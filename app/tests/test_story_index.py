"""Run in app with python -B -m unittest tests.test_story_index."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from build_guide import GAME, index_blocks, scripts
from story_history import annotate_history
from story_index import PreviewFeed, StoryIndex, normalize, instructions


def record(path, preview, slot=1):
    return dict(slot=slot, file=f"Game_{slot-1:03}.dat", saved_at="2026-01-01 10:00:00",
                script=path, preview=preview)


class LocationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.blocks = dict(scripts((GAME/"Data/CHN/Script/Script.pck").read_bytes()))
        cls.nodes = index_blocks(cls.blocks)
        cls.index = StoryIndex(cls.blocks, cls.nodes)

    def test_entire_pc_index(self):
        self.assertEqual(len(self.blocks), 528)
        lines = sum(len(self.index.dialogue(p)[0]) for p in self.blocks)
        self.assertEqual(lines, 39882)
        self.assertEqual(sum(n["map"] for n in self.nodes), 15)
        self.assertEqual(sum(len(n["items"]) for n in self.nodes if n["map"]), 174)
        self.assertEqual(len({n["id"] for n in self.nodes}), 160)

    def test_history_separates_map_event_and_exclusive_answer(self):
        nodes = index_blocks(self.blocks)
        annotate_history(nodes, self.blocks)
        items = {node["id"]: node["items"] for node in nodes}
        event = next(v for v in items["1st/day02_mp1#0"] if v["event"] == "1st/day02_ORIGAMI1")
        self.assertEqual(event["eventFlags"], [72, 128])
        a, b = items["1st/day02_ORIGAMI1#0"]
        self.assertEqual(a["branchFlags"], [128])
        self.assertNotIn("branchFlags", b)
        self.assertEqual(a["branchRange"], [0x7af, 0xb72])
        self.assertEqual(b["branchRange"], [0xb72, 0xd76])
        self.assertNotIn("branchRange", items["1st/day03_ORIGAMI1#0"][0])  # nested
        for group in items.values():
            for item in group:
                bits = item.get("eventFlags", []) + item.get("branchFlags", [])
                self.assertFalse({37, 59, 483}.intersection(bits))  # ambiguous side event or shared writers

    def test_complete_menus(self):
        count = 0
        for node in self.nodes:
            if node["map"] or node.get("scene"):
                continue
            options = "\n".join(i["text"] for i in node["items"])
            preview = f"日期：６月２７日　周二\n\n≪选项≫\n{options}\n游玩时间：1:00:00"
            r = self.index.match(record(node["id"].split("#")[0] + ".bin", preview))
            self.assertEqual(r["nodeId"], node["id"])
            count += 1
        self.assertEqual(count, 140)

    def test_distinguish_repeated_choices_and_reject_partial(self):
        path = "2nd/609_12_21"
        self.assertIsNone(self.index.match(record(path, "≪选项≫\n吻她"))["nodeId"])
        for i, other in enumerate(("不吻她", "还是不吻她", "只能吻她"), start=1):
            r = self.index.match(record(path, f"≪选项≫\n吻她\n{other}"))
            self.assertEqual(r["nodeId"], f"{path}#{i}")

    def test_dialogue_immediately_before_each_multi_menu(self):
        count = 0
        for path, nodes in self.index.by_path.items():
            if len(nodes) < 2:
                continue
            text, j = "", 0
            for _, op, raw in instructions(self.blocks[path]):
                if op == 0x50 and normalize(raw):
                    text = raw
                if op == 0x54:
                    r = self.index.match(record(path, text))
                    self.assertEqual(r["nodeId"], nodes[j]["id"], (path, j))
                    self.assertEqual(r["confidence"], "中")
                    count += 1
                    j += 1
        self.assertEqual(count, 20)

    def test_story_scene_and_map(self):
        path = "1st/day02_RINNE0"
        preview = "日期：６月２７日　周二\n\n殿町\n「噢！　不愧是袋棍球部！　真吸引目光啊！」\n\n游玩时间：1:00:00"
        r = self.index.match(record(path, preview))
        self.assertEqual(r["nodeId"], path + "#scene")
        self.assertEqual(r["preview"], preview)
        self.assertIsNone(self.index.match(record("1st/day02_TOUKA0", preview))["nodeId"])
        r = self.index.match(record("1st/day01_mp1", "≪地图移动≫"))
        self.assertEqual(r["nodeId"], "1st/day01_mp1#0")
        self.assertIsNone(self.index.match(record("missing", "≪地图移动≫"))["nodeId"])

    def test_cheer_split_and_rejoin(self):
        nodes = {n["id"]: n for n in self.nodes}
        question = nodes["1st/day02_01a#0"]
        for opt, who in zip(question["items"], ("TOUKA", "ORIGAMI", "RINNE"), strict=True):
            self.assertEqual(opt["to"], f"1st/day02_{who}0#scene")
            self.assertEqual(nodes[opt["to"]]["next"], ["1st/day02_01b#scene"])
        self.assertEqual(nodes["1st/day02_01b#scene"]["next"], ["1st/day02_mp1#0"])
        for n in self.nodes:
            self.assertFalse(set(n["parents"] + n["next"]) - nodes.keys())

    def test_personal_endings_use_separate_counters(self):
        for actor, expected in enumerate((4, 4, 3, 4, 4, 3, 4), start=1):
            rows = [n for n in self.nodes if n["id"].startswith(f"2nd/60{actor}_")
                    and "endingThreshold" in n]
            self.assertEqual({n["endingThreshold"] for n in rows}, {expected})
            for n in rows:
                self.assertEqual({v["endingPoint"] for v in n["items"]}, {0, 1})
                self.assertTrue(all("points" not in v for v in n["items"]))

    def test_snapshot_update_and_partial_write(self):
        with TemporaryDirectory(dir=Path.cwd()) as root:
            feed = PreviewFeed(root, self.index)
            path = Path(root)/"saves.json"
            first = record("1st/day01_mp1", "≪地图移动≫")
            path.write_text(json.dumps([first]), encoding="utf-8-sig")
            feed.refresh()
            snap = Path(root)/"app"/"saves.js"
            report = Path(root)/"output"/"存档匹配核对表.csv"
            self.assertIn("1st/day01_mp1#0", report.read_text(encoding="utf-8-sig"))
            self.assertFalse((Path(root)/report.name).exists())
            self.assertFalse((Path(root)/"saves.js").exists())
            original = snap.read_bytes()
            for invalid in ("[", "{}", json.dumps([first, first])):
                path.write_text(invalid, encoding="utf-8")
                self.assertIn("warning", feed.refresh())
                self.assertEqual(snap.read_bytes(), original)
            path.write_text("[]", encoding="utf-8")
            self.assertEqual(feed.refresh()["records"], [])
            self.assertNotEqual(snap.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
