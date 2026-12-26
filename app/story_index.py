"""Match already exported, plain JSON previews to the Chinese story graph."""
from collections import defaultdict
from datetime import datetime
import csv
import io
import json
import os
from pathlib import Path
import re
import struct
import tempfile
from threading import Lock
import unicodedata

from stsc import U32, instructions, parse_if
from conditions import ScriptConditions

PREVIEW_SCRIPT = Path("app/saves.js")
MATCH_REPORT = Path("output/存档匹配核对表.csv")

CHEER = "1st/day02_01a"
AFTER_CHEER = "1st/day02_01b"
REUNION = "1st/day01_02"
CHEER_ROUTES = ("1st/day02_TOUKA0", "1st/day02_ORIGAMI0", "1st/day02_RINNE0")


def annotate_endings(nodes, blocks):
    """Read the seven personal-route counters independently of map points.

    Restrict this to known DALRR menus. Require both outgoing scene families,
    the comparison against the same counter and a verified +1 in a menu branch.
    """
    by_path = defaultdict(list)
    for node in nodes:
        by_path[node["id"].split("#")[0]].append(node)
    for actor in range(1, 8):
        prefix = f"2nd/60{actor}_"
        counter = 0xA1000109 + actor
        threshold = None
        scored = []
        for path, b in blocks.items():
            if not path.startswith(prefix):
                continue
            seq = list(instructions(b))
            jumps = [(pos, dest) for pos, op, dest in seq if op == 0x0F]
            # The final branch compares the personal counter with a literal.
            # Both sisters share a threshold, then split by their earlier choice.
            for pos, op, _ in seq:
                if op != 0x1D:
                    continue
                (operator, lhs, rhs), target = parse_if(b, pos)
                if lhs != counter or operator not in (">", ">=") or not isinstance(rhs, int):
                    continue
                above = [s for a, s in jumps if pos < a < target]
                below = [s for a, s in jumps if target <= a]
                if (above and below and all(re.match(prefix+r"[13]8_", s) for s in above)
                        and all(re.match(prefix+r"[13]9_", s) for s in below)):
                    threshold = rhs + (operator == ">")
            choices = [(U32.unpack_from(b, a+1)[0], t) for a, op, t in seq if op == 0x53]
            options = [(n, i, v) for n in by_path[path] for i, v in enumerate(n["items"])]
            if not options or [normalize(t) for _, t in choices] != [normalize(v["text"]) for _, _, v in options]:
                continue
            targets = sorted((start, i) for i, (start, _) in enumerate(choices))
            for pos, op, _ in seq:
                if op != 0x17 or struct.unpack_from("<Ii", b, pos+1) != (counter, 1):
                    continue
                # Ignore reward commands outside the menu or after its branch merges.
                branch = [(a, i) for a, i in targets if a <= pos]
                if not branch:
                    continue
                start, i = branch[-1]
                if any(start <= pc < pos and cmd in (0x06, 0x0F, 0x53) for pc, cmd, _ in seq):
                    continue
                n, _, item = options[i]
                scored.append((n, item))
        if threshold and scored:
            for node, item in scored:
                node["endingThreshold"] = threshold
                for v in node["items"]:
                    v.setdefault("endingPoint", 0)
                item["endingPoint"] = 1


