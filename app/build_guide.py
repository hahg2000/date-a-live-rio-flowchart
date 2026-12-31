"""只读索引本机 Steam 中文版的选择菜单、地图和存档时间。无需第三方库。"""
import hashlib
import json
import os
import re
import struct
import sys
import time
from collections import defaultdict
from datetime import datetime
from save_metadata import scan_metadata
from stsc import PRM, instructions
from story_history import annotate_history
from story_index import PREVIEW_SCRIPT, add_story_nodes, annotate_endings, PreviewFeed, StoryIndex, write_atomic
from transition_dag import build_transition_dag
from ending_rules import analyze_endings
from round_gates import analyze_round_gates
from state_replay import ReplayEngine
from runtime_paths import (APP_DIR, ROOT, FROZEN, ScriptUnavailable, detect_saves,
                           read_paths, read_script, script_path)

WEB_DIR = APP_DIR / "web"
PATHS = read_paths()
SAVES = PATHS.get("SAVES") or detect_saves()
SCRIPT_FILE = script_path(PATHS)
OUT = ROOT / "约战流程图.html"
PORTABLE_OUT = (ROOT if FROZEN else ROOT / "output") / "约战流程图-离线版.html"
NAMES = ["十香", "折纸", "四糸乃", "狂三", "琴里", "八舞", "美九", "或守", "或守"]
ACTORS = dict(zip(("TOUKA", "ORIGAMI", "YOSHINO", "KURUMI", "KOTORI", "RINNE"),
                  NAMES[:5] + ["凛祢"]))
ACTORS.update(REINE="令音", RYOUKO="燎子", KANNAZUKI="神无月", AIMAIMII="亚衣她们",
              TONOMACHI="殿町", TAMAE="小珠")


def u32(data, i):
    return struct.unpack_from("<I", data, i)[0]


def scripts(data, include_memory=False):
    # Script.pck contains a Filename list and an aligned Pack table.
    pack = (u32(data, 20) + 7) & ~7
    if data[:8] != b"Filename" or data[pack:pack + 4] != b"Pack":
        raise ValueError("无法识别此版本的剧情文件")
    count = u32(data, pack + 24)
    if u32(data, 24) != count * 4:
        raise ValueError("脚本目录大小不符")
    for j in range(count):
        p = 24 + u32(data, 24 + 4 * j)
        name = data[p:data.index(0, p)].decode("ascii")
        pos, size = struct.unpack_from("<II", data, pack + 28 + 8 * j)
        block = data[pos:pos + size]
        if (block[:4] != b"STSC" or len(block) != size or block[60] != 14 or
                block[12:44].split(b"\0")[0].decode("ascii").lower() != name.split("/")[-1].lower()):
            raise ValueError(f"无法识别脚本 {name}")
        if "/" in name or include_memory:
            yield name.removesuffix(".bin"), block


def inspect(block):
    """Accept only pointers into the string table and branch targets inside this script."""
    end = u32(block, 61)
    strings = {}
    for m in re.finditer(rb"[^\0]+", block[end:]):
        strings[end + m.start()] = m.group().decode("utf-8")
    options, locations, links = [], [], []
    for m in re.finditer(rb"[\x0fSV]", block[60:end]):
        i = 60 + m.start()
        if block[i] == 15:
            ref = strings.get(u32(block, i + 1), "")
            if ref.startswith(("1st/", "2nd/", "3rd/")):
                links.append((i, ref))
        elif i + 11 <= end and block[i] == 83:
            target, text, number = struct.unpack_from("<IIH", block, i + 1)
            if 60 <= target < end and text in strings:
                if number != len(options):
                    raise ValueError("遇到不连续的选择编号")
                options.append((target, strings[text], block[i + 11] == 84))
        elif i + 11 <= end and block[i] == 86:
            place, text, target = struct.unpack_from("<HII", block, i + 1)
            if 60 <= target < end and text in strings and place < 40:
                locations.append((target, strings[text]))

    # Some menus have multiple pages or repeat an option under another condition.
    paging = any(text in ("上一页", "下一页") for _, text, _ in options)
    menus, current = [], []
    for target, text, last in options:
        if text not in ("上一页", "下一页") and (target, text) not in current:
            current.append((target, text))
        if last and not paging:
            menus.append(current)
            current = []
    if current:
        menus.append(current)

    locations.sort()
    places = []
    for (start, place), (stop, _) in zip(locations, locations[1:] + [(end, "")]):
        # Drop empty-location fallbacks and city/school navigation.
        for offset, dest in links:
            if start <= offset < stop and "/etc_" not in dest:
                places.append((place, dest))
    return menus, places, list(dict.fromkeys(t for _, t in links))


