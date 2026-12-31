"""Fast read-only regressions. See verify_transitions.py for the exhaustive VM oracle."""
from pathlib import Path
import json
import struct
import sys
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app"))

from live_server import LiveIndex
from state_replay import PRM, ReplayEngine, ReplayError
import transition_dag as TD
import watch_saves as W
from story_index import match_records
from round_gates import analyze_round_gates


def _system_flags(idx):
    raw = (W.SAVES / "System.dat").read_bytes()
    plain = W.decode(raw, W.load_key(), system=True)
    return W.flags(plain, 0x0508, idx.story.conditions.max_system, W.SYSTEM_SIZE)


def _decode_saves(idx, sysflags):
    key = W.load_key()
    addresses = W.load_addresses(idx.story.conditions.parameters)
    rows = []
    for p in sorted(W.SAVES.glob("Game_[0-9][0-9][0-9].dat")):
        data = p.read_bytes()
        meta = W.parse_header(p.name, data, len(data))
        if not meta:
            continue
        plain = W.decode(data, key)
        rows.append(dict(slot=meta["slotNumber"], file=p.name, saved_at=meta["savedAt"],
                         script=W.text_at(plain, 0x1DF0, 0x1E30),
                         preview=W.text_at(plain, 0xC0, 0x3E4),
                         prm={str(i): struct.unpack_from("<i", plain, a)[0] for i, a in addresses.items()},
                         flags_8100=W.flags(plain, 0x11B0, idx.story.conditions.max_local, 0x1210),
                         flags_8200=sysflags, mtime_ms=0))
    return match_records(idx.story, rows)