def add_story_nodes(nodes, blocks):
    """Restore collapsed scenes without renumbering any menus."""
    ids = {n["id"]: n for n in nodes}
    menu = ids[CHEER + "#0"]
    jumps = list(instructions(blocks[CHEER]))
    targets = [U32.unpack_from(blocks[CHEER], p + 1)[0] for p, op, _ in jumps if op == 0x53]
    destinations = [[text for p, op, text in jumps if start <= p < stop and op == 0x0F]
                    for start, stop in zip(targets, targets[1:] + [len(blocks[CHEER])])]
    if destinations != [[route] for route in CHEER_ROUTES]:
        raise ValueError("加油对象的分支已变化，请核对中文版剧本")

    def scene(path, title, date, parents, following):
        return dict(id=path + "#scene", game=1, chapter=date, title=title, map=False,
                    scene=True, items=[], parents=parents, next=following)

    # A shared dialogue after the second map. Do not infer which girl was visited.
    previous = []
    for n in nodes:
        if n["id"].startswith("1st/day01_") and not n["map"]:
            if any(op == 0x0F and t == REUNION for _, op, t in instructions(blocks[n["id"].split("#")[0]])):
                previous.append(n["id"])
                n["next"] = [REUNION + "#scene"]
    shared = scene(REUNION, "共通剧情 · 地图 2 后", "6 月 26 日", previous, [menu["id"]])
    for event in ids["1st/day01_mp2#0"]["items"]:
        if not event.get("to") and event["event"] in blocks:
            exits = {t for _, op, t in instructions(blocks[event["event"]]) if op == 0x0F}
            if exits == {REUNION}:
                event["next"] = [shared["id"]]
    menu["parents"].append(shared["id"])
    after = []
    merge = scene(AFTER_CHEER, "加油后汇合", menu["chapter"], [], list(menu["next"]))
    if {t for _, op, t in instructions(blocks[AFTER_CHEER]) if op == 0x0F} != {"1st/day02_mp1"}:
        raise ValueError("加油后汇合的剧本已变化，请核对流程图")
    for target in merge["next"]:
        ids[target]["parents"].append(merge["id"])
    for item, path in zip(menu["items"], CHEER_ROUTES):
        route_exits = {t for _, op, t in instructions(blocks[path]) if op == 0x0F}
        if route_exits != {AFTER_CHEER}:
            raise ValueError("加油后汇合的剧本已变化，请核对流程图")
        child = scene(path, item["text"].removeprefix("去") + "后", menu["chapter"],
                      [menu["id"]], [merge["id"]])
        item["to"] = child["id"]
        merge["parents"].append(child["id"])
        after.append(child)
    menu["title"] = "加油对象"
    menu["next"] = []
    i = nodes.index(menu)
    nodes[i:i+1] = [shared, menu, *after, merge]


def normalize(s):
    text = unicodedata.normalize("NFKC", s.replace("\\n", "\n"))
    return re.sub(r"[\s\u200b\ufeff]+", "", text).strip("「」『』“”\"")


def clean_preview(raw):
    text = unicodedata.normalize("NFKC", raw.replace("\\n", "\n"))
    text = re.split(r"游玩时间\s*:", text, maxsplit=1)[0]
    text = re.sub(r"^\s*(?:日期\s*:[^\n]*|序章)\s*(?:\n|$)", "", text)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return "empty", ""
    if "地图移动" in lines[0]:
        return "map", "地图移动"
    if "选项" in lines[0] and len(lines[0]) <= 8:
        return "choices", "\n".join(lines[1:])
    # Preview names can be on their own line or precede the opening quote.
    if len(lines) > 1 and len(lines[0]) <= 12 and not lines[0].startswith(("「", "『", "“")):
        if lines[1].startswith(("「", "『", "“")) or lines[0].endswith(":"):
            lines.pop(0)
    lines[0] = re.sub(r"^[^「『“:。！？]{1,12}(?::\s*|(?=[「『“]))", "", lines[0])
    return "line", "".join(lines)


