"""Opt-in exhaustive reference. Run python -B -X utf8 app/tests/verify_transitions.py.

No transition code is used to generate the expected answers. Every distinct
menu/map prefix is branched in ReplayEngine, including non-menu FileJumps.
This is intentionally slower than building the page.
"""
import json
import os
from concurrent.futures import ProcessPoolExecutor
import random
import subprocess
import sys
import time
from collections import defaultdict, Counter
from functools import lru_cache, partial
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "app"), str(ROOT)]
from live_server import LiveIndex
from state_replay import ReplayEngine, ReplayError
from tests.test_transition_dag import _decode_saves, _system_flags


class State(dict):
    # VM state contains only flat arrays/dicts of integers. Avoid recursively
    # copying each of 1400 immutable int objects during every map probe.
    def __deepcopy__(self, memo):
        return State((k, v.copy()) for k, v in self.items())


def expected(paths):
    count = len(paths)
    hits = Counter(pair for path in paths for pair in set(path))
    evidence = sorted(f"{n}:{i}" for (n, i), k in hits.items() if k == count)
    ambiguity = {}
    for n in {n for n, i in hits}:
        options = {i for node, i in hits if node == n and hits[node, i] < count}
        if options:
            visited = sum(any(node == n and i in options for node, i in path) for path in paths)
            ambiguity[n] = dict(paths=count, options=len(options), visited=visited)
    return dict(paths=count, evidence=evidence, ambiguity=ambiguity)


def packed(stage, state):
    return (stage, tuple(sorted((int(i), v) for i, v in state["prm"].items() if v)),
            tuple(i for i, v in enumerate(state["flags_8100"]) if v))


def advance(m, choices):
    for i in choices:
        m = m.branch(dict(node_id=m.frontier["node_id"], option_index=i))
        m.run()
    return m


def visits(m, path=(), results=None, depth=None):
    nid = m.frontier["node_id"]
    if results is not None:
        results[packed(nid, m.state)].add(path)
    yield m, path
    if nid.startswith(("1st/day01_", "1st/day02_", "1st/day03_")):
        counter = 25 if nid.endswith("mp2#0") else 24
        assert m.state["prm"][counter] <= 2, (nid, path, m.state["prm"][counter])
    if depth == 0:
        return
    for i, item in enumerate(m.frontier["node"]["items"]):
        event = item.get("event", "")
        if not event.startswith("1st/nig_"):
            continue
        try:
            child = advance(m, [i])
        except ReplayError as exc:
            if exc.code != "map_option_unreachable":
                raise
            continue
        assert child.frontier["node_id"] == nid
        new = path + ((nid, i),)
        if results is not None:
            results[packed(event, child.script_entries[event])].add(new)
        yield from visits(child, new, results, None if depth is None else depth - 1)


def day_one_returns(root, results):
    """Exercise every order on both maps with the unique +3 Touka main
    prefix. Group at the overnight reset, before combining with 6/27.
    """

    groups = {}
    for a, first in visits(root, results=results):
        prefix = first + (("1st/day01_mp1#0", 1), ("1st/day01_TOUKA1#0", 1))
        for b, path in visits(advance(a, [1, 1]), prefix, results):
            side = first + path[len(prefix):]
            next_day = advance(b, [0, 0])
            key = packed(next_day.frontier["node_id"], next_day.state)
            results[key].add(path + (("1st/day01_mp2#0", 0), ("1st/day01_TOUKA2#0", 0)))
            groups.setdefault(key, (next_day, set()))[1].add(side)
    print("6/26 side orders", sum(len(paths) for _, paths in groups.values()),
          "overnight states", len(groups), flush=True)
    assert sum(len(paths) for _, paths in groups.values()) == 195
    return list(groups.values())


def overnight_vm(groups):
    """VM-only side histories. After one 6/28 return both location
    parameters have been overwritten. Only flags 27 and 35 survive.
    """
    first = defaultdict(set)
    second = defaultdict(set)
    for m, paths in groups:
        first[m.state["flags_8100"][27]].update(paths)
    for a, x in visits(advance(groups[0][0], [1])):
        for b, y in visits(advance(a, [3, 1])):
            morning = advance(b, [0, 1])
            second[morning.state["flags_8100"][35]].add(x + y)
    print("6/27 side orders", sum(map(len, second.values())), flush=True)
    assert sum(map(len, second.values())) == 174
    return {flag: frozenset(x + y for x in first[0] for y in paths)
            for flag, paths in second.items()}


