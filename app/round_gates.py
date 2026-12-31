"""Per-node playthrough-gate requirements derived from the real Script.pck.

The guide/trial views must NOT grey a card just because its actor label is a
round-gated character (凛祢 / 琴里 / 狂三). Common-route content that merely
features them — e.g. the 6/27 cheer scene 1st/day02_RINNE0 — is reachable in a
first playthrough. Only nodes whose real entry needs 0x8100[28] (凛祢 route) or
0x8100[29] (琴里 / 狂三 route) are round-locked in the first title. The second
title restores its Maria gate at the start of the run.

The result maps a decision key to the list of required 0x8100 bits:
  * "mapId:optionIndex" for a gated map place;
  * "nodeId"           for a gated route menu / event / scene node.
Nodes absent from the map (common scenes, prologue, 十香/折纸/四糸乃, …) are never
round-locked. 6/26 through 6/28 use guard-aware reachability on Script.pck transitions.
Later route nodes use their script entry gates.
"""
from __future__ import annotations

RINNE_FLAG = 28
KOTORI_KURUMI_FLAG = 29
CHEER_ROUTES = ("1st/day02_TOUKA0", "1st/day02_ORIGAMI0", "1st/day02_RINNE0")


def _route_flag(stem):
    if "RINNE" in stem:
        return RINNE_FLAG
    if "KURUMI" in stem or "KOTORI" in stem:
        return KOTORI_KURUMI_FLAG
    return None


def _gate_reach(early_rules):
    # Accept either the legacy path table or the new symbolic transition DAG.
    if isinstance(early_rules, dict) and "transitions" in early_rules:
        from transition_dag import dag_gate_reach
        return dag_gate_reach(early_rules)
    bygate = {g: set() for g in range(4)}
    for path in (early_rules or {}).get("paths", []):
        g = path.get("gate")
        if g not in bygate:
            continue
        for nid, _opt in path.get("decisions", []):
            bygate[g].add(nid)
        for nid in path.get("stages", {}):
            bygate[g].add(nid)
    return bygate


def analyze_round_gates(nodes, early_rules, *, maria_flag=None):
    bygate = _gate_reach(early_rules)
    all_early = set().union(*bygate.values()) if bygate else set()

    def required_from_gates(nid):
        gs = [g for g in range(4) if nid in bygate[g]]
        if not gs:
            return None  # not a legal 6/26 path target (dead-end / BE)
        need = []
        if all(g & 1 for g in gs):
            need.append(RINNE_FLAG)
        if all(g & 2 for g in gs):
            need.append(KOTORI_KURUMI_FLAG)
        return need

    gates = {}
    cheer_scenes = {r + "#scene" for r in CHEER_ROUTES}
    for n in nodes:
        if maria_flag is not None and n["id"].startswith(("2nd/608_", "2nd/609_")):
            gates[n["id"]] = [maria_flag]
            continue
        if n.get("game") != 1:
            continue
        nid = n["id"]
        stem = nid.split("#", 1)[0].split("/")[-1]
        if n.get("map"):
            for i, item in enumerate(n.get("items", [])):
                key = f"{nid}:{i}"
                if key in all_early:
                    need = required_from_gates(key)
                    if need:
                        gates[key] = need
                    continue
                evstem = str(item.get("event", "")).split("/")[-1]
                flag = _route_flag(evstem)
                if flag is None:
                    continue
                # A map place is round-locked exactly when its route event is.
                gates[nid + ":" + str(i)] = [flag]
            continue
        if n.get("scene"):
            # Common cheer scenes stay reachable in every playthrough.
            continue
        flag = _route_flag(stem)
        if flag is None:
            continue
        if nid in cheer_scenes:
            continue
        if nid in all_early:
            need = required_from_gates(nid)
            if need is None:
                # Dead-end independent BE, not a playthrough-gated route node.
                continue
            if not need:
                continue  # reachable in gate 0 -> common, do not lock
            gates[nid] = need
        else:
            gates[nid] = [flag]
    return gates