class StoryIndex:
    """The archive stays local. Cache only the scripts referenced by previews."""
    def __init__(self, blocks, nodes, memory=None):
        self.blocks = blocks
        self.conditions = ScriptConditions({**blocks, "memory": memory} if memory else blocks)
        self.paths = {p.casefold(): p for p in blocks}
        self.by_path = defaultdict(list)
        self.event_maps = defaultdict(list)
        for node in nodes:
            self.by_path[node["id"].split("#")[0]].append(node)
            if node["map"]:
                for item in node["items"]:
                    self.event_maps[item["event"]].append((node, item["text"]))
        self.cache = {}

    def nearby(self, path):
        """Only follow a unique map entry or an unbranched FileJump chain."""
        events = self.event_maps[path]
        if len(events) == 1:
            node, place = events[0]
            return node, "事件所在地图 · " + place
        visited = set()
        while path not in visited:
            visited.add(path)
            exits = {t for _, op, t in instructions(self.blocks[path]) if op == 0x0F}
            if len(exits) != 1:
                break
            path = exits.pop()
            if path not in self.blocks:
                break
            if self.by_path.get(path):
                return self.by_path[path][0], "后续首个节点 · 静态顺序"
        return None, "命中台词，图中尚无该剧本的节点"

    def dialogue(self, path):
        if path not in self.cache:
            lines, menus = [], []
            for pos, op, text in instructions(self.blocks[path]):
                if op == 0x50 and normalize(text):
                    lines.append((pos, normalize(text)))
                elif op == 0x54:
                    menus.append((pos, len(lines)))
            self.cache[path] = lines, menus
        return self.cache[path]

    def match(self, record):
        row = {k: record[k] for k in ("slot", "file", "saved_at", "script", "preview")}
        path = row["script"].strip().replace("\\", "/").casefold().removesuffix(".bin")
        path = self.paths.get(path)
        nodes = self.by_path.get(path, [])
        if "prm" in record:
            for field in ("prm", "flags_8100", "flags_8200", "mtime_ms"):
                row[field] = record.get(field)
            if path:
                row["refs"] = self.conditions.refs[path]
                row["checks"] = self.conditions.checks(path, row)
        kind, text = clean_preview(row["preview"])
        key = normalize(text)

        def result(n, via, hit="", confidence="高"):
            return dict(row, nodeId=n["id"] if n else None, nodeName=n["title"] if n else "待核对",
                        chapter=n["chapter"] if n else "", method=via, hit=hit,
                        confidence=confidence if n else "待核对")

        if not path:
            return result(None, "未找到剧本")
        if kind == "map":
            maps = [n for n in nodes if n["map"]]
            return result(maps[0] if len(maps) == 1 else None, "地图标记", text)
        if not key:
            return result(None, "没有可匹配的文本")
        exact = [n for n in nodes if not n["map"] and not n.get("scene")
                 and key == normalize("".join(x["text"] for x in n["items"]))]
        if kind == "choices" and path == "1st/day04_03" and row.get("checks"):
            visible = [item["text"] for i, item in zip((0, 2, 4, 1, 3), nodes[0]["items"])
                       if row["checks"][f"with{i}"]["ok"] or row["checks"][f"with{i}"].get("fallback")]
            if key == normalize("".join(visible)):
                return result(nodes[0], "条件筛选后的完整选项", " / ".join(visible))
        if kind == "choices" or exact:
            if len(exact) != 1:
                return result(None, "选项组合不完整或重复", text.replace("\n", " / "))
            return result(exact[0], "完整选项", " / ".join(x["text"] for x in exact[0]["items"]))
        lines, menus = self.dialogue(path)
        hits = [i for i, (_, line) in enumerate(lines) if key == line]
        # Unquoted internal monologues can still have a separate speaker line.
        if not hits:
            body = re.split(r"游玩时间\s*[:：]", row["preview"].replace("\\n", "\n"), maxsplit=1)[0]
            lines_in_save = [s.strip() for s in body.splitlines() if s.strip()]
            if lines_in_save and lines_in_save[0].startswith(("日期", "序章")):
                lines_in_save.pop(0)
            if len(lines_in_save) > 1 and len(lines_in_save[0]) <= 8:
                without_name = normalize("".join(lines_in_save[1:]))
                if len(without_name) >= 8:
                    hits = [i for i, (_, line) in enumerate(lines) if without_name == line]
                    if hits:
                        key = without_name
        partial = False
        if not hits and len(key) >= 8:
            hits = [i for i, (_, line) in enumerate(lines) if key in line]
            partial = True
        if len(hits) != 1:
            return result(None, "剧本内重复台词" if hits else "台词未命中", key)
        i = hits[0]
        row["lineNumber"] = i + 1
        row["lineOffset"] = hex(lines[i][0])
        if not nodes:
            nearby, method = self.nearby(path)
            return result(nearby, method, key, "中")
        if len(nodes) == 1 and nodes[0].get("scene"):
            return result(nodes[0], "唯一台词片段" if partial else "剧本内唯一台词",
                          key, "中" if partial else "高")
        if len(nodes) == 1:
            return result(nodes[0], "同剧本附近节点", key, "中")
        if len(menus) != len(nodes):
            return result(None, "菜单数不一致", key)
        preceding = [j for j, (_, count) in enumerate(menus) if count == i+1]
        if len(preceding) == 1:
            return result(nodes[preceding[0]], "菜单前台词 · 静态顺序", key, "中")
        # Distance is measured in dialogue lines, never by a global message ID.
        distance = [abs(i + .5 - line_count) for _, line_count in menus]
        if distance.count(min(distance)) != 1:
            return result(None, "相邻菜单等距", key)
        j = distance.index(min(distance))
        return result(nodes[j], "最近菜单 · 静态顺序", key, "中")


