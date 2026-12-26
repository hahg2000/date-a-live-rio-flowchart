"""Read-only ending facts scanned from the Chinese Script.pck.

The offline page uses these facts to distinguish the shared Memory 159 bad end
(``1st/day05_02`` >BAD-ENDルート, duplicated in ``1st/day04_02``) from short
standalone bad ends.  No save or game file is written here.
"""
from __future__ import annotations

import re
import struct

from stsc import U16, U32, instructions, parse_if, _WIDTHS

TEMP = 0xA0000000
PRM = 0xA1000000
LOCAL = 0x81000000
SYSTEM = 0x82000000
COMMON_BAD_SCRIPTS = ("1st/day05_02", "1st/day04_02")
MEMORY_159_KEY = 158  # memory switch is zero-based; UI shows Memory 159
FLAG_END_SCRIPTS = ("1st/day07_03b",)


def _strings(block):
    end = U32.unpack_from(block, 61)[0]
    out = {}
    for m in __import__("re").finditer(rb"[^\0]+", block[end:]):
        try:
            out[end + m.start()] = m.group().decode("utf-8")
        except UnicodeDecodeError:
            pass
    return out


def _next_pc(block, pc, op):
    if op == 0x0D:
        return pc + 2 + 4 * block[pc + 1]
    if op == 0x1D:
        return pc + 7 + 9 * U16.unpack_from(block, pc + 1)[0]
    if op == 0x1E:
        count = U16.unpack_from(block, pc + 5)[0]
        return pc + 7 + 8 * (count & 0x7FF if count & 0x8000 else count)
    return pc + 1 + int(_WIDTHS[op], 16)


def _header_label(block, strings):
    for pc, op, _text in instructions(block):
        if op == 0x0E:
            ptr = U32.unpack_from(block, pc + 1)[0]
            value = strings.get(ptr, "")
            if value.startswith("<") and value.endswith(">"):
                return value[1:-1]
            return value
    return ""


def _refs(tree):
    if isinstance(tree, int):
        yield tree
    else:
        yield from _refs(tree[1])
        yield from _refs(tree[2])


def _memory_replay_condition(block, pc):
    tree, otherwise = parse_if(block, pc)
    refs = set(_refs(tree))
    return (LOCAL in refs and PRM in refs), otherwise


def _trace_branch(blocks, script, start, *, follow_files=False):
    """Collect ending PCs and FileJump targets reachable from one menu branch.

    Conditions are explored conservatively.  Memory-replay checks
    (0x8100[0] == 1 && Prm[0] == N) only keep the normal-play false branch.
    Cross-script tracing is deliberately restricted to simple terminal
    scripts so an option is never blamed for a later conditional bad end.
    """
    block = blocks[script]
    end = U32.unpack_from(block, 61)[0]
    seq = list(instructions(block))
    ops = {pc: (op, text) for pc, op, text in seq}
    endings, jumps, menus = [], [], []
    stack = [start]
    seen = set()
    while stack and len(seen) < 5000:
        pc = stack.pop()
        if pc in seen or pc < 60 or pc >= end:
            continue
        seen.add(pc)
        op, text = ops.get(pc, (None, ""))
        if op is None:
            continue
        if op == 0x8E:
            endings.append(pc)
            continue
        if op == 0x0F:
            jumps.append(text)
            continue
        if op == 0x01 or op == 0x1B:
            continue
        if op == 0x54:
            menus.append(pc)
            continue
        if op == 0x1D:
            replay, otherwise = _memory_replay_condition(block, pc)
            if replay:
                stack.append(otherwise)
            else:
                stack.append(otherwise)
                stack.append(_next_pc(block, pc, op))
            continue
        if op == 0x06:
            stack.append(U32.unpack_from(block, pc + 1)[0])
            continue
        if op == 0x1A:
            stack.append(_next_pc(block, pc, op))
            stack.append(U32.unpack_from(block, pc + 1)[0])
            continue
        stack.append(_next_pc(block, pc, op))
    return endings, jumps, menus


