"""Script reference scanner and legacy enumeration for comparison tests.

Production builds use transition_dag. The historical enumerator deliberately
retains its original 6/26 prefix and limited late-stage matching semantics.
"""
from __future__ import annotations

import struct

from save_metadata import FLAG_BITS
from state_replay import ENTRY, ReplayError
from stsc import LOCAL, PRM, instructions, iter_refs, parse_if


SCOPE_PREFIXES = ("1st/start", "1st/day01_")
TARGET_NODE = "1st/day02_01a#0"
# Continue recording real stages through the cheer choice / merge up to the 6/27
# map 1 so saves parked after 6/26 still deduce their 6/26 prefix by constraint
# intersection. Stopping at map 1 keeps the enumeration bounded (cheer branches only).
STOP_NODE = "1st/day02_mp1#0"
GATE_FIELDS = (28, 29)


def _script_in_scope(name, prefixes=SCOPE_PREFIXES):
    return name.startswith(prefixes)


def scan_early_references(blocks, prefixes=SCOPE_PREFIXES):
    """Scan the real instructions in the given script scope.

    Returns the PRM/0x8100 fields touched (written or read by if/switch) so
    state matching uses script-derived fields, not hand-picked magic indices.
    """
    prm_write, prm_read, flag_write, flag_read = set(), set(), set(), set()
    writes = []
    for name in sorted(blocks):
        if not _script_in_scope(name, prefixes):
            continue
        block = blocks[name]
        for pc, op, _text in instructions(block):
            if op == 0x1D:
                tree, _otherwise = parse_if(block, pc)
                for ref in iter_refs(tree):
                    bank, index = ref & 0xFFFF0000, ref & 0xFFFF
                    if bank == PRM:
                        prm_read.add(index)
                    elif bank == LOCAL:
                        flag_read.add(index)
            elif op == 0x1E:
                ref = struct.unpack_from("<I", block, pc + 1)[0]
                bank, index = ref & 0xFFFF0000, ref & 0xFFFF
                if bank == PRM:
                    prm_read.add(index)
                elif bank == LOCAL:
                    flag_read.add(index)
            elif op in (0x15, 0x16, 0x17):
                ref = struct.unpack_from("<I", block, pc + 1)[0]
                bank, index = ref & 0xFFFF0000, ref & 0xFFFF
                if bank == PRM:
                    prm_write.add(index)
                    writes.append({
                        "script": name, "pc": pc, "op": op,
                        "index": index,
                        "delta": (struct.unpack_from("<i", block, pc + 5)[0]
                                  if op in (0x15, 0x17) else None),
                    })
            elif op == 0x12:
                ref = struct.unpack_from("<I", block, pc + 1)[0]
                bank, index = ref & 0xFFFF0000, ref & 0xFFFF
                if bank == LOCAL:
                    flag_write.add(index)
    return {
        "prmWrites": sorted(prm_write),
        "prmReads": sorted(prm_read),
        "flagWrites": sorted(flag_write),
        "flagReads": sorted(flag_read),
        "scriptWrites": writes,
    }


def _scene_node_ids(engine):
    result = {}
    for node in engine.nodes:
        if not node.get("scene"):
            continue
        script = node["id"].split("#", 1)[0]
        if script.startswith(("1st/day01_", "1st/day02_")):
            result[script.casefold()] = node["id"]
    return result


def _pack_state(state, prm_fields, flag_fields):
    prm = [int(state["prm"].get(index, 0)) for index in prm_fields]
    flags = [index for index in flag_fields
             if 0 <= index < len(state["flags_8100"]) and state["flags_8100"][index]]
    return {"p": prm, "f": flags}