def day_three_vm(roots, results, prior, orders):
    """Branch all VM choices within the selected invariant morning groups.
    No DAG or score rules are consulted, including for double menus and BEs.
    """
    observed = {}
    covered, places = set(), set()
    def save_map(m, path):
        nid = m.frontier["node_id"]
        # Restrict only on fields that cannot change on these returns.
        if m.state["prm"][9] != 1 or m.state["prm"][16] != 2:
            return
        for flag in (0, 1):
            # Replay the same choices with a real earlier visit setting #35.
            parent = m
            if flag:
                actions = []
                for key, i in path:
                    if key == "1st/day02_mp1#0":
                        actions.append(8)
                    actions.append(i)
                base = m.engine.create_machine([], capture_scripts=True)
                base.state = State(base.state)
                base.run()
                while base.frontier["node_id"].startswith("1st/start"):
                    base = advance(base, [0])
                base.state["flags_8200"][8] = m.state["flags_8100"][34]
                parent = advance(base, actions)
                assert parent.state["flags_8100"][35] == 1
            for child, side in visits(parent, depth=2):
                if not side:
                    continue
                places.update(side)
                key = packed(nid, child.state)
                results[key].add(path + side)
                prior[key] = orders[flag]

    def walk(m, path):
        nid = m.frontier["node_id"]
        if not nid.startswith("1st/day03_"):
            # Rinne goes through day04_RINNE1 without another menu.
            assert any(s.startswith("1st/day04_") for s in m.script_entries), nid
            return
        results[packed(nid, m.state)].add(path)
        if m.frontier["node"]["map"]:
            save_map(m, path)
        for i, item in enumerate(m.frontier["node"]["items"]):
            if item.get("event", "").startswith("1st/nig_") or (nid, i) in path:
                continue  # normalize idempotent re-inspection to first visits
            new = path + ((nid, i),)
            child = m.branch(dict(node_id=nid, option_index=i))
            step = child._step_simple

            def watch(op, text, nxt):
                s = child.script
                if op == 0x50 and s.startswith("1st/day03_"):
                    if s not in observed:
                        mes = [pc for pc, opcode, _ in m.engine.script_data(s)["seq"] if opcode == 0x50]
                        observed[s] = {mes[0], mes[-1]}
                    if child.pc in observed[s]:
                        results[packed(f"{s}@{child.pc}", child.state)].add(new)
                return step(op, text, nxt)

            child._step_simple = watch
            ended = False
            try:
                child.run()
            except ReplayError as exc:
                if exc.code == "map_option_unreachable":
                    continue
                if exc.code != "ending_reached":
                    raise
                results[packed(f"{child.script}@{child.pc}", child.state)].add(new)
                ended = True
            finally:
                del child._step_simple
            record(child, new)
            if not ended:
                walk(child, new)

    def record(machine, path):
        for script, state in machine.script_entries.items():
            if script.startswith("1st/day03_"):
                results[packed(script, state)].add(path)
                covered.add(script)

    for machine, path in roots:
        record(machine, path)
        for bit in (0, 1):
            machine.state["flags_8200"][8] = bit
            walk(machine, path)
    scripts = {s for s in roots[0][0].engine.blocks if s.startswith("1st/day03_")}
    assert scripts - covered == {"1st/day03_ORIGAMI0"}, scripts - covered
    assert len(places) == 9, places
    print("6/28 VM", len(roots), "prefixes,", len(covered), "scripts,",
          len(places), "side entrances,", sum(k[0].startswith("1st/day03_") for k in results),
          "targets", flush=True)