def event_scores(path, block, menus):
    """Limit point annotations to the two known sets of date scripts.

    These counters are used for the next map / route selection, not percentages.
    In nested menus the start address identifies the owning answer, including
    a parent answer placed physically after the nested branch.
    """
    first = re.fullmatch(r"1st/day0[123]_([A-Z]+)[12]b?", path)
    second = re.fullmatch(r"2nd/50([1-7])_0[1-4]_[0-9]{2}", path)
    if first and first[1] in ("TOUKA", "ORIGAMI", "YOSHINO", "KURUMI", "KOTORI"):
        counter = 2 + list(ACTORS).index(first[1])
    elif second:
        counter = 257 + int(second[1])
    else:
        return {}, None
    add = b'\x17' + struct.pack('<I', PRM + counter)
    starts = sorted((target, j, i) for j, menu in enumerate(menus)
                    for i, (target, _) in enumerate(menu))
    choices = {}
    automatic = None
    for m in re.finditer(re.escape(add), block[:u32(block, 61)]):
        amount = struct.unpack_from('<i', block, m.start() + 5)[0]
        if amount not in (-1, 0, 1, 2):
            continue
        if not starts:
            automatic = amount
        elif m.start() >= starts[0][0]:
            _, j, i = max(a for a in starts if a[0] <= m.start())
            choices[j, i] = amount
    # The second title tests the event answers for +1; the other answers add 0.
    if second:
        for _, j, i in starts:
            choices.setdefault((j, i), 0)
    return choices, automatic


def person(path):
    game, stem = path.split("/")
    if game == "1st":
        match = re.search(r"_([A-Z]+)", stem)
        return ACTORS.get(match[1], "") if match else ""
    if game == "2nd" and re.match(r"[56]0[1-9]_", stem):
        return NAMES[int(stem[2]) - 1]
    return ""


def describe(path, is_map):
    game, stem = path.split("/")
    who = person(path)
    if game == "1st":
        if stem.startswith("start"):
            return 0, "序章", "序章选择" if stem == "start01" else "序章对话"
        day = int(stem[3:5])
        date = ["", "6 月 26 日", "6 月 27 日", "6 月 28 日", "6 月 29 日",
                "6 月 30 日", "7 月 1 日", "7 月 2 日"][day]
        title = f"地图 {int(stem[-1])}" if is_map else who or "共同剧情"
        return day, date, title
    if game == "3rd":
        day = 4 if stem.startswith("904") else int(stem[2])
        return day, f"第 {day} 天", "地点选择" if is_map else "剧情选择"
    code = int(stem[:3])
    if code < 9:
        label = {1: "序章选择", 3: "约会邀请", 4: "场景回想菜单"}[code]
        return 0, "序章", label
    if 601 <= code <= 609:
        return min(code, 608), who + "路线", who + "篇"
    if 501 <= code <= 507:
        day = int(stem[4:6])
    else:
        day = sum(code >= k for k in [9, 14, 18, 22])
    return day, f"第 {day} 天", "地点选择" if is_map else who or "共同剧情"


