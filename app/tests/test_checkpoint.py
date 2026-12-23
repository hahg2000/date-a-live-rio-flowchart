"""Plan B auto-checkpoint tests: synthetic HADP saves and a fake mouse/window."""
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import struct
import sys
import tempfile
import threading
import time
import unittest
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app"))

from checkpoint_manager import (CheckpointError, CheckpointManager, SAVE_KEY_SEQUENCE,
                                TRANSFER_SLOT, checkpoint_state_hash, decode_save,
                                load_addresses, load_config, run_save_macro, save_header,
                                transfer_path)
from build_checkpoint_targets import build_targets
from live_server import LiveHandler

SAVE_SIZE = 0x2038
KEY_VKS = [0x49, 0x4C, 0x4C, 0x25, 0x4C, 0x4B]


def make_save(slot, key, script, preview, prm, bits=(), year=2026, month=12, day=23,
              hour=10, minute=30, second=0, data0e=0x41, addresses=None):
    plain = bytearray(SAVE_SIZE)
    plain[0xC0:0xC0 + len(preview.encode())] = preview.encode()
    plain[0x11B0:0x1210] = bytes(96)
    for bit in bits:
        plain[0x11B0 + bit // 8] |= 1 << (bit % 8)
    for index, value in prm.items():
        struct.pack_into("<i", plain, addresses[int(index)], int(value))
    name = script.encode()
    plain[0x1DF0:0x1DF0 + len(name)] = name
    header = bytearray(0x18)
    struct.pack_into("<4sIIH", header, 0, b"HADP", SAVE_SIZE, 2, slot)
    header[0x0E] = data0e
    struct.pack_into("<HBBBBB", header, 0x10, ((month & 0xF) << 12) | (year & 0xFFF),
                     day, 0, hour, minute, second)
    delta = 0xBA - (slot + data0e)
    body = bytes(b ^ key[(i - delta) % len(key)] for i, b in enumerate(plain[0x18:]))
    return bytes(header) + body


class FakeWindow:
    """Fake game window recording the fixed keyboard macro."""

    def __init__(self, on_key=None, foreground=True):
        self.foreground_flag = foreground
        self.keys = []
        self.key_holds = []
        self.focused = []
        self.escape = False
        self.on_key = on_key

    def is_game_foreground(self):
        return self.foreground_flag

    def game_window(self):
        return 101

    def foreground(self):
        return 202

    def focus(self, hwnd, sleep=None):
        self.focused.append(hwnd)
        self.foreground_flag = hwnd == 101
        return True

    def key_press(self, vk, hold_ms=60):
        self.keys.append(vk)
        self.key_holds.append(hold_ms)
        if self.on_key:
            self.on_key(vk)

    def escape_down(self):
        return self.escape


class StubMonitor:
    def __init__(self, row):
        self.row = row

    def snapshot(self):
        return ("active", self.row) if self.row else ("idle", None)

    def poll(self):
        return dict(state="active", **self.row) if self.row else dict(state="idle")


def wait_for(predicate, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.03)
    return predicate()


def load_addresses_for_tests():
    mapping = json.loads((ROOT / "app/prm_map.json").read_text(encoding="utf-8-sig"))
    return load_addresses({p["index"] for p in mapping["parameters"]})


class CheckpointTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.addresses = load_addresses_for_tests()
        cls.key = bytes((i * 37 + 11) & 0xFF for i in range(0x2000))
        cls.targets_path = ROOT / "checkpoint_targets.json"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.save_dir = self.root / "saves"
        self.save_dir.mkdir()
        self.checkpoint_dir = self.root / "checkpoints"
        self.index_path = self.root / "checkpoints.json"
        self.config_path = self.root / "checkpoint_config.json"
        self.transfer = self.save_dir / "Game_016.dat"
        self.managers = []

    def tearDown(self):
        for manager in self.managers:
            manager.close()
        self.tmp.cleanup()

    def prm(self, values=None):
        mapping = json.loads((ROOT / "app/prm_map.json").read_text(encoding="utf-8-sig"))
        prm = {str(p["index"]): 0 for p in mapping["parameters"]}
        prm.update({str(k): v for k, v in (values or {}).items()})
        return prm

    def target(self, target_id):
        data = json.loads(self.targets_path.read_text(encoding="utf-8"))
        return next(t for t in data["targets"] if t["target_id"] == target_id)

    def manager(self, window, **overrides):
        config = {
            "transfer_slot": 17, "transfer_slot_path": str(self.transfer),
            "key_interval_ms": 50, "key_hold_ms": 20, "auto_enabled": True,
            "wait_seconds": 0.4, "restore_cooldown_seconds": 4.0, "calibrated_at": "test",
        }
        config.update(overrides)
        manager = CheckpointManager(
            None, root=self.root, config_path=self.config_path, targets_path=self.targets_path,
            checkpoint_dir=self.checkpoint_dir, index_path=self.index_path,
            key=self.key, addresses=self.addresses, window=window, sleep=time.sleep,
            clock=time.monotonic, overrides=config,
        )
        self.managers.append(manager)
        return manager

    def row_for(self, target_id, prm, bits=(), node_id=None):
        target = self.target(target_id)
        flags = [0] * 756
        for bit in bits:
            flags[bit] = 1
        return {
            "script": target["script"], "code_off": target["trigger_off"],
            "anchor": {"kind": target["trigger_kind"], "offset": target["anchor_offset"]},
            "nodeId": node_id if node_id is not None else target_id,
            "prm": prm, "flags_8100": flags,
        }

    def key_writes(self, window, data_factory):
        """Write the transfer save when the final macro key K is pressed."""
        def on_key(vk):
            if vk == 0x4B:
                self.transfer.write_bytes(data_factory())
        window.on_key = on_key
        return window

    def test_generated_targets(self):
        data = build_targets()
        self.assertEqual(data["counts"], {"choice": 140, "map": 15, "total": 155})
        targets = data["targets"]
        self.assertEqual({t["work"] for t in targets}, {"1st", "2nd", "3rd"})
        ids = [t["target_id"] for t in targets]
        self.assertEqual(len(ids), len(set(ids)))
        choices = [t for t in targets if t["type"] == "choice"]
        maps = [t for t in targets if t["type"] == "map"]
        self.assertEqual(len(choices), 140)
        self.assertEqual(len(maps), 15)
        self.assertTrue(all(t["trigger_kind"] in ("Mes", "ShowChoices") for t in choices))
        self.assertTrue(all(t["trigger_off"] + 0x3C == t["anchor_offset"] for t in choices))
        self.assertTrue(all(t.get("options") and t.get("label") and t.get("script") for t in targets))
        for t in maps:
            self.assertEqual(t["trigger_kind"], "MapPlace")
            self.assertTrue(t["map_place_offs"])
            self.assertTrue(t["fallback_triggers"])
            self.assertEqual(t["fallback_trigger"], t["fallback_triggers"][0])
        fallback_keys = {}
        for t in maps:
            for item in t["fallback_triggers"]:
                key = (item["script"], item["anchor_offset"])
                self.assertNotIn(key, fallback_keys)
                fallback_keys[key] = t["target_id"]
        no_mes = [t["target_id"] for t in choices if t["trigger_kind"] == "ShowChoices"]
        self.assertEqual(set(no_mes), {"1st/start01#0", "2nd/001_00_00#0",
                                       "2nd/004_10_00#0", "2nd/606_20_00#0"})

    def test_transfer_path_only_allows_game_016(self):
        config = {"transfer_slot": 17, "transfer_slot_path": str(self.save_dir / "Game_016.dat")}
        self.assertEqual(transfer_path(config), self.save_dir / "Game_016.dat")
        for bad in ("Game_015.dat", "Game_000.dat", "System.dat"):
            with self.assertRaises(CheckpointError):
                transfer_path({"transfer_slot": 17, "transfer_slot_path": str(self.save_dir / bad)})
        with self.assertRaises(CheckpointError):
            transfer_path({"transfer_slot": 16, "transfer_slot_path": str(self.save_dir / "Game_016.dat")})

    def test_save_roundtrip_and_state_hash(self):
        target = self.target("1st/day02_ORIGAMI1#0")
        prm = self.prm({2: 3, 3: 1, 10: 2})
        data = make_save(17, self.key, target["script"], "≪选项≫\n一起收拾东西如何？\n一起偷懒回去如何？",
                         prm, bits=(8,), addresses=self.addresses)
        decoded = decode_save(data, self.key, self.addresses)
        self.assertEqual(decoded["slot"], 17)
        self.assertEqual(decoded["script"], target["script"])
        self.assertEqual(decoded["saved_at"], "2026-12-23 10:30:00")
        self.assertEqual(decoded["prm"]["2"], 3)
        self.assertEqual(decoded["prm"]["3"], 1)
        self.assertEqual(decoded["flags_8100"][8], 1)
        self.assertEqual(len(decoded["flags_8100"]), 756)
        self.assertNotEqual(checkpoint_state_hash(prm, decoded["flags_8100"]),
                            checkpoint_state_hash({**prm, "2": 4}, decoded["flags_8100"]))
        self.assertEqual(save_header(data), {"slot": 17, "saved_at": "2026-12-23 10:30:00"})

    def test_auto_macro_dedup_naming_index_and_restart(self):
        target = self.target("1st/day02_ORIGAMI1#0")
        prm = self.prm({2: 3, 3: 1, 10: 2})
        self.transfer.write_bytes(make_save(17, self.key, "1st/start01", "旧中转槽",
                                            self.prm(), addresses=self.addresses))
        archived = make_save(17, self.key, target["script"],
                             "≪选项≫\n一起收拾东西如何？\n一起偷懒回去如何？",
                             prm, bits=(8,), addresses=self.addresses)
        window = self.key_writes(FakeWindow(), lambda: archived)
        manager = self.manager(window)
        row = self.row_for(target["target_id"], prm, bits=(8,))
        manager.observe(row, "active")
        self.assertTrue(wait_for(lambda: manager.status()["count"] == 1))
        status = manager.status()
        entry = status["checkpoints"][0]
        self.assertEqual(window.keys, KEY_VKS)
        self.assertEqual(window.key_holds, [20] * 6)
        self.assertEqual(entry["target_id"], target["target_id"])
        self.assertEqual(entry["script"], target["script"])
        self.assertEqual(entry["code_off"], target["trigger_off"])
        self.assertEqual(entry["slot"], 17)
        self.assertEqual(entry["saved_at"], "2026-12-23 10:30:00")
        self.assertIn("一起收拾东西如何", entry["preview"])
        self.assertEqual(entry["prm"]["2"], 3)
        self.assertEqual(entry["flags_8100"][8], 1)
        self.assertEqual(entry["source"], "auto")
        self.assertRegex(entry["file"], r"^1st_day02_ORIGAMI1_0_\d{8}-\d{6}_[0-9a-f]{8}\.dat$")
        self.assertEqual((self.checkpoint_dir / entry["file"]).read_bytes(), archived)
        index = json.loads(self.index_path.read_text(encoding="utf-8"))
        self.assertEqual(len(index), 1)
        self.assertEqual(index[0]["id"], entry["id"])
        self.assertEqual(status["last_status"], "saved")

        # Same target + same state is deduplicated (no new keys).
        manager.observe(row, "active")
        time.sleep(0.25)
        self.assertEqual(len(window.keys), 6)
        self.assertEqual(manager.status()["count"], 1)
        manager.close()

        # A fresh server process must not re-archive the same state either.
        window2 = FakeWindow()
        manager2 = self.manager(window2)
        manager2.observe(row, "active")
        time.sleep(0.3)
        self.assertEqual(window2.keys, [])
        self.assertEqual(manager2.status()["count"], 1)

        # Different score state at the same option is archived separately.
        prm2 = {**prm, "2": 5}
        archived2 = make_save(17, self.key, target["script"], "≪选项≫\n同样选项不同分数",
                              prm2, bits=(8,), year=2026, month=12, day=23, hour=10,
                              minute=31, addresses=self.addresses)
        self.key_writes(window2, lambda: archived2)
        manager2.observe(self.row_for(target["target_id"], prm2, bits=(8,)), "active")
        self.assertTrue(wait_for(lambda: manager2.status()["count"] == 2))
        self.assertEqual(len(window2.keys), 6)

    def test_failed_macro_skip_not_repeated_and_wrong_slot_rejected(self):
        target = self.target("1st/day02_ORIGAMI1#0")
        prm = self.prm({2: 1})
        self.transfer.write_bytes(make_save(17, self.key, "1st/start01", "旧中转槽",
                                            self.prm(), addresses=self.addresses))
        window = FakeWindow()  # keys do not update Game_016.dat
        manager = self.manager(window, wait_seconds=0.35)
        row = self.row_for(target["target_id"], prm)
        manager.observe(row, "active")
        self.assertTrue(wait_for(lambda: manager.status()["last_status"] == "skipped"))
        self.assertIn("未更新", manager.status()["last_skip_reason"])
        self.assertEqual(len(window.keys), 6)
        manager.observe(row, "active")
        time.sleep(0.25)
        self.assertEqual(len(window.keys), 6)
        self.assertEqual(manager.status()["count"], 0)

        # Wrong header slot (e.g. another slot) must never be archived.
        prm2 = self.prm({2: 2})
        wrong = make_save(15, self.key, target["script"], "错槽", prm2,
                          addresses=self.addresses)
        window2 = self.key_writes(FakeWindow(), lambda: wrong)
        manager2 = self.manager(window2, wait_seconds=0.5)
        manager2.observe(self.row_for(target["target_id"], prm2), "active")
        self.assertTrue(wait_for(lambda: "槽号" in manager2.status()["last_skip_reason"], timeout=4))
        self.assertEqual(manager2.status()["count"], 0)
        self.assertIn("期望的中转槽 #17", manager2.status()["last_skip_reason"])

    def test_config_defaults_and_fixed_key_macro(self):
        raw = {
            "version": 2, "transfer_slot": 17, "transfer_slot_path": str(self.transfer),
            "save_steps": [{"key": "save", "rx": 0.2, "ry": 0.2}],
        }
        self.config_path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        config = load_config(self.config_path)
        self.assertEqual(config["version"], 3)
        self.assertEqual(config["key_interval_ms"], 1000)
        self.assertEqual(config["key_hold_ms"], 60)
        self.assertNotIn("save_steps", config)
        self.assertEqual([label for label, _vk in SAVE_KEY_SEQUENCE],
                         ["I", "L", "L", "左方向键", "L", "K"])
        window = FakeWindow()
        seen = []
        slept = []

        def on_step(kind, step):
            seen.append((kind, step))

        result = run_save_macro(window, config, sleep=lambda seconds: slept.append(seconds),
                                on_step=on_step)
        self.assertEqual(window.keys, KEY_VKS)
        self.assertEqual(window.key_holds, [60] * 6)
        self.assertEqual(result, {"keys": 6, "clicks": 0})
        self.assertEqual(len(seen), 6)
        self.assertEqual([payload["key"] for kind, payload in seen if kind == "key"],
                         ["I", "L", "L", "左方向键", "L", "K"])
        self.assertAlmostEqual(sum(slept), 5.0, places=3)

    def test_escape_and_focus_loss_abort_macro_immediately(self):
        target = self.target("1st/day02_ORIGAMI1#0")
        prm = self.prm({2: 1})
        self.transfer.write_bytes(make_save(17, self.key, "1st/start01", "旧中转槽",
                                            self.prm(), addresses=self.addresses))
        window = FakeWindow()
        window.escape = True
        manager = self.manager(window, wait_seconds=0.4)
        row = self.row_for(target["target_id"], prm)
        manager.observe(row, "active")
        self.assertTrue(wait_for(lambda: manager.status()["last_status"] == "aborted"))
        self.assertIn("Esc", manager.status()["last_skip_reason"])
        self.assertEqual(window.keys, [])
        # Aborted state is not retried in a loop.
        manager.observe(row, "active")
        time.sleep(0.2)
        self.assertEqual(len(window.keys), 0)

        prm2 = self.prm({2: 2})
        window2 = FakeWindow()

        def lose_focus(vk):
            if vk == 0x49:
                window2.foreground_flag = False
        window2.on_key = lose_focus
        manager2 = self.manager(window2, wait_seconds=0.4)
        manager2.observe(self.row_for(target["target_id"], prm2), "active")
        self.assertTrue(wait_for(lambda: manager2.status()["last_status"] == "aborted"))
        self.assertIn("前台", manager2.status()["last_skip_reason"])
        self.assertEqual(window2.keys, [0x49])
        self.assertEqual(manager2.status()["count"], 0)

    def test_calibration_lock_blocks_auto_then_resumes(self):
        target = self.target("1st/day02_ORIGAMI1#0")
        prm = self.prm({2: 4})
        self.transfer.write_bytes(make_save(17, self.key, "1st/start01", "旧中转槽",
                                            self.prm(), addresses=self.addresses))
        archived = make_save(17, self.key, target["script"], "≪选项≫\n校准后", prm,
                             addresses=self.addresses)
        window = self.key_writes(FakeWindow(), lambda: archived)
        manager = self.manager(window)
        marker = self.root / ".checkpoint_calibrating"
        marker.write_text("test", encoding="utf-8")
        row = self.row_for(target["target_id"], prm)
        manager.observe(row, "active")
        time.sleep(0.25)
        self.assertEqual(window.keys, [])
        self.assertEqual(manager.status()["count"], 0)
        self.assertTrue(manager.calibrating())
        marker.unlink()
        manager.observe(row, "active")
        self.assertTrue(wait_for(lambda: manager.status()["count"] == 1))

    def test_map_primary_failure_falls_back_to_mes_trigger(self):
        target = self.target("1st/day02_mp1#0")
        fallback = target["fallback_trigger"]
        prm = self.prm({10: 2})
        self.transfer.write_bytes(make_save(17, self.key, "1st/start01", "旧中转槽",
                                            self.prm(), addresses=self.addresses))
        window = FakeWindow()
        manager = self.manager(window, wait_seconds=0.35)
        map_row = self.row_for(target["target_id"], prm)
        manager.observe(map_row, "active")
        self.assertTrue(wait_for(lambda: target["target_id"] in manager.status()["map_fallback_targets"]))
        self.assertIn("回退", manager.status()["last_skip_reason"])
        self.assertEqual(manager.status()["last_status"], "map_fallback")
        self.assertEqual(len(window.keys), 6)
        # Map screen trigger is now ignored; the last Mes before map triggers instead.
        manager.observe(map_row, "active")
        time.sleep(0.2)
        self.assertEqual(len(window.keys), 6)
        archived = make_save(17, self.key, target["script"], "≪地图移动≫", prm,
                             addresses=self.addresses)
        self.key_writes(window, lambda: archived)
        fallback_row = {
            "script": fallback["script"], "code_off": fallback["trigger_off"],
            "anchor": {"kind": "Mes", "offset": fallback["anchor_offset"]},
            "nodeId": "1st/day02_01b#scene", "prm": prm, "flags_8100": [0] * 756,
        }
        manager.observe(fallback_row, "active")
        self.assertTrue(wait_for(lambda: manager.status()["count"] == 1))
        self.assertEqual(manager.status()["checkpoints"][0]["target_id"], target["target_id"])
        self.assertEqual(len(window.keys), 12)

    def test_manual_capture_focuses_game_and_restores_browser(self):
        target = self.target("2nd/003_01_00#0")
        prm = self.prm({258: 4, 259: 2})
        self.transfer.write_bytes(make_save(17, self.key, "2nd/001_00_00", "旧中转槽",
                                            self.prm(), addresses=self.addresses))
        window = FakeWindow(foreground=False)
        archived = make_save(17, self.key, target["script"], "≪选项≫\n序章", prm,
                             year=2026, month=12, day=23, hour=11, minute=0,
                             addresses=self.addresses)

        def on_key(vk):
            if vk == 0x4B:
                window.foreground_before_confirm = window.foreground_flag
                self.transfer.write_bytes(archived)
        window.on_key = on_key
        manager = self.manager(window)
        row = self.row_for(target["target_id"], prm, node_id="2nd/003_01_00#0")
        # Auto must not fire while the game is not foreground.
        manager.observe(row, "active")
        time.sleep(0.2)
        self.assertEqual(window.keys, [])
        entry = manager.manual_capture(row)
        self.assertEqual(entry["source"], "manual")
        self.assertEqual(window.foreground_before_confirm, True)
        self.assertEqual(window.focused, [101, 202])
        self.assertEqual(window.foreground_flag, False)
        self.assertEqual(window.keys, KEY_VKS)

    def test_restore_isolated_to_slot_17_backs_up_and_deletes(self):
        target = self.target("1st/day02_ORIGAMI1#0")
        prm = self.prm({2: 3, 3: 1, 10: 2, 522: 7})
        self.transfer.write_bytes(make_save(17, self.key, "1st/start01", "旧中转槽",
                                            self.prm(), addresses=self.addresses))
        # Sentinel regular slots and System.dat must stay byte-identical.
        sentinels = {}
        for name in ("Game_000.dat", "Game_015.dat", "System.dat"):
            payload = (name + "-DO-NOT-TOUCH").encode() + bytes(64)
            (self.save_dir / name).write_bytes(payload)
            sentinels[name] = payload
        archived = make_save(17, self.key, target["script"], "≪选项≫\n归档内容", prm,
                             bits=(8,), year=2026, month=12, day=23, hour=9, minute=0,
                             addresses=self.addresses)
        window = self.key_writes(FakeWindow(), lambda: archived)
        manager = self.manager(window)
        manager.observe(self.row_for(target["target_id"], prm, bits=(8,)), "active")
        self.assertTrue(wait_for(lambda: manager.status()["count"] == 1))
        entry = manager.status()["checkpoints"][0]
        # Simulate another save written to the transfer slot after the archive.
        current = make_save(17, self.key, "1st/start01", "当前中转槽", self.prm(),
                            addresses=self.addresses)
        self.transfer.write_bytes(current)

        # Wrong-slot archive must be refused and transfer slot untouched.
        bad = make_save(15, self.key, target["script"], "错槽", prm, addresses=self.addresses)
        (self.checkpoint_dir / "bad_slot.dat").write_bytes(bad)
        manager.entries.append({"id": "bad_slot", "file": "bad_slot.dat", "target_id": target["target_id"],
                                "state_hash": "bad"})
        with self.assertRaises(CheckpointError) as ctx:
            manager.restore("bad_slot")
        self.assertIn("不是 #17", ctx.exception.message)
        self.assertEqual(self.transfer.read_bytes(), current)

        result = manager.restore(entry["id"])
        self.assertTrue(result["backed_up"])
        self.assertEqual(result["slot"], 17)
        self.assertEqual(result["message"], "已写入中转槽 #017，切回游戏 Load 读取 #017 即可（原 #017 已备份）")
        self.assertEqual(self.transfer.read_bytes(), archived)
        self.assertEqual((self.checkpoint_dir / "_last_before_restore.dat").read_bytes(), current)
        for name, payload in sentinels.items():
            self.assertEqual((self.save_dir / name).read_bytes(), payload)
        self.assertGreaterEqual(manager.status()["restore_cooldown_remaining"], 3.0)
        self.assertEqual(manager.status()["last_status"], "restored")

        # Cooldown blocks a new automatic attempt right away.
        prm2 = {**prm, "2": 9}
        window.on_key = lambda vk: self.transfer.write_bytes(make_save(
            17, self.key, target["script"], "冷却期", prm2, addresses=self.addresses))
        manager.observe(self.row_for(target["target_id"], prm2, bits=(8,)), "active")
        time.sleep(0.2)
        self.assertEqual(len(window.keys), 6)
        # Delete removes file and index entry.
        manager.delete(entry["id"])
        self.assertFalse((self.checkpoint_dir / entry["file"]).exists())
        self.assertNotIn(entry["id"], [e["id"] for e in json.loads(self.index_path.read_text(encoding="utf-8"))])

    def test_http_endpoints_cors(self):
        target = self.target("1st/day02_ORIGAMI1#0")
        prm = self.prm({2: 2, 3: 1})
        self.transfer.write_bytes(make_save(17, self.key, "1st/start01", "旧中转槽",
                                            self.prm(), addresses=self.addresses))
        archived = make_save(17, self.key, target["script"], "≪选项≫\nHTTP 抓拍", prm,
                             addresses=self.addresses)
        window = self.key_writes(FakeWindow(), lambda: archived)
        manager = self.manager(window, auto_enabled=False)
        row = self.row_for(target["target_id"], prm)
        server = ThreadingHTTPServer(("127.0.0.1", 0), LiveHandler)
        server.monitor = StubMonitor(row)
        server.checkpoints = manager
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_port}"
        try:
            req = Request(base + "/checkpoint/restore", method="OPTIONS", headers={
                "Origin": "null", "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type"})
            with urlopen(req, timeout=3) as response:
                self.assertEqual(response.status, 204)
                self.assertEqual(response.headers.get("Access-Control-Allow-Origin"), "*")
                self.assertIn("POST", response.headers.get("Access-Control-Allow-Methods"))
                self.assertIn("OPTIONS", response.headers.get("Access-Control-Allow-Methods"))
            with urlopen(base + "/checkpoints", timeout=3) as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(response.headers.get("Access-Control-Allow-Origin"), "*")
                data = json.loads(response.read().decode("utf-8"))
                self.assertEqual(data["count"], 0)
                self.assertFalse(data["auto_enabled"])
                self.assertTrue(data["calibrated"])
                self.assertEqual(data["transfer_slot"], 17)
                self.assertIn("last_status", data)
                self.assertIn("last_skip_reason", data)

            def post(path, body):
                request = Request(base + path, data=json.dumps(body).encode("utf-8"), method="POST",
                                  headers={"Content-Type": "application/json", "Origin": "null"})
                try:
                    with urlopen(request, timeout=12) as response:
                        return response.status, response.headers, json.loads(response.read().decode("utf-8"))
                except Exception as exc:
                    body = exc.read()
                    status, headers = exc.code, exc.headers
                    exc.close()
                    return status, headers, json.loads(body.decode("utf-8"))

            status, headers, data = post("/checkpoint/toggle", {"enabled": True})
            self.assertEqual(status, 200)
            self.assertEqual(headers.get("Access-Control-Allow-Origin"), "*")
            self.assertTrue(data["auto_enabled"])
            status, _headers, data = post("/checkpoint/manual", {})
            self.assertEqual(status, 200, data)
            self.assertTrue(data["ok"])
            self.assertEqual(data["count"], 1)
            cp_id = data["checkpoint"]["id"]
            self.transfer.write_bytes(make_save(17, self.key, "1st/start01", "再改一次",
                                                self.prm(), addresses=self.addresses))
            status, _headers, data = post("/checkpoint/restore", {"id": cp_id})
            self.assertEqual(status, 200, data)
            self.assertTrue(data["backed_up"])
            self.assertEqual(data["slot"], 17)
            self.assertEqual(data["message"],
                             "已写入中转槽 #017，切回游戏 Load 读取 #017 即可（原 #017 已备份）")
            status, headers, data = post("/checkpoint/delete", {"id": cp_id})
            self.assertEqual(status, 200)
            self.assertEqual(data["count"], 0)
            self.assertEqual(headers.get("Access-Control-Allow-Origin"), "*")
            status, headers, data = post("/checkpoint/restore", {"id": "missing"})
            self.assertEqual(status, 404)
            self.assertEqual(headers.get("Access-Control-Allow-Origin"), "*")
            with urlopen(base + "/live", timeout=3) as response:
                live = json.loads(response.read().decode("utf-8"))
                self.assertEqual(live["state"], "active")
                self.assertEqual(response.headers.get("Access-Control-Allow-Origin"), "*")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