def enumerate_early_paths(engine):
    """Enumerate legal 1st 6/26 paths with the shared STSC replay machine.

    Both prologue menu branches are explored (they have no effect on the four
    6/26 decisions).  Start01 derives 0x8100[28]/[29] from System.dat
    0x8200[6]/[0]; all four playthrough gate combinations are enumerated by
    varying those read-only system bits, so day01 map gates use real script
    conditions.  The 6/26 decision prefix is recorded at the cheer menu
    (day02_01a#0); exploration then continues through the cheer / merge up to
    day02_mp1#0, recording real stages so saves parked after 6/26 still deduce
    their 6/26 prefix by constraint intersection.
    """
    refs = scan_early_references(engine.blocks)
    prm_fields = sorted(set(refs["prmWrites"]) | set(refs["prmReads"]))
    flag_fields = sorted(set(refs["flagWrites"]) | set(refs["flagReads"]))
    scenes = _scene_node_ids(engine)
    capture = set(scenes.keys())
    paths = []
    path_by_key = {}
    base_states = {}
    stats = {"terminals": 0, "errors": {}}

    def explore(machine, day01_decisions, stages, gate, entry=None):
        try:
            machine.run()
        except ReplayError as exc:
            stats["errors"][exc.code] = stats["errors"].get(exc.code, 0) + 1
            return
        frontier = machine.frontier
        if not frontier:
            stats["errors"]["no_frontier"] = stats["errors"].get("no_frontier", 0) + 1
            return
        node = frontier["node"]
        node_id = node["id"]
        next_stages = dict(stages)
        if node_id.startswith(("1st/day01_", "1st/day02_")):
            next_stages[node_id] = {
                "i": len(day01_decisions),
                **_pack_state(machine.state, prm_fields, flag_fields),
            }
        for script_key, state in machine.script_entries.items():
            scene_id = scenes.get(script_key.casefold())
            if scene_id and scene_id not in next_stages:
                next_stages[scene_id] = {
                    "i": len(day01_decisions),
                    **_pack_state(state, prm_fields, flag_fields),
                }
        if entry is not None:
            entry["stages"].update(next_stages)
        if node_id == TARGET_NODE:
            stats["terminals"] += 1
            key = (gate, tuple(tuple(item) for item in day01_decisions))
            base_states[key] = {
                "prm": dict(machine.state["prm"]),
                "flags_8100": list(machine.state["flags_8100"]),
            }
            if key not in path_by_key:
                entry = {
                    "gate": gate,
                    "decisions": [list(item) for item in day01_decisions],
                    "stages": next_stages,
                }
                path_by_key[key] = entry
                paths.append(entry)
            else:
                entry = path_by_key[key]
                entry["stages"].update(next_stages)
            # Keep going through the cheer / merge / 6/27 so later saves deduce
            # their 6/26 prefix too; the decision prefix stays the four day01 choices.
        elif node_id == STOP_NODE:
            return
        # Freeze this legacy comparison at its original main-route scope.
        # Side visits are covered by the independent VM verifier.
        for option_index, item in enumerate(node.get("items") or []):
            if item.get("event", "").startswith("1st/nig_"):
                continue
            decision = {"node_id": node_id, "option_index": option_index}
            child = machine.branch(decision)
            decisions = list(day01_decisions)
            if node_id.startswith("1st/day01_"):
                decisions.append((node_id, option_index))
            explore(child, decisions, next_stages, gate, entry)

    original_system = engine.system_flags
    try:
        for gate in range(4):
            # bit 0 = saved 0x8100[28], bit 1 = saved 0x8100[29].
            # start01 writes 28 from 0x8200[6] and can set 29 from 0x8200[0].
            size = max(len(original_system), 7)
            system = [0] * size
            system[6] = 1 if gate & 1 else 0
            system[0] = 1 if gate & 2 else 0
            engine.system_flags = system
            base = {
                "kind": "analysis",
                "script": "1st/start",
                "pc": ENTRY,
                "prm": {},
                "flags_8100": [0] * FLAG_BITS,
            }
            root = engine.create_machine([], base=base, capture_scripts=capture)
            explore(root, [], {}, gate)
    finally:
        engine.system_flags = original_system

    decision_nodes = []
    stage_nodes = []
    for path in paths:
        for node_id, _option in path["decisions"]:
            if node_id not in decision_nodes:
                decision_nodes.append(node_id)
        for node_id in path["stages"]:
            if node_id not in stage_nodes:
                stage_nodes.append(node_id)
    late_sources = _enumerate_late_sources(engine, paths, prm_fields, flag_fields, base_states)
    for source in late_sources:
        for node_id in source["stages"]:
            if node_id not in stage_nodes:
                stage_nodes.append(node_id)
    return {
        "version": 1,
        "source": "Script.pck / ReplayEngine",
        "scope": "1st 6/26 决策前缀（序章 → 6/27 加油菜单），阶段延伸至 6/27 地图 1",
        "gateFields": list(GATE_FIELDS),
        "prmFields": prm_fields,
        "flagFields": flag_fields,
        "decisionNodes": decision_nodes,
        "stageNodes": stage_nodes,
        "paths": paths,
        "lateSources": late_sources,
        "stats": stats,
    }


