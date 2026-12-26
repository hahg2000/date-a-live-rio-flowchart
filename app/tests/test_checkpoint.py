"""Checkpoint archive, restore and config tests (no game input or macro)."""
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import struct
import sys
import tempfile
import threading
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app"))

import checkpoint_manager
from checkpoint_manager import (CheckpointError, CheckpointManager, TRANSFER_SLOT,
                                decode_save, load_addresses, load_config, save_header,
                                transfer_path)
from live_server import LiveHandler

SAVE_SIZE = 0x2038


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


class StubMonitor:
    def poll(self):
        return {"state": "idle"}


class CheckpointTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        mapping = json.loads((ROOT / "app/prm_map.json").read_text(encoding="utf-8-sig"))
        cls.addresses = load_addresses({p["index"] for p in mapping["parameters"]})
        cls.key = bytes((i * 37 + 11) & 0xFF for i in range(0x2000))

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.save_dir = self.root / "saves"
        self.save_dir.mkdir()
        self.checkpoint_dir = self.root / "checkpoints"
        self.index_path = self.root / "checkpoints.json"
        self.config_path = self.root / "checkpoint_config.json"
        self.transfer = self.save_dir / "Game_016.dat"

    def tearDown(self):
        self.tmp.cleanup()

    def prm(self, values=None):
        mapping = json.loads((ROOT / "app/prm_map.json").read_text(encoding="utf-8-sig"))
        prm = {str(p["index"]): 0 for p in mapping["parameters"]}
        prm.update({str(k): v for k, v in (values or {}).items()})
        return prm

    def manager(self, **overrides):
        config = {
            "transfer_slot": 17,
            "transfer_slot_path": str(self.transfer),
            "restore_cooldown_seconds": 4.0,
        }
        config.update(overrides)
        return CheckpointManager(
            None, root=self.root, config_path=self.config_path,
            checkpoint_dir=self.checkpoint_dir, index_path=self.index_path,
            key=self.key, addresses=self.addresses, clock=time.monotonic,
            overrides=config,
        )

    def seed_entry(self, manager, checkpoint_id, filename, data, target_id="1st/day02_ORIGAMI1#0"):
        self.checkpoint_dir.mkdir(parents=True, exist_ok=True)
        (self.checkpoint_dir / filename).write_bytes(data)
        entry = {
            "id": checkpoint_id,
            "file": filename,
            "target_id": target_id,
            "node_id": target_id,
            "script": "1st/day02_ORIGAMI1",
            "slot": 17,
            "saved_at": "2026-12-23 10:30:00",
            "source": "archive",
            "prm": self.prm(),
            "flags_8100": [0] * 756,
        }
        manager.entries.append(entry)
        manager._save_index()
        return entry

    def test_removed_capture_api_not_exposed(self):
        for name in ("WindowsInput", "run_save_macro", "checkpoint_state_hash"):
            self.assertFalse(hasattr(checkpoint_manager, name))
        for name in ("observe", "set_auto", "manual_capture", "_capture", "calibrating"):
            self.assertFalse(hasattr(CheckpointManager, name))

    def test_transfer_path_only_allows_game_016(self):
        config = {"transfer_slot": 17, "transfer_slot_path": str(self.save_dir / "Game_016.dat")}
        self.assertEqual(transfer_path(config), self.save_dir / "Game_016.dat")
        for bad in ("Game_015.dat", "Game_000.dat", "System.dat"):
            with self.assertRaises(CheckpointError):
                transfer_path({"transfer_slot": 17, "transfer_slot_path": str(self.save_dir / bad)})
        with self.assertRaises(CheckpointError):
            transfer_path({"transfer_slot": 16, "transfer_slot_path": str(self.save_dir / "Game_016.dat")})

    def test_save_roundtrip(self):
        prm = self.prm({2: 3, 3: 1, 10: 2})
        data = make_save(17, self.key, "1st/day02_ORIGAMI1",
                         "≪选项≫\n一起收拾东西如何？\n一起偷懒回去如何？",
                         prm, bits=(8,), addresses=self.addresses)
        decoded = decode_save(data, self.key, self.addresses)
        self.assertEqual(decoded["slot"], 17)
        self.assertEqual(decoded["script"], "1st/day02_ORIGAMI1")
        self.assertEqual(decoded["saved_at"], "2026-12-23 10:30:00")
        self.assertEqual(decoded["prm"]["2"], 3)
        self.assertEqual(decoded["prm"]["3"], 1)
        self.assertEqual(decoded["flags_8100"][8], 1)
        self.assertEqual(len(decoded["flags_8100"]), 756)
        self.assertEqual(save_header(data), {"slot": 17, "saved_at": "2026-12-23 10:30:00"})

    def test_config_defaults_ignore_removed_auto_keys(self):
        raw = {
            "version": 3,
            "transfer_slot": 17,
            "transfer_slot_path": str(self.transfer),
            "key_interval_ms": 1000,
            "key_hold_ms": 60,
            "auto_enabled": True,
            "map_mode": "mes",
            "wait_seconds": 2.5,
            "map_fallback_targets": ["1st/day02_mp1#0"],
            "calibrated_at": "2026-01-01",
            "restore_cooldown_seconds": 0.2,
        }
        self.config_path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        config = load_config(self.config_path)
        self.assertEqual(config["version"], 4)
        self.assertEqual(config["transfer_slot"], 17)
        self.assertEqual(config["transfer_slot_path"], str(self.transfer))
        self.assertEqual(config["restore_cooldown_seconds"], 3.0)
        for removed in ("key_interval_ms", "key_hold_ms", "auto_enabled", "map_mode",
                        "wait_seconds", "map_fallback_targets", "calibrated_at"):
            self.assertNotIn(removed, config)

    def test_restore_isolated_to_slot_17_backs_up_and_deletes(self):
        prm = self.prm({2: 3, 3: 1, 10: 2, 522: 7})
        manager = self.manager()
        # Sentinel regular slots and System.dat must stay byte-identical.
        sentinels = {}
        for name in ("Game_000.dat", "Game_015.dat", "System.dat"):
            payload = (name + "-DO-NOT-TOUCH").encode() + bytes(64)
            (self.save_dir / name).write_bytes(payload)
            sentinels[name] = payload
        archived = make_save(17, self.key, "1st/day02_ORIGAMI1", "≪选项≫\n归档内容", prm,
                             bits=(8,), year=2026, month=12, day=23, hour=9, minute=0,
                             addresses=self.addresses)
        entry = self.seed_entry(manager, "cp_ok", "cp_ok.dat", archived)
        # Simulate another save written to the transfer slot after the archive.
        current = make_save(17, self.key, "1st/start01", "当前中转槽", self.prm(),
                            addresses=self.addresses)
        self.transfer.write_bytes(current)

        # Wrong-slot archive must be refused and transfer slot untouched.
        bad = make_save(15, self.key, "1st/day02_ORIGAMI1", "错槽", prm,
                        addresses=self.addresses)
        self.seed_entry(manager, "bad_slot", "bad_slot.dat", bad)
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
        self.assertEqual(manager.status()["last_restore"]["id"], "cp_ok")

        # Delete removes file and index entry.
        manager.delete(entry["id"])
        self.assertFalse((self.checkpoint_dir / entry["file"]).exists())
        self.assertNotIn(entry["id"], [e["id"] for e in json.loads(
            self.index_path.read_text(encoding="utf-8"))])

    def test_http_endpoints_cors(self):
        prm = self.prm({2: 2, 3: 1})
        manager = self.manager()
        archived = make_save(17, self.key, "1st/day02_ORIGAMI1", "≪选项≫\nHTTP 归档", prm,
                             addresses=self.addresses)
        entry = self.seed_entry(manager, "cp_http", "cp_http.dat", archived)
        current = make_save(17, self.key, "1st/start01", "旧中转槽", self.prm(),
                            addresses=self.addresses)
        self.transfer.write_bytes(current)
        server = ThreadingHTTPServer(("127.0.0.1", 0), LiveHandler)
        server.monitor = StubMonitor()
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
                self.assertEqual(data["count"], 1)
                self.assertTrue(data["ready"])
                self.assertEqual(data["transfer_slot"], 17)
                self.assertNotIn("auto_enabled", data)
                self.assertNotIn("calibrated", data)
                self.assertIn("last_status", data)

            def post(path, body):
                request = Request(base + path, data=json.dumps(body).encode("utf-8"), method="POST",
                                  headers={"Content-Type": "application/json", "Origin": "null"})
                try:
                    with urlopen(request, timeout=12) as response:
                        return response.status, response.headers, json.loads(response.read().decode("utf-8"))
                except HTTPError as exc:
                    payload = exc.read()
                    status, headers = exc.code, exc.headers
                    exc.close()
                    return status, headers, json.loads(payload.decode("utf-8"))

            # Removed game-input endpoints must not exist anymore.
            status, headers, data = post("/checkpoint/toggle", {"enabled": True})
            self.assertEqual(status, 404)
            self.assertEqual(headers.get("Access-Control-Allow-Origin"), "*")
            status, headers, data = post("/checkpoint/manual", {})
            self.assertEqual(status, 404)
            self.assertEqual(headers.get("Access-Control-Allow-Origin"), "*")

            status, headers, data = post("/checkpoint/restore", {"id": entry["id"]})
            self.assertEqual(status, 200, data)
            self.assertTrue(data["backed_up"])
            self.assertEqual(data["slot"], 17)
            self.assertEqual(data["message"],
                             "已写入中转槽 #017，切回游戏 Load 读取 #017 即可（原 #017 已备份）")
            self.assertEqual(headers.get("Access-Control-Allow-Origin"), "*")
            status, headers, data = post("/checkpoint/delete", {"id": entry["id"]})
            self.assertEqual(status, 200)
            self.assertEqual(data["count"], 0)
            self.assertEqual(headers.get("Access-Control-Allow-Origin"), "*")
            status, headers, data = post("/checkpoint/restore", {"id": "missing"})
            self.assertEqual(status, 404)
            self.assertEqual(headers.get("Access-Control-Allow-Origin"), "*")
            with urlopen(base + "/live", timeout=3) as response:
                live = json.loads(response.read().decode("utf-8"))
                self.assertEqual(live["state"], "idle")
                self.assertEqual(response.headers.get("Access-Control-Allow-Origin"), "*")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
