"""Exercise the read-only pipeline without creating or editing any .dat files."""
import json
import struct
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from watch_saves import (ROOT, SaveWatcher, decode, flags, load_addresses, load_key,
                         prepare_guide)
from conditions import LOCAL, PRM, SYSTEM, evaluate
from story_index import PreviewFeed
from stsc import parse_if


class ComparisonTests(unittest.TestCase):
    def test_pc_comparisons_on_both_sides_and_equality(self):
        # Raw PC opcodes, independent of the shared VM / DAG operator table.
        for op, expected in [(2, [True, False, False]), (3, [True, True, False]),
                             (4, [False, False, True]), (5, [False, True, True])]:
            with self.subTest(op=op):
                block = struct.pack("<BHI B4xHH BI4x BI4x", 0x1D, 3, 34, op, 2, 3,
                                    0x80, PRM+2, 0x80, 2)
                tree, _ = parse_if(block, 0)
                self.assertEqual([evaluate(tree, {"prm": {"2": n}}) for n in (1, 2, 3)], expected)


class SaveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _, _, _, feed = prepare_guide()
        cls.index = feed.index
        cls.scan = feed.index.conditions

    def setUp(self):
        self.row = dict(prm={str(i): 0 for i in self.scan.parameters},
                        flags_8100=[0] * 513, flags_8200=[0] * 636)

    def test_archive_bounds(self):
        self.assertEqual((self.scan.max_local, self.scan.max_system), (512, 635))
        self.assertEqual(self.scan.count, 11333 + 5)  # includes memory.bin
        self.assertEqual(len(load_addresses(self.scan.parameters)), 59)
        self.assertEqual(flags(bytes([0x81, 1]), 0, 8, 2), [1, 0, 0, 0, 0, 0, 0, 1, 1])
        with self.assertRaises(ValueError):
            flags(bytes(0x2038), 0x11B0, 768, 0x1210)
        with self.assertRaises(ValueError):
            flags(bytes(0x0509), 0x508, 8, 0x568)

    def test_portable_guide_does_not_scan_or_publish_local_data(self):
        from build_guide import read_index
        with patch("build_guide.scan_metadata", side_effect=AssertionError), \
                patch.object(PreviewFeed, "refresh", side_effect=AssertionError):
            page, nodes, files, _ = prepare_guide(portable=True, session="private-session-example")
        self.assertTrue(nodes)
        self.assertEqual(files, [])
        self.assertIn('"saves":[]', page)
        self.assertIn('"previewScript":null', page)
        payload, _ = json.JSONDecoder().raw_decode(page.partition("const data=")[2])
        for field, value in read_index().items():
            self.assertEqual(payload[field], value, field)
        for text in ("127.0.0.1:8765", "openSynthesizeDialog", '"slotNumber":', "app/saves.js",
                     "private-session-example"):
            self.assertNotIn(text, page)

    def test_first_launch_before_any_save(self):
        with TemporaryDirectory(dir=ROOT) as tmp, patch("watch_saves.load_key", side_effect=AssertionError):
            root = Path(tmp)
            folder = root / "not-created"
            watcher = SaveWatcher(folder, PreviewFeed(root, self.index))
            self.assertEqual(watcher.refresh(), [])
            self.assertTrue(watcher.waiting)
            self.assertFalse(folder.exists())
            self.assertEqual(watcher.feed.source.read_bytes(), b"[]")
            script = root / "app/saves.js"
            self.assertEqual(script.read_bytes(), b"window.SAVES_DATA = [];\n")
            # A missing directory must never erase a previous good snapshot.
            script.write_bytes(b"previous")
            self.assertIsNone(watcher.refresh())
            self.assertEqual(script.read_bytes(), b"previous")
            folder.mkdir()
            self.assertEqual(watcher.refresh(), [])
            self.assertFalse(watcher.waiting)
            self.assertIsNone(watcher.refresh())
            with patch("watch_saves.fingerprint", return_value={"System.dat": (1, 20)}):
                self.assertEqual(watcher.refresh(), [])
            with patch("watch_saves.fingerprint", side_effect=PermissionError):
                with self.assertRaises(PermissionError):
                    watcher.refresh()

    def test_assistant_and_guide_are_separate_pages(self):
        from save_assistant import assistant_page
        from types import SimpleNamespace
        page = prepare_guide()[0]
        assistant = assistant_page(SimpleNamespace(nodes={}))
        for text in ('/*local-session*/null', "X-Guide-Session", "恢复到原槽位",
                     'id="source"', 'id="capture"', 'id="scan"'):
            self.assertNotIn(text, page)
            self.assertIn(text, assistant)
        for text in ('href="#trial"', 'id="saveStatus"', 'transitionDag', 'openSynthesizeDialog'):
            self.assertIn(text, page)
            self.assertNotIn(text, assistant)
        for html in (page, assistant):
            self.assertNotIn('href="#copies"', html)
            self.assertNotIn('id="copyPanel"', html)

    def test_ast_and_unknown_values(self):
        tree, otherwise = parse_if(self.index.blocks["1st/day05_mp2"], 0x6C4)
        self.assertEqual(otherwise, 0x70F)
        self.assertEqual(tree, ("&&", ("==", LOCAL + 22, 1), ("==", PRM + 17, 1)))
        self.row["prm"]["17"] = 1
        self.assertFalse(evaluate(tree, self.row))
        self.row["flags_8100"][22] = 1
        self.assertTrue(evaluate(tree, self.row))
        self.row["flags_8200"] = None
        unknown = ("==", SYSTEM + 277, 1)
        self.assertIsNone(evaluate(unknown, self.row))
        self.assertTrue(evaluate(("||", tree, unknown), self.row))
        self.assertIsNone(evaluate(("&&", tree, unknown), self.row))
        self.assertIsNone(evaluate((">", 0xA2000006, 1), self.row))

    def test_first_title_tie_and_scratch_state(self):
        trees = self.scan.trees["1st/day04_mp1"]
        self.assertFalse(evaluate(trees[0x1001][0], self.row))  # 琴里 > 狂三
        self.assertTrue(evaluate(trees[0xF5E][0], self.row))    # 狂三 >= 琴里
        self.row["prm"].update({"8": 3, "19": 2})
        self.row["flags_8100"][32:34] = [1, 1]
        before = json.dumps(self.row)
        checks = self.scan.checks("1st/day02_01a", self.row)
        self.assertTrue(checks["rinne"]["ok"])
        self.assertTrue(checks["route2"]["ok"])
        self.assertFalse(checks["route0"]["ok"])
        self.assertTrue(checks["rank0"]["ok"])
        self.assertFalse(checks["rank3"]["ok"])
        self.assertEqual(json.dumps(self.row), before)

    def test_first_title_rank_explanations(self):
        self.row["prm"].update({"2": 3, "3": 1, "4": 1})
        checks = self.scan.checks("1st/day04_mp1", self.row)
        self.assertEqual([checks[f"rank{i}"]["ok"] for i in range(5)], [True]*2 + [False]*3)
        self.assertEqual(len({checks[f"rank{i}"]["why"] for i in range(5)}), 5)
        self.assertIn("× @0x818 Prm[3] > Prm[2]", checks["rank1"]["rule"])
        self.assertIn("× @0x843 Prm[3] > Prm[4]", checks["rank1"]["rule"])
        self.assertIn("未执行 @0xf5e", checks["rank3"]["rule"])
        self.row["flags_8100"][29] = 1
        self.row["prm"].update({"5": 2, "6": 2})
        checks = self.scan.checks("1st/day04_mp1", self.row)
        self.assertIn("✓ @0xf5e Prm[5] >= Prm[6]", checks["rank3"]["rule"])
        self.assertIn("× @0x1001 Prm[6] > Prm[5]", checks["rank4"]["rule"])
        self.assertTrue(checks["rank3"]["ok"])
        self.assertTrue(checks["rank4"]["ok"])
        self.row["prm"].update({"2": 0, "3": 0, "4": 0, "5": 0, "6": 7})
        checks = self.scan.checks("1st/day04_mp1", self.row)
        self.assertEqual([i for i in range(5) if checks[f"rank{i}"]["ok"]], [0, 1, 4])
        self.assertIn("跳过比分", checks["rank1"]["why"])
        for i in range(2, 7):
            self.row["prm"][str(i)] = -1
        for variant in range(4):
            self.row["prm"]["28"] = variant
            checks = self.scan.checks("1st/day04_mp1", self.row)
            self.assertIn("补位入选", checks["rank0"]["why"])
            self.assertEqual(sum(bool(checks[f"rank{i}"]["ok"]) for i in range(5)), 3)
            self.assertIn(f"switch Prm[28] = {variant}", checks["rank1"]["rule"])
            self.assertIn("名额已满", checks[f"rank{(variant-1)%4+1}"]["why"])
        del self.row["prm"]["2"]
        self.assertIsNone(self.scan.checks("1st/day04_mp1", self.row)["rank0"]["ok"])

    def test_fallback_is_visible_without_passing_the_guard(self):
        row = dict(self.row, slot=1, file="Game_000.dat", saved_at="2026-01-01 10:00:00",
                   script="1st/day04_03", preview="≪选项≫\n带着十香去")
        matched = self.index.match(row)
        self.assertEqual(matched["nodeId"], "1st/day04_03#0")
        fallback = matched["checks"]["with0"]
        self.assertFalse(fallback["ok"])
        self.assertTrue(fallback["fallback"])
        self.assertIn("0x8100[22] = 0", fallback["why"])
        self.assertIn("A0[10] == 0", fallback["rule"])
        self.assertIn("0x2c7", fallback["source"])
        row["flags_8100"][23] = 1
        matched = self.index.match(row)
        self.assertNotIn("fallback", matched["checks"]["with0"])
        self.assertIsNone(matched["nodeId"])
        row["flags_8100"][22:24] = [1, 0]
        normal = self.index.match(row)["checks"]["with0"]
        self.assertTrue(normal["ok"])
        self.assertNotIn("fallback", normal)

    def test_progress_sentinel_and_character_order(self):
        # A different character can satisfy the shared progress guard.
        self.row["prm"].update({"8": 4, "14": 99, "17": 2, "20": 1})
        checks = self.scan.checks("1st/day05_02", self.row)
        self.assertEqual([v["name"] for k,v in checks.items() if k.startswith("route")],
                         [n+"个人线" for n in ("十香", "折纸", "四糸乃", "狂三", "琴里")])
        self.assertTrue(checks["route3"]["ok"])
        self.assertIn("Prm[20] = 1 · Prm[8] = 4", checks["route3"]["why"])
        self.assertIn("@0x21d Prm[17] == 2", checks["route3"]["prerequisite"])
        self.assertIn("@0x384 switch Prm[8] → case 4 @ 0x375", checks["route3"]["rule"])
        self.assertFalse(checks["route0"]["ok"])
        self.row["prm"]["17"] = 3
        self.assertFalse(self.scan.checks("1st/day05_02", self.row)["route3"]["ok"])

    def test_references_are_script_local_and_rinne_is_separate(self):
        name = "1st/day02_ORIGAMI1"
        self.assertEqual(len(self.scan.refs[name]["flags_8200"]), 62)
        self.assertEqual(self.scan.refs[name]["flags_8100"], [0, 2])
        self.assertEqual({n for n, refs in self.scan.refs.items() if 7 in refs.get("prm", [])},
                         {"1st/day01_01a", "1st/day01_RINNE1"})
        results = self.scan.checks(name, self.row)
        self.row["prm"]["7"] = 2
        self.assertEqual(results, self.scan.checks(name, self.row))

    def test_special_routes_need_only_their_own_ending_set(self):
        rules = self.scan.unlock_rules()
        for key, script, pcs, required, system, local in (
            ("rinne", "1st/day07_03b", (0x1B7, 0x1FD, 0x243), [1, 2, 3, 4, 5], 6, 28),
            ("maria", "2nd/601_18_01", (0x10F7, 0x113D, 0x1183, 0x11C9),
             [257, 258, 259, 260, 262, 263, 264, 265], 277, 303),
        ):
            self.assertEqual(rules[key], dict(required=required, system=system, local=local))
            full = (1 << len(required)) - 1
            for mask in range(full+1):
                flags = [0] * 636
                for j, bit in enumerate(required):
                    flags[bit] = (mask >> j) & 1
                hit = all(evaluate(self.scan.trees[script][pc][0], {"flags_8200": flags}) for pc in pcs)
                self.assertEqual(hit, mask == full, (key, mask))
        for local in (0, 1):
            for system in (0, 1):
                self.row["flags_8100"][303] = local
                self.row["flags_8200"][277] = system
                for script, pc in (("2nd/001_00_00", 0x128), ("2nd/008_00_00", 0x10F3)):
                    self.assertEqual(evaluate(self.scan.trees[script][pc][0], self.row), bool(local and system))

    def test_second_title_priority_and_endings(self):
        self.row["prm"].update({"258": 2, "259": 3, "260": 4, "266": 3, "268": 3})
        results = self.scan.checks("2nd/024_03_00", self.row)
        self.assertTrue(results["route0"]["ok"])
        self.assertFalse(results["route1"]["ok"])
        self.assertFalse(results["route2"]["ok"])
        self.assertFalse(results["fail"]["ok"])
        self.assertTrue(results["good0"]["ok"])
        self.assertTrue(results["good2"]["ok"])
        self.assertFalse(results["normal0"]["ok"])
        self.row["prm"].update({"258": 1, "259": 1, "260": 1, "263": 2, "266": 2, "271": 2})
        self.row["flags_8200"][277] = self.row["flags_8100"][303] = 1
        results = self.scan.checks("2nd/024_03_00", self.row)
        self.assertTrue(results["normal0"]["ok"])
        self.assertTrue(results["route5"]["ok"])
        self.assertTrue(results["good5"]["ok"])
        self.assertFalse(results["normal5"]["ok"])
        self.assertTrue(results["maria"]["ok"])

    def test_third_title_inclusive_chain(self):
        for a, b, expected in [(0, 2, 2), (1, 1, 1), (1, 2, 1), (1, 3, 0)]:
            with self.subTest(a=a, b=b):
                self.row["prm"].update({"522": a, "523": b})
                results = self.scan.checks("3rd/904_03_02", self.row)
                self.assertEqual([k for k, v in results.items() if v["ok"]], [f"end{expected}"])

    def test_unquoted_monologue(self):
        r = self.index.match(dict(slot=1, file="Game_000.dat", saved_at="2026-01-01 10:00:00",
            script="1st/day02_01b", preview="日期：６月２７日　周二\n\n士道\n这就是所谓的自作自受吧……\n"
                                           "也算是让殿町接受一次教训。\n\n游玩时间：1:00:00"))
        self.assertEqual(r["nodeId"], "1st/day02_01b#scene")
        self.assertEqual(r["lineOffset"], "0xc5d")

    def test_conditional_menu_and_collapsed_event(self):
        row = dict(self.row, slot=1, file="Game_000.dat", saved_at="2026-01-01 10:00:00",
                   script="1st/day04_03", preview="≪选项≫\n带着四糸乃去\n和折纸一起去")
        row["flags_8100"][23:25] = [1, 1]
        matched = self.index.match(row)
        self.assertEqual(matched["nodeId"], "1st/day04_03#0")
        self.assertEqual(matched["confidence"], "高")
        row["flags_8100"][22] = 1
        self.assertIsNone(self.index.match(row)["nodeId"])
        row.update(script="1st/day02_ORIGAMI2", preview="呼……不知折纸还在不在学校……")
        matched = self.index.match(row)
        self.assertEqual(matched["nodeId"], "1st/day02_mp2#0")
        self.assertEqual(matched["confidence"], "中")

    def test_poll_and_system_only_update(self):
        # Redirect inputs in memory to the existing before/after validation pair.
        samples = ROOT.parent / "flag_pairs"
        if not (samples / "id72_before_sys.dat").is_file():
            self.skipTest("本机未安装 ID 72 只读验证样本")
        slot, system = "Game_013.dat", "System.dat"
        raw = {slot: (samples / "id72_before.dat").read_bytes(),
               system: (samples / "id72_before_sys.dat").read_bytes()}
        current = {k: (1, len(v)) for k, v in raw.items()}
        read = Path.read_bytes

        def source(path):
            return raw[path.name] if path.name in raw else read(path)

        with TemporaryDirectory(dir=ROOT) as tmp, patch("watch_saves.fingerprint",
                side_effect=lambda _: current.copy()), patch.object(Path, "read_bytes", source):
            feed = PreviewFeed(tmp, self.index)
            watcher = SaveWatcher(Path(tmp), feed)
            first = watcher.refresh()[0]
            self.assertEqual(first["flags_8200"][72], 0)
            self.assertEqual(first["flags_8100"][2], 1)
            self.assertIsNone(watcher.refresh())
            js = Path(tmp) / "app/saves.js"
            snapshot = js.read_bytes(), feed.source.read_bytes()
            current[system] = (2, 10)
            raw[system] = b"incomplete"
            with self.assertRaises(ValueError):
                watcher.refresh()
            self.assertEqual(snapshot, (js.read_bytes(), feed.source.read_bytes()))
            raw[system] = (samples / "id72_after_sys.dat").read_bytes()
            current[system] = (3, len(raw[system]))
            self.assertEqual(watcher.refresh()[0]["flags_8200"][72], 1)
            self.assertEqual(json.loads(feed.source.read_bytes())[0]["flags_8200"][72], 1)
            self.assertNotEqual(js.read_bytes(), snapshot[0])
            self.assertIsNone(watcher.refresh())
            current.pop(system)
            self.assertIsNone(watcher.refresh()[0]["flags_8200"])
            current.pop(slot)
            self.assertEqual(watcher.refresh(), [])

    def test_local_flag_pair(self):
        samples = ROOT.parent / "flag_pairs"
        if not (samples / "id2_before.dat").is_file():
            self.skipTest("本机未安装 ID 2 只读验证样本")
        key = load_key()
        for bit, suffix in enumerate(("before", "after")):
            plain = decode((samples / f"id2_{suffix}.dat").read_bytes(), key)
            self.assertEqual(flags(plain, 0x11B0, 512, 0x1210)[2], bit)


if __name__ == "__main__":
    unittest.main()
