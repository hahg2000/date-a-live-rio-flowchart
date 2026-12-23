"""Probe fixtures use an in-memory reader. No game, service or saves needed."""
from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from live_server import ENTRY, LiveIndex, LiveMonitor
import live_probe as probe


class Memory:
    def __init__(self, index):
        self.block = index.story.blocks["1st/day02_ORIGAMI1"]
        self.words = {probe.ROOT_GLOBAL: 0x10000, 0x10014: 0x20000, 0x20008: 0x30000,
                      0x30000: 0x40000, 0x30004: 0x40000+ENTRY, 0x30008: 0x40686,
                      0x301DC: len(self.block), 0x30340: 0x50000, 0x30344: 0x60000}
        self.banks = {0x50DA4: bytearray(96), 0x600FC: bytearray(96)}
        self.values = {0x50E04+4*i: 0 for i in index.indices}
        self.values[0x50E04+40] = 2
        self.values[0x50E04+16*4] = 2
        self.banks[0x50DA4][1] = 1

    def u32(self, address):
        if address == 0x40038:
            return struct.unpack_from("<I", self.block, 56)[0]
        return self.words[address]

    def read(self, address, size):
        if 0x40000 <= address < 0x40100:
            return self.block[address-0x40000:address-0x40000+size]
        if size == 96:
            return bytes(self.banks[address])
        return struct.pack("<i", self.values[address])


class LiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.index = LiveIndex()

    def setUp(self):
        self.memory = Memory(self.index)
        self.monitor = LiveMonitor(self.index, self)

    def read(self):
        return probe.read_active_snapshot(self.memory, self.index.indices) if self.memory else None

    def test_verified_handle_only(self):
        reader = probe.GameReader(self.index.indices)
        with patch.object(probe, "find_processes", return_value=[(123, "game")]), \
                patch.object(probe.k32, "OpenProcess", return_value=456) as opened, \
                patch.object(probe.k32, "CloseHandle") as closed, \
                patch.object(probe, "process_image_path", return_value="game.exe"), \
                patch.object(probe, "verify_exe", side_effect=probe.FatalProbeError("version")), \
                patch.object(probe.k32, "ReadProcessMemory") as read:
            with self.assertRaises(probe.FatalProbeError):
                reader.read()
            opened.assert_called_once_with(0x0410, False, 123)
            closed.assert_called_once_with(456)
            read.assert_not_called()

    def test_transitions_and_disconnection(self):
        self.memory.words[0x10014] = 0
        idle = self.monitor.poll()
        self.assertEqual(idle["state"], "idle")
        self.assertIsNone(idle["last_valid"])
        self.memory.words[0x10014] = 0x20000
        row = self.monitor.poll()
        self.assertEqual(row["state"], "active")
        self.assertEqual(set(row["prm"]), {str(i) for i in self.index.indices})
        self.assertEqual(len(row["prm"]), 59)
        self.assertEqual(row["anchor"]["kind"], "Mes")
        self.assertEqual(row["anchor"]["offset"], 0x686)
        self.assertEqual(row["code_off"], 0x686-ENTRY)
        self.assertEqual(row["flags_8100"][8], 1)
        self.assertNotIn("g_ptr", row)
        self.assertIn("route1", row["checks"])
        self.memory.values[0x50E04+12] = 1
        self.memory.banks[0x50DA4][1] = 0
        self.memory.banks[0x600FC][16] = 1
        self.memory.words[0x30008] += 1
        updated = self.monitor.poll()
        self.assertEqual(updated["anchor"], row["anchor"])
        self.assertEqual(updated["prm"]["3"], 1)
        self.assertEqual(updated["flags_8100"][8], 0)
        self.assertEqual(updated["flags_8200"][128], 1)
        self.memory.words[0x10014] = 0
        self.assertEqual(self.monitor.poll()["last_valid"], updated)
        self.memory.words[0x10014] = 0x20000
        self.memory.block = self.index.story.blocks["1st/day02_mp2"]
        self.memory.words[0x30008] = 0x400A2
        mapped = self.monitor.poll()
        self.assertEqual(mapped["nodeId"], "1st/day02_mp2#0")
        self.assertEqual(mapped["anchor"]["kind"], "MapPlace")
        self.memory = None
        self.assertEqual(self.monitor.poll()["state"], "disconnected")
        self.assertIsNone(self.monitor.last_valid)

    def test_second_menu_and_unknown_header(self):
        self.memory.block = self.index.story.blocks["1st/day03_ORIGAMI1"]
        self.memory.words[0x30008] = 0x4038C
        self.assertEqual(self.monitor.poll()["nodeId"], "1st/day03_ORIGAMI1#1")
        self.memory.words[0x30008] = 0x40630
        self.assertEqual(self.monitor.poll()["nodeId"], "1st/day03_ORIGAMI1#0")
        self.memory.block = self.memory.block[:12]+b"unknown.bin\0"+self.memory.block[24:]
        self.assertEqual(self.monitor.poll()["state"], "idle")
        self.memory.words[0x30008] = 0x40001
        self.assertEqual(self.monitor.poll()["state"], "idle")