def prior_histories(groups):
    # After day02_01a only Prm[11/12] and flag 27 can differ among the
    # groups. None controls a 6/27 main choice. Replay each distinct state
    # through the same side sequence to find which histories become equal.
    def snapshot(m):
        return (m.state["prm"][11], m.state["prm"][12], m.state["flags_8100"][27])

    assert () in groups[0][1]
    assert len({snapshot(m) for m, _ in groups}) == len(groups)
    starts = {}
    for node, actions in (("1st/day02_mp1#0", [1]), ("1st/day02_mp2#0", [1, 3, 1])):
        starts[node] = [(advance(m, actions), paths) for m, paths in groups]

    @lru_cache(None)
    def profile(node, options, script):
        matches = set()
        for index, (m, paths) in enumerate(starts[node]):
            end = advance(m, options)
            state = end.script_entries[script] if script else end.state
            result = packed("", state)
            if index == 0:
                baseline = result
            if result == baseline:
                matches.update(paths)
        return frozenset(matches)
    return profile


@lru_cache(None)
def prior_stats(paths):
    return expected(paths)


def combined(paths, prior):
    """Independent day-one side and main decisions have disjoint option
    keys. Multiply counts, and count 'not visited' on both sides exactly.
    """
    a = expected(paths)
    if not prior:
        return a
    b = prior_stats(prior)
    total = a["paths"] * b["paths"]
    ambiguity = {}
    for node in a["ambiguity"].keys() | b["ambiguity"].keys():
        x, y = (r["ambiguity"].get(node, {}) for r in (a, b))
        absent = (a["paths"] - x.get("visited", 0)) * (b["paths"] - y.get("visited", 0))
        ambiguity[node] = dict(paths=total, options=x.get("options", 0) + y.get("options", 0),
                               visited=total - absent)
    return dict(paths=total, evidence=sorted(a["evidence"] + b["evidence"]), ambiguity=ambiguity)


