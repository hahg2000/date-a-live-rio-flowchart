"""Tests for auto_runner route matching and MVP keyboard-runner loop."""
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app"))

from auto_runner import (AutoRunner, ConfigError, RunnerStop, RouteError,
                         code_off_to_file_off, file_off_to_code_off,
                         load_route, load_runner_config, match_row, parse_key,
                         row_summary)
from checkpoint_manager import checkpoint_state_hash, load_targets


TRIGGER_ROW = {
    "script": "1st/day02_01a", "code_off": 11456,
    "anchor": {"kind": "Mes", "offset": 11516, "text": "要去给谁加油呢？"},
    "nodeId": "1st/day02_01a#0", "prm": {}, "flags_8100": [],
}
SHOW_CHOICES_ROW = {
    "script": "1st/day02_01a", "code_off": 11596,
    "anchor": {"kind": "ShowChoices", "offset": 11656},
    "nodeId": "1st/day02_01a#0", "prm": {}, "flags_8100": [],
}
TOUKA_ROW = {
    "script": "1st/day02_TOUKA0", "code_off": 0,
    "anchor": {"kind": "Mes", "offset": 60, "text": "给十香加油后"},
    "nodeId": "1st/day02_TOUKA0#scene", "prm": {}, "flags_8100": [],
}
MAP_ROW = {
    "script": "1st/day02_mp1", "code_off": 0,
    "anchor": {"kind": "MapPlace", "offset": 100},
    "nodeId": "1st/day02_mp1#0", "prm": {}, "flags_8100": [],
}


class FakeProbe:
    def __init__(self, row):
        self.row = row
        self.state = "active"
        self.position = 0

    def poll(self):
        return self.state, self.row, ""

    def close(self):
        pass


class FakeWindow:
    def __init__(self, probe):
        self.probe = probe
        self.keys = []
        self.foreground = True
        self.escape = False
        self.f12 = False
        self.on_key = None

    def is_game_foreground(self):
        return self.foreground

    def is_key_down(self, vk):
        if vk == 0x1B:
            return self.escape
        if vk == 0x7B:
            return self.f12
        return False

    def key_press(self, vk, hold_ms=60):
        self.keys.append(vk)
        if self.on_key:
            self.on_key(vk)


class FakeManager:
    def __init__(self, targets_path):
        self.target_book = load_targets(targets_path)
        self.handled = set()
        self.active_check = None
        self._op_lock = threading.RLock()
        self.calls = []
        self.entries = []
        self.last_skip_reason = ""

    def ready(self):
        return True

    def _error_message(self):
        return None

    def status(self):
        return {"last_skip_reason": self.last_skip_reason}

    def _capture(self, row, target, source, *, state_hash=None, dedup_key=None,
                 auto=False, mode=None):
        self.calls.append((target["target_id"], dedup_key, state_hash))
        if self.active_check is not None and self.active_check()[0] != "active":
            self.last_skip_reason = "中止"
            return None
        entry = {
            "id": f"cp_{len(self.calls)}", "slot": 17,
            "target_id": target["target_id"], "saved_at": "2026-12-23 13:30:00",
            "file": f"cp_{len(self.calls)}.dat",
        }
        self.entries.append(entry)
        if dedup_key is not None:
            self.handled.add(dedup_key)
        return entry

    def close(self):
        pass


class AutoRunnerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.targets_path = ROOT / "checkpoint_targets.json"
        cls.route_path = ROOT / "routes" / "test_one_choice.json"
        cls.config_path = ROOT / "runner_config.json"

    def config(self):
        config = load_runner_config(self.config_path)
        config.update({
            "advance_key": "K", "confirm_key": "L", "down_key": "DOWN",
            "advance_interval_ms": 50, "key_hold_ms": 10,
            "choice_key_delay_ms": 20, "choose_verify_seconds": 1.0,
            "checkpoint_stability_ms": 0,
            "max_steps": 20, "stuck_seconds": 15, "idle_seconds": 5,
        })
        return config

    def test_key_parsing_and_route_validation(self):
        self.assertEqual(parse_key("I"), 0x49)
        self.assertEqual(parse_key("k"), 0x4B)
        self.assertEqual(parse_key("LEFT"), 0x25)
        self.assertEqual(parse_key("down"), 0x28)
        self.assertEqual(parse_key("0x4b"), 0x4B)
        self.assertIsNone(parse_key(""))
        route = load_route(self.route_path)
        self.assertEqual(route["name"], "test_one_choice")
        self.assertEqual([s["action"] for s in route["steps"]],
                         ["checkpoint", "choose", "stop"])
        with self.assertRaises(RouteError):
            load_route(ROOT / "routes" / "missing-route.json")

    def test_target_trigger_match_is_exact_not_whole_scene(self):
        book = load_targets(self.targets_path)
        match = {"target_id": "1st/day02_01a#0"}
        early = {**TRIGGER_ROW, "code_off": 100,
                 "anchor": {"kind": "Mes", "offset": 160}}
        self.assertFalse(match_row(match, early, book))
        self.assertTrue(match_row(match, TRIGGER_ROW, book))
        # Game_005.dat is saved while the choice menu is already open.
        self.assertTrue(match_row(match, SHOW_CHOICES_ROW, book))
        self.assertTrue(match_row(
            {"script": "1st/day02_01a",
             "anchor": {"kind": "Mes", "offset": 11516}},
            TRIGGER_ROW, book))
        self.assertTrue(match_row({"target_id": "1st/day02_mp1#0"}, MAP_ROW, book))
        # Canonical file_off and legacy body code_off are converted consistently.
        self.assertEqual(code_off_to_file_off(11456), 11516)
        self.assertEqual(file_off_to_code_off(11516), 11456)
        self.assertTrue(match_row(
            {"script": "1st/day02_01a", "file_off": 11516}, TRIGGER_ROW, book))
        self.assertTrue(match_row(
            {"script": "1st/day02_01a", "code_off": 11456}, TRIGGER_ROW, book))
        self.assertFalse(match_row(
            {"script": "1st/day02_01a", "file_off": 11456}, TRIGGER_ROW, book))
        self.assertIn("file_off=11516", row_summary(TRIGGER_ROW))
        self.assertNotIn("code_off=", row_summary(TRIGGER_ROW))

    def test_mvp_route_advances_checkpoints_chooses_and_stops(self):
        probe = FakeProbe(SHOW_CHOICES_ROW)
        window = FakeWindow(probe)

        def on_key(vk):
            if vk == 0x4C:  # confirm_key -> expected_script
                probe.row = TOUKA_ROW
            elif vk == 0x4B:  # advance_key after choose -> map
                probe.row = MAP_ROW

        window.on_key = on_key
        manager = FakeManager(self.targets_path)
        logs = []
        runner = AutoRunner(load_route(self.route_path), self.config(), manager,
                            probe, window, sleep=time.sleep, clock=time.monotonic,
                            beep=lambda: None, input_func=lambda: "", out=logs.append)
        self.assertEqual(runner.run(), 0)
        self.assertEqual(window.keys, [0x4C, 0x4B])
        self.assertEqual(len(manager.calls), 1)
        target_id, dedup_key, state_hash = manager.calls[0]
        self.assertEqual(target_id, "1st/day02_01a#0")
        self.assertEqual(dedup_key, (target_id, checkpoint_state_hash({}, [])))
        self.assertEqual(state_hash, checkpoint_state_hash({}, []))
        self.assertTrue(any("[检查点] 已归档" in line for line in logs))
        self.assertTrue(any("[选择] index=0" in line for line in logs))
        self.assertTrue(any("校验通过" in line for line in logs))
        self.assertTrue(any("[停止]" in line for line in logs))
        self.assertEqual(runner.steps_used, 3)

    def test_mvp_route_from_pre_choice_trigger_advances_then_chooses(self):
        probe = FakeProbe({**TRIGGER_ROW, "code_off": 100,
                           "anchor": {"kind": "Mes", "offset": 160}})
        window = FakeWindow(probe)

        def on_key(vk):
            if vk == 0x4B:
                if probe.row.get("script") != "1st/day02_01a":
                    probe.row = MAP_ROW
                elif probe.row.get("anchor", {}).get("offset") == TRIGGER_ROW["anchor"]["offset"]:
                    probe.row = SHOW_CHOICES_ROW
                else:
                    probe.row = TRIGGER_ROW
            elif vk == 0x4C:
                probe.row = TOUKA_ROW

        window.on_key = on_key
        manager = FakeManager(self.targets_path)
        runner = AutoRunner(load_route(self.route_path), self.config(), manager,
                            probe, window, sleep=time.sleep, clock=time.monotonic,
                            beep=lambda: None, input_func=lambda: "", out=lambda *a, **k: None)
        self.assertEqual(runner.run(), 0)
        self.assertEqual(window.keys, [0x4B, 0x4B, 0x4C, 0x4B])
        self.assertEqual(len(manager.calls), 1)
        self.assertEqual(runner.steps_used, 5)

    def test_checkpoint_dedup_skips_existing_archive(self):
        probe = FakeProbe(TRIGGER_ROW)
        window = FakeWindow(probe)

        def on_key(vk):
            if vk == 0x4C:
                probe.row = TOUKA_ROW
            elif vk == 0x4B:
                if (probe.row.get("script") == "1st/day02_01a"
                        and probe.row.get("anchor", {}).get("offset") == TRIGGER_ROW["anchor"]["offset"]):
                    probe.row = SHOW_CHOICES_ROW
                elif probe.row.get("script") == "1st/day02_01a":
                    probe.row = TRIGGER_ROW
                else:
                    probe.row = MAP_ROW

        window.on_key = on_key
        manager = FakeManager(self.targets_path)
        key = ("1st/day02_01a#0", checkpoint_state_hash({}, []))
        manager.handled.add(key)
        logs = []
        runner = AutoRunner(load_route(self.route_path), self.config(), manager,
                            probe, window, sleep=time.sleep, clock=time.monotonic,
                            beep=lambda: None, input_func=lambda: "", out=logs.append)
        self.assertEqual(runner.run(), 0)
        self.assertEqual(manager.calls, [])
        self.assertEqual(window.keys, [0x4B, 0x4C, 0x4B])
        self.assertTrue(any("已存在，跳过保存" in line for line in logs))

    def test_choose_expected_script_mismatch_alarms_and_stops(self):
        probe = FakeProbe(SHOW_CHOICES_ROW)
        window = FakeWindow(probe)
        wrong_row = {**TOUKA_ROW, "script": "1st/day02_RINNE0",
                     "nodeId": "1st/day02_RINNE0#scene"}

        def on_key(vk):
            if vk == 0x4C:
                probe.row = wrong_row

        window.on_key = on_key
        manager = FakeManager(self.targets_path)
        key = ("1st/day02_01a#0", checkpoint_state_hash({}, []))
        manager.handled.add(key)
        logs = []
        beeps = []
        runner = AutoRunner(load_route(self.route_path), self.config(), manager,
                            probe, window, sleep=time.sleep, clock=time.monotonic,
                            beep=lambda: beeps.append(1), input_func=lambda: "",
                            out=logs.append)
        with self.assertRaises(RunnerStop) as ctx:
            runner.run()
        self.assertEqual(ctx.exception.code, 1)
        self.assertEqual(window.keys, [0x4C])
        self.assertEqual(beeps, [1])
        self.assertTrue(any("script=1st/day02_TOUKA0" in line
                            and "script=1st/day02_RINNE0" in line for line in logs))

    def test_choose_expected_prm_mismatch_alarms_and_stops(self):
        probe = FakeProbe({**SHOW_CHOICES_ROW, "prm": {"16": 0}})
        window = FakeWindow(probe)

        def on_key(vk):
            if vk == 0x4C:
                probe.row = {**SHOW_CHOICES_ROW, "prm": {"16": 3}}

        window.on_key = on_key
        route = {
            "name": "prm_check",
            "steps": [{
                "action": "choose", "index": 0,
                "match": {"target_id": "1st/day02_01a#0"},
                "expected_prm": {"16": 2},
            }],
        }
        config = self.config()
        config["default_checkpoints"] = False
        manager = FakeManager(self.targets_path)
        logs = []
        beeps = []
        runner = AutoRunner(route, config, manager, probe, window,
                            sleep=time.sleep, clock=time.monotonic,
                            beep=lambda: beeps.append(1), input_func=lambda: "",
                            out=logs.append)
        with self.assertRaises(RunnerStop) as ctx:
            runner.run()
        self.assertEqual(ctx.exception.code, 1)
        self.assertEqual(window.keys, [0x4C])
        self.assertEqual(beeps, [1])
        self.assertTrue(any("Prm[16]=2" in line and "Prm[16]=3" in line for line in logs))

    def test_dry_run_does_not_send_keys_or_capture(self):
        probe = FakeProbe(TRIGGER_ROW)
        window = FakeWindow(probe)
        manager = FakeManager(self.targets_path)
        logs = []
        runner = AutoRunner(load_route(self.route_path), self.config(), manager,
                            probe, window, dry_run=True, beep=lambda: None,
                            out=logs.append)
        self.assertEqual(runner.run(), 0)
        self.assertEqual(window.keys, [])
        self.assertEqual(manager.calls, [])
        self.assertTrue(any("[dry-run]" in line for line in logs))

    def test_config_validation_requires_keys_for_run(self):
        config = self.config()
        config["advance_key"] = ""
        probe = FakeProbe(TRIGGER_ROW)
        window = FakeWindow(probe)
        manager = FakeManager(self.targets_path)
        runner = AutoRunner(load_route(self.route_path), config, manager,
                            probe, window, beep=lambda: None, out=lambda *a, **k: None)
        with self.assertRaises(ConfigError):
            runner.run()

    def test_cancel_key_cannot_be_esc(self):
        raw = json.loads(self.config_path.read_text(encoding="utf-8"))
        raw["cancel_key"] = "ESC"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "runner_config.json"
            path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(ConfigError) as ctx:
                load_runner_config(path)
            self.assertIn("Esc", str(ctx.exception))

    def test_map_choose_is_rejected(self):
        route = {
            "name": "bad_map_choose",
            "steps": [{
                "action": "choose", "index": 0,
                "match": {"target_id": "1st/day02_mp1#0"},
            }],
        }
        probe = FakeProbe(MAP_ROW)
        window = FakeWindow(probe)
        manager = FakeManager(self.targets_path)
        runner = AutoRunner(route, self.config(), manager, probe, window,
                            sleep=time.sleep, clock=time.monotonic,
                            beep=lambda: None, out=lambda *a, **k: None)
        with self.assertRaises(RouteError):
            runner.run()
        with self.assertRaises(RouteError):
            AutoRunner(route, self.config(), manager, probe, window,
                       dry_run=True, beep=lambda: None, out=lambda *a, **k: None).run()
        self.assertEqual(window.keys, [])
        self.assertEqual(manager.calls, [])

    def test_map_checkpoint_uses_fallback_line_then_pauses_on_map(self):
        fallback_row = {
            "script": "1st/day02_01b", "code_off": 4460,
            "anchor": {"kind": "Mes", "offset": 4520, "text": "那么……今天要和谁约会呢？"},
            "nodeId": "1st/day02_01b#scene", "prm": {}, "flags_8100": [],
        }
        route = {
            "name": "map_pause",
            "steps": [
                {"action": "checkpoint", "match": {"target_id": "1st/day02_mp1#0"}},
                {"action": "pause", "match": {"script": "1st/day02_mp1"},
                 "message": "请手动点选地点", "then": "stop"},
            ],
        }
        probe = FakeProbe(fallback_row)
        window = FakeWindow(probe)
        window.on_key = lambda vk: setattr(probe, "row", MAP_ROW)
        manager = FakeManager(self.targets_path)
        logs = []
        config = self.config()
        config["default_checkpoints"] = False
        runner = AutoRunner(route, config, manager, probe, window,
                            sleep=time.sleep, clock=time.monotonic,
                            beep=lambda: None, input_func=lambda: "", out=logs.append)
        self.assertEqual(runner.run(), 0)
        self.assertEqual(window.keys, [0x4B])
        self.assertEqual(len(manager.calls), 1)
        self.assertEqual(manager.calls[0][0], "1st/day02_mp1#0")
        self.assertTrue(any("[暂停]" in line and "请手动点选地点" in line for line in logs))
        self.assertTrue(any("[停止]" in line for line in logs))

    def test_same_script_choose_waits_for_screen_change(self):
        route = {
            "name": "same_script",
            "steps": [
                {"action": "choose", "index": 0,
                 "match": {"target_id": "1st/day02_01a#0"},
                 "expected_script": "1st/day02_01a"},
                {"action": "stop",
                 "match": {"script": "1st/day02_01a", "anchor_kind": "Mes"}},
            ],
        }
        probe = FakeProbe(SHOW_CHOICES_ROW)
        window = FakeWindow(probe)
        window.on_key = lambda vk: setattr(probe, "row", TRIGGER_ROW)
        manager = FakeManager(self.targets_path)
        logs = []
        config = self.config()
        config["default_checkpoints"] = False
        runner = AutoRunner(route, config, manager, probe, window,
                            sleep=time.sleep, clock=time.monotonic,
                            beep=lambda: None, out=logs.append)
        self.assertEqual(runner.run(), 0)
        self.assertEqual(window.keys, [0x4C])
        self.assertTrue(any("仍在预期剧本" in line and "画面已切换" in line for line in logs))

    def test_new_one_playthrough_routes_are_loaded_safely(self):
        expected = {
            "d02_origami.json": ("1st/day02_01a#0", 1, "1st/day02_ORIGAMI0", "1st/day02_mp1"),
            "d02_rinne_prep.json": ("1st/day02_01a#0", 2, "1st/day02_RINNE0", "1st/day02_mp1"),
        }
        for filename, (target_id, index, script, map_script) in expected.items():
            route = load_route(ROOT / "routes" / filename)
            actions = [step["action"] for step in route["steps"]]
            self.assertEqual(actions, ["checkpoint", "choose", "checkpoint", "pause"])
            choose = route["steps"][1]
            self.assertEqual(choose["match"]["target_id"], target_id)
            self.assertEqual(choose["index"], index)
            self.assertEqual(choose["expected_script"], script)
            # Map nodes are never selected by index; instead checkpoint + pause.
            self.assertEqual(route["steps"][2]["match"]["target_id"], map_script + "#0")
            self.assertEqual(route["steps"][3]["match"]["script"], map_script)
            self.assertEqual(route["steps"][3].get("then"), "stop")
        route = load_route(ROOT / "routes" / "d03_common.json")
        self.assertIn("1st/day03_01b#0", [s["match"].get("target_id") for s in route["steps"]])
        self.assertIn("1st/day03_YOSHINO0#0", [s["match"].get("target_id") for s in route["steps"]])
        self.assertIn("1st/day03_01c2#0", [s["match"].get("target_id") for s in route["steps"]])
        for step in route["steps"]:
            if step["action"] == "choose":
                self.assertNotIn("_mp", str(step["match"].get("target_id", "")))
                self.assertNotIn("_mp", str(step["match"].get("script", "")))
        self.assertIn({"script": "1st/day03_mp1"},
                      [s["match"] for s in route["steps"] if s["action"] == "pause"])
        self.assertIn({"script": "1st/day03_mp2"},
                      [s["match"] for s in route["steps"] if s["action"] == "pause"])


if __name__ == "__main__":
    unittest.main()
