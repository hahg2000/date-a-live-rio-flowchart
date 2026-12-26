"""Script.pck ending branch regression tests (Memory 159 vs standalone BEs)."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app"))

from build_guide import GAME, index_blocks, scripts
from ending_rules import analyze_endings


class EndingRulesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.blocks = dict(scripts(
            (GAME / "Data/CHN/Script/Script.pck").read_bytes(), include_memory=True))
        cls.nodes = index_blocks({k: v for k, v in cls.blocks.items() if k != "memory"})
        cls.rules = analyze_endings(cls.blocks, cls.nodes)

    def test_memory_159_points_to_shared_bad_end_route(self):
        common = self.rules["common"]
        self.assertEqual(common["memory"], 159)
        self.assertEqual(common["memoryKey"], 158)
        self.assertEqual(common["script"], "1st/day05_02")
        self.assertEqual(common["label"], ">BAD-ENDルート")
        self.assertEqual(common["labelPc"], "0x622")
        self.assertEqual(common["endingPc"], "0xA6F")
        self.assertEqual(common["endingArg"], 0)
        self.assertTrue(common["unlocksMemory159"])
        self.assertEqual(common["unlock"], {
            "memoryOn": 158, "memoryOnPc": "0xABD",
            "systemFlag": "0x8200[23]", "systemFlagIndex": 23,
            "systemFlagPc": "0xA3F", "systemFlagValue": 1,
            "normalPlayOnly": True, "unlocksMemory159": True,
        })
        duplicate = common["duplicate"]
        self.assertEqual(duplicate["script"], "1st/day04_02")
        self.assertEqual(duplicate["label"], ">BAD-ENDルート")
        self.assertEqual(duplicate["labelPc"], "0x3FA")
        self.assertEqual(duplicate["endingPc"], "0x847")
        self.assertTrue(duplicate["unlocksMemory159"])
        self.assertEqual(duplicate["unlock"], {
            "memoryOn": 158, "memoryOnPc": "0x895",
            "systemFlag": "0x8200[23]", "systemFlagIndex": 23,
            "systemFlagPc": "0x817", "systemFlagValue": 1,
            "normalPlayOnly": True, "unlocksMemory159": True,
        })

    def test_only_6_30_replay_map_options_clear_progress_to_memory_159(self):
        self.assertEqual(self.rules["memory159Options"], {
            "1st/day05_mp2#0": [0, 1, 5, 6, 11],
        })
        details = self.rules["memory159Details"]
        self.assertEqual(
            [details[str(i)]["script"] for i in [0, 1, 5, 6, 11]],
            ["1st/day04_TOUKA2", "1st/day04_YOSHINO2", "1st/day04_KOTORI2",
             "1st/day04_ORIGAMI1", "1st/day04_KURUMI2"])

    def test_tenka_pond_and_companion_choice_are_not_memory_159(self):
        independent = self.rules["independent"]
        self.assertNotIn("1st/day04_TOUKA2#0:0", independent)
        self.assertNotIn("1st/day04_TOUKA2#0:1", independent)
        for i in range(5):
            self.assertNotIn(f"1st/day04_03#0:{i}", independent)

    def test_standalone_bad_end_scripts_and_options(self):
        independent = self.rules["independent"]
        expected = {
            "1st/day01_RINNE2#0:0": ("1st/day01_RINNE2", "0x385"),
            "1st/day02_TOUKA1#0:0": ("1st/day02_TOUKA1", "0x83A"),
            "1st/day03_01c2#0:1": ("1st/day03_01c2r", "0x5CD"),
            "1st/day03_RINNE1#0:0": ("1st/day03_RINNE1", "0x24E8"),
            "1st/day04_TOUKA1#0:2": ("1st/day04_TOUKA1", "0x1F28"),
            "1st/day05_ORIGAMI2#0:0": ("1st/day05_ORIGAMI2", "0x7D6"),
            "1st/day05_KOTORI3#0:2": ("1st/day05_KOTORI3", "0x79E"),
            "1st/day05_KURUMI3#0:0": ("1st/day05_KURUMI3", "0x3EB"),
            "1st/day05_KURUMI3#0:1": ("1st/day05_KURUMI3", "0x66E"),
            "1st/day05_ORIGAMI3#0:1": ("1st/day05_ORIGAMI3", "0x7C1"),
            "1st/day05_RINNE1#0:0": ("1st/day05_RINNE1", "0x1317"),
            "1st/day05_TOUKA3#0:1": ("1st/day05_TOUKA3", "0x659"),
            "1st/day05_YOSHINO3#0:2": ("1st/day05_YOSHINO3", "0x666"),
            "1st/day06_RINNE1b#0:0": ("1st/day06_RINNE1b", "0x2543"),
        }
        self.assertEqual(set(independent), set(expected))
        for key, (script, pc) in expected.items():
            self.assertEqual(independent[key]["script"], script, key)
            self.assertEqual(independent[key]["endingPc"], pc, key)
            self.assertTrue(independent[key]["name"], key)
            self.assertTrue(independent[key]["optionText"], key)
        self.assertEqual(self.rules["flagEndScripts"], ["1st/day07_03b"])
        self.assertNotIn("1st/day07_03b", {
            v["script"] for v in independent.values()})

    def test_route_generator_reads_bad_end_options_from_rules(self):
        from ending_rules import (
            make_ending_choose_step, resolve_independent_option,
            resolve_memory159_option,
        )
        # The old hand-copied route mistake: day05_TOUKA3 is index 1, not 0.
        option = resolve_independent_option(self.rules, "1st/day05_TOUKA3#0")
        self.assertEqual(option["index"], 1)
        self.assertEqual(option["text"], "喜欢的女孩")
        self.assertEqual(option["endingPc"], "0x659")
        with self.assertRaises(LookupError):
            resolve_independent_option(self.rules, "1st/day05_TOUKA3#0", index=0)
        with self.assertRaises(LookupError):
            resolve_independent_option(self.rules, "1st/day05_KURUMI3#0")
        k0 = resolve_independent_option(self.rules, "1st/day05_KURUMI3#0", index=0)
        k1 = resolve_independent_option(self.rules, "1st/day05_KURUMI3#0", index=1)
        self.assertEqual((k0["endingPc"], k1["endingPc"]), ("0x3EB", "0x66E"))
        step = make_ending_choose_step(self.rules, "1st/day05_TOUKA3#0")
        self.assertEqual(step["action"], "choose")
        self.assertEqual(step["index"], 1)
        self.assertIn("喜欢的女孩", step["note"])
        self.assertIn("day05_十香03", step["note"])
        memory_option = resolve_memory159_option(
            self.rules, event="1st/day04_KURUMI2")
        self.assertEqual(memory_option["index"], 11)
        self.assertEqual(memory_option["text"], "天台 · 狂三")
        memory_step = make_ending_choose_step(
            self.rules, "1st/day05_mp2#0", kind="memory159",
            event="1st/day04_KURUMI2", expected_script="1st/day04_KURUMI2")
        self.assertEqual(memory_step["index"], 11)
        self.assertEqual(memory_step["expected_script"], "1st/day04_KURUMI2")
        self.assertIn("天台 · 狂三", memory_step["note"])
        with self.assertRaises(LookupError):
            resolve_memory159_option(self.rules, index=0, event="1st/day04_KURUMI2")


if __name__ == "__main__":
    unittest.main()