def match_records(index, source):
    if not isinstance(source, list):
        raise ValueError("需要 JSON 数组")
    matched, seen = [], set()
    for s in source:
        if (not isinstance(s, dict) or type(s.get("slot")) is not int or not 1 <= s["slot"] <= 1000
                or s["slot"] in seen or not all(isinstance(s.get(k), str)
                    for k in ("file", "saved_at", "script", "preview"))):
            raise ValueError("记录缺少字段或槽号重复")
        seen.add(s["slot"])
        timestamp = datetime.strptime(s["saved_at"], "%Y-%m-%d %H:%M:%S")
        matched.append(index.match(dict(s, saved_at=timestamp.isoformat(" "))))
    return sorted(matched, key=lambda row: row["slot"])


def write_atomic(path, content):
    if path.exists() and path.read_bytes() == content:
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        name = Path(tmp.name)
        tmp.write(content)
    try:
        os.replace(name, path)
    finally:
        name.unlink(missing_ok=True)


def publish(folder, records):
    rows = io.StringIO(newline="")
    out = csv.writer(rows)
    out.writerow(["槽位", "保存时间", "文件", "剧本", "节点 ID", "章节", "节点名称", "置信度", "依据", "命中文本"])
    for r in records:
        fields = [r[k] for k in ("slot", "saved_at", "file", "script", "nodeId", "chapter",
                                 "nodeName", "confidence", "method", "hit")]
        out.writerow(["'" + x if isinstance(x, str) and x.lstrip().startswith(("=", "+", "-", "@"))
                      else x for x in fields])
    encoded = json.dumps(records, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    script_path = folder / PREVIEW_SCRIPT
    script_path.parent.mkdir(exist_ok=True)
    write_atomic(script_path, ("window.SAVES_DATA = " + encoded + ";\n").encode("utf-8"))
    report = folder / MATCH_REPORT
    report.parent.mkdir(exist_ok=True)
    write_atomic(report, rows.getvalue().encode("utf-8-sig"))


class PreviewFeed:
    """Publish only complete JSON snapshots. A partial export never replaces good data."""
    def __init__(self, folder, index):
        self.folder, self.index = Path(folder), index
        self.source = self.folder / "saves.json"
        self.previous = None
        self.records = []
        self.lock = Lock()

    def refresh(self):
        with self.lock:
            try:
                raw = self.source.read_bytes()
                if raw != self.previous:
                    records = match_records(self.index, json.loads(raw.decode("utf-8-sig")))
                    publish(self.folder, records)
                    self.records, self.previous = records, raw
                return dict(records=self.records)
            except (ValueError, OSError, IndexError, struct.error) as e:
                return dict(records=self.records, warning="未能更新存档预览，请检查 saves.json。" + str(e))
