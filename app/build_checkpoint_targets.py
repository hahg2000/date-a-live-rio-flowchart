"""Generate checkpoint_targets.json from the verified Chinese script pack.

Each choice group triggers on the nearest Mes line before its ShowChoices
instruction.  Map screens trigger on their MapPlace anchor, with fallback
triggers on the last Mes before entering the map (for maps that do not allow
quick saving).  Run with: python -B -X utf8 app/build_checkpoint_targets.py
"""
import hashlib
import json
from pathlib import Path
import sys

APP_DIR = Path(__file__).resolve().parent
ROOT = APP_DIR.parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from build_guide import GAME, scripts, index_blocks
from stsc import instructions

ENTRY = 0x3C
TARGETS_FILE = ROOT / "checkpoint_targets.json"


def _u32(data, offset):
    return int.from_bytes(data[offset:offset + 4], "little")


def _short(text, limit=88):
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _nearest_mes(seq, before):
    found = None
    for pc, op, text in seq:
        if pc >= before:
            break
        if op == 0x50:
            found = (pc, text)
    return found


def _label(node):
    label = f"{node['chapter']} · {node['title']}"
    if node.get("map"):
        # Keep the date prefix on map titles, e.g. 6 月 26 日 · 地图 1.
        label = f"{node['chapter']} · {node['title']}"
    return label


def build_targets(archive_bytes=None):
    archive = archive_bytes
    if archive is None:
        archive = (GAME / "Data/CHN/Script/Script.pck").read_bytes()
    mapping = json.loads((APP_DIR / "prm_map.json").read_text(encoding="utf-8-sig"))
    pck_sha = hashlib.sha256(archive).hexdigest()
    if mapping.get("metadata", {}).get("pck_sha256") not in (None, pck_sha):
        raise ValueError("Script.pck 与 prm_map.json 版本不符")
    blocks = dict(scripts(archive, include_memory=False))
    nodes = index_blocks(blocks)
    seqs = {path: list(instructions(block)) for path, block in blocks.items()}

    # Incoming FileJump edges are used to find the last stable dialogue line
    # before entering a map script.
    incoming = {}
    for path, seq in seqs.items():
        for pc, op, text in seq:
            if op == 0x0F and text in blocks:
                incoming.setdefault(text, []).append((path, pc))

    menu_nodes = [n for n in nodes if not n["map"] and not n.get("scene")]
    map_nodes = [n for n in nodes if n["map"]]

    # Resolve fallback map triggers first so ambiguous generic side-event
    # scripts (for example 2nd/70x_*_* shared by several maps) are dropped.
    fallback_candidates = {}
    for node in map_nodes:
        path = node["id"].split("#")[0]
        for source, jump_pc in incoming.get(path, []):
            if "/etc_" in source or "/nig_" in source:
                continue
            seq = seqs.get(source, [])
            mes = _nearest_mes(seq, jump_pc)
            if not mes:
                continue
            key = (source, mes[0])
            fallback_candidates.setdefault(key, []).append(node["id"])
    unique_fallbacks = {}
    for (source, mes_pc), owners in fallback_candidates.items():
        if len(owners) == 1:
            unique_fallbacks.setdefault(owners[0], []).append((source, mes_pc))

    targets = []
    for node in menu_nodes:
        path = node["id"].split("#")[0]
        seq = seqs[path]
        node_index = int(node["id"].split("#")[1])
        shows = [pc for pc, op, _ in seq if op == 0x54]
        show_pc = node.get("menuOffset")
        if show_pc is None:
            show_pc = shows[node_index] if node_index < len(shows) else None
        if show_pc is None:
            raise ValueError(f"无法确定 {node['id']} 的 ShowChoices 偏移")
        mes = _nearest_mes(seq, show_pc)
        if mes:
            trigger_kind, trigger_pc, trigger_text = "Mes", mes[0], mes[1]
        else:
            # Menus at script start or special memory menus have no preceding
            # Mes instruction.  They still get a target on ShowChoices itself;
            # if that screen cannot quick-save the server records a skip.
            trigger_kind, trigger_pc, trigger_text = "ShowChoices", show_pc, ""
        options = [item["text"] for item in node["items"]]
        target = {
            "target_id": node["id"],
            "node_id": node["id"],
            "work": path.split("/")[0],
            "script": path,
            "node_index": node_index,
            "type": "choice",
            "label": _label(node),
            "option_summary": _short(" / ".join(options)),
            "options": options,
            "trigger_kind": trigger_kind,
            "trigger_off": trigger_pc - ENTRY,
            "anchor_offset": trigger_pc,
            "trigger_text": _short(trigger_text, 140),
            "showchoices_offset": show_pc,
            "menu_offset": node.get("menuOffset"),
        }
        if trigger_kind == "ShowChoices":
            target["trigger_note"] = "无前置 Mes，使用 ShowChoices 锚点；若该画面不可快速保存则记录跳过原因"
        targets.append(target)

    for node in map_nodes:
        path = node["id"].split("#")[0]
        seq = seqs[path]
        places = [pc for pc, op, _ in seq if op == 0x56]
        starts = [pc for pc, op, _ in seq if op == 0x5A]
        inits = [pc for pc, op, _ in seq if op == 0x5B]
        if not places:
            raise ValueError(f"{node['id']} 没有 MapPlace 指令")
        options = [item["text"] for item in node["items"]]
        fallbacks = []
        for source, mes_pc in sorted(unique_fallbacks.get(node["id"], [])):
            seq_source = seqs[source]
            text = next((t for pc, op, t in seq_source if pc == mes_pc and op == 0x50), "")
            fallbacks.append({
                "script": source,
                "trigger_kind": "Mes",
                "trigger_off": mes_pc - ENTRY,
                "anchor_offset": mes_pc,
                "trigger_text": _short(text, 140),
            })
        targets.append({
            "target_id": node["id"],
            "node_id": node["id"],
            "work": path.split("/")[0],
            "script": path,
            "node_index": 0,
            "type": "map",
            "label": _label(node),
            "option_summary": _short(f"{len(options)} 处地点：" + " / ".join(options)),
            "options": options,
            "trigger_kind": "MapPlace",
            "trigger_off": places[0] - ENTRY,
            "anchor_offset": places[0],
            "map_place_offs": [pc - ENTRY for pc in places],
            "map_start_offs": [pc - ENTRY for pc in starts],
            "map_init_offs": [pc - ENTRY for pc in inits],
            "fallback_triggers": fallbacks,
            "fallback_trigger": fallbacks[0] if fallbacks else None,
        })

    targets.sort(key=lambda t: (t["script"], t["node_index"]))
    return {
        "version": 1,
        "generated_from": {
            "pck_sha256": pck_sha,
            "entry": ENTRY,
        },
        "counts": {
            "choice": len(menu_nodes),
            "map": len(map_nodes),
            "total": len(targets),
        },
        "targets": targets,
    }


def main():
    data = build_targets()
    encoded = json.dumps(data, ensure_ascii=False, indent=1) + "\n"
    TARGETS_FILE.write_text(encoded, encoding="utf-8")
    counts = data["counts"]
    print(f"已生成 {TARGETS_FILE.name}：选项 {counts['choice']} 组，地图 {counts['map']} 张。")
    return data


if __name__ == "__main__":
    main()