def _simple_terminal(script, blocks):
    """A helper script with no choices/jumps that reaches an ending directly."""
    block = blocks.get(script)
    if not block:
        return None
    seq = list(instructions(block))
    ops = {pc: (op, text) for pc, op, text in seq}
    end = U32.unpack_from(block, 61)[0]
    stack = [0x3C]
    seen = set()
    endings = []
    while stack and len(seen) < 4000:
        pc = stack.pop()
        if pc in seen or pc < 60 or pc >= end:
            continue
        seen.add(pc)
        op, text = ops.get(pc, (None, ""))
        if op is None:
            continue
        if op == 0x8E:
            endings.append(pc)
            continue
        if op in (0x0F, 0x54, 0x1E, 0x0D, 0x53):
            return None
        if op == 0x01 or op == 0x1B:
            continue
        if op == 0x1D:
            replay, otherwise = _memory_replay_condition(block, pc)
            if replay:
                stack.append(otherwise)
            else:
                stack.append(otherwise)
                stack.append(_next_pc(block, pc, op))
            continue
        if op == 0x06:
            stack.append(U32.unpack_from(block, pc + 1)[0])
            continue
        if op == 0x1A:
            stack.append(_next_pc(block, pc, op))
            stack.append(U32.unpack_from(block, pc + 1)[0])
            continue
        stack.append(_next_pc(block, pc, op))
    if not endings:
        return None
    return endings[0]


def _ending_ids(script, block, strings):
    ids = []
    for pc, op, _text in instructions(block):
        if op == 0x30:
            ptr = U32.unpack_from(block, pc + 1)[0]
            value = strings.get(ptr)
            if value:
                ids.append(value)
    return ids


def _common_unlock_facts(block, ending_pc, memory_key):
    """Read the normal-play MemoryOn(memory_key) call and nearby 0x8200 flag.

    Both 1st/day05_02 and its 1st/day04_02 duplicate set a shared 0x8200 flag
    immediately before Ending and call MemoryOn(memory_key) after Ending when
    not replaying the memory itself.
    """
    seq = list(instructions(block))
    memory_on = None
    for pc, op, _text in seq:
        if op == 0x85 and U16.unpack_from(block, pc + 1)[0] == memory_key:
            memory_on = pc
            break
    flag_index = flag_pc = None
    for pc, op, _text in seq:
        if pc >= ending_pc:
            break
        if op != 0x12:
            continue
        ref = U32.unpack_from(block, pc + 1)[0]
        if (ref & 0xFFFF0000) == SYSTEM and block[pc + 5] == 1:
            flag_index, flag_pc = ref & 0xFFFF, pc
    if memory_on is None or flag_index is None:
        return None
    return {
        "memoryOn": memory_key,
        "memoryOnPc": f"0x{memory_on:X}",
        "systemFlag": f"0x8200[{flag_index}]",
        "systemFlagIndex": flag_index,
        "systemFlagPc": f"0x{flag_pc:X}",
        "systemFlagValue": 1,
        "normalPlayOnly": True,
        "unlocksMemory159": True,
    }


def _clears_progress_to_common(script, block, strings):
    if not script.startswith("1st/"):
        return False
    jumps = [text for _pc, op, text in instructions(block) if op == 0x0F]
    if "1st/day05_02" not in jumps:
        return False
    cleared = set()
    for pc, op, _text in instructions(block):
        if op == 0x15:
            ref, value = struct.unpack_from("<Ii", block, pc + 1)
            if (ref & 0xFFFF0000) == PRM and 17 <= (ref & 0xFFFF) <= 21 and value == 0:
                cleared.add(ref & 0xFFFF)
    return cleared == {17, 18, 19, 20, 21}