def enumerate_vm(idx, system, rows, gates=range(4)):
    vm = ReplayEngine(idx.story.blocks, idx.nodes, idx.indices, system)
    results = defaultdict(set)
    observed = defaultdict(set)
    failures = Counter()
    side_bases = {}
    prior = {}
    day_three = []

    def save(key, path, extra):
        results[key].add(path)
        if extra:
            node = path[-1][0]
            cut = len(path) - 1
            while cut and path[cut-1][0] == node:
                cut -= 1
            options = tuple(i for _, i in path[cut:])
            profile = histories(node, options, key[0] if "#" not in key[0] else None)
            assert prior.setdefault(key, profile) == profile

    for row in rows:
        if row.get("lineOffset"):
            observed[row["script"]].add(int(row["lineOffset"], 0))

    mp2 = vm.node_by_id["1st/day02_mp2#0"]
    for item in mp2["items"]:
        s = item["event"]
        if not s.startswith("1st/nig_"):
            # Exercise dialogue inside menu-less events and AFTER answer writes.
            observed[s].add(max(pc for pc, op, text in vm.script_data(s)["seq"] if op == 0x50))

    def visit(machine, path, *, historical=False, extra=False):
        # Observe the *actual* Mes of each saved line in addition to menus.
        step = machine._step_simple
        def watch(op, text, nxt):
            if op == 0x50 and machine.pc in observed.get(machine.script, ()):
                results[packed(f"{machine.script}@{machine.pc}", machine.state)].add(path)
            return step(op, text, nxt)
        machine._step_simple = watch
        try:
            machine.run()
        except ReplayError as error:
            failures[error.code] += 1
            if error.code not in ("map_option_unreachable", "ending_reached"):
                raise
            return
        finally:
            del machine._step_simple
        node = machine.frontier["node"]
        nid = node["id"]
        for script, state in machine.script_entries.items():
            if script.startswith(("1st/day01_", "1st/day02_", "1st/nig_")):
                save(packed(script, state), path, extra)
        if nid.startswith("1st/day03_"):
            # Select complete strata by per-slot invariants preserved by
            # all later choices. Keep *every* matching earlier VM prefix.
            p, f = machine.state["prm"], machine.state["flags_8100"]
            if (f[28] and f[29] and p[7] == 2 and p[15] == 0 and
                ((nid == "1st/day03_01b#0" and f[36] and (p[9], p[13]) in ((1, 3), (2, 2))) or
                 (nid == "1st/day03_RINNE1#0" and p[9] == 6 and p[13] == 4))):
                day_three.append((machine, path))
            return
        if not nid.startswith(("1st/start", "1st/day01_", "1st/day02_")):
            raise AssertionError(nid)
        save(packed(nid, machine.state), path, extra)
        if historical and nid == "1st/day02_mp1#0":
            return
        if nid in ("1st/day02_mp1#0", "1st/day02_mp2#0") and not historical and not extra:
            if not (machine.state["flags_8100"][28] or machine.state["flags_8100"][29]):
                side_bases.setdefault(nid, []).append((machine, path))
        for i, item in enumerate(node["items"]):
            side = item.get("event", "").startswith("1st/nig_")
            if extra and (not side or sum(machine.state["prm"][k] for k in (24, 25)) >= 2):
                continue
            if not extra and side:
                # Side visits are verified separately and factored at the overnight reset.
                continue
            child = machine.branch(dict(node_id=nid, option_index=i))
            prefix = path if nid.startswith("1st/start") else path + ((nid, i),)
            visit(child, prefix, historical=historical, extra=extra)

    for gate in gates:
        start = time.perf_counter()
        vm.system_flags[0], vm.system_flags[6] = gate >> 1, gate & 1
        for historical in ([True, False] if gate == 0 else [False]):
            vm.system_flags[7] = int(not historical)
            # Prologue branches collapse by 6/26 prefix, including skip.
            m = vm.create_machine([], capture_scripts=True)
            m.state = State(m.state)
            # Enumerate prologue separately, dedup identical map roots.
            roots = {}
            def prologue(machine):
                machine.run()
                nid = machine.frontier["node_id"]
                results[packed(nid, machine.state)].add(())
                if not nid.startswith("1st/start"):
                    assert nid == "1st/day01_mp1#0"
                    roots[packed(nid, machine.state)] = machine
                    return
                for i in range(len(machine.frontier["node"]["items"])):
                    prologue(machine.branch(dict(node_id=nid, option_index=i)))
            prologue(m)
            for machine in roots.values():
                if not gate and not historical:
                    groups = day_one_returns(machine, results)
                    histories = prior_histories(groups)
                    orders = overnight_vm(groups)
                for i, item in enumerate(machine.frontier["node"]["items"]):
                    if item.get("event", "").startswith("1st/nig_"):
                        continue
                    key = machine.frontier["node_id"]
                    visit(machine.branch(dict(node_id=key, option_index=i)), ((key, i),),
                          historical=historical)
        print(f"gate {gate}: {len(results)} distinct targets, {time.perf_counter()-start:.2f}s", flush=True)

    # Additional samples stop back at the map after one or two side events.
    # Enumerate every main prefix and all orders. At mp2 require Prm[24]=0.
    for nid, bases in side_bases.items():
        for machine, path in bases:
            for i, item in enumerate(machine.frontier["node"]["items"]):
                if item.get("event", "").startswith("1st/nig_"):
                    visit(machine.branch(dict(node_id=nid, option_index=i)),
                          path + ((nid, i),), extra=True)
    print("VM stops", failures, flush=True)
    if day_three:
        day_three_vm(day_three, results, prior, orders)
    return results, prior


