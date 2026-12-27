"""Release packaging and launcher checks without touching game state."""
from contextlib import ExitStack
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import desktop
from build_guide import render_guide
from live_server import LiveHandler
from package_windows import bundled_files, read_index, tcl_tk_license
from runtime_paths import GAME_NAME, SCRIPT, detect_game


class DesktopTests(unittest.TestCase):
    def test_tk_license_layouts(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "DLLs").mkdir()
            for dll, name in (("tcl90.dll", "tcl"), ("tcl9tk90.dll", "tk")):
                with ZipFile(root / "DLLs" / dll, "w") as archive:
                    archive.writestr(f"{name}_library/license.terms", name)
            self.assertEqual(tcl_tk_license(root), b"tcl\r\n\r\ntk")
            notice = root / "tcl/tk8.6/license.terms"
            notice.parent.mkdir(parents=True)
            notice.write_bytes(b"on disk")
            self.assertEqual(tcl_tk_license(root), b"on disk")

    def test_secondary_steam_library_and_unicode_folder(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "steamapps").mkdir()
            library = root / "第二个 Steam 库"
            target = library / "steamapps/common" / GAME_NAME
            with patch("runtime_paths.windows_path", return_value=root):
                self.assertEqual(detect_game(), root / "steamapps/common" / GAME_NAME)
                (target / SCRIPT).parent.mkdir(parents=True)
                (target / SCRIPT).touch()
                (root / "steamapps/libraryfolders.vdf").write_text(
                    '"path"\t' + json.dumps(str(library), ensure_ascii=False), encoding="utf-8")
                self.assertEqual(detect_game(), target)

    def test_release_assets_are_static(self):
        files = list(bundled_files())
        self.assertTrue(all(p.is_file() for p, _ in files))
        self.assertEqual([p.name for p, d in files if d == "app"], ["prm_map.json"])
        web = [p.name for p, d in files if d == "app/web"]
        self.assertNotIn("saves.js", web)
        for name in ("guide.template", "assistant.html", "assistant.js", "tokens.css",
                     "live.js", "checkpoints.js", "patch.js", "synthesize.js"):
            self.assertIn(name, web)

    def test_offline_index_needs_no_player_files(self):
        with patch("build_guide.load_story", side_effect=AssertionError), \
                patch("build_guide.scan_metadata", side_effect=AssertionError):
            index = read_index()
            page = render_guide(index, session="private-test-session")
        self.assertEqual({n["game"] for n in index["nodes"]}, {1, 2, 3})
        self.assertFalse(index["transitionDag"]["unsupported"])
        self.assertIn('"saves":[]', page)
        self.assertIn('"previewScript":null', page)
        for token in ("private-test-session", "app/saves.js", "127.0.0.1:", "/*DATA*/", "/*atlas.js*/"):
            self.assertNotIn(token, page)
        with patch("package_windows.index_digest", return_value="modified"):
            with self.assertRaisesRegex(ValueError, "--refresh-index"):
                read_index()

    def test_packaged_service_requires_the_current_session(self):
        with ExitStack() as stack:
            server = stack.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), LiveHandler))
            server.session = "session-for-test"
            server.monitor = unittest.mock.Mock()
            server.monitor.poll.return_value = {"state": "idle"}
            desktop.serve(stack, server)
            base = f"http://127.0.0.1:{server.server_port}"
            for method, path in (("GET", "/live"), ("GET", "/checkpoints"),
                                 ("POST", "/checkpoint/restore")):
                for headers in ({}, {"X-Live-Session": "expired"}):
                    with self.assertRaises(HTTPError) as error:
                        urlopen(Request(base + path, headers=headers, method=method), timeout=3)
                    self.assertEqual(error.exception.code, 403)
                    error.exception.close()
            server.monitor.poll.assert_not_called()
            with urlopen(Request(base + "/live", method="OPTIONS"), timeout=3) as response:
                self.assertIn("X-Live-Session", response.headers["Access-Control-Allow-Headers"])
            with urlopen(Request(base + "/live", headers={"X-Live-Session": server.session,
                                                           "Origin": "null"}), timeout=3) as response:
                self.assertEqual(json.load(response), {"state": "idle"})