def resolve_independent_option(rules, node_id, *, index=None, text=None,
                                script=None, name=None):
    """Resolve one standalone BE option from endingRules, never hand-copied."""
    independent = (rules or {}).get("independent") or {}
    node = node_id if "#" in node_id else node_id + "#0"
    candidates = []
    for key, info in independent.items():
        key_node, key_index = key.rsplit(":", 1)
        if key_node != node:
            continue
        if index is not None and int(key_index) != int(index):
            continue
        if text is not None and text not in (info.get("optionText") or ""):
            continue
        if script is not None and info.get("script") != script:
            continue
        if name is not None and info.get("name") != name:
            continue
        candidates.append({
            "node_id": key_node,
            "index": int(key_index),
            "text": info.get("optionText", ""),
            "script": info.get("script", ""),
            "name": info.get("name", ""),
            "endingPc": info.get("endingPc", ""),
            "kind": "independent",
        })
    if not candidates:
        raise LookupError(f"endingRules 中没有匹配的独立 BE 选项：{node_id} "
                          f"index={index!r} text={text!r} script={script!r}")
    if len(candidates) > 1:
        raise LookupError(f"endingRules 匹配到多个选项，请指定 index/text/script：{candidates}")
    return candidates[0]


def resolve_memory159_option(rules, *, map_node_id="1st/day05_mp2#0",
                             event=None, text=None, index=None):
    """Resolve one direct Memory 159 option (6/30 replay map choice)."""
    options = ((rules or {}).get("memory159Options") or {}).get(map_node_id) or []
    details = (rules or {}).get("memory159Details") or {}
    matches = []
    for i in options:
        info = details.get(str(i), {})
        if index is not None and int(i) != int(index):
            continue
        if event is not None and info.get("script") != event:
            continue
        if text is not None and text not in (info.get("text") or ""):
            continue
        matches.append({
            "node_id": map_node_id,
            "index": int(i),
            "text": info.get("text", ""),
            "script": info.get("script", ""),
            "name": info.get("label", ""),
            "kind": "memory159",
        })
    if not matches:
        raise LookupError(f"endingRules 中没有匹配的 Memory 159 选项："
                          f"{map_node_id} event={event!r} text={text!r} index={index!r}")
    if len(matches) > 1:
        raise LookupError(f"endingRules 匹配到多个 Memory 159 选项，请指定 index/event/text：{matches}")
    return matches[0]


def make_ending_choose_step(rules, node_id, *, kind="independent", index=None,
                            text=None, script=None, name=None, event=None,
                            expected_script=None, match=None, note=None, **extra):
    """Build a route choose step whose index/text are read from endingRules.

    A manually supplied index/text is treated as an assertion and verified
    against endingRules; it is never trusted as the source of truth.
    """
    if kind == "independent":
        option = resolve_independent_option(rules, node_id, index=index,
                                            text=text, script=script, name=name)
    elif kind in ("memory159", "common"):
        option = resolve_memory159_option(rules, map_node_id=node_id,
                                          event=script or event, text=text, index=index)
    else:
        raise ValueError(f"未知结局类型：{kind}")
    match_obj = dict(match or {})
    if not match_obj:
        match_obj = {"target_id": option["node_id"]}
    elif "target_id" not in match_obj:
        match_obj["target_id"] = option["node_id"]
    step = {
        "match": match_obj,
        "action": "choose",
        "index": option["index"],
        "note": note or (
            f"endingRules 自动解析：index={option['index']}「{option['text']}」"
            f" → {option['script']}（{option['name']}）"
        ),
    }
    if expected_script:
        step["expected_script"] = expected_script
    for key, value in extra.items():
        step[key] = value
    return step


def load_ending_rules():
    """Convenience loader for route generators (reads Script.pck, no writes)."""
    from build_guide import GAME, index_blocks, scripts
    blocks = dict(scripts((GAME / "Data/CHN/Script/Script.pck").read_bytes(),
                          include_memory=True))
    nodes = index_blocks({k: v for k, v in blocks.items() if k != "memory"})
    return analyze_endings(blocks, nodes), nodes