def samples(idx, rows, table, prior):
    rng = random.Random(20260627)
    cases = []
    def append(key, name):
        stage, p, f = key
        assert key in table, (name, key)
        cases.append(dict(label=name, stage=stage, prm={i:dict(p).get(i, 0) for i in idx.indices},
                          flags=[int(i in f) for i in range(513)], **combined(table[key], prior.get(key))))
    for row in rows:
        stage = row["nodeId"]
        if row.get("lineOffset"):
            stage = f"{row['script']}@{int(row['lineOffset'], 0)}"
        append(packed(stage, row), f"#{row['slot']:02d}")
    groups = defaultdict(list)
    for k in table:
        s, p, f = k
        if not s.startswith(("1st/day01_", "1st/day02_", "1st/nig_")) or "@" in s:
            continue
        # A nig_ entry can be shared by several maps. For the side loop
        # assertions use the actual MapStart after return, never a partial
        # unenumerated set of candidates inside a second side script.
        if s.startswith("1st/nig_"):
            if dict(p).get(24, 0) + dict(p).get(25, 0) > 1:
                continue
        if s in ("1st/day02_mp1", "1st/day02_mp2", "1st/day01_mp1"):
            continue
        groups[s].append(k)
    keys = [rng.choice(g) for g in groups.values()]
    for side in (24, 25):
        g = [k for k in table if dict(k[1]).get(side) == 2 and "_mp" in k[0] and "#" in k[0]
             and not k[0].startswith("1st/day03_")]
        keys += rng.sample(g, 5)
    amb = [k for g in groups.values() for k in g if len(table[k]) > 1 and k not in keys]
    keys += rng.sample(amb, 15)
    keys += rng.sample([k for g in groups.values() for k in g if k not in keys], 100-len(keys))
    for i, k in enumerate(keys):
        append(k, f"random-{i:03d}")
    # Every 6/27 map-2 event must appear among the samples. There is a
    # second, independent assertion for late dialogue in each non-side file.
    events = {it["event"] for n in idx.nodes if n["id"] == "1st/day02_mp2#0"
              for it in n["items"]}
    assert events <= {c["stage"] for c in cases if c["label"].startswith("random-")}
    for event in sorted(events):
        if event.startswith("1st/nig_"):
            continue
        lines = [k for k in table if k[0].startswith(event + "@")]
        assert lines, event
        append(rng.choice(lines), "late-" + event)
    third = defaultdict(list)
    for key in table:
        if key[0].startswith("1st/day03_"):
            third[key[0]].append(key)
    for stage, group in sorted(third.items()):
        append(rng.choice(group), "6/28-" + stage)
    for map_no in (1, 2):
        group = third[f"1st/day03_mp{map_no}#0"]
        for flag in (0, 1):
            for count in (1, 2):
                choices = [k for k in group if (35 in k[2]) == flag and dict(k[1]).get(23+map_no) == count]
                append(rng.choice(choices), f"return-{map_no}-{flag}-{count}")
    for i, key in enumerate(rng.sample([k for group in third.values() for k in group], 100)):
        append(key, f"day3-random-{i:03d}")
    print("cases", len(cases), "ambiguous", sum(c["paths"] > 1 for c in cases), flush=True)
    return cases


def solve_target(dag, key):
    # Workers receive only the table and compact target fields. The VM and
    # its recorded paths stay in the parent process.
    from transition_dag import solve_dag
    stage, p, f = key
    flags = [0] * 513
    for i in f:
        flags[i] = 1
    prm = dict.fromkeys(dag["prmFields"], 0)
    prm.update(p)
    res = solve_dag(dag, stage, prm, flags)
    return dict(paths=res["paths"], evidence=sorted(res["evidence"]), ambiguity=res["ambiguity"])


def main():
    begin = time.perf_counter()
    idx = LiveIndex()
    system = _system_flags(idx)
    rows = _decode_saves(idx, system)
    table, prior = enumerate_vm(idx, system, rows)
    cases = samples(idx, rows, table, prior)
    from transition_dag import build_transition_dag, solve_dag
    vm = ReplayEngine(idx.story.blocks, idx.nodes, idx.indices, system)
    dag = build_transition_dag(vm, idx.nodes, system_flags=system)
    assert not dag["unsupported"], dag["unsupported"]
    if "--all" in sys.argv:
        start = time.perf_counter()
        workers = min(6, os.cpu_count() or 1)
        prefixes = 0
        with ProcessPoolExecutor(max_workers=workers) as pool:
            answers = pool.map(partial(solve_target, dag), table, chunksize=96)
            for key, actual in zip(table, answers, strict=True):
                reference = combined(table[key], prior.get(key))
                assert actual == reference, (key, actual, reference)
                prefixes += reference["paths"]
        print(f"Verified {len(table)} states from {prefixes} prefixes "
              f"in {time.perf_counter()-start:.2f}s ({workers} workers)", flush=True)
    for c in cases:
        res = solve_dag(dag, c["stage"], c["prm"], c["flags"])
        actual = dict(paths=res["paths"], evidence=sorted(res["evidence"]), ambiguity=res["ambiguity"])
        assert all(actual[k] == c[k] for k in actual), (c["label"], c["stage"], actual, c)
    subprocess.run(["node", str(Path(__file__).with_name("verify_transitions.cjs"))],
                   input=json.dumps(dict(dag=dag, cases=cases)), text=True, check=True)
    print(f"VM, Python and JS total: {time.perf_counter()-begin:.2f}s")


if __name__ == "__main__":
    main()