def index(data):
    blocks = dict(scripts(data))
    return index_blocks(blocks)


def index_blocks(blocks):
    records = {name: inspect(d) for name, d in blocks.items()}
    points = {name: event_scores(name, blocks[name], menus)
              for name, (menus, _, _) in records.items()}
    nodes, by_path, incoming = [], defaultdict(list), defaultdict(list)
    for path, (_, places, _) in records.items():
        for place, dest in places:
            incoming[dest].append((path, place))
    for path, (menus, places, _) in records.items():
        if not menus and not places:
            continue
        game = int(path[0])
        order, chapter, title = describe(path, bool(places))
        # Compare a matched line with the choice command at this exact menu.
        # Paged menus may have multiple commands for a single node.
        menu_pcs = [pc for pc, op, _ in instructions(blocks[path]) if op == 0x54]
        if incoming[path]:
            title += " · " + incoming[path][0][1]
        for j, menu in enumerate([places] if places else menus):
            items = []
            for i, (a, b) in enumerate(menu):
                if places:
                    actor = person(b)
                    item = {"text": a + (" · " + actor if actor else ""), "path": b,
                            "event": b, "actor": actor,
                            "side": bool(re.search(r"/(?:nig_|70[1-8]_|910_)", b))}
                    automatic = points.get(b, ({}, None))[1]
                    if automatic is not None:
                        item["points"] = automatic
                else:
                    item = {"text": b.replace(r"\n", " ").strip()}
                    if (j, i) in points[path][0]:
                        item["points"] = points[path][0][j, i]
                items.append(item)
            node = dict(id=f"{path}#{j}", game=game, chapter=chapter, title=title, order=order,
                        map=bool(places), items=items, next=[], parents=[])
            if not places and len(menu_pcs) == len(menus):
                node["menuOffset"] = menu_pcs[j]
            nodes.append(node)
            by_path[path].append(node)

    def following(paths):
        # Collapse passages without choices. Conditional story flags are not evaluated.
        found, visited = [], set()
        queue = list(paths)
        for path in queue:
            if path in visited or path not in records:
                continue
            visited.add(path)
            if path in by_path:
                found.append(by_path[path][0]["id"])
            elif "/etc_" not in path and "/nig_" not in path:
                queue.extend(records[path][2])
        return found

    for path, seq in by_path.items():
        all_exits = following(records[path][2])
        exits = [k for k in all_exits if k != seq[0]["id"]]
        # 606_13_50 jumps directly to the other sister's script for choice B.
        # The second local menu is only on the first sister's branch.
        if path == "2nd/606_13_50":
            for item, child in zip(seq[0]["items"], [seq[1], by_path["2nd/606_13_23"][0]]):
                item["to"] = child["id"]
                child["parents"].append(seq[0]["id"])
            continue
        # Common dispatch scripts list all five routes, even after locking into one.
        if re.fullmatch(r"1st/day05_[A-Z]+3", path):
            exits = [k for k in exits if person(k.split("#")[0]) == person(path)]
        for j, node in enumerate(seq):
            if seq[0]["id"] in all_exits:
                node["repeat"] = True
            if node["map"]:
                for item in node["items"]:
                    dest = item.pop("path")
                    if dest in by_path:
                        child = by_path[dest][0]
                        item["to"] = child["id"]
                        child["parents"].append(node["id"])
                    else:
                        item["next"] = [k for k in following([dest]) if k != node["id"]]
                node["items"].sort(key=lambda x: "to" not in x)
            elif j + 1 < len(seq):
                # In these scenes only one answer enters the nested menu.
                nested = {"1st/day03_TOUKA2": 0, "1st/day03_ORIGAMI1": 0,
                          "2nd/609_12_21": 1}
                if path in nested and (path[0] == "1" or j > 0):
                    node["items"][nested[path]]["to"] = seq[j + 1]["id"]
                    seq[j + 1]["parents"].append(node["id"])
                    node["next"] = exits
                else:
                    node["next"] = [seq[j + 1]["id"]]
            else:
                node["next"] = exits

    # Sort by chapter for browsing, without implying that file order is play order.
    def order_key(n):
        path = n["id"].split("#")[0]
        if n["game"] == 1:
            if incoming[path]:
                rank = int(incoming[path][0][0][-1]) * 10 + 1
            elif n["map"]:
                rank = int(path[-1]) * 10
            elif "01" in path.split("_")[-1] or path.endswith("YOSHINO0"):
                rank = 1
            else:
                rank = 30
        else:
            rank = int(path[4:7])
        return n["game"], n["order"], rank

    nodes.sort(key=order_key)
    counts = defaultdict(int)
    for n in nodes:
        key = n["game"], n["chapter"], n["title"]
        counts[key] += 1
    number = defaultdict(int)
    for n in nodes:
        key = n["game"], n["chapter"], n["title"]
        if counts[key] > 1:
            number[key] += 1
            n["title"] += f" {number[key]:02d}"
        del n["order"]
    add_story_nodes(nodes, blocks)
    annotate_endings(nodes, blocks)
    return nodes


