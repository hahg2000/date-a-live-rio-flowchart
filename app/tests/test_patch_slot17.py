"""Tests for #017 template patching (core whitelist + HTTP endpoints)."""
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import struct
import sys
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app"))

import patch_slot17
from checkpoint_manager import (CheckpointError, CheckpointManager, load_addresses,
                                decode_save)
from live_server import LiveHandler, apply_checkpoint_patch, patch_meta, undo_checkpoint_patch

SAVE_SIZE = 0x2038


def make_save(slot, key, script, preview, prm, bits=(), year=2026, month=12, day=23,
              hour=10, minute=30, second=0, data0e=0x9e, ms17=0x91, addresses=None):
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
    header[0x17] = ms17
    struct.pack_into("<HBBBBB", header, 0x10, ((month & 0xF) << 12) | (year & 0xFFF),
                     day, 0, hour, minute, second)
    delta = 0xBA - (slot + data0e)
    body = bytes(b ^ key[(i - delta) % len(key)] for i, b in enumerate(plain[0x18:]))
    return bytes(header) + body


class StubMonitor:
    def snapshot(self):
        return ("idle", None)

    def poll(self):
        return {"state": "idle"}


class PatchSlot17Tests(unittest.TestCase):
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
        self.checkpoint_dir.mkdir()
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

    def manager(self, transfer_path=None, **overrides):
        config = {
            "transfer_slot": 17,
            "transfer_slot_path": str(transfer_path or self.transfer),
            "restore_cooldown_seconds": 4.0,
        }
        config.update(overrides)
        return CheckpointManager(
            None, root=self.root, config_path=self.config_path,
            checkpoint_dir=self.checkpoint_dir, index_path=self.index_path,
            key=self.key, addresses=self.addresses,
            overrides=config,
        )

    def seed_template(self, manager):
        prm = self.prm({2: 3, 3: 0, 4: 0, 5: 0, 6: 0, 7: 0, 9: 1, 10: 2})
        raw = make_save(17, self.key, "1st/day02_01a", "≪选项≫\n去给折纸加油",
                        prm, bits=(8, 16), data0e=0x9e, addresses=self.addresses)
        path = self.checkpoint_dir / "cp_tpl.dat"
        path.write_bytes(raw)
        manager.entries.append({
            "id": "cp_tpl", "file": "cp_tpl.dat",
            "target_id": "1st/day02_01a#0", "node_id": "1st/day02_01a#0",
            "script": "1st/day02_01a", "slot": 17, "saved_at": "2026-12-23 18:23:56",
            "source": "runner", "type": "choice", "label": "6 月 27 日 · 加油对象",
            "prm": prm, "flags_8100": [0] * 756,
        })
        return raw

    def sentinels(self):
        items = {}
        for name in ("Game_000.dat", "Game_015.dat", "System.dat"):
            payload = (name + "-DO-NOT-TOUCH").encode() + bytes(64)
            (self.save_dir / name).write_bytes(payload)
            items[name] = payload
        return items

    def test_whitelist_metadata_and_normalization(self):
        meta = patch_slot17.whitelist_meta()
        prm_by_index = {item["index"]: item for item in meta["prm_fields"]}
        self.assertIn(3, prm_by_index)
        self.assertIn("折纸", prm_by_index[3]["label"])
        self.assertEqual(prm_by_index[2]["group"], "first_scores")
        self.assertEqual(prm_by_index[17]["group"], "first_progress")
        self.assertEqual(meta["allowed_prm_indices"], sorted(prm_by_index))
        self.assertNotIn(9, meta["allowed_prm_indices"])
        self.assertEqual(meta["forbidden"]["prm_indices"], [10])
        self.assertEqual(meta["forbidden"]["script_offset"], "0x1DF0")
        flag_ids = [item["id"] for item in meta["flag_fields"]]
        self.assertEqual(flag_ids, [22, 23, 24, 25, 26, 28, 29, 32, 33])
        self.assertIn("候选", next(f["label"] for f in meta["flag_fields"] if f["id"] == 22))

        self.assertEqual(patch_slot17.normalize_prm_updates({"3": 2, "Prm[18]": 1}),
                         {3: 2, 18: 1})
        self.assertEqual(patch_slot17.normalize_flag_updates({
            "28": 1, "0x8100[33]": True}), {28: 1, 33: 1})
        with self.assertRaises(patch_slot17.PatchError) as ctx:
            patch_slot17.normalize_prm_updates({"10": 3})
        self.assertIn("Prm[10]", str(ctx.exception))
        with self.assertRaises(patch_slot17.PatchError):
            patch_slot17.normalize_prm_updates({"1": 1})
        with self.assertRaises(patch_slot17.PatchError):
            patch_slot17.normalize_prm_updates({"0x1DF0": 1})
        with self.assertRaises(patch_slot17.PatchError):
            patch_slot17.normalize_prm_updates({"3": True})
        with self.assertRaises(patch_slot17.PatchError):
            patch_slot17.normalize_flag_updates({"756": 1})
        with self.assertRaises(patch_slot17.PatchError):
            patch_slot17.normalize_flag_updates({"28": 2})

    def test_core_patch_preserves_header_and_only_changes_whitelist(self):
        manager = self.manager()
        template = self.seed_template(manager)
        patch = patch_slot17.build_patch(
            template, self.key, {3: 2}, {28: 1, 33: 0})
        self.assertEqual(patch["new_raw"][:0x18], template[:0x18])
        self.assertEqual(patch["header"]["slot"], 17)
        self.assertEqual(patch["header"]["word_0e"], 0x9E)
        self.assertEqual(patch["header"]["delta"], 0xBA - (17 + 0x9E))
        self.assertEqual(patch["header"]["ms_0x17"], 0x91)
        before = patch_slot17.xor_payload(template, self.key)
        after = patch_slot17.xor_payload(patch["new_raw"], self.key)
        self.assertEqual(patch_slot17.read_prm(after, 3), 2)
        self.assertEqual(patch_slot17.read_flag(after, 28), 1)
        changed = [i for i, (a, b) in enumerate(zip(before, after)) if a != b]
        self.assertEqual(changed, [0x11B3, 0x121C])
        with self.assertRaises(patch_slot17.PatchError):
            patch_slot17.build_patch(template, self.key, {10: 3}, {})
        with self.assertRaises(patch_slot17.PatchError):
            patch_slot17.build_patch(template, self.key, {}, {999: 1})

    def test_non_017_template_rewrites_slot_and_reencodes(self):
        prm = self.prm({2: 3, 3: 1, 10: 2})
        template = make_save(6, self.key, "1st/day02_01a", "≪选项≫\n去给折纸加油",
                             prm, bits=(8, 16), data0e=0x9E, ms17=0x91,
                             addresses=self.addresses)
        original = bytes(template)
        header, plain, script, preview = patch_slot17.decode_template(template, self.key)
        self.assertEqual(header["slot"], 6)
        self.assertEqual(script, "1st/day02_01a")
        self.assertIn("去给折纸加油", preview)
        self.assertEqual(patch_slot17.read_prm(plain, 3), 1)

        patch = patch_slot17.build_patch(template, self.key, {3: 2}, {28: 1})
        self.assertEqual(template, original)
        self.assertEqual(patch["template_slot"], 6)
        self.assertEqual(patch["template_header"]["slot"], 6)
        self.assertEqual(patch["header"]["slot"], 17)
        self.assertEqual(patch["header"]["word_0e"], 0x9E)
        self.assertEqual(patch["header"]["ms_0x17"], 0x91)
        self.assertEqual(patch["header"]["delta"], 0xBA - (17 + 0x9E))
        new_raw = patch["new_raw"]
        # Header 0x0C becomes #017; every other header byte matches the template.
        self.assertEqual(new_raw[:0x0C], original[:0x0C])
        self.assertEqual(new_raw[0x0C:0x0E], struct.pack("<H", 17))
        self.assertEqual(new_raw[0x0E:0x18], original[0x0E:0x18])
        # Payload is re-encrypted with slot=17, not the source slot=6 stream.
        out_plain = patch_slot17.xor_payload(new_raw, self.key)
        self.assertEqual(int.from_bytes(out_plain[0x0C:0x0E], "little"), 17)
        self.assertEqual(patch_slot17.read_prm(out_plain, 3), 2)
        self.assertEqual(patch_slot17.read_flag(out_plain, 28), 1)
        delta17 = 0xBA - (17 + 0x9E)
        expected_body = bytes(
            value ^ self.key[(index - delta17) % 0x2000]
            for index, value in enumerate(out_plain[0x18:]))
        self.assertEqual(new_raw[0x18:], expected_body)
        # The source template's decoded state was not altered.
        self.assertEqual(patch_slot17.read_prm(plain, 3), 1)
        self.assertEqual(patch_slot17.read_flag(plain, 28), 0)
        with self.assertRaises(patch_slot17.PatchError):
            patch_slot17.decode_template(make_save(
                0, self.key, "1st/day02_01a", "slot0", prm,
                addresses=self.addresses), self.key)

    def test_replay_whitelist_allows_only_executed_fields(self):
        manager = self.manager()
        template = self.seed_template(manager)
        patch = patch_slot17.build_patch(
            template, self.key,
            {2: 3, 9: 1, 16: 6, 22: 1},
            {8: 1, 16: 1, 17: 1, 18: 1},
            replay_whitelist={
                "prm": [2, 9, 16, 22],
                "flags": [8, 16, 17, 18],
            },
        )
        self.assertEqual(patch["new_raw"][:0x18], template[:0x18])
        after = patch_slot17.xor_payload(patch["new_raw"], self.key)
        self.assertEqual(patch_slot17.read_prm(after, 9), 1)
        self.assertEqual(patch_slot17.read_prm(after, 16), 6)
        self.assertEqual(patch_slot17.read_flag(after, 17), 1)
        self.assertEqual(patch_slot17.read_flag(after, 18), 1)
        # Prm[10] stays forbidden even if a caller tries to allow it.
        with self.assertRaises(patch_slot17.PatchError) as ctx:
            patch_slot17.build_patch(
                template, self.key, {10: 3}, {},
                replay_whitelist={"prm": [2, 10], "flags": []})
        self.assertIn("Prm[10]", str(ctx.exception))
        with self.assertRaises(patch_slot17.PatchError):
            patch_slot17.build_patch(
                template, self.key, {3: 1}, {},
                replay_whitelist={"prm": [2], "flags": []})
        with self.assertRaises(patch_slot17.PatchError):
            patch_slot17.build_patch(
                template, self.key, {}, {28: 1},
                replay_whitelist={"prm": [2], "flags": [17]})

    def test_http_patch_meta_patch_and_undo(self):
        manager = self.manager()
        template = self.seed_template(manager)
        old_slot = make_save(17, self.key, "1st/start01", "旧 #017",
                             self.prm(), data0e=0x41, ms17=0x22,
                             addresses=self.addresses)
        self.transfer.write_bytes(old_slot)
        sentinels = self.sentinels()
        server = ThreadingHTTPServer(("127.0.0.1", 0), LiveHandler)
        server.monitor = StubMonitor()
        server.checkpoints = manager
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_port}"

        def get(path):
            with urlopen(base + path, timeout=3) as response:
                return response.status, response.headers, json.loads(response.read().decode("utf-8"))

        def post(path, body):
            request = Request(base + path, data=json.dumps(body).encode("utf-8"),
                              method="POST",
                              headers={"Content-Type": "application/json", "Origin": "null"})
            try:
                with urlopen(request, timeout=5) as response:
                    return response.status, response.headers, json.loads(response.read().decode("utf-8"))
            except HTTPError as exc:
                payload = exc.read()
                status, headers = exc.code, exc.headers
                exc.close()
                return status, headers, json.loads(payload.decode("utf-8"))

        try:
            status, headers, meta = get("/patch/meta")
            self.assertEqual(status, 200)
            self.assertEqual(headers.get("Access-Control-Allow-Origin"), "*")
            self.assertTrue(meta["ok"])
            self.assertFalse(meta["backup_available"])
            self.assertEqual([t["id"] for t in meta["templates"]], ["cp_tpl"])
            item = meta["templates"][0]
            self.assertEqual(item["script"], "1st/day02_01a")
            self.assertEqual(item["prm"]["3"], 0)
            self.assertIn(8, item["flags_set"])
            self.assertIn(16, item["flags_set"])
            self.assertIn("prm_fields", meta)
            self.assertIn("flag_fields", meta)
            self.assertEqual(meta["forbidden"]["script_offset"], "0x1DF0")

            status, _headers, data = post("/checkpoint/patch", {
                "template_id": "cp_tpl",
                "prm": {"3": 2},
                "flags_8100": {"28": 1},
            })
            self.assertEqual(status, 200, data)
            self.assertTrue(data["ok"])
            self.assertEqual(data["message"],
                             "已写入 #017，切回游戏 Load #017 即可（原 #017 可一键撤销）")
            self.assertEqual(data["slot"], 17)
            self.assertTrue(data["backed_up"])
            self.assertTrue(data["backup_available"])
            self.assertEqual(data["backup"], "_last_before_patch.dat")
            self.assertEqual(data["last_status"], "patched")
            backup = self.checkpoint_dir / "_last_before_patch.dat"
            self.assertEqual(backup.read_bytes(), old_slot)
            patched = self.transfer.read_bytes()
            self.assertEqual(patched[:0x18], template[:0x18])
            decoded = decode_save(patched, self.key, self.addresses)
            self.assertEqual(decoded["script"], "1st/day02_01a")
            self.assertEqual(decoded["prm"]["3"], 2)
            self.assertEqual(decoded["flags_8100"][28], 1)
            self.assertEqual(decoded["flags_8100"][8], 1)
            decoded_before = decode_save(template, self.key, self.addresses)
            for key, value in decoded_before["prm"].items():
                if key != "3":
                    self.assertEqual(decoded["prm"][key], value)
            self.assertNotEqual(decoded["flags_8100"][33], 1)
            for name, payload in sentinels.items():
                self.assertEqual((self.save_dir / name).read_bytes(), payload)

            status, _headers, meta_after = get("/patch/meta")
            self.assertEqual(status, 200)
            self.assertTrue(meta_after["backup_available"])

            status, _headers, data = post("/checkpoint/undo_patch", {})
            self.assertEqual(status, 200, data)
            self.assertTrue(data["ok"])
            self.assertEqual(data["slot"], 17)
            self.assertEqual(data["last_status"], "patch_undone")
            self.assertEqual(self.transfer.read_bytes(), old_slot)
            self.assertTrue(backup.is_file())
            for name, payload in sentinels.items():
                self.assertEqual((self.save_dir / name).read_bytes(), payload)

            # Whitelist and validation failures never touch #017.
            status, _headers, data = post("/checkpoint/patch", {
                "template_id": "cp_tpl", "prm": {"10": 3}})
            self.assertEqual(status, 400)
            self.assertIn("Prm[10]", data["error"])
            status, _headers, data = post("/checkpoint/patch", {
                "template_id": "cp_tpl", "prm": {"0": 1}})
            self.assertEqual(status, 400)
            self.assertIn("白名单", data["error"])
            status, _headers, data = post("/checkpoint/patch", {
                "template_id": "cp_tpl", "flags_8100": {"28": 2}})
            self.assertEqual(status, 400)
            status, _headers, data = post("/checkpoint/patch", {
                "template_id": "missing", "prm": {"3": 2}})
            self.assertEqual(status, 404)
            status, _headers, data = post("/checkpoint/patch", {
                "template_id": "cp_tpl"})
            self.assertEqual(status, 400)
            self.assertEqual(self.transfer.read_bytes(), old_slot)
            for name, payload in sentinels.items():
                self.assertEqual((self.save_dir / name).read_bytes(), payload)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_patch_refuses_non_016_transfer_path(self):
        other = self.save_dir / "Game_015.dat"
        sentinel = b"Game_015-DO-NOT-TOUCH" + bytes(64)
        other.write_bytes(sentinel)
        manager = self.manager(transfer_path=other)
        self.seed_template(manager)
        self.transfer.write_bytes(make_save(
            17, self.key, "1st/start01", "旧 #017", self.prm(),
            addresses=self.addresses))
        with self.assertRaises(CheckpointError):
            apply_checkpoint_patch(manager, {
                "template_id": "cp_tpl", "prm": {"3": 2}})
        self.assertEqual(other.read_bytes(), sentinel)
        self.assertEqual(self.transfer.read_bytes(), make_save(
            17, self.key, "1st/start01", "旧 #017", self.prm(),
            addresses=self.addresses))

    def test_zero_change_manual_patch_writes_template(self):
        manager = self.manager()
        template = self.seed_template(manager)
        old_slot = make_save(17, self.key, "1st/start01", "old",
                             self.prm(), data0e=0x41, addresses=self.addresses)
        self.transfer.write_bytes(old_slot)
        result = apply_checkpoint_patch(manager, {
            "template_id": "cp_tpl", "prm": {}, "flags_8100": {}})
        self.assertTrue(result["ok"])
        self.assertEqual(self.transfer.read_bytes(), template)
        self.assertEqual(
            (self.checkpoint_dir / "_last_before_patch.dat").read_bytes(), old_slot)
        self.assertEqual(result["message"],
                         "已写入 #017，切回游戏 Load #017 即可（原 #017 可一键撤销）")

    def test_undo_without_backup_is_error(self):
        manager = self.manager()
        with self.assertRaises(CheckpointError):
            undo_checkpoint_patch(manager)


if __name__ == "__main__":
    unittest.main()
