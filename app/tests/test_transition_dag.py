"""Fast read-only regressions. See verify_transitions.py for the exhaustive VM oracle."""
from pathlib import Path
import json
import struct
import sys
import time
import unittest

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

    def run_vm(self, choices, gate=0):
        system = self.system.copy()
        system[0], system[6] = gate >> 1, gate & 1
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
        # 6/27 overwrites the prior location pair. All 135 day-one
        # orders without Ryouko are indistinguishable at this point.
        self.assertEqual(res["paths"], 135)
        self.assertEqual(res["ambiguity"]["1st/day01_mp1#0"],
                         dict(paths=135, options=3, visited=119))
        for i in (3, 4):
            self.assertIn("1st/day02_mp2#0:" + str(i), res["evidence"])
        m = self.run_vm(prefix + [9, 10, 0])
        self.assertEqual(m.state["prm"][1], 0)
        self.assertEqual(self.solve(m)["paths"], 135)

    def test_multiple_orders_do_not_count_visits_as_distinct_selections(self):
        m = self.run_vm([1, 1, 0, 0, 1, 4, 5, 6])
        res = self.solve(m)
        self.assertEqual(res["paths"], 2 * 135)
        for i in (4, 5, 6):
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

    def test_day_one_swap_and_overnight_clear(self):
        m = self.run_vm([4, 5, 6])
        r = self.solve(m)
        self.assertEqual(r["paths"], 2)
        self.assertEqual(set(r["evidence"]), {f"1st/day01_mp1#0:{i}" for i in (4, 5, 6)})
        m = self.run_vm([4, 1, 1, 6, 0, 0])
        r = self.solve(m)
        self.assertEqual(r["paths"], 141)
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


if __name__ == "__main__":
    unittest.main()