_ENDING_CACHE = {}


def load_story():
    """Shared, version-checked script index. No HTML, DAG or save exports."""
    archive, mapping = read_script(SCRIPT_FILE)
    pck_sha = mapping["metadata"]["pck_sha256"]
    blocks = dict(scripts(archive, include_memory=True))
    nodes = index_blocks({name: block for name, block in blocks.items() if name != "memory"})
    annotate_history(nodes, blocks)
    memory = blocks.pop("memory")
    story = StoryIndex(blocks, nodes, memory)
    return story, nodes, mapping, memory, pck_sha


def build_guide_index():
    """Derive the shareable guide data without opening any player's files."""
    story, nodes, mapping, memory, pck_sha = load_story()
    blocks = story.blocks
    # Derive the transition table from this script pack. Never load/write a
    # path cache or enumerate the player's possible histories at build time.
    engine = ReplayEngine(blocks, nodes, [p["index"] for p in mapping["parameters"]])
    transition_dag = build_transition_dag(engine, nodes)
    if transition_dag["unsupported"]:
        locations = sorted({f"{u['script']}@{u['pc']} {u['reason']}" for u in transition_dag["unsupported"]})
        print("[transition] 尚未覆盖的脚本位置 " + "、".join(locations),
              file=sys.stderr)
    trial_rules = story.conditions.trial_rules(nodes)
    round_gates = analyze_round_gates(nodes, transition_dag, maria_flag=trial_rules["unlocks"]["maria"]["local"])
    endings = _ENDING_CACHE.get(pck_sha + ":endings")
    if endings is None:
        endings = analyze_endings({**blocks, "memory": memory}, nodes)
        _ENDING_CACHE[pck_sha + ":endings"] = endings
    params = {str(p["index"]): p["meaning"] for p in mapping["parameters"]}
    return dict(nodes=nodes, params=params, trialRules=trial_rules, transitionDag=transition_dag,
                roundGates=round_gates, endingRules=endings), story


def render_guide(index, *, files=None, session=None):
    # None means a standalone page. An empty list still enables local sync.
    portable = files is None
    payload = dict(**index, saves=[] if portable else files,
                   previewScript=None if portable else PREVIEW_SCRIPT.as_posix(),
                   stamp=datetime.now().strftime("%Y-%m-%d %H:%M"))
    if session and not portable:
        payload["session"] = session
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c")
    page = (WEB_DIR / "guide.template").read_text(encoding="utf-8")
    for name in ("tokens.css", "atlas.css", "atlas.js", "play.css", "play.js", "evidence.js", "early_infer.js",
                 "trial_base.js", "trial.js", "views.js",
                 "locations.css", "locations.js", "save_list.js", "status.css", "status.js", "status_export.js", "live.js",
                 "checkpoints.js", "patch.js", "synthesize.js"):
        local_service = name in ("live.js", "checkpoints.js", "patch.js", "synthesize.js")
        content = "" if portable and local_service else (WEB_DIR / name).read_text(encoding="utf-8")
        page = page.replace(f"/*{name}*/", content)
    return page.replace("/*DATA*/", encoded)


