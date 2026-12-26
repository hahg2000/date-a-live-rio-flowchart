"""Script-driven 6/26 constraint deduction regression tests."""
from collections import defaultdict
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app"))

from early_rules import (
    deduce_early_choices, enumerate_early_paths, match_early_paths,
    scan_early_references,
)
from round_gates import analyze_round_gates
from live_server import LiveIndex
from state_replay import ReplayEngine


def state_from_stage(rules, stage, flag_length=513):
    prm = {index: value for index, value in zip(rules["prmFields"], stage["p"])}
    flags = [0] * flag_length
    for index in stage["f"]:
        if index < flag_length:
            flags[index] = 1
    return prm, flags


def path_by_decisions(rules, expected, gate=0):
    for path in rules["paths"]:
        if path["gate"] != gate:
            continue
        if path["decisions"] == expected:
            return path
    raise AssertionError(f"path not found: {expected}")


class EarlyRulesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.index = LiveIndex()
        cls.system = [0] * (cls.index.story.conditions.max_system + 1)
        cls.engine = ReplayEngine(cls.index.story.blocks, cls.index.nodes,
                                  cls.index.indices, cls.system)
        cls.rules = enumerate_early_paths(cls.engine)

    def test_round_gates_are_node_level_not_actor_blanket(self):
        gates = analyze_round_gates(self.index.nodes, self.rules)
        # The common 6/27 Rinne cheer scene is reachable in a first playthrough
        # and must never be round-locked, even though its actor is 凛祢.
        for cheer in ("1st/day02_RINNE0#scene", "1st/day02_TOUKA0#scene",
                      "1st/day02_ORIGAMI0#scene", "1st/day02_01a#0"):
            self.assertNotIn(cheer, gates)
        # Genuine route nodes / map places keep their real playthrough gate.
        self.assertEqual(gates.get("1st/day01_RINNE2#0"), [28])
        self.assertEqual(gates.get("1st/day03_RINNE1#0"), [28])
        self.assertEqual(gates.get("1st/day01_KOTORI1#0"), [29])
        self.assertEqual(gates.get("1st/day02_KURUMI1#0"), [29])
        self.assertEqual(gates.get("1st/day01_mp2#0:2"), [28])  # 车站前 · 凛祢
        self.assertEqual(gates.get("1st/day01_mp1#0:2"), [29])  # 楼梯平台 · 琴里
        # 6/26 reachability agrees with the Script.pck path table per gate.
        bygate = {g: set() for g in range(4)}
        for path in self.rules["paths"]:
            for nid, _ in path["decisions"]:
                bygate[path["gate"]].add(nid)
            for nid in path["stages"]:
                bygate[path["gate"]].add(nid)
        self.assertNotIn("1st/day01_RINNE2#0", bygate[0])
        self.assertIn("1st/day01_RINNE2#0", bygate[1])
        self.assertNotIn("1st/day01_KOTORI1#0", bygate[0])
        self.assertIn("1st/day01_KOTORI1#0", bygate[2])

    def test_day01_prm_writes_have_no_other_scoring_source(self):
        refs = scan_early_references(self.index.story.blocks)
        writes = defaultdict(set)
        resets = defaultdict(set)
        for item in refs["scriptWrites"]:
            if 2 <= item["index"] <= 6:
                entry = (item["script"], item["op"], item["delta"])
                (resets if item["script"] == "1st/day01_01a" else writes)[
                    item["index"]].add(entry)
        # 6/26 starts by resetting all five scores once.
        for index in range(2, 7):
            self.assertEqual(resets[index], {("1st/day01_01a", 0x15, 0)})
        self.assertNotIn(5, writes)  # Kurumi cannot score on 6/26
        self.assertEqual(writes[2], {
            ("1st/day01_TOUKA1", 0x17, -1),
            ("1st/day01_TOUKA1", 0x17, 2),
            ("1st/day01_TOUKA2", 0x17, 1),
            ("1st/day01_TOUKA2", 0x17, 0),
        })
        self.assertEqual(writes[3], {
            ("1st/day01_ORIGAMI1", 0x17, 1),
            ("1st/day01_ORIGAMI1", 0x17, -1),
            ("1st/day01_ORIGAMI1", 0x17, 0),
            ("1st/day01_ORIGAMI2", 0x17, 2),
        })
        self.assertEqual(writes[4], {
            ("1st/day01_YOSHINO1", 0x17, 2),
            ("1st/day01_YOSHINO1", 0x17, -1),
            ("1st/day01_YOSHINO2", 0x17, 1),
            ("1st/day01_YOSHINO2", 0x17, -1),
        })
        self.assertEqual(writes[6], {
            ("1st/day01_KOTORI1", 0x17, 0),
            ("1st/day01_KOTORI2", 0x17, 1),
            ("1st/day01_KOTORI2", 0x17, -1),
            ("1st/day01_KOTORI2b", 0x17, 2),
        })
        self.assertTrue(all(name.startswith("1st/day01_")
                            for values in writes.values()
                            for name, _op, _delta in values))
        # No 1st/start* script modifies Prm[2..6].
        self.assertFalse(any(name.startswith("1st/start")
                             for values in writes.values()
                             for name, _op, _delta in values))

    def test_shared_replay_enumerates_all_legal_626_paths(self):
        rules = self.rules
        self.assertEqual(rules["source"], "Script.pck / ReplayEngine")
        counts = defaultdict(int)
        for path in rules["paths"]:
            counts[path["gate"]] += 1
        self.assertEqual(dict(counts), {0: 35, 1: 48, 2: 60, 3: 77})
        self.assertEqual(self.engine.system_flags, self.system)
        # Forward synthesis uses the same VM; every gate-0 table path must
        # reproduce its packed stage state exactly.
        for path in rules["paths"]:
            if path["gate"] != 0:
                continue
            decisions = [{"node_id": "1st/start02#0", "option_index": 0}] + [
                {"node_id": node_id, "option_index": option}
                for node_id, option in path["decisions"]
            ]
            result = self.engine.simulate(decisions)
            self.assertEqual(result["frontier"]["node_id"], "1st/day02_01a#0")
            self.assertEqual(result["uncovered"], [])
            state = result["frontier"]["snapshots"][0]["state"]
            stage = path["stages"]["1st/day02_01a#0"]
            self.assertEqual([state["prm"][i] for i in rules["prmFields"]],
                             stage["p"])
            self.assertEqual(
                [i for i in rules["flagFields"] if state["flags_8100"][i]],
                stage["f"])

    def test_prm2_equals_3_implies_exactly_the_four_touka_choices(self):
        expected = [
            ["1st/day01_mp1#0", 1],
            ["1st/day01_TOUKA1#0", 1],
            ["1st/day01_mp2#0", 0],
            ["1st/day01_TOUKA2#0", 0],
        ]
        path = path_by_decisions(self.rules, expected, gate=0)
        for stage_key, decision_count in [
            ("1st/day02_01a#0", 4),
            ("1st/day01_02#scene", 4),
            ("1st/day01_TOUKA2#0", 3),
            ("1st/day01_TOUKA1#0", 1),
            ("1st/day01_mp1#0", 0),
        ]:
            prm, flags = state_from_stage(
                self.rules, path["stages"][stage_key])
            result = deduce_early_choices(
                self.rules, stage_key, prm, flags)
            self.assertEqual(result["paths"], 1)
            self.assertEqual(result["ambiguity"], {})
            self.assertEqual(sorted(result["evidence"]), sorted(
                f"{node_id}:{option}"
                for node_id, option in expected[:decision_count]))

    def test_post_cheer_saves_still_deduce_the_626_prefix(self):
        # Saves parked after the cheer menu (cheer scenes / merge) must deduce
        # their 6/26 prefix by constraint intersection, not fall back to guesses.
        expected = [
            ["1st/day01_mp1#0", 1],
            ["1st/day01_TOUKA1#0", 1],
            ["1st/day01_mp2#0", 0],
            ["1st/day01_TOUKA2#0", 0],
        ]
        path = path_by_decisions(self.rules, expected, gate=0)
        for stage_key in ("1st/day02_RINNE0#scene", "1st/day02_TOUKA0#scene",
                          "1st/day02_01b#scene", "1st/day02_mp1#0"):
            self.assertIn(stage_key, path["stages"])
            prm, flags = state_from_stage(self.rules, path["stages"][stage_key])
            result = deduce_early_choices(self.rules, stage_key, prm, flags)
            self.assertEqual(result["paths"], 1)
            self.assertEqual(result["ambiguity"], {})
            self.assertEqual(sorted(result["evidence"]), sorted(
                f"{node_id}:{option}" for node_id, option in expected))

    def test_late_sources_deduce_627_prefix_by_state_intersection(self):
        # A save parked at a 6/27 map-1 event deduces its 6/26 prefix by
        # intersecting the feasible day02_01a source states (two-level intersection).
        rules = self.rules
        pf, ff = rules["prmFields"], rules["flagFields"]
        sources = rules["lateSources"]
        self.assertTrue(sources)
        stage = "1st/day02_ORIGAMI1#0"
        src = next(s for s in sources if s["gate"] == 0 and stage in s["stages"])
        variant = src["stages"][stage][0]
        prm = {pf[i]: variant["p"][i] for i in range(len(pf))}
        flags = [0] * 513
        for i in variant["f"]:
            flags[i] = 1
        # Intersect feasible sources (mirror of early_infer.js late fallback).
        by_node, total = {}, 0
        for s in sources:
            if s["gate"] != 0 or stage not in s["stages"]:
                continue
            hit = any(
                all(prm.get(pf[i]) == v["p"][i] for i in range(len(pf))
                    if prm.get(pf[i]) is not None)
                and all((flags[i] if i < len(flags) else 0) == (1 if i in v["f"] else 0)
                        for i in ff if i < len(flags))
                for v in s["stages"][stage])
            if not hit:
                continue
            total += s["paths"]
            for nid, opts in s["byNode"].items():
                d = by_node.setdefault(nid, {})
                for o, c in opts.items():
                    d[o] = d.get(o, 0) + c
        evidence = sorted(f"{nid}:{o}" for nid, opts in by_node.items()
                          if len(opts) == 1 and next(iter(opts.values())) == total)
        # The source's own 6/26 prefix must be among the unanimous decisions.
        own = sorted(f"{nid}:{o}" for nid, opts in src["byNode"].items()
                     if len(opts) == 1 and next(iter(opts.values())) == src["paths"])
        self.assertTrue(total >= 1)
        self.assertTrue(set(own) <= set(evidence))
        # Every reported evidence decision is a real day01 (6/26) choice.
        self.assertTrue(all(e.startswith("1st/day01_") for e in evidence))

    def test_ambiguous_state_intersects_only_unanimous_choices(self):
        groups = defaultdict(list)
        for path in self.rules["paths"]:
            if path["gate"] != 0:
                continue
            stage = path["stages"].get("1st/day02_01a#0")
            if stage is None:
                continue
            groups[(tuple(stage["p"]), tuple(stage["f"]))].append(path)
        pair = next(paths for paths in groups.values() if len(paths) == 2)
        prm, flags = state_from_stage(
            self.rules, pair[0]["stages"]["1st/day02_01a#0"])
        result = deduce_early_choices(
            self.rules, "1st/day02_01a#0", prm, flags)
        self.assertEqual(result["paths"], 2)
        self.assertEqual(list(result["evidence"]), ["1st/day01_mp2#0:1"])
        self.assertEqual(result["ambiguity"]["1st/day01_mp1#0"]["options"], 2)
        self.assertEqual(result["ambiguity"]["1st/day01_YOSHINO2#0"]["options"], 2)
        self.assertNotIn("1st/day01_mp1#0:0", result["evidence"])
        self.assertNotIn("1st/day01_mp1#0:3", result["evidence"])

    def test_playthrough_gate_uses_real_start01_conditions(self):
        kotori = [
            ["1st/day01_mp1#0", 2],
            ["1st/day01_KOTORI1#0", 0],
            ["1st/day01_mp2#0", 0],
            ["1st/day01_TOUKA2#0", 0],
        ]
        path = path_by_decisions(self.rules, kotori, gate=2)
        stage = path["stages"]["1st/day01_mp2#0"]
        prm, flags = state_from_stage(self.rules, stage)
        self.assertEqual(len(match_early_paths(
            self.rules, "1st/day01_mp2#0", prm, flags)), 1)
        # Clearing the real 0x8100[29] gate makes this path illegal.
        for index in (28, 29):
            flags[index] = 0
        self.assertEqual(match_early_paths(
            self.rules, "1st/day01_mp2#0", prm, flags), [])
        result = deduce_early_choices(
            self.rules, "1st/day01_mp2#0", prm, flags)
        self.assertEqual(result["paths"], 0)
        self.assertEqual(result["evidence"], {})


if __name__ == "__main__":
    unittest.main()