class TransitionDagTests(unittest.TestCase):
    morning = [8, 2, 1, 1, 1, 1, 6]
    @classmethod
    def setUpClass(cls):
        cls.idx = LiveIndex()
        cls.system = [0] * (cls.idx.story.conditions.max_system + 1)
        cls.system[7] = 1
        cls.engine = ReplayEngine(cls.idx.story.blocks, cls.idx.nodes, cls.idx.indices,
                                  cls.system)
        start = time.perf_counter()
        table = TD.build_transition_dag(cls.engine, cls.idx.nodes)
        cls.gates = analyze_round_gates(cls.idx.nodes, table)
        cls.json = json.dumps(table, separators=(",", ":"))
        cls.build_seconds = time.perf_counter() - start
        cls.dag = json.loads(cls.json)

    def run_vm(self, choices, gate=0, history=0):
        system = self.system.copy()
        system[0], system[6] = gate >> 1, gate & 1
        system[8] = history
        vm = ReplayEngine(self.idx.story.blocks, self.idx.nodes, self.idx.indices, system)
        m = vm.create_machine([dict(node_id=f"1st/start0{i}#0", option_index=0)
                               for i in (1, 2)])
        m.run()
        for i in choices:
            m = m.branch(dict(node_id=m.frontier["node_id"], option_index=i))
            m.run()
        return m

    def solve(self, machine):
        return TD.solve_dag(self.dag, machine.frontier["node_id"],
                            machine.state["prm"], machine.state["flags_8100"])

    def test_budget_and_no_concrete_path_cache(self):
        self.assertLess(self.build_seconds, 2.0)
        self.assertLess(len(self.json.encode()), 100_000)
        self.assertNotIn("paths", self.dag)
        self.assertEqual(self.engine.system_flags, self.system)
        self.assertIn(12, self.dag["prmFields"])

    def test_direct_events_use_their_actual_map_page(self):
        for gate, actions, previous in [(0, [1, 1, 7], 2), (2, [2, 1, 8], 5)]:
            with self.subTest(gate=gate):
                m = self.run_vm(actions, gate)
                self.assertEqual(m.frontier["node_id"], "1st/day02_01a#0")
                self.assertEqual(m.state["prm"][1], 1)
                self.assertEqual(m.state["prm"][9], previous)
                self.assertTrue(self.solve(m)["paths"])
                self.assertIn("1st/day01_mp2#0:" + str(actions[-1]), self.solve(m)["evidence"])

    def test_map_two_reentry_shared_shrine_and_flip_back(self):
        prefix = [1, 1, 0, 0, 1, 3, 1]
        with self.assertRaisesRegex(ReplayError, "无法进入"):
            self.run_vm(prefix + [4])
        m = self.run_vm(prefix + [3, 4])
        self.assertEqual(m.state["prm"][25], 2)
        res = self.solve(m)
        # 6/27 overwrites the prior location pair. All 75 day-one
        # orders without Ryouko are indistinguishable at this point.
        self.assertEqual(res["paths"], 75)
        self.assertEqual(res["ambiguity"]["1st/day01_mp1#0"],
                         dict(paths=75, options=3, visited=65))
        for i in (3, 4):
            self.assertIn("1st/day02_mp2#0:" + str(i), res["evidence"])
        m = self.run_vm(prefix + [9, 10, 0])
        self.assertEqual(m.state["prm"][1], 0)
        self.assertEqual(self.solve(m)["paths"], 75)

    def test_multiple_orders_do_not_count_visits_as_distinct_selections(self):
        m = self.run_vm([1, 1, 0, 0, 1, 4, 5])
        res = self.solve(m)
        self.assertEqual(res["paths"], 75)
        for i in (4, 5):
            self.assertIn("1st/day02_mp1#0:" + str(i), res["evidence"])
        self.assertNotIn("1st/day02_mp1#0", res["ambiguity"])

    def test_no_matches_no_evidence(self):
        m = self.run_vm([1, 1, 0, 0])
        m.state["prm"][16] = 1  # not written until after the cheer menu
        res = self.solve(m)
        self.assertEqual((res["paths"], res["evidence"]), (0, {}))

    def test_ambiguous_paths(self):
        m = self.run_vm([0, 0, 1, 1])
        res = self.solve(m)
        self.assertEqual(res["paths"], 2)
        self.assertEqual(set(res["evidence"]), {"1st/day01_mp2#0:1"})
        self.assertEqual(res["ambiguity"]["1st/day01_YOSHINO1#0"],
                         dict(paths=2, options=1, visited=1))

    def test_slot16_exact_stop_and_evidence(self):
        row = next(r for r in _decode_saves(self.idx, _system_flags(self.idx)) if r["slot"] == 16)
        node = self.engine.node_by_id[row["nodeId"]]
        self.assertEqual(node["id"], "1st/day02_TOUKA2#0")
        pc = int(row["lineOffset"], 0)
        self.assertLess(pc, node["menuOffset"])
        self.assertEqual((row["prm"]["2"], row["prm"]["3"]), (3, 0))
        for target in (node["id"], f"{row['script']}@{pc}"):
            res = TD.solve_dag(self.dag, target, row["prm"], row["flags_8100"])
            self.assertEqual(res["paths"], 1)
            self.assertEqual(set(res["evidence"]), {
                "1st/day01_mp1#0:1", "1st/day01_TOUKA1#0:1",
                "1st/day01_mp2#0:0", "1st/day01_TOUKA2#0:0",
                "1st/day02_01a#0:1", "1st/day02_mp1#0:3",
                "1st/day02_ORIGAMI1#0:1", "1st/day02_mp2#0:0"})

    def test_switch_first_match_default_and_fallthrough(self):
        # Artificial table with duplicate keys, explicit zero and a nonzero
        # key in the last row. Validate the VM and symbolic branches separately.
        pc = 65
        for encoded, rows in [
                (0x8004, [(0, 0), (0, 1), (-1, 2), (77, 3)]),
                (3, [(0, 0), (0, 1), (-1, 2)]), (0, []), (0x8000, [])]:
            after = pc + 7 + len(rows) * 8
            block = bytearray(after + 5)
            block[:4] = b"STSC"
            struct.pack_into("<I", block, 8, 7)
            struct.pack_into("<BI", block, 60, 14, len(block))
            struct.pack_into("<BIH", block, pc, 0x1E, PRM | 10, encoded)
            for i, (key, dest) in enumerate(rows):
                struct.pack_into("<iI", block, pc + 7 + 8*i, key, after + 1 + dest)
            block[after:] = bytes([1] * 5)
            vm = ReplayEngine({"1st/start": block}, [], [10])
            compiler = TD.Compiler(vm, [10], [])
            edges = list(compiler.walk("1st/start", pc))
            for value in (0, -1, 1, 77):
                with self.subTest(count=encoded, value=value):
                    expected = after
                    if rows and value in (0, -1):
                        expected += 1 if value == 0 else 3
                    elif encoded == 0x8004:
                        expected += 4
                    m = vm.create_machine()
                    m.pc = pc
                    m.state["prm"][10] = value
                    m._step_simple(*vm.instruction(m.script, pc))
                    self.assertEqual(m.pc, expected)
                    hits = [end for _, end, _, guard, *_ in edges
                            if all(TD._value(t, [value]) for t in guard)]
                    self.assertEqual(hits, [expected])

    def test_all_day_one_side_returns_and_changes(self):
        self.assertEqual(self.dag["unsupported"], [])
        # PC, default PC, Prm[11:13], local bits, system event bits.
        cases = {
            "RYOUKO": (0x17B0, 0x169D, (9, 14), {11, 27}, {115, 46}),
            "REINE": (0xFA6, 0xE93, (7, 13), {15}, {41}),
            "KANNAZUKI": (0x13B4, 0x12A1, (13, 1), {10}, {36}),
            "AIMAIMII": (0x14CD, 0x13BA, (8, 18), {14}, {31}),
            "TAMAE": (0x13DE, 0x12CB, (18, 7), {13}, {49}),
            "TONOMACHI": (0x1303, 0x11F0, (19, 11), {12}, {54}),
        }
        checked = 0
        for before, counter in [([], 24), ([1, 1], 25)]:
            parent = self.run_vm(before)
            node = parent.frontier["node"]
            for i, item in enumerate(node["items"]):
                s = item["event"]
                if not s.startswith("1st/nig_"):
                    continue
                with self.subTest(node=node["id"], script=s):
                    pc, default, pair, local, system = cases[s[8:-2]]
                    ref, keys, fallback = self.engine.switch_table(s, pc)
                    self.assertEqual((ref, list(keys), fallback), (PRM | 10, [2,3,4,5], default))
                    self.assertEqual(self.engine.instruction(s, pc + 47)[0], 0x1B)
                    child = self.run_vm(before + [i])
                    self.assertEqual(child.frontier["node_id"], node["id"])
                    prm = parent.state["prm"].copy()
                    prm[counter] += 1
                    prm[11], prm[12] = pair
                    prm[1] = int(i in (6, 9) and counter == 25)
                    self.assertEqual(child.state["prm"], prm)
                    for field, bits in [("flags_8100", local), ("flags_8200", system)]:
                        expected = parent.state[field].copy()
                        for bit in bits:
                            expected[bit] = 1
                        self.assertEqual(child.state[field], expected)
                    r = self.solve(child)
                    self.assertEqual(r["paths"], 1)
                    self.assertIn(f"{node['id']}:{i}", r["evidence"])
                    checked += 1
        self.assertEqual(checked, 8)

    def test_per_map_side_limit(self):
        for gate, prefix, choices in [(0, [], [4, 5, 6]), (0, [1, 1], [6, 9, 5]),
                                      (0, [1, 1, 0, 0, 1], [4, 5, 6]),
                                      (3, self.morning+[1, 2], [4, 5, 6])]:
            with self.subTest(prefix=prefix):
                m = self.run_vm(prefix+choices[:2], gate)
                self.assertGreater(self.solve(m)["paths"], 0)
                with self.assertRaises(ReplayError) as error:
                    self.run_vm(prefix+choices, gate)
                self.assertEqual(error.exception.code, "map_option_unreachable")
                counter = 25 if m.frontier["node_id"].endswith("mp2#0") else 24
                m.state["prm"][counter] = 3
                self.assertEqual(self.solve(m)["paths"], 0)

    def test_day_one_order_and_overnight_clear(self):
        m = self.run_vm([4, 5])
        r = self.solve(m)
        self.assertEqual(r["paths"], 1)
        self.assertEqual(set(r["evidence"]), {f"1st/day01_mp1#0:{i}" for i in (4, 5)})
        m = self.run_vm([4, 1, 1, 6, 0, 0])
        r = self.solve(m)
        self.assertEqual(r["paths"], 29)
        self.assertIn("1st/day01_mp2#0:6", r["evidence"])
        for n in (1, 2):
            self.assertNotIn(f"1st/day01_mp{n}#0:4", r["evidence"])

    def test_round_gates_node_level(self):
        for cheer in ("1st/day02_RINNE0#scene", "1st/day02_TOUKA0#scene",
                      "1st/day02_ORIGAMI0#scene", "1st/day02_01a#0"):
            self.assertNotIn(cheer, self.gates)
        for key, bit in [("1st/day01_RINNE2#0", 28), ("1st/day01_KOTORI1#0", 29),
                         ("1st/day02_KURUMI1#0", 29), ("1st/day02_mp2#0:6", 28),
                         ("1st/day02_mp2#0:5", 29)]:
            self.assertEqual(self.gates[key], [bit])

    def test_day_three_switch_and_dormant_entry(self):
        cases = [
            ("01b", 0x262, 9, 0x253, "01c1"),
            ("ORIGAMI0", 0x9F, 9, 0x90, "01c1"),
            ("YOSHINO0", 0x9EF, 9, 0x9E0, "01c1"),
            ("02", 0x3CA, 8, 0x393, "TOUKA3"),
        ]
        compiler = TD.Compiler(self.engine, self.dag["prmFields"], self.dag["flagFields"])
        for name, pc, index, default, dest in cases:
            s = "1st/day03_" + name
            ref, keys, miss = self.engine.switch_table(s, pc)
            self.assertEqual((ref, miss), (PRM | index, default))
            self.assertEqual(self.engine.instruction(s, miss)[:2], (15, "1st/day03_" + dest))
            symbolic = list(compiler.walk(s, pc))
            for value in (0, 1, 2, 3, 4, 5, 6):
                m = self.engine.create_machine()
                m.script, m.pc = s, pc
                m.state["prm"][index] = value
                m._step_simple(*self.engine.instruction(s, pc))
                self.assertEqual(m.pc, keys.get(value, miss))
                state = [0] * self.dag["width"]
                state[compiler.pos[ref]] = value
                self.assertEqual([to for _, end, to, guard, *_ in symbolic
                                  if all(TD._value(t, state) for t in guard)],
                                 [self.engine.instruction(s, m.pc)[1]])
        self.assertEqual(self.dag["transitions"]["1st/day03_ORIGAMI0"], [])
        self.assertEqual(self.gates["1st/day03_RINNE1#0"], [28])
        self.assertEqual(self.gates["1st/day03_KURUMI3#0"], [29])
        for name in ("day03_01b", "day03_YOSHINO0", "day03_01c2"):
            self.assertNotIn(f"1st/{name}#0", self.gates)

    def test_unsupported_instruction_disables_partial_inference(self):
        script = "1st/day03_ORIGAMI1"
        code = self.engine.script_data(script)["by_pc"]
        pc = 0x41
        with patch.dict(code, {pc: (0x0D, "", code[pc][2])}):
            table = TD.build_transition_dag(self.engine, self.idx.nodes)
        self.assertEqual(table["order"], [])
        self.assertEqual(table["transitions"], {})
        self.assertEqual(table["unsupported"][0]["script"], script)
        self.assertEqual(table["unsupported"][0]["pc"], hex(pc))
        self.assertIn("0xd", table["unsupported"][0]["reason"])

    def test_day_three_investigation_repeats_and_overwrite(self):
        node = "1st/day03_YOSHINO0#0"
        for actions, orders in [([], 1), ([0], 1), ([0, 0, 2], 2), ([0, 0, 2, 0, 1], 6)]:
            m = self.run_vm(self.morning + [0] + actions, 3)
            res = self.solve(m)
            self.assertEqual(res["paths"], orders)
            self.assertEqual({int(k[-1]) for k in res["evidence"] if k.startswith(node)}, set(actions))
        # During an idempotent repeat the response line still proves A.
        m = self.run_vm(self.morning + [0, 0], 3)
        res = TD.solve_dag(self.dag, "1st/day03_YOSHINO0@0x356", m.state["prm"], m.state["flags_8100"])
        self.assertEqual(res["paths"], 1)
        self.assertIn(node + ":0", res["evidence"])

    def test_day_three_lunch_history_is_not_an_answer(self):
        node = "1st/day03_01c2#0"
        for history, answer in [(0, 2), (1, 0), (1, 2)]:
            m = self.run_vm(self.morning + [1, answer], 3, history)
            res = self.solve(m)
            if history and answer == 2:
                self.assertEqual(res["paths"], 1)
                self.assertIn(node + ":2", res["evidence"])
                self.assertEqual(m.state["flags_8100"][34], 1)
            else:
                self.assertEqual(res["ambiguity"][node], dict(paths=2, options=2, visited=2))
                self.assertFalse(any(k.startswith(node) for k in res["evidence"]))
        self.assertEqual(TD.build_transition_dag(self.engine, self.idx.nodes,
                                                system_flags=[0]*8 + [1])["transitions"],
                         TD.build_transition_dag(self.engine, self.idx.nodes)["transitions"])

    def test_day_three_two_menus_and_bypass(self):
        for name, prefix in [("ORIGAMI1", [3]), ("TOUKA2", [3, 0, 1, 2])]:
            s = "1st/day03_" + name
            before = self.morning + [1, 2] + prefix
            for j in (0, 1):
                m = self.run_vm(before + [0]*j, 3, 1)
                result = self.solve(m)
                self.assertEqual(result["stage"], s + "#" + str(j))
                self.assertEqual(s + "#0:0" in result["evidence"], bool(j))
                self.assertFalse(any(k.startswith(s + "#1:") for k in result["evidence"]))
            a = self.run_vm(before, 3, 1)
            bypass = self.dag["transitions"][s+"#0"][-1][4][0][0]
            self.assertGreater(bypass, self.dag["menuOffsets"][s+"#1"])
            result = TD.solve_dag(self.dag, s+"@"+str(bypass), a.state["prm"], a.state["flags_8100"])
            self.assertIn(s + "#0:1", result["evidence"])
            self.assertFalse(any(k.startswith(s + "#1:") for k in result["evidence"]))

    def test_day_three_standalone_endings(self):
        for before, option, script in [(self.morning+[1], 1, "01c2r"), ([8, 2, 1, 1, 9, 6], 0, "RINNE1")]:
            m = self.run_vm(before, 3)
            node = m.frontier["node_id"]
            end = m.branch(dict(node_id=node, option_index=option))
            with self.assertRaises(ReplayError) as ctx:
                end.run()
            self.assertEqual(ctx.exception.code, "ending_reached")
            self.assertEqual(end.script, "1st/day03_" + script)
            self.assertEqual(end.pc, self.dag["endings"][end.script])
            res = TD.solve_dag(self.dag, f"{end.script}@{end.pc}", end.state["prm"], end.state["flags_8100"])
            self.assertIn(f"{node}:{option}", res["evidence"])
            self.assertFalse(any("_mp" in k and "day03" in k for k in res["evidence"]))

    def test_day_three_overnight_factor_matches_unfactored_dp(self):
        for prefix, tail in [(self.morning, [4, 5, 3, 0, 1, 7, 2, 0]),
                             ([4, *self.morning[:4], 8, *self.morning[4:]], [9, 6]),
                             (self.morning, [3, 0, 1, 5, 7])]:
            m = self.run_vm(prefix + [1, 2] + tail, 3, 1)
            fast = self.solve(m)
            self.assertGreater(fast["paths"], 0)
            with patch.object(TD, "_prior", return_value=None):
                self.assertEqual(fast, self.solve(m))


if __name__ == "__main__":
    unittest.main()
