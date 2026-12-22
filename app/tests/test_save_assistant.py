"""All tests use fabricated saves under an isolated temporary directory."""
import sqlite3
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from save_assistant import SIZE, Vault, SaveError
from save_metadata import HEADER, parse_header, scan_metadata


def sample(index, fill):
    return struct.pack("<4sIIH", b"HADP", SIZE, 2, index+1) + bytes([fill])*(SIZE-14)


def dated_sample(index, month, day, fill=0):
    data = bytearray(sample(index, fill))
    struct.pack_into("<HBBBBB", data, 16, 2026 | (month << 12), day, 4, 22, 25, 33)
    return bytes(data)


class VaultTests(unittest.TestCase):
    node = "1st/day01_mp1#0"

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.game = root / "saves"
        self.game.mkdir()
        self.db = root / "copies" / "test.sqlite3"
        self.running = False
        self.vault = Vault(self.game, self.db, [self.node], lambda: self.running)
        self.s = self.game / "Game_000.dat"
        self.system = self.game / "System.dat"
        self.other = self.game / "Game_001.dat"
        self.system.write_bytes(b"global progress")
        self.other.write_bytes(sample(1, 7))
        self.s.write_bytes(sample(0, 1))

    def tearDown(self):
        self.assertEqual(self.system.read_bytes(), b"global progress")
        self.assertEqual(self.other.read_bytes(), sample(1, 7))
        self.assertFalse(list(self.game.glob(".dal-*.tmp")))

    def request(self, action, **fields):
        return dict(self.vault.read(self.s.name).info(), action=action, id=self.node, **fields)

    def prepare(self):
        info = self.vault.perform(self.request("archive"))
        self.s.write_bytes(sample(0, 2))
        return self.request("restore", copyId=info["copies"][0]["copyId"], confirm=True)

    def test_header_matches_offline_and_live_views(self):
        data = dated_sample(0, 10, 15)
        self.s.write_bytes(data)
        slot = self.vault.read(self.s.name).info()
        self.assertEqual(slot["savedAt"], "2026-10-15 22:25:33")
        self.assertEqual(slot["slotNumber"], 1)
        self.assertEqual(list(scan_metadata(self.game))[0],
                         {k: v for k, v in slot.items() if k != "version"})
        prefix = data[:HEADER.size]
        self.assertIsNone(parse_header(self.other.name, prefix, SIZE))
        self.assertIsNone(parse_header(self.s.name, prefix[:-1], SIZE))
        self.assertIsNone(parse_header(self.s.name, prefix, SIZE-1))
        self.assertIsNone(parse_header("System.dat", prefix, SIZE))

    def test_invalid_calendar_date_does_not_invent_a_game_time(self):
        self.s.write_bytes(dated_sample(0, 2, 29))
        slot = self.vault.read(self.s.name).info()
        self.assertIsNone(slot["savedAt"])
        self.assertEqual(slot["time"], self.s.stat().st_mtime_ns // 1_000_000)

    def test_restore_keeps_game_time_independent_of_file_time(self):
        self.s.write_bytes(dated_sample(0, 7, 20))
        first = self.vault.perform(self.request("archive"))["copies"][0]
        self.assertNotIn("header", first)
        self.assertEqual(first["savedAt"], "2026-07-20 22:25:33")
        self.s.write_bytes(dated_sample(0, 10, 15))
        state = self.vault.perform(self.request("restore", copyId=first["copyId"], confirm=True))
        self.assertEqual(state["slots"][0]["savedAt"], first["savedAt"])
        self.assertEqual(state["copies"][0]["savedAt"], "2026-10-15 22:25:33")
        self.assertEqual(state["copies"][0]["kind"], "rollback")

    def test_reuse_slot_and_rollback(self):
        request = self.prepare()
        original = self.vault.perform(request)
        self.assertEqual(self.s.read_bytes(), sample(0, 1))
        backup = original["copies"][0]
        self.assertEqual(backup["kind"], "rollback")
        reopened = Vault(self.game, self.db, [self.node], lambda: False)
        reopened.perform(self.request("restore", copyId=backup["copyId"], confirm=True))
        self.assertEqual(self.s.read_bytes(), sample(0, 2))

    def test_game_running_and_unknown_are_blocked(self):
        request = self.prepare()
        for state in [True, None]:
            self.running = state
            with self.assertRaises(SaveError):
                self.vault.perform(request)
            self.assertEqual(self.s.read_bytes(), sample(0, 2))

    def test_chart_state_roundtrip_does_not_touch_slot(self):
        trial = {"round": 0, "choices": [[self.node, 1]], "side": []}
        copy = self.vault.perform(self.request("archive", trial=trial))["copies"][0]
        self.assertTrue(copy["hasTrial"])
        self.s.write_bytes(sample(0, 3))
        info = self.vault.perform(dict(action="trial", id=self.node, copyId=copy["copyId"]))
        self.assertEqual(info["trial"], trial)
        self.assertEqual(self.s.read_bytes(), sample(0, 3))

    def test_unconfirmed_or_changed(self):
        request = self.prepare()
        with self.assertRaises(SaveError):
            self.vault.perform(dict(request, confirm=False))
        self.s.write_bytes(sample(0, 3))
        with self.assertRaises(SaveError):
            self.vault.perform(request)
        self.assertEqual(self.s.read_bytes(), sample(0, 3))

    def test_reject_unrelated_or_wrong_slot(self):
        for name in ["System.dat", "../Game_000.dat", "Game_000.dat.old", "steam_autocloud.vdf"]:
            with self.assertRaises(SaveError):
                self.vault.read(name)
        self.s.write_bytes(sample(1, 1))
        self.assertEqual(self.vault.status()["skipped"], ["Game_000.dat"])

    def test_corrupt_copy(self):
        request = self.prepare()
        db = sqlite3.connect(self.db)
        with db:
            db.execute("UPDATE copies SET content=?", (sample(0, 4),))
        db.close()
        with self.assertRaises(SaveError):
            self.vault.perform(request)
        self.assertEqual(self.s.read_bytes(), sample(0, 2))

    def test_cannot_back_up(self):
        request = self.prepare()
        with patch.object(self.vault, "put", side_effect=OSError("no space")):
            with self.assertRaises(OSError):
                self.vault.perform(request)
        self.assertEqual(self.s.read_bytes(), sample(0, 2))

    def test_refuse_if_game_opens_during_restore(self):
        request = self.prepare()
        with patch.object(self.vault, "running", side_effect=[False, True]):
            with self.assertRaises(SaveError):
                self.vault.perform(request)
        self.assertEqual(self.s.read_bytes(), sample(0, 2))


if __name__ == "__main__":
    unittest.main()
