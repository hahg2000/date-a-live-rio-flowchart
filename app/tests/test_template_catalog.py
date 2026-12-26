"""Standalone template manager on real script indices and isolated fake saves."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from save_assistant import SaveError, Vault
from template_catalog import TemplateCatalog
from template_store import list_node_copies, read_copy
from tests.test_state_replay import make_save

KEY = bytes((n * 13 + 9) % 256 for n in range(8192))
MAP = "1st/day01_mp1#0"
FIRST = "1st/day03_ORIGAMI1#0"
SECOND = "1st/day03_ORIGAMI1#1"


def sample(catalog, node, slot=1, preview=None, **kwargs):
    n = catalog.nodes[node]
    if preview is None:
        preview = ("≪地图移动≫" if n["kind"] == "map" else
                   "≪选项≫\n" + "\n".join(n["options"]))
    return make_save(slot, KEY, node.partition("#")[0], preview, {}, **kwargs)


class TemplateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        cls.catalog = TemplateCatalog(Path(cls.folder.name), key=KEY)

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.path = root / "Game_000.dat"
        self.path.write_bytes(sample(self.catalog, FIRST))
        self.db = root / "vault.sqlite3"
        self.vault = Vault(root, self.db, self.catalog.nodes, lambda: False, catalog=self.catalog)
        self.act = self.vault.perform

    def test_exact_menu_and_unique_line_replay_in_double_menu(self):
        for node, line in [(FIRST, "折纸跑到哪里去了？"), (SECOND, "「我只是答应考虑一下。")]:
            match = self.catalog.identify(self.path.name, sample(self.catalog, node))
            self.assertEqual(match["target"], node)
            lines, _ = self.catalog.story.dialogue(node.partition("#")[0])
            body = next(text for _, text in lines if line.strip('「').replace('？', '?') in text)
            match = self.catalog.identify(self.path.name, sample(self.catalog, node, preview=body))
            self.assertEqual(match["target"], node, match)
            self.assertTrue(match["lineOffset"])
        result = self.catalog.identify(self.path.name,
                                      sample(self.catalog, SECOND, preview="≪选项≫\n试试看吧"))
        self.assertIsNone(result["target"])

    def test_map_pre_entry_and_checkpoint_integrity(self):
        root = self.catalog.root
        index = root / "checkpoints.json"
        self.addCleanup(index.unlink, missing_ok=True)
        path = root / "checkpoints" / "old.dat"
        path.parent.mkdir(exist_ok=True)
        raw = sample(self.catalog, "1st/day02_01b#scene", 17, "那么……今天要和谁约会呢？")
        path.write_bytes(raw)
        node = "1st/day02_mp1#0"
        entry = dict(id="old", file=path.name, node_id=node,
                     save_sha256=hashlib.sha256(raw).hexdigest())
        index.write_text(json.dumps([entry, dict(entry, file="../old.dat")]))
        self.assertEqual([c["valid"] for c in self.catalog.checkpoints()], [True, False])
        path.write_bytes(raw[:-1])
        self.assertFalse(self.catalog.checkpoints()[0]["valid"])

    def test_batch_rechecks_every_version_and_rolls_back_if_any_changed(self):
        other = self.path.with_name("Game_001.dat")
        other.write_bytes(sample(self.catalog, SECOND, 2))
        items = [dict(id=s["target"], name=s["name"], version=s["version"])
                 for s in self.vault.status()["slots"]]
        other.write_bytes(sample(self.catalog, FIRST, 2))
        with self.assertRaises(SaveError):
            self.act(dict(action="batch", items=items))
        self.assertFalse(list_node_copies(self.db))
        before = self.path.read_bytes()
        for _ in range(2):
            self.act(dict(action="batch", items=items[:1]))
        entries = list_node_copies(self.db)
        self.assertEqual(len(entries), 1)
        self.assertEqual(read_copy(self.db, entries[0])["content"], before)
        self.assertEqual(self.path.read_bytes(), before)
        for wrong in [MAP, SECOND]:
            with self.assertRaises(SaveError):
                self.act(dict(items[0], action="archive", id=wrong, confirm=True))

    def test_capture_only_after_two_stable_samples_and_never_slot_17(self):
        self.act(dict(action="capture", enabled=True))
        tick = self.vault.capture_tick
        tick()
        tick()
        self.assertFalse(list_node_copies(self.db))
        self.path.with_name("Game_016.dat").write_bytes(sample(self.catalog, MAP, 17))
        self.path.write_bytes(b"partial")
        tick()
        self.path.write_bytes(sample(self.catalog, MAP))
        tick()
        self.path.write_bytes(sample(self.catalog, SECOND))
        tick()
        self.assertFalse(list_node_copies(self.db))
        tick()
        tick()
        self.assertEqual([c["node_id"] for c in list_node_copies(self.db)], [SECOND])
        with self.assertRaisesRegex(SaveError, "停止连续捕获"):
            self.act(dict(action="restore"))
        with self.assertRaises(SaveError):
            self.act(dict(action="batch", items=[dict(self.vault.status()["slots"][1], id=MAP)]))
        self.act(dict(action="capture", enabled=False))
        self.path.write_bytes(sample(self.catalog, FIRST))
        tick()
        tick()
        self.assertEqual(len(list_node_copies(self.db)), 1)

    def test_pending_copy_survives_slot_reuse_without_becoming_a_template(self):
        self.act(dict(action="capture", enabled=True))
        raw = sample(self.catalog, SECOND, preview="≪选项≫\n试试看吧")
        self.path.write_bytes(raw)
        self.vault.capture_tick()
        self.vault.capture_tick()
        self.path.write_bytes(sample(self.catalog, MAP))
        c = self.act(dict(action="capture", enabled=False))["copies"][0]
        self.assertEqual(c["kind"], "pending")
        self.assertFalse(list_node_copies(self.db))
        request = dict(action="archive", id=SECOND, digest=c["digest"], copyId=c["copyId"])
        with self.assertRaises(SaveError):
            self.act(request)
        self.act(dict(request, confirm=True))
        self.assertEqual(read_copy(self.db, list_node_copies(self.db)[0])["content"], raw)
        self.assertEqual(self.path.read_bytes(), sample(self.catalog, MAP))

    def test_single_capture_requires_the_selected_node_and_stops(self):
        for expected, actual, kind in [(MAP, MAP, "node"), (FIRST, SECOND, "pending")]:
            self.act(dict(action="capture", enabled=True, id=expected, note="等下次"))
            self.path.write_bytes(sample(self.catalog, actual))
            self.vault.capture_tick()
            self.vault.capture_tick()
            state = self.vault.status()
            self.assertFalse(state["capturing"])
            self.assertEqual(state["copies"][0]["kind"], kind)
            self.assertEqual(state["copies"][0]["note"], "等下次")
        self.assertEqual([c["node_id"] for c in list_node_copies(self.db)], [MAP])

    def test_single_capture_does_not_choose_between_simultaneous_updates(self):
        self.act(dict(action="capture", enabled=True, id=MAP))
        self.path.write_bytes(sample(self.catalog, MAP))
        self.path.with_name("Game_001.dat").write_bytes(sample(self.catalog, SECOND, 2))
        self.vault.capture_tick()
        self.assertFalse(self.vault.status()["capturing"])
        self.assertFalse(list_node_copies(self.db))

    def test_conflicting_legacy_binding_is_flagged_and_can_be_copied(self):
        self.vault.put(MAP, self.vault.read(self.path.name), "旧副本", "node")
        old = self.vault.status()["copies"][0]
        self.assertFalse(old["valid"])
        self.assertEqual(old["target"], FIRST)
        copies = self.act(dict(action="archive", id=FIRST, copyId=old["copyId"],
                               digest=old["digest"], confirm=True))["copies"]
        self.assertTrue(copies[0]["valid"])
        self.assertEqual(copies[1], old)