def _enumerate_late_sources(engine, paths, prm_fields, flag_fields, base_states):
    """Dedup by day02_01a state, then enumerate 6/27 once per unique state.

    Each source stores the intersection of every 6/26 path reaching that state
    (byNode option counts) plus the real 6/27 stages reachable from it, obtained
    by full replay so Prm/flag sets and clears stay exact (strictly equivalent to
    full per-path enumeration). The day02_01a state captured during the 6/26
    enumeration is reused as the replay base, so the 6/26 prefix is not re-run.
    """
    groups = {}
    for path in paths:
        stage = path["stages"].get(TARGET_NODE)
        if not stage:
            continue
        key = (path["gate"], tuple(stage["p"]), tuple(stage["f"]))
        day01_key = (path["gate"], tuple(tuple(item) for item in path["decisions"]))
        groups.setdefault(key, []).append((path, day01_key))

    menu_pc = int(engine.node_by_id[TARGET_NODE]["menuOffset"])
    sources = []
    original_system = engine.system_flags
    try:
        for (gate, src_p, src_f), members in groups.items():
            size = max(len(original_system), 7)
            system = [0] * size
            system[6] = 1 if gate & 1 else 0
            system[0] = 1 if gate & 2 else 0
            engine.system_flags = system
            path, day01_key = members[0]
            base_state = base_states.get(day01_key)
            if base_state is None:
                continue
            base = {
                "kind": "analysis", "script": TARGET_NODE.split("#")[0],
                "pc": menu_pc,
                "prm": base_state["prm"], "flags_8100": base_state["flags_8100"],
            }
            machine = engine.create_machine([], base=base)
            stages = {}

            def explore(machine, visited):
                try:
                    machine.run()
                except ReplayError:
                    return
                frontier = machine.frontier
                if not frontier:
                    return
                node_id = frontier["node"]["id"]
                if node_id.startswith("1st/day03_"):
                    return
                if node_id.startswith("1st/day02_"):
                    packed = _pack_state(machine.state, prm_fields, flag_fields)
                    variants = stages.setdefault(node_id, [])
                    if packed not in variants:
                        variants.append(packed)
                # Stop at 6/27 map 2: covers cheer/merge, map 1 events and map 2
                # while keeping the per-source replay bounded (build stays fast).
                if node_id == "1st/day02_mp2#0" or node_id in visited:
                    return
                next_visited = visited | {node_id}
                node = frontier["node"]
                for option_index in range(len(node.get("items") or [])):
                    explore(machine.branch(
                        {"node_id": node_id, "option_index": option_index}), next_visited)

            explore(machine, set())
            by_node = {}
            for member_path, _k in members:
                for node_id, option in member_path["decisions"]:
                    options = by_node.setdefault(node_id, {})
                    options[option] = options.get(option, 0) + 1
            sources.append({
                "gate": gate,
                "p": list(src_p),
                "f": list(src_f),
                "paths": len(members),
                "byNode": {node_id: {str(opt): cnt for opt, cnt in options.items()}
                           for node_id, options in by_node.items()},
                "stages": stages,
            })
    finally:
        engine.system_flags = original_system
    return sources


def _normalize_row_state(prm, flags):
    values = {}
    if isinstance(prm, dict):
        for key, value in prm.items():
            try:
                values[int(key)] = int(value)
            except (TypeError, ValueError):
                continue
    flag_values = [int(bool(value)) for value in flags] if isinstance(flags, (list, tuple)) else None
    return values, flag_values


def match_early_paths(rules, stage_key, prm, flags):
    """Return unique past-decision prefixes matching a stage and save state."""
    if not isinstance(rules, dict) or not stage_key:
        return []
    values, flag_values = _normalize_row_state(prm, flags)
    if flag_values is None:
        return []
    gate_fields = rules.get("gateFields") or list(GATE_FIELDS)
    gate = 0
    for bit, index in enumerate(gate_fields):
        if index < len(flag_values) and flag_values[index]:
            gate |= 1 << bit
    prm_fields = rules.get("prmFields") or []
    flag_fields = rules.get("flagFields") or []
    matches = {}
    for path in rules.get("paths") or []:
        if path.get("gate") != gate:
            continue
        stage = (path.get("stages") or {}).get(stage_key)
        if not stage:
            continue
        packed_prm = stage.get("p") or []
        ok = True
        for pos, index in enumerate(prm_fields):
            if index not in values:
                continue
            if pos >= len(packed_prm) or values[index] != packed_prm[pos]:
                ok = False
                break
        if not ok:
            continue
        expected_flags = set(stage.get("f") or [])
        for index in flag_fields:
            if index >= len(flag_values):
                continue
            expected = 1 if index in expected_flags else 0
            if flag_values[index] != expected:
                ok = False
                break
        if not ok:
            continue
        prefix = tuple(
            (item[0], int(item[1]))
            for item in (path.get("decisions") or [])[:int(stage.get("i", 0))]
        )
        matches[prefix] = {"path": path, "stage": stage}
    return sorted(matches.items(), key=lambda item: item[0])


def deduce_early_choices(rules, stage_key, prm, flags):
    """Intersect all feasible legal paths; only unanimous decisions survive."""
    matched = match_early_paths(rules, stage_key, prm, flags)
    prefixes = [prefix for prefix, _item in matched]
    total = len(prefixes)
    if not total:
        return {"stage": stage_key, "paths": 0, "decisions": [], "evidence": {}, "ambiguity": {}}
    by_node = {}
    for prefix in prefixes:
        for node_id, option in prefix:
            by_node.setdefault(node_id, {})
            by_node[node_id][option] = by_node[node_id].get(option, 0) + 1
    evidence = {}
    ambiguity = {}
    for node_id, options in by_node.items():
        if len(options) == 1:
            option, count = next(iter(options.items()))
            if count == total:
                evidence[f"{node_id}:{option}"] = {
                    "paths": total,
                    "reason": f"Script.pck 约束反推 · 全部 {total} 条合法 6/26 路径均包含此选择",
                }
            else:
                ambiguity[node_id] = {"paths": total, "options": 1, "visited": count}
        else:
            ambiguity[node_id] = {
                "paths": total, "options": len(options),
                "visited": sum(options.values()),
            }
    decisions = [list(prefix) for prefix in prefixes]
    return {
        "stage": stage_key,
        "paths": total,
        "decisions": decisions,
        "evidence": evidence,
        "ambiguity": ambiguity,
    }