def analyze_endings(blocks, nodes):
    """Return the common Memory 159 facts and standalone short bad-end table."""
    # Memory switch table: key 158 -> 1st/day05_02.
    mem = blocks.get("memory")
    if not mem:
        raise ValueError("Script.pck 缺少 memory 剧本")
    mem_seq = list(instructions(mem))
    switch_pc = next(pc for pc, op, _ in mem_seq if op == 0x1E)
    mem_ops = {pc: (op, text) for pc, op, text in mem_seq}
    count = U16.unpack_from(mem, switch_pc + 5)[0]
    key, target = None, None
    for i in range(count & 0x7FF):
        k, t = struct.unpack_from("<II", mem, switch_pc + 7 + 8 * i)
        if k == MEMORY_159_KEY:
            key, target = k, t
            break
    if key is None:
        raise ValueError("memory 剧本缺少 158 号条目")
    op, common_script = mem_ops.get(target, (None, ""))
    if op != 0x0F:
        raise ValueError("Memory 159 不是 FileJump 条目")

    common_block = blocks[common_script]
    common_strings = _strings(common_block)
    common_labels = []
    common_ending = None
    for pc, op, _text in instructions(common_block):
        if op == 0x0E:
            common_labels.append((pc, common_strings.get(U32.unpack_from(common_block, pc + 1)[0], "")))
        elif op == 0x8E:
            common_ending = pc
            break
    bad_label = next(((pc, text) for pc, text in common_labels if "BAD-END" in text), None)
    if not bad_label or common_ending is None:
        raise ValueError("Memory 159 目标剧本缺少 BAD-END 标签或 Ending 指令")

    common_unlock = _common_unlock_facts(common_block, common_ending, MEMORY_159_KEY)

    # The same night-park BAD-END scene is duplicated at 1st/day04_02.
    duplicate = None
    if "1st/day04_02" in blocks:
        dup = blocks["1st/day04_02"]
        dup_strings = _strings(dup)
        dup_label = None
        dup_ending = None
        for pc, op, _text in instructions(dup):
            if op == 0x0E:
                text = dup_strings.get(U32.unpack_from(dup, pc + 1)[0], "")
                if "BAD-END" in text:
                    dup_label = (pc, text)
            elif op == 0x8E and dup_ending is None:
                dup_ending = pc
        if dup_label and dup_ending is not None:
            dup_unlock = _common_unlock_facts(dup, dup_ending, MEMORY_159_KEY)
            duplicate = {
                "script": "1st/day04_02",
                "label": dup_label[1],
                "labelPc": f"0x{dup_label[0]:X}",
                "endingPc": f"0x{dup_ending:X}",
                "unlock": dup_unlock,
                "unlocksMemory159": bool(dup_unlock),
            }

    labels = {}
    scripts_strings = {}
    ending_meta = {}
    simple_ending = {}
    for script, block in blocks.items():
        strings = _strings(block)
        scripts_strings[script] = strings
        label = _header_label(block, strings)
        labels[script] = label
        ending_pcs = [pc for pc, op, _text in instructions(block) if op == 0x8E]
        if ending_pcs:
            ending_meta[script] = {
                "endingPc": f"0x{ending_pcs[0]:X}",
                "endingIds": _ending_ids(script, block, strings),
                "label": label,
            }
        if script in COMMON_BAD_SCRIPTS:
            continue
        end_pc = _simple_terminal(script, blocks)
        if end_pc is not None:
            simple_ending[script] = {
                "endingPc": f"0x{end_pc:X}",
                "endingIds": _ending_ids(script, block, strings),
                "label": label,
            }

    def classify_meta(script, info):
        if info is None:
            return None, script, {}
        if info["endingIds"]:
            return "good", script, info
        if script in FLAG_END_SCRIPTS:
            return "flag", script, info
        return "independent", script, {
            "script": script,
            "name": info["label"] or script.split("/")[-1],
            "endingPc": info["endingPc"],
        }

    def classify_end_script(script):
        if script in COMMON_BAD_SCRIPTS:
            return "common", script, {}
        return classify_meta(script, simple_ending.get(script))

    independent = {}
    for node in nodes:
        if node.get("game") != 1 or node.get("map") or node.get("scene"):
            continue
        script = node["id"].split("#", 1)[0]
        block = blocks.get(script)
        if not block:
            continue
        choices = [(text, U32.unpack_from(block, pc + 1)[0])
                   for pc, op, text in instructions(block) if op == 0x53]
        if not choices:
            continue
        strings = scripts_strings[script]
        for i, item in enumerate(node.get("items") or []):
            text = item.get("text", "")
            matches = [target for choice_text, target in choices if choice_text == text]
            if not matches:
                # Some transcripts normalize whitespace; fall back to index.
                matches = [choices[i][1]] if i < len(choices) else []
            if not matches:
                continue
            found = None
            for start in matches:
                endings, jumps, _menus = _trace_branch(blocks, script, start)
                candidates = []
                if endings:
                    # Direct ENDING in this script.
                    result = classify_meta(script, ending_meta.get(script))
                    if result and result[0]:
                        kind, end_script, info = result
                        info = dict(info)
                        info["endingPc"] = f"0x{endings[0]:X}"
                        candidates.append((kind, end_script, info))
                else:
                    for target_script in jumps:
                        kind, end_script, info = classify_end_script(target_script)
                        if kind == "independent":
                            candidates.append((kind, end_script, info))
                for kind, end_script, info in candidates:
                    if kind == "independent":
                        found = info
                        break
                if found:
                    break
            if found:
                independent[f"{node['id']}:{i}"] = dict(found, optionText=text)

    # 6/30 map5 replay events unconditionally clear Prm[17..21] and jump to
    # 1st/day05_02, which cannot select a personal route and enters Memory 159.
    memory_options = {}
    details = {}
    map5 = next((n for n in nodes if n.get("id") == "1st/day05_mp2#0"), None)
    if map5:
        indices = []
        for i, item in enumerate(map5.get("items") or []):
            event = item.get("event")
            block = blocks.get(event)
            if not block:
                continue
            if _clears_progress_to_common(event, block, scripts_strings.get(event, {})):
                indices.append(i)
                details[str(i)] = {
                    "script": event,
                    "label": labels.get(event, event.split("/")[-1]),
                    "text": item.get("text", ""),
                }
        if indices:
            memory_options[map5["id"]] = indices
            for key, value in details.items():
                value["displayOrder"] = key

    return {
        "version": 1,
        "source": "Script.pck",
        "common": {
            "memory": MEMORY_159_KEY + 1,
            "memoryKey": MEMORY_159_KEY,
            "script": common_script,
            "scriptName": labels.get(common_script, common_script.split("/")[-1]),
            "label": bad_label[1],
            "labelPc": f"0x{bad_label[0]:X}",
            "endingPc": f"0x{common_ending:X}",
            "endingArg": common_block[common_ending + 1],
            "unlock": common_unlock,
            "unlocksMemory159": bool(common_unlock),
            "duplicate": duplicate,
        },
        "memory159Options": memory_options,
        "memory159Details": details,
        "independent": independent,
        "flagEndScripts": list(FLAG_END_SCRIPTS),
    }