def prepare_guide(*, portable=False, session=None):
    index, story = build_guide_index()
    files = None if portable else list(scan_metadata(SAVES))
    page = render_guide(index, files=files, session=session)
    return page, index["nodes"], files or [], PreviewFeed(ROOT, story)


def build_page():
    return prepare_guide()[:3]


INDEX = APP_DIR / "portable_index.json"
INDEX_SOURCES = (
    "build_guide.py", "conditions.py", "early_rules.py", "ending_rules.py", "prm_map.json",
    "round_gates.py", "save_metadata.py", "state_replay.py", "story_history.py",
    "story_index.py", "stsc.py", "transition_dag.py",
)


def index_digest():
    # Normalize checkout line endings. CSS, JS and templates are always read fresh.
    digest = hashlib.sha256()
    for name in INDEX_SOURCES:
        digest.update((APP_DIR / name).read_text(encoding="utf-8").encode("utf-8"))
    return digest.hexdigest()


def read_index():
    snapshot = json.loads(INDEX.read_text(encoding="utf-8"))
    # Frozen apps contain the snapshot checked by the packager, no Python sources.
    if not FROZEN and snapshot["generator"] != index_digest():
        raise ValueError("离线索引已过期，请在装有游戏的电脑运行 python app/package_windows.py --refresh-index")
    index = snapshot["index"]
    if set(index) != {"nodes", "params", "trialRules", "transitionDag", "roundGates", "endingRules"} or not index["nodes"]:
        raise ValueError("离线索引字段异常，请重新生成或下载手册。")
    return index


def write_offline_page(page=None):
    """Keep the last synced HTML, snapshots and browser storage separate."""
    if page is None:
        page = render_guide(read_index())
    PORTABLE_OUT.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(PORTABLE_OUT, page.encode("utf-8"))
    return PORTABLE_OUT


def offline_fallback(error, *, open_page):
    path = write_offline_page()
    print(f"{error} 已生成离线手册 {path}\n存档同步未启动。可运行 python app/desktop.py 选择剧本文件。")
    if open_page:
        os.startfile(path)


def main():
    page, nodes, files, feed = prepare_guide()
    result = feed.refresh()
    OUT.write_text(page, encoding="utf-8")
    maps = sum(n["map"] for n in nodes)
    scenes = sum(bool(n.get("scene")) for n in nodes)
    print(f"已生成 {len(nodes) - maps - scenes} 组选项、{maps} 张地图、{scenes} 个剧情节点。")
    rows = result["records"]
    print(result.get("warning") or f"已定位 {sum(bool(r['nodeId']) for r in rows)}/{len(rows)} 份存档。")
    return feed


def run():
    if "--portable" in sys.argv:
        write_offline_page(prepare_guide(portable=True)[0])
        print(f"已生成单文件离线手册，不含本机存档信息。{PORTABLE_OUT}")
        if "--open" in sys.argv:
            os.startfile(PORTABLE_OUT)
        return
    feed = main()
    if "--open" in sys.argv:
        os.startfile(OUT)
    if "--watch" in sys.argv:
        print("保持此窗口打开。saves.json 更新时，流程图与核对表会自动刷新。")
        try:
            last = None
            while True:
                time.sleep(2)
                error = feed.refresh().get("warning")
                if error != last:
                    print(error or "存档预览已恢复同步。")
                    last = error
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    try:
        run()
    except ScriptUnavailable as error:
        offline_fallback(error, open_page="--open" in sys.argv)
