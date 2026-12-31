"""Script-driven route replay and /checkpoint/synthesize regression tests.

The relevant 1st/序章 → 6/27 paths are replayed against the real STSC script
pack.  System.dat 0x8200 is supplied as a fixed read-only fixture so the tests
are deterministic; template saves are encoded with a synthetic test key.
"""
from http.server import ThreadingHTTPServer
import hashlib
import json
from pathlib import Path
import sqlite3
import struct
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app"))

import patch_slot17
from checkpoint_manager import (CheckpointError, CheckpointManager,
                                decode_save, load_addresses)
from live_server import (LiveHandler, LiveIndex, apply_checkpoint_patch,
                         patch_meta, synthesize_checkpoint_patch)
from state_replay import ReplayEngine, ReplayError
from tests.save_fixtures import make_save


class StubMonitor:
    def poll(self):
        return {"state": "idle"}


def write_assistant_copy(vault_path, *, copy_id, node, name, content,
                         note="", kind="node", created=1797680616004):
    vault_path = Path(vault_path)
    vault_path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(vault_path)
    try:
        db.execute("""CREATE TABLE IF NOT EXISTS copies (
            id INTEGER PRIMARY KEY, node TEXT NOT NULL, name TEXT NOT NULL,
            modified INTEGER NOT NULL, digest TEXT NOT NULL, content BLOB NOT NULL,
            note TEXT NOT NULL, kind TEXT NOT NULL, created INTEGER NOT NULL,
            trial TEXT NOT NULL DEFAULT '')""")
        db.execute(
            "INSERT OR REPLACE INTO copies "
            "(id,node,name,modified,digest,content,note,kind,created,trial) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            (copy_id, node, name, 123456, hashlib.sha256(content).hexdigest(),
             content, note, kind, created, ""))
        db.commit()
    finally:
        db.close()
    return hashlib.sha256(vault_path.read_bytes()).hexdigest()


class StateReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.index = LiveIndex()
        cls.nodes = cls.index.nodes
        mapping = json.loads((ROOT / "app/prm_map.json").read_text(encoding="utf-8-sig"))
        cls.addresses = load_addresses({p["index"] for p in mapping["parameters"]})
        cls.prm_indices = [p["index"] for p in mapping["parameters"]]
        # Read-only 0x8200 fixture: 7 = 1 makes day02_01b set F8100[18]=1,
        # while 0/6/9/10=0 keeps first-run prologue/map gates closed.
        cls.system_flags = [0] * (cls.index.story.conditions.max_system + 1)
        cls.system_flags[7] = 1
        cls.engine = ReplayEngine(cls.index.story.blocks, cls.nodes,
                                  cls.index.indices, cls.system_flags)
        cls.key = bytes((i * 37 + 11) & 0xFF for i in range(0x2000))

    @classmethod
    def decisions(cls, extra=()):
        return [
            {"node_id": "1st/start02#0", "option_index": 0},
            {"node_id": "1st/day01_mp1#0", "option_index": 1},
            {"node_id": "1st/day01_TOUKA1#0", "option_index": 1},
            {"node_id": "1st/day01_mp2#0", "option_index": 0},
            {"node_id": "1st/day01_TOUKA2#0", "option_index": 0},
            *extra,
        ]

    def test_1st_prologue_to_627_template1_state(self):
        result = self.engine.simulate(self.decisions())
        frontier = result["frontier"]
        self.assertEqual(frontier["node_id"], "1st/day02_01a#0")
        self.assertEqual(frontier["script"], "1st/day02_01a")
        self.assertEqual(frontier["pc"], 0x2D88)
        state = frontier["snapshots"][0]["state"]
        nonzero = {i: state["prm"][i] for i in range(30) if state["prm"].get(i)}
        self.assertEqual(nonzero, {2: 3, 9: 1, 10: 2})
        self.assertEqual([i for i, v in enumerate(state["flags_8100"]) if v], [8, 16])
        self.assertEqual(result["uncovered"], [])
        self.assertEqual(len(result["decisions"]), 5)
        self.assertEqual(result["decisions"][0]["step"], 1)
        self.assertTrue(all(item["script"] for item in result["trace"]))

    def test_1st_627_cheer_routes_match_template2_and_template3(self):
        origami = self.engine.simulate(self.decisions([
            {"node_id": "1st/day02_01a#0", "option_index": 1},
        ]))
        frontier = origami["frontier"]
        self.assertEqual(frontier["node_id"], "1st/day02_mp1#0")
        self.assertEqual(frontier["script"], "1st/day02_mp1")
        snapshots = {item["script"]: item for item in frontier["snapshots"]}
        self.assertIn("1st/day02_01b", snapshots)
        self.assertEqual(snapshots["1st/day02_01b"]["kind"], "pre_entry")
        state = snapshots["1st/day02_01b"]["state"]
        self.assertEqual({i: state["prm"][i] for i in range(30) if state["prm"].get(i)},
                         {2: 3, 9: 1, 10: 2, 16: 2})
        self.assertEqual([i for i, v in enumerate(state["flags_8100"]) if v],
                         [8, 16, 18])
        self.assertEqual(origami["uncovered"], [])

        rinne = self.engine.simulate(self.decisions([
            {"node_id": "1st/day02_01a#0", "option_index": 2},
        ]))
        frontier = rinne["frontier"]
        snapshots = {item["script"]: item for item in frontier["snapshots"]}
        state = snapshots["1st/day02_01b"]["state"]
        self.assertEqual({i: state["prm"][i] for i in range(30) if state["prm"].get(i)},
                         {2: 3, 9: 1, 10: 2, 16: 6})
        self.assertEqual([i for i, v in enumerate(state["flags_8100"]) if v],
                         [8, 16, 17, 18])
        self.assertEqual(rinne["uncovered"], [])

    def test_rinne_evening_switch_is_separate_from_both_event_flags(self):
        # Neither second map has to be a Rinne visit. Origami on 6/27
        # changes the evening speaker, bypassing the final flag test.
        for last, target in [([("day02_mp2", 6)], "day03_RINNE1"),
                             ([("day02_mp2", 0), ("day02_TOUKA2", 0)], "day03_RINNE1"),
                             ([("day02_mp2", 8)], "day03_01b")]:
            choices = [("start02", 0), ("day01_mp1", 8), ("day01_mp2", 0),
                       ("day01_TOUKA2", 0), ("day02_01a", 0), ("day02_mp1", 9), *last]
            machine = self.engine.create_machine([{"node_id": f"1st/{name}#0", "option_index": i}
                                                  for name, i in choices])
            machine.state["flags_8200"][:7] = [1] * 7
            machine.run()
            self.assertEqual(machine.state["flags_8100"][32:34], [1, 1])
            self.assertEqual(machine.frontier["node_id"], f"1st/{target}#0")

    def test_1st_full_627_to_day3_boundary(self):
        full = self.decisions([
            {"node_id": "1st/day02_01a#0", "option_index": 0},
            {"node_id": "1st/day02_mp1#0", "option_index": 1},
            {"node_id": "1st/day02_TOUKA1#0", "option_index": 1},
            {"node_id": "1st/day02_mp2#0", "option_index": 0},
            {"node_id": "1st/day02_TOUKA2#0", "option_index": 0},
        ])
        result = self.engine.simulate(full)
        frontier = result["frontier"]
        self.assertEqual(frontier["node_id"], "1st/day03_01b#0")
        state = frontier["snapshots"][0]["state"]
        self.assertEqual(state["prm"][2], 6)
        self.assertEqual(state["prm"][9], 1)
        self.assertEqual(state["prm"][10], 3)
        self.assertEqual(state["prm"][16], 1)
        self.assertEqual(state["prm"][22], 1)
        self.assertEqual([i for i, v in enumerate(state["flags_8100"]) if v],
                         [8, 16, 17, 18, 36])
        self.assertEqual(result["uncovered"], [])
        self.assertTrue(any(t["step"] == 10 and t["index"] == 2 and t["new"] == 6
                            for t in result["trace"]))
        # Every changed replay field has a real script/step provenance.
        self.assertTrue(all(key in result["last_source"]
                            for key in [("prm", 2), ("flag_8100", 36)]))

    def test_1st_replay_through_629_map2_to_702_and_preview(self):
        path = [
            {"node_id": "1st/start02#0", "option_index": 0},
            {"node_id": "1st/day01_mp1#0", "option_index": 0},
            {"node_id": "1st/day01_YOSHINO1#0", "option_index": 0},
            {"node_id": "1st/day01_mp2#0", "option_index": 7},
            {"node_id": "1st/day02_01a#0", "option_index": 0},
            {"node_id": "1st/day02_mp1#0", "option_index": 1},
            {"node_id": "1st/day02_TOUKA1#0", "option_index": 1},
            {"node_id": "1st/day02_mp2#0", "option_index": 7},
            {"node_id": "1st/day03_01b#0", "option_index": 0},
            {"node_id": "1st/day03_YOSHINO0#0", "option_index": 0},
            {"node_id": "1st/day03_YOSHINO0#0", "option_index": 1},
            {"node_id": "1st/day03_YOSHINO0#0", "option_index": 2},
            {"node_id": "1st/day03_01c2#0", "option_index": 0},
            {"node_id": "1st/day03_mp1#0", "option_index": 0},
            {"node_id": "1st/day03_YOSHINO1#0", "option_index": 0},
            {"node_id": "1st/day03_mp2#0", "option_index": 6},
        ]
        reached = self.engine.simulate(path)
        self.assertEqual(reached["frontier"]["node_id"], "1st/day04_mp1#0")
        self.assertEqual(reached["state"]["prm"][10], 4)
        self.assertEqual(reached["uncovered"], [])
        path.append({"node_id": "1st/day04_mp1#0", "option_index": 0})
        event = self.engine.simulate(path)
        self.assertEqual(event["frontier"]["node_id"], "1st/day04_ORIGAMI1#0")
        path.append({"node_id": "1st/day04_ORIGAMI1#0", "option_index": 0})
        second = self.engine.simulate(path)
        self.assertEqual(second["frontier"]["node_id"], "1st/day04_mp2#0")
        self.assertEqual(second["state"]["flags_8000"], {3: 1})
        self.assertEqual(second["state"]["flags_8100"][3], 0)
        path.extend([
            {"node_id": "1st/day04_mp2#0", "option_index": 3},
            {"node_id": "1st/day04_03#0", "option_index": 3},
        ])
        friday = self.engine.simulate(path)
        self.assertEqual(friday["frontier"]["node_id"], "1st/day05_mp2#0")
        self.assertEqual(friday["state"]["prm"][26], 2)
        self.assertEqual(friday["state"]["prm"][18], 1)
        path.extend([
            {"node_id": "1st/day05_mp2#0", "option_index": 2},
            {"node_id": "1st/day05_ORIGAMI2#0", "option_index": 1},
            {"node_id": "1st/day05_ORIGAMI3#0", "option_index": 0},
        ])
        result = self.engine.simulate(path)
        self.assertEqual(result["uncovered"], [])
        node = result["frontier"]["node_id"]
        self.assertEqual(node, "1st/day07_ORIGAMI1#0")
        state = result["state"]
        self.assertEqual([state["prm"][i] for i in (10, 8, 18)], [7, 2, 2])

        # Supply a mock template in memory. Exercise the real dry-run checks
        # without creating a transfer slot or a checkpoint file.
        script = result["frontier"]["script"]
        entry = dict(id="cp_origami", script=script, node_id=node, target_id=node)
        raw = make_save(17, self.key, script, "test", {**state["prm"], 18: 1},
                        [i for i, v in enumerate(state["flags_8100"]) if v],
                        addresses=self.addresses)
        manager = SimpleNamespace(key=self.key, addresses=self.addresses, checkpoint_dir=ROOT)
        with patch("live_server._all_template_entries", return_value=[entry]), \
                patch("live_server._template_raw", return_value=raw):
            preview = synthesize_checkpoint_patch(manager, self.engine,
                                                  {"decisions": path, "dry_run": True})
        self.assertFalse(preview["applied"])
        self.assertEqual(preview["target_node_id"], node)
        self.assertEqual(preview["prm_updates"], {"18": 2})
        self.assertEqual(preview["flags_8100_updates"], {})
        self.assertNotIn("flags_8000", preview["replay_state"])
        with self.assertRaises(ReplayError) as ctx:
            self.engine.simulate(path + [{"node_id": node, "option_index": 1}])
        self.assertEqual(ctx.exception.code, "ending_reached")
        self.assertEqual(ctx.exception.details["script"], "1st/day07_ORIGAMI1e")

    def test_day04_runtime_flag_is_private_and_unknown_until_written(self):
        script = "1st/day04_mp2"
        for f12, f13 in [(0, 0), (0, 1), (1, 0), (1, 1)]:
            flags = [0] * 756
            flags[12], flags[13] = f12, f13
            flags[3] = f12 & f13
            base = dict(script=script, pc=0x285, flags_8100=flags)
            m = self.engine.create_machine(base=base)
            m.run()
            self.assertEqual(m.state["flags_8000"], {3: 1 - flags[3]})
            self.assertEqual(m.state["flags_8100"], flags)
            self.assertFalse(m.touched_flags or m.trace or m.system_writes)
            self.assertEqual(m.frontier["pc"], 0x307)
        with self.assertRaises(ReplayError) as ctx:
            self.engine.simulate(base=dict(script=script, pc=0x2DB))
        self.assertEqual(ctx.exception.code, "uncovered_condition")
        self.assertIn("0x8000[3]", ctx.exception.message)

    def test_day05_companion_switch_default_and_explicit_rows(self):
        script = "1st/day05_01"
        for code, actor in [(1, "TOUKA"), (2, "ORIGAMI"), (3, "YOSHINO"),
                            (4, "KURUMI"), (5, "KOTORI"), (0, "TOUKA")]:
            with self.subTest(code=code):
                m = self.engine.create_machine(base=dict(script=script, pc=0x146, prm={26: code}))
                m._step_simple(*self.engine.instruction(script, m.pc))
                self.assertEqual(self.engine.instruction(script, m.pc)[:2],
                                 (0x0F, f"1st/day05_{actor}0a"))
                if actor == "TOUKA":
                    self.assertEqual(m.pc, 0x10F)

    def test_other_early_paths_cover_all_accessible_choices(self):
        # Day-1 morning accessible events: YOSHINO1 / TOUKA1 / ORIGAMI1;
        # afternoon events TOUKA2 / YOSHINO2 / ORIGAMI2.
        cases = [
            (0, 0, 1, 0, {4: 3, 9: 3, 10: 2}, [8]),
            (1, 1, 1, 0, {2: 2, 4: 1, 9: 1, 10: 2}, [8, 16]),
            (1, 0, 7, 0, {1: 1, 2: -1, 3: 2, 9: 2, 10: 2}, [8, 16]),
            (3, 0, 7, 0, {1: 1, 3: 3, 9: 2, 10: 2}, [8]),
            (3, 1, 1, 1, {3: -1, 4: -1, 9: 3, 10: 2}, [8]),
        ]
        for map1, choice1, map2, choice2, expected_prm, expected_flags in cases:
            with self.subTest(map1=map1, choice1=choice1, map2=map2):
                menu1 = {
                    0: "1st/day01_YOSHINO1#0",
                    1: "1st/day01_TOUKA1#0",
                    3: "1st/day01_ORIGAMI1#0",
                }[map1]
                menu2 = {0: "1st/day01_TOUKA2#0", 1: "1st/day01_YOSHINO2#0"}.get(map2)
                decisions = [
                    {"node_id": "1st/start02#0", "option_index": 1},
                    {"node_id": "1st/day01_mp1#0", "option_index": map1},
                    {"node_id": menu1, "option_index": choice1},
                    {"node_id": "1st/day01_mp2#0", "option_index": map2},
                ]
                if menu2:
                    decisions.append({"node_id": menu2, "option_index": choice2})
                result = self.engine.simulate(decisions)
                self.assertEqual(result["frontier"]["node_id"], "1st/day02_01a#0")
                state = result["frontier"]["snapshots"][0]["state"]
                nonzero = {i: state["prm"][i] for i in range(30) if state["prm"].get(i)}
                self.assertEqual(nonzero, expected_prm)
                flags = [i for i, v in enumerate(state["flags_8100"]) if v]
                self.assertEqual(flags, expected_flags)
                self.assertEqual(result["uncovered"], [])

    def test_start01_menu_skipped_by_system_only_accepts_forced_prologue(self):
        decisions = [
            {"node_id": "1st/start01#0", "option_index": 0},
            *self.decisions(),
        ]
        result = self.engine.simulate(decisions)
        self.assertEqual(result["frontier"]["node_id"], "1st/day02_01a#0")
        self.assertTrue(result["decisions"][0].get("implicit"))
        self.assertEqual(result["decisions"][0]["option_index"], 0)

        with self.assertRaises(ReplayError) as ctx:
            self.engine.simulate([{"node_id": "1st/start01#0", "option_index": 1}])
        self.assertEqual(ctx.exception.code, "menu_condition_skipped")

    def test_auto_rebase_full_path_with_changed_history_choice(self):
        # Auto-Rebase: the user changes a 6/26 historical map choice while the
        # trial baseline sits at 6/27. The frontend rebuilds the whole start01
        # path (prologue + inferred history + the override), dropping the dead
        # branch's old event menu. The replay must still land on the same 6/27
        # target node, not refuse or hard-edit scores.
        prologue = [
            {"node_id": "1st/start01#0", "option_index": 0},
            {"node_id": "1st/start02#0", "option_index": 0},
        ]
        original = prologue + [
            {"node_id": "1st/day01_mp1#0", "option_index": 1},
            {"node_id": "1st/day01_TOUKA1#0", "option_index": 1},
            {"node_id": "1st/day01_mp2#0", "option_index": 0},
            {"node_id": "1st/day01_TOUKA2#0", "option_index": 0},
        ]
        base_result = self.engine.simulate(original)
        self.assertEqual(base_result["frontier"]["node_id"], "1st/day02_01a#0")
        # Override 6/26 map 2 to a different location; the old TOUKA2 menu is a
        # dead branch and is replaced by the new location's YOSHINO2 menu.
        rebased = prologue + [
            {"node_id": "1st/day01_mp1#0", "option_index": 1},
            {"node_id": "1st/day01_TOUKA1#0", "option_index": 1},
            {"node_id": "1st/day01_mp2#0", "option_index": 1},
            {"node_id": "1st/day01_YOSHINO2#0", "option_index": 0},
        ]
        result = self.engine.simulate(rebased)
        self.assertEqual(result["frontier"]["node_id"], "1st/day02_01a#0")
        state = result["frontier"]["snapshots"][0]["state"]
        self.assertEqual({i: state["prm"][i] for i in range(30) if state["prm"].get(i)},
                         {2: 2, 4: 1, 9: 1, 10: 2})
        self.assertEqual([i for i, v in enumerate(state["flags_8100"]) if v], [8, 16])
        self.assertEqual(result["uncovered"], [])
        # A missing upstream choice surfaces as a precise sequence mismatch the
        # UI can turn into an in-place "fill this step" prompt, not a guess.
        with self.assertRaises(ReplayError) as ctx:
            self.engine.simulate(prologue + [
                {"node_id": "1st/day01_mp1#0", "option_index": 1},
                {"node_id": "1st/day01_mp2#0", "option_index": 0},
            ])
        self.assertEqual(ctx.exception.code, "decision_sequence_mismatch")
        self.assertEqual(ctx.exception.details["reached_node_id"], "1st/day01_TOUKA1#0")

    def test_base_template_resume_and_strict_sequence(self):
        org_result = self.engine.simulate(self.decisions([
            {"node_id": "1st/day02_01a#0", "option_index": 1},
        ]))
        snap = {s["script"]: s for s in org_result["frontier"]["snapshots"]}["1st/day02_01b"]
        base = {
            "kind": "template", "script": "1st/day02_01b", "pc": 0x11A8,
            "prm": snap["state"]["prm"],
            "flags_8100": snap["state"]["flags_8100"],
            "template_id": "cp_base", "label": "6/27 模板",
        }
        result = self.engine.simulate([
            {"node_id": "1st/day02_mp1#0", "option_index": 1},
        ], base=base)
        self.assertEqual(result["frontier"]["node_id"], "1st/day02_TOUKA1#0")
        self.assertEqual(result["decisions"][0]["node_id"], "1st/day02_mp1#0")

        with self.assertRaises(ReplayError) as ctx:
            self.engine.simulate([
                {"node_id": "1st/day02_TOUKA1#0", "option_index": 1},
            ], base=base)
        self.assertEqual(ctx.exception.code, "decision_sequence_mismatch")

    def test_synthesize_rejects_prm10_and_unexplained_template_fields(self):
        base_decisions = self.decisions([
            {"node_id": "1st/day02_01a#0", "option_index": 1},
        ])
        replay = self.engine.simulate(base_decisions)
        snap = {s["script"]: s for s in replay["frontier"]["snapshots"]}["1st/day02_01b"]["state"]
        prm = {str(k): int(v) for k, v in snap["prm"].items()}
        bits = [i for i, v in enumerate(snap["flags_8100"]) if v]
        script = "1st/day02_01b"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            save_dir = root / "saves"; save_dir.mkdir()
            cpdir = root / "checkpoints"; cpdir.mkdir()
            transfer = save_dir / "Game_016.dat"
            transfer.write_bytes(make_save(17, self.key, "1st/start01", "old",
                                           {str(i): 0 for i in self.prm_indices},
                                           data0e=0x41, addresses=self.addresses))
            mgr = CheckpointManager(
                None, root=root, config_path=root / "checkpoint_config.json",
                checkpoint_dir=cpdir, index_path=root / "checkpoints.json",
                key=self.key, addresses=self.addresses,
                overrides={"transfer_slot": 17, "transfer_slot_path": str(transfer),
                           "restore_cooldown_seconds": 4.0})
            for cid, extra_bits, day_override in (
                    ("cp_bad10", [], 1), ("cp_extra_flag", bits + [500], None)):
                values = dict(prm)
                if day_override is not None:
                    values["10"] = day_override
                raw = make_save(17, self.key, script, "template", values, extra_bits,
                                addresses=self.addresses)
                (cpdir / f"{cid}.dat").write_bytes(raw)
                mgr.entries.append({
                    "id": cid, "file": f"{cid}.dat",
                    "target_id": "1st/day02_mp1#0", "node_id": "1st/day02_mp1#0",
                    "script": script, "slot": 17, "saved_at": "2026-12-23 20:41:50",
                    "source": "archive", "label": "template", "anchor_offset": 0x11A8,
                })
            with self.assertRaises(CheckpointError) as ctx:
                synthesize_checkpoint_patch(mgr, self.engine, {
                    "decisions": base_decisions, "template_id": "cp_bad10", "dry_run": True,
                })
            self.assertEqual(ctx.exception.code, "prm10_mismatch")
            with self.assertRaises(CheckpointError) as ctx:
                synthesize_checkpoint_patch(mgr, self.engine, {
                    "decisions": base_decisions, "template_id": "cp_extra_flag", "dry_run": True,
                })
            self.assertEqual(ctx.exception.code, "template_state_mismatch")
            self.assertIn("0x8100[500]", " ".join(ctx.exception.extra["unexpected_fields"]))

    def test_synthesize_local_save_baseline_continue_and_missing_errors(self):
        menu_state = self.engine.simulate(self.decisions())["frontier"]["snapshots"][0]["state"]
        origami = self.engine.simulate(self.decisions([
            {"node_id": "1st/day02_01a#0", "option_index": 1},
        ]))
        pre_state = {s["script"]: s for s in origami["frontier"]["snapshots"]}["1st/day02_01b"]["state"]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            save_dir = root / "saves"; save_dir.mkdir()
            cpdir = root / "checkpoints"; cpdir.mkdir()
            transfer = save_dir / "Game_016.dat"

            def state_save(slot, script, state):
                payload = {str(i): int(state["prm"][i]) for i in self.prm_indices}
                bits = [i for i, v in enumerate(state["flags_8100"]) if v]
                return make_save(slot, self.key, script, "local baseline", payload, bits,
                                 addresses=self.addresses)

            # Regular slot 16 (Game_015.dat) holds a real day02_01a menu state.
            baseline = state_save(16, "1st/day02_01a", menu_state)
            (save_dir / "Game_015.dat").write_bytes(baseline)
            (cpdir / "cp_01a.dat").write_bytes(state_save(17, "1st/day02_01a", menu_state))
            (cpdir / "cp_mp1.dat").write_bytes(state_save(17, "1st/day02_01b", pre_state))
            transfer.write_bytes(make_save(17, self.key, "1st/start01", "old",
                                           {str(i): 0 for i in self.prm_indices},
                                           data0e=0x41, addresses=self.addresses))
            mgr = CheckpointManager(
                None, root=root, config_path=root / "checkpoint_config.json",
                checkpoint_dir=cpdir, index_path=root / "checkpoints.json",
                key=self.key, addresses=self.addresses,
                overrides={"transfer_slot": 17, "transfer_slot_path": str(transfer),
                           "restore_cooldown_seconds": 4.0})
            node_01a = next(n for n in self.nodes if n["id"] == "1st/day02_01a#0")
            mgr.entries.extend([
                {"id": "cp_01a", "file": "cp_01a.dat",
                 "target_id": "1st/day02_01a#0", "node_id": "1st/day02_01a#0",
                 "script": "1st/day02_01a", "slot": 17,
                 "saved_at": "2026-12-23 10:30:00", "source": "archive",
                 "label": "menu", "anchor_offset": node_01a["menuOffset"]},
                {"id": "cp_mp1", "file": "cp_mp1.dat",
                 "target_id": "1st/day02_mp1#0", "node_id": "1st/day02_mp1#0",
                 "script": "1st/day02_01b", "slot": 17,
                 "saved_at": "2026-12-23 20:41:50", "source": "archive",
                 "label": "map", "anchor_offset": 0x11A8},
            ])
            base = {"slot": 16, "saved_at": "2026-12-23 10:30:00",
                    "script": "1st/day02_01a", "node_id": "1st/day02_01a#0",
                    "line_offset": None}
            result = synthesize_checkpoint_patch(mgr, self.engine, {
                "base_save": base,
                "decisions": [{"node_id": "1st/day02_01a#0", "option_index": 1}],
                "template_id": "cp_mp1", "dry_run": True,
            }, save_dir=save_dir)
            self.assertEqual(result["base"]["kind"], "save")
            self.assertEqual(result["base"]["anchor_kind"], "menu")
            self.assertEqual(result["target_node_id"], "1st/day02_mp1#0")
            self.assertEqual(result["template"]["id"], "cp_mp1")
            self.assertEqual(result["changes"], [])
            self.assertEqual(result["uncovered"], [])

            # Without choosing the menu option, a later map decision is refused.
            with self.assertRaises(CheckpointError) as ctx:
                synthesize_checkpoint_patch(mgr, self.engine, {
                    "base_save": base,
                    "decisions": [{"node_id": "1st/day02_mp1#0", "option_index": 3}],
                    "dry_run": True,
                }, save_dir=save_dir)
            self.assertEqual(ctx.exception.code, "decision_sequence_mismatch")
            self.assertIn("补齐该节点的选择", ctx.exception.message)

            # A changed save file (saved_at mismatch) must be re-selected.
            stale = dict(base, saved_at="2026-12-24 00:00:00")
            with self.assertRaises(CheckpointError) as ctx:
                synthesize_checkpoint_patch(mgr, self.engine, {
                    "base_save": stale,
                    "decisions": [{"node_id": "1st/day02_01a#0", "option_index": 1}],
                    "dry_run": True,
                }, save_dir=save_dir)
            self.assertEqual(ctx.exception.code, "base_save_changed")
            self.assertEqual(transfer.read_bytes(), make_save(
                17, self.key, "1st/start01", "old",
                {str(i): 0 for i in self.prm_indices}, data0e=0x41,
                addresses=self.addresses))

    def test_synthesize_http_strict_match_apply_and_undo(self):
        self.engine.system_flags  # fixed fixture
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            save_dir = root / "saves"
            save_dir.mkdir()
            checkpoint_dir = root / "checkpoints"
            checkpoint_dir.mkdir()
            index_path = root / "checkpoints.json"
            config_path = root / "checkpoint_config.json"
            transfer = save_dir / "Game_016.dat"

            def manager():
                return CheckpointManager(
                    None, root=root, config_path=config_path,
                    checkpoint_dir=checkpoint_dir, index_path=index_path,
                    key=self.key, addresses=self.addresses,
                    overrides={
                        "transfer_slot": 17,
                        "transfer_slot_path": str(transfer),
                        "restore_cooldown_seconds": 4.0,
                    })

            # Build two real-state templates from the replay itself.
            p1 = self.engine.simulate(self.decisions())
            menu_snap = p1["frontier"]["snapshots"][0]
            node_01a = next(n for n in self.nodes if n["id"] == "1st/day02_01a#0")
            p2 = self.engine.simulate(self.decisions([
                {"node_id": "1st/day02_01a#0", "option_index": 1},
            ]))
            pre_snap = {s["script"]: s for s in p2["frontier"]["snapshots"]}["1st/day02_01b"]

            def save_for(script, snapshot, bits_override=None):
                prm = {str(k): int(v) for k, v in snapshot["state"]["prm"].items()}
                bits = [i for i, v in enumerate(snapshot["state"]["flags_8100"]) if v]
                if bits_override is not None:
                    bits = list(bits_override)
                return make_save(17, self.key, script, "6月27日测试模板", prm, bits,
                                 addresses=self.addresses)

            raw_01a = save_for("1st/day02_01a", menu_snap)
            raw_mp1 = save_for("1st/day02_01b", pre_snap)
            (checkpoint_dir / "cp_01a.dat").write_bytes(raw_01a)
            (checkpoint_dir / "cp_mp1.dat").write_bytes(raw_mp1)
            # A deliberately mismatched node/script entry: same target node as
            # cp_mp1 but the file says day02_01a.
            (checkpoint_dir / "cp_bad_script.dat").write_bytes(raw_01a)

            mgr = manager()
            mgr.entries.extend([
                {
                    "id": "cp_01a", "file": "cp_01a.dat",
                    "target_id": "1st/day02_01a#0", "node_id": "1st/day02_01a#0",
                    "script": "1st/day02_01a", "slot": 17,
                    "saved_at": "2026-12-23 18:23:56", "source": "archive",
                    "label": "6 月 27 日 · 加油对象", "anchor_offset": node_01a["menuOffset"],
                },
                {
                    "id": "cp_mp1", "file": "cp_mp1.dat",
                    "target_id": "1st/day02_mp1#0", "node_id": "1st/day02_mp1#0",
                    "script": "1st/day02_01b", "slot": 17,
                    "saved_at": "2026-12-23 20:41:50", "source": "archive",
                    "label": "6 月 27 日 · 地图 1 · 选择地点",
                    "anchor_offset": 0x11A8,
                },
                {
                    "id": "cp_bad_script", "file": "cp_bad_script.dat",
                    "target_id": "1st/day02_mp1#0", "node_id": "1st/day02_mp1#0",
                    "script": "1st/day02_01a", "slot": 17,
                    "saved_at": "2026-12-24 00:00:00", "source": "archive",
                    "label": "错误 script 模板", "anchor_offset": 0x11A8,
                },
            ])
            old_slot = make_save(17, self.key, "1st/start01", "旧 #017",
                                 {str(i): 0 for i in self.prm_indices},
                                 data0e=0x41, addresses=self.addresses)
            transfer.write_bytes(old_slot)
            sentinels = {}
            for name in ("Game_000.dat", "Game_015.dat", "System.dat"):
                payload = (name + "-DO-NOT-TOUCH").encode() + bytes(64)
                (save_dir / name).write_bytes(payload)
                sentinels[name] = payload

            # Dry-run preview for the RINNE branch against the ORIGAMI template.
            rinne_decisions = self.decisions([
                {"node_id": "1st/day02_01a#0", "option_index": 2},
            ])
            preview = synthesize_checkpoint_patch(mgr, self.engine, {
                "base_template_id": "start01",
                "decisions": rinne_decisions,
                "template_id": "cp_mp1",
                "dry_run": True,
            })
            self.assertTrue(preview["ok"])
            self.assertEqual(preview["target_node_id"], "1st/day02_mp1#0")
            self.assertEqual(preview["target_script"], "1st/day02_01b")
            self.assertEqual(preview["template"]["id"], "cp_mp1")
            changes = {c["field"]: (c["old"], c["new"]) for c in preview["changes"]}
            self.assertEqual(changes, {"Prm[16]": (2, 6), "0x8100[17]": (0, 1)})
            self.assertTrue(all(c["source_text"] for c in preview["changes"]))
            self.assertEqual(preview["uncovered"], [])
            self.assertEqual(transfer.read_bytes(), old_slot)
            self.assertFalse((checkpoint_dir / "_last_before_patch.dat").exists())

            # Exact state template is a zero-change legal preview.
            exact = synthesize_checkpoint_patch(mgr, self.engine, {
                "decisions": self.decisions(),
                "template_id": "cp_01a",
                "dry_run": True,
            })
            self.assertTrue(exact["unchanged"])
            self.assertEqual(exact["changes"], [])

            # Node/script strict gate: wrong node or mismatched script refuses.
            with self.assertRaises(CheckpointError) as ctx:
                synthesize_checkpoint_patch(mgr, self.engine, {
                    "decisions": rinne_decisions,
                    "template_id": "cp_01a",
                    "dry_run": True,
                })
            self.assertEqual(ctx.exception.code, "template_mismatch")
            with self.assertRaises(CheckpointError) as ctx:
                synthesize_checkpoint_patch(mgr, self.engine, {
                    "decisions": rinne_decisions,
                    "template_id": "cp_bad_script",
                    "dry_run": True,
                })
            self.assertEqual(ctx.exception.code, "template_mismatch")

            # Missing template at frontier node is explicit and does not write.
            with self.assertRaises(CheckpointError) as ctx:
                synthesize_checkpoint_patch(mgr, self.engine, {
                    "decisions": self.decisions()[:2],
                    "dry_run": True,
                })
            self.assertEqual(ctx.exception.code, "template_missing")
            self.assertIn("缺少该节点的真实模板档", ctx.exception.message)
            self.assertEqual(transfer.read_bytes(), old_slot)

            # HTTP end-to-end: preview, apply, verify, undo.
            server = ThreadingHTTPServer(("127.0.0.1", 0), LiveHandler)
            server.monitor = StubMonitor()
            server.checkpoints = mgr
            server.replay = self.engine
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{server.server_port}"

            def post(path, body):
                request = Request(base + path, data=json.dumps(body).encode("utf-8"),
                                  method="POST",
                                  headers={"Content-Type": "application/json",
                                           "Origin": "null"})
                try:
                    with urlopen(request, timeout=10) as response:
                        return (response.status, response.headers,
                                json.loads(response.read().decode("utf-8")))
                except HTTPError as exc:
                    payload = exc.read()
                    status, headers = exc.code, exc.headers
                    exc.close()
                    return status, headers, json.loads(payload.decode("utf-8"))

            try:
                status, headers, data = post("/checkpoint/synthesize", {
                    "base_template_id": "start01",
                    "decisions": rinne_decisions,
                    "template_id": "cp_mp1",
                    "dry_run": True,
                })
                self.assertEqual(status, 200, data)
                self.assertEqual(headers.get("Access-Control-Allow-Origin"), "*")
                self.assertEqual(data["target_node_id"], "1st/day02_mp1#0")
                self.assertEqual(transfer.read_bytes(), old_slot)

                status, _headers, data = post("/checkpoint/synthesize", {
                    "base_template_id": "start01",
                    "decisions": rinne_decisions,
                    "template_id": "cp_mp1",
                    "dry_run": False,
                })
                self.assertEqual(status, 200, data)
                self.assertTrue(data["applied"])
                self.assertEqual(data["message"],
                                 "已写入 #017，切回游戏 Load #017 即可（原 #017 可一键撤销）")
                self.assertEqual(data["slot"], 17)
                self.assertTrue(data["backed_up"])
                backup = checkpoint_dir / "_last_before_patch.dat"
                self.assertEqual(backup.read_bytes(), old_slot)
                patched = transfer.read_bytes()
                self.assertEqual(patched[:0x18], raw_mp1[:0x18])
                decoded = decode_save(patched, self.key, self.addresses)
                self.assertEqual(decoded["script"], "1st/day02_01b")
                self.assertEqual(decoded["prm"]["16"], 6)
                self.assertEqual(decoded["prm"]["2"], 3)
                self.assertEqual(decoded["prm"]["10"], 2)
                self.assertEqual(decoded["flags_8100"][17], 1)
                self.assertEqual(decoded["flags_8100"][18], 1)
                for name, payload in sentinels.items():
                    self.assertEqual((save_dir / name).read_bytes(), payload)

                # Synthetic patch rejects direct prm/flags injection.
                status, _headers, data = post("/checkpoint/synthesize", {
                    "decisions": rinne_decisions, "prm": {"16": 6}, "dry_run": True,
                })
                self.assertEqual(status, 400)
                self.assertEqual(data["code"], "invalid_decisions")
                self.assertEqual(transfer.read_bytes(), patched)

                status, _headers, data = post("/checkpoint/undo_patch", {})
                self.assertEqual(status, 200, data)
                self.assertEqual(transfer.read_bytes(), old_slot)
                for name, payload in sentinels.items():
                    self.assertEqual((save_dir / name).read_bytes(), payload)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

    def test_save_assistant_node_copy_as_template_slot6(self):
        origami = self.engine.simulate(self.decisions([
            {"node_id": "1st/day02_01a#0", "option_index": 1},
        ]))
        pre_snap = {s["script"]: s for s in origami["frontier"]["snapshots"]}["1st/day02_01b"]
        prm = {str(i): int(pre_snap["state"]["prm"].get(i, 0))
               for i in self.prm_indices}
        bits = [i for i, value in enumerate(pre_snap["state"]["flags_8100"]) if value]
        template_raw = make_save(6, self.key, "1st/day02_01b", "6/27 节点副本",
                                 prm, bits, addresses=self.addresses)
        rinne_decisions = self.decisions([
            {"node_id": "1st/day02_01a#0", "option_index": 2},
        ])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            save_dir = root / "saves"
            save_dir.mkdir()
            checkpoint_dir = root / "checkpoints"
            checkpoint_dir.mkdir()
            transfer = save_dir / "Game_016.dat"
            old_slot = make_save(17, self.key, "1st/start01", "旧 #017",
                                 {str(i): 0 for i in self.prm_indices},
                                 data0e=0x41, addresses=self.addresses)
            transfer.write_bytes(old_slot)
            vault = root / "存档副本" / "节点存档.sqlite3"
            vault_digest = write_assistant_copy(
                vault, copy_id=1, node="1st/day02_mp1#0", name="Game_005.dat",
                content=template_raw, note="6/27 模板")
            sentinels = {
                "Game_000.dat": b"ordinary-do-not-touch" + bytes(32),
                "Game_005.dat": template_raw,
                "System.dat": b"system-do-not-touch" + bytes(32),
            }
            for name, payload in sentinels.items():
                (save_dir / name).write_bytes(payload)
            mgr = CheckpointManager(
                None, root=root, config_path=root / "checkpoint_config.json",
                checkpoint_dir=checkpoint_dir, index_path=root / "checkpoints.json",
                key=self.key, addresses=self.addresses,
                overrides={"transfer_slot": 17,
                           "transfer_slot_path": str(transfer),
                           "restore_cooldown_seconds": 4.0})
            self.assertEqual(mgr.vault_path, vault)

            meta = patch_meta(mgr, self.engine)
            self.assertTrue(meta["ok"])
            self.assertEqual([t["id"] for t in meta["templates"]], ["copy:1"])
            item = meta["templates"][0]
            self.assertEqual(item["source"], "save_assistant")
            self.assertEqual(item["source_label"], "存档助手节点副本")
            self.assertEqual(item["source_slot"], 6)
            self.assertEqual(item["script"], "1st/day02_01b")
            self.assertEqual(item["target_id"], "1st/day02_mp1#0")
            self.assertEqual(item["saved_at"], "2026-12-23 10:30:00")
            self.assertEqual(item["note"], "6/27 模板")
            self.assertEqual(item["prm"]["2"], 3)
            self.assertIn(18, item["flags_set"])
            self.assertEqual(meta["template_sources"],
                             {"checkpoints": 0, "save_assistant": 1})

            preview = synthesize_checkpoint_patch(mgr, self.engine, {
                "decisions": rinne_decisions, "template_id": "copy:1",
                "dry_run": True,
            })
            self.assertEqual(preview["target_node_id"], "1st/day02_mp1#0")
            self.assertEqual(preview["template"]["id"], "copy:1")
            self.assertEqual(preview["template"]["source_slot"], 6)
            changes = {c["field"]: (c["old"], c["new"])
                       for c in preview["changes"]}
            self.assertEqual(changes,
                             {"Prm[16]": (2, 6), "0x8100[17]": (0, 1)})
            self.assertEqual(transfer.read_bytes(), old_slot)

            auto = synthesize_checkpoint_patch(mgr, self.engine, {
                "decisions": rinne_decisions, "dry_run": True,
            })
            self.assertEqual(auto["template"]["id"], "copy:1")

            applied = synthesize_checkpoint_patch(mgr, self.engine, {
                "decisions": rinne_decisions, "template_id": "copy:1",
                "dry_run": False,
            })
            self.assertTrue(applied["applied"])
            self.assertEqual(applied["template_id"], "copy:1")
            self.assertEqual(applied["template"]["source_slot"], 6)
            backup = checkpoint_dir / "_last_before_patch.dat"
            self.assertEqual(backup.read_bytes(), old_slot)
            patched = transfer.read_bytes()
            self.assertEqual(patched[:0x0C], template_raw[:0x0C])
            self.assertEqual(patched[0x0C:0x0E], struct.pack("<H", 17))
            self.assertEqual(patched[0x0E:0x18], template_raw[0x0E:0x18])
            decoded = decode_save(patched, self.key, self.addresses)
            self.assertEqual(decoded["slot"], 17)
            self.assertEqual(decoded["script"], "1st/day02_01b")
            self.assertEqual(decoded["prm"]["16"], 6)
            self.assertEqual(decoded["flags_8100"][17], 1)
            self.assertEqual(decoded["flags_8100"][18], 1)
            # Original copy, vault db, ordinary saves and System.dat are untouched.
            self.assertEqual(hashlib.sha256(vault.read_bytes()).hexdigest(), vault_digest)
            self.assertEqual([p.name for p in vault.parent.iterdir()],
                             ["节点存档.sqlite3"])
            for name, payload in sentinels.items():
                self.assertEqual((save_dir / name).read_bytes(), payload)

            # Manual "生成测试档到 #017" path also accepts the node copy.
            transfer.write_bytes(old_slot)
            manual = apply_checkpoint_patch(mgr, {
                "template_id": "copy:1",
                "prm": {"3": 2}, "flags_8100": {"28": 1},
            })
            self.assertTrue(manual["ok"])
            self.assertEqual(manual["template_source"], "save_assistant")
            self.assertEqual(manual["template_slot"], 6)
            patched_manual = transfer.read_bytes()
            self.assertEqual(patched_manual[:0x0C], template_raw[:0x0C])
            self.assertEqual(patched_manual[0x0C:0x0E], struct.pack("<H", 17))
            decoded_manual = decode_save(patched_manual, self.key, self.addresses)
            self.assertEqual(decoded_manual["slot"], 17)
            self.assertEqual(decoded_manual["prm"]["3"], 2)
            self.assertEqual(decoded_manual["flags_8100"][28], 1)
            self.assertEqual(hashlib.sha256(vault.read_bytes()).hexdigest(), vault_digest)
            for name, payload in sentinels.items():
                self.assertEqual((save_dir / name).read_bytes(), payload)

    def test_save_assistant_node_copy_as_base_template(self):
        menu = self.engine.simulate(self.decisions())
        menu_state = menu["frontier"]["snapshots"][0]["state"]
        origami = self.engine.simulate(self.decisions([
            {"node_id": "1st/day02_01a#0", "option_index": 1},
        ]))
        pre_state = {s["script"]: s for s in origami["frontier"]["snapshots"]}[
            "1st/day02_01b"]["state"]

        def raw_for(slot, script, state):
            prm = {str(i): int(state["prm"].get(i, 0)) for i in self.prm_indices}
            bits = [i for i, value in enumerate(state["flags_8100"]) if value]
            return make_save(slot, self.key, script, "节点副本", prm, bits,
                             addresses=self.addresses)

        menu_raw = raw_for(7, "1st/day02_01a", menu_state)
        pre_raw = raw_for(6, "1st/day02_01b", pre_state)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            save_dir = root / "saves"
            save_dir.mkdir()
            transfer = save_dir / "Game_016.dat"
            transfer.write_bytes(make_save(
                17, self.key, "1st/start01", "旧 #017",
                {str(i): 0 for i in self.prm_indices}, data0e=0x41,
                addresses=self.addresses))
            vault = root / "存档副本" / "节点存档.sqlite3"
            write_assistant_copy(vault, copy_id=1, node="1st/day02_mp1#0",
                                 name="Game_005.dat", content=pre_raw)
            write_assistant_copy(vault, copy_id=2, node="1st/day02_01a#0",
                                 name="Game_006.dat", content=menu_raw)
            vault_digest = hashlib.sha256(vault.read_bytes()).hexdigest()
            mgr = CheckpointManager(
                None, root=root, config_path=root / "checkpoint_config.json",
                checkpoint_dir=root / "checkpoints",
                index_path=root / "checkpoints.json",
                key=self.key, addresses=self.addresses,
                overrides={"transfer_slot": 17,
                           "transfer_slot_path": str(transfer),
                           "restore_cooldown_seconds": 4.0})
            preview = synthesize_checkpoint_patch(mgr, self.engine, {
                "base_template_id": "copy:2",
                "decisions": [{"node_id": "1st/day02_01a#0", "option_index": 1}],
                "dry_run": True,
            })
            self.assertEqual(preview["base"]["kind"], "template")
            self.assertEqual(preview["base"]["id"], "copy:2")
            self.assertEqual(preview["target_node_id"], "1st/day02_mp1#0")
            self.assertEqual(preview["template"]["id"], "copy:1")
            self.assertEqual(preview["template"]["source_slot"], 6)
            self.assertEqual(preview["changes"], [])
            self.assertTrue(preview["unchanged"])
            self.assertEqual(hashlib.sha256(vault.read_bytes()).hexdigest(), vault_digest)
            self.assertEqual(transfer.read_bytes(), make_save(
                17, self.key, "1st/start01", "旧 #017",
                {str(i): 0 for i in self.prm_indices}, data0e=0x41,
                addresses=self.addresses))


if __name__ == "__main__":
    unittest.main()