def _cli():
    import argparse
    import json
    parser = argparse.ArgumentParser(description="Read endingRules from Script.pck")
    parser.add_argument("--json", action="store_true", help="dump endingRules JSON")
    parser.add_argument("--choice", metavar="NODE_ID", help="resolve one option")
    parser.add_argument("--step", metavar="NODE_ID",
                        help="emit a route choose step from endingRules")
    parser.add_argument("--kind", default="independent",
                        choices=("independent", "memory159"))
    parser.add_argument("--expected-script")
    parser.add_argument("--index", type=int)
    parser.add_argument("--text")
    parser.add_argument("--script")
    parser.add_argument("--name")
    parser.add_argument("--event")
    args = parser.parse_args()
    rules, _nodes = load_ending_rules()
    if args.json:
        print(json.dumps(rules, ensure_ascii=False, indent=2))
        return
    if args.choice or args.step:
        node_id = args.choice or args.step
        if args.kind == "memory159":
            result = resolve_memory159_option(
                rules, map_node_id=node_id, event=args.event,
                text=args.text, index=args.index)
        else:
            result = resolve_independent_option(
                rules, node_id, index=args.index, text=args.text,
                script=args.script, name=args.name)
        if args.step:
            result = make_ending_choose_step(
                rules, node_id, kind=args.kind, index=args.index,
                text=args.text, script=args.script, name=args.name,
                event=args.event, expected_script=args.expected_script)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    parser.print_help()


if __name__ == "__main__":
    _cli()
