"""Release packaging and launcher checks without touching game state."""
from contextlib import ExitStack
import hashlib
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import build_guide as guide
import desktop
import package_windows
import watch_saves
from build_guide import read_index, render_guide
from live_server import LiveHandler
from package_windows import bundled_files, tcl_tk_license
from runtime_paths import (GAME_NAME, SCRIPT, ScriptUnavailable, detect_game,
                           read_paths, read_script, script_path)


class DesktopTests(unittest.TestCase):
    def launcher(self):
        # No Tk display, host registry, or game files required on the CI runner.
        launcher = desktop.Launcher.__new__(desktop.Launcher)
        launcher.prepared, launcher.services = False, {}
        launcher.session = "test-session"
        launcher.paths = {name: Mock() for name in ("SCRIPT_PCK", "SAVES")}
        launcher.buttons = {name: Mock() for name in ("guide", "live", "assistant")}
        launcher.script_status, launcher.status, launcher.sync = Mock(), Mock(), Mock()
        return launcher

    def test_script_selection_validation_and_persistence(self):
        with TemporaryDirectory() as tmp, ExitStack() as stack:
            root = Path(tmp)
            settings = root / "手册数据/paths.json"
            (root / "paths.json").write_text(json.dumps({"GAME": tmp, "SAVES": tmp}), encoding="utf8")
            stack.enter_context(patch.multiple("runtime_paths", SETTINGS=settings, ROOT=root, APP_DIR=root))
            stack.enter_context(patch.object(desktop, "SETTINGS", settings))
            config = read_paths()
            self.assertEqual(script_path(config), root / SCRIPT)
            stack.enter_context(patch.multiple(guide, PATHS=config, SCRIPT_FILE=script_path(config)))
            good = root / "独立 中文剧本.pck"
            good.write_bytes(b"synthetic")
            digest = hashlib.sha256(good.read_bytes()).hexdigest()
            (root / "prm_map.json").write_text(json.dumps({"metadata": {"pck_sha256": digest}}))
            bad = root / "other.pck"
            bad.write_bytes(b"other")
            with self.assertRaisesRegex(ScriptUnavailable, "未找到"):
                read_script(root / SCRIPT)
            with self.assertRaisesRegex(ScriptUnavailable, "版本不匹配"):
                read_script(bad)
            launcher = self.launcher()
            stack.enter_context(patch("desktop.filedialog.askopenfilename", side_effect=[str(good), str(bad), ""]))
            show_error = stack.enter_context(patch("desktop.messagebox.showerror"))
            launcher.choose("SCRIPT_PCK")
            self.assertEqual(read_paths(), {"SCRIPT_PCK": good, "SAVES": root})
            self.assertEqual(script_path(read_paths()), good)
            launcher.buttons["live"].configure.assert_called_with(state="normal")
            launcher.choose("SCRIPT_PCK")
            launcher.choose("SCRIPT_PCK")
            show_error.assert_called_once()
            self.assertEqual(guide.SCRIPT_FILE, good)
            self.assertEqual(read_paths()["SCRIPT_PCK"], good)
            (root / SCRIPT).parent.mkdir(parents=True)
            (root / SCRIPT).write_bytes(good.read_bytes())
            with patch("desktop.filedialog.askdirectory", return_value=tmp):
                launcher.choose("GAME")
            self.assertEqual(read_paths(), {"GAME": root, "SAVES": root})
            with patch("runtime_paths.detect_game", return_value=root):
                launcher.choose("AUTO")
            self.assertEqual(read_paths(), {"SAVES": root})
            self.assertEqual(guide.SCRIPT_FILE, root / SCRIPT)

    def test_offline_fallback_keeps_previous_session_and_can_reconfigure(self):
        with TemporaryDirectory() as tmp, ExitStack() as stack:
            root = Path(tmp)
            script = root / "missing.pck"
            output = root / "offline.html"
            synced = root / "guide.html"
            synced.write_bytes(b"previous")
            stack.enter_context(patch.multiple(guide, ROOT=root, SCRIPT_FILE=script, OUT=synced,
                                               PORTABLE_OUT=output))
            stack.enter_context(patch("build_guide.scan_metadata", side_effect=AssertionError))
            stack.enter_context(patch("watch_saves.SaveWatcher", side_effect=AssertionError))
            stack.enter_context(patch("desktop.publish", side_effect=AssertionError))
            launcher = self.launcher()
            for state in ("missing", "wrong version"):
                if state == "wrong version":
                    script.write_bytes(b"unsupported")
                self.assertEqual(launcher.prepare(), output)
                self.assertFalse(launcher.prepared)
                for name in ("assistant", "live"):
                    launcher.buttons[name].configure.assert_called_with(state="disabled")
                page = output.read_text(encoding="utf8")
                self.assertNotIn(launcher.session, page)
                self.assertIn('"previewScript":null', page)
                self.assertEqual(synced.read_bytes(), b"previous")
                self.assertFalse((root / "saves.json").exists())
                self.assertFalse((root / "app/saves.js").exists())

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
        self.assertEqual([p.name for p, d in files if d == "app"], ["prm_map.json", "portable_index.json"])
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
        with patch("build_guide.index_digest", return_value="modified"):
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

    def test_include_key_validation_and_zip_packaging(self):
        with TemporaryDirectory() as tmp, ExitStack() as stack:
            root = Path(tmp)
            fake_key = b"K" * 0x2000
            fake_hash = hashlib.sha256(fake_key).hexdigest()
            key_file = root / "hadp_key_full.bin"
            key_file.write_bytes(fake_key)
            bad_file = root / "bad.bin"
            bad_file.write_bytes(b"wrong")
            wrong_hash_file = root / "wrong_hash.bin"
            wrong_hash_file.write_bytes(b"X" * 0x2000)
            stack.enter_context(patch.object(watch_saves, "KEY_HASH", fake_hash))
            self.assertEqual(watch_saves.load_key_file(key_file), fake_key)
            for invalid in (bad_file, wrong_hash_file):
                with self.assertRaisesRegex(ValueError, "校验失败"):
                    watch_saves.load_key_file(invalid)
            with self.assertRaises(FileNotFoundError):
                watch_saves.load_key_file(root / "missing.bin")

            # Verify launcher status text reflects missing / valid / invalid key.
            with patch.object(watch_saves, "KEY_DIRS", (root / "empty",)):
                self.assertIn("放置已有的 hadp_key_full.bin", desktop.Launcher.key_hint())
            with patch.object(watch_saves, "KEY_DIRS", (root,)):
                self.assertIn("已检测到 hadp_key_full.bin", desktop.Launcher.key_hint())
            bad_dir = root / "bad_dir"
            bad_dir.mkdir()
            (bad_dir / "hadp_key_full.bin").write_bytes(b"wrong")
            with patch.object(watch_saves, "KEY_DIRS", (bad_dir,)):
                self.assertIn("无法使用 hadp_key_full.bin", desktop.Launcher.key_hint())

            # Verify --include-key writes hadp_key_full.bin only to ZIP root, never offline HTML.
            (root / "docs").mkdir()
            (root / "docs/Windows使用说明.txt").write_text("usage", encoding="utf8")
            py_dir = root / "python"
            py_dir.mkdir()
            (py_dir / "LICENSE.txt").write_text("py-license", encoding="utf8")
            dist_mock = Mock()
            lic_rel = "pyinstaller/licenses/COPYING.txt"
            lic_abs = root / lic_rel
            lic_abs.parent.mkdir(parents=True)
            lic_abs.write_text("pi-license", encoding="utf8")
            dist_mock.files = [lic_rel]
            dist_mock.locate_file.return_value = lic_abs

            def fake_pyinstaller(args, cwd, check):
                dist_dir = Path(args[args.index("--distpath") + 1])
                dist_dir.mkdir(parents=True, exist_ok=True)
                (dist_dir / "DALGuide.exe").write_bytes(b"fake-exe")

            stack.enter_context(patch.object(package_windows, "ROOT", root))
            stack.enter_context(patch.object(package_windows, "distribution", return_value=dist_mock))
            stack.enter_context(patch.object(package_windows, "tcl_tk_license", return_value=b"tk-license"))
            stack.enter_context(patch.object(package_windows.subprocess, "run", side_effect=fake_pyinstaller))
            stack.enter_context(patch.object(package_windows.sys, "base_prefix", str(py_dir)))
            stack.enter_context(patch.object(package_windows.sys, "platform", "win32"))
            stack.enter_context(patch.object(package_windows.platform, "machine", return_value="AMD64"))
            stack.enter_context(patch.object(package_windows.sys, "argv", [
                "package_windows.py", "--from-index", "--include-key", str(key_file)]))
            package_windows.main()

            archive = root / "output/ci/DALGuide-Windows-x64.zip"
            with ZipFile(archive) as z:
                self.assertIn("hadp_key_full.bin", z.namelist())
                self.assertEqual(z.read("hadp_key_full.bin"), fake_key)
                self.assertIn("DALGuide.exe", z.namelist())
            offline_html = (root / "output/ci/DALGuide-Offline.html").read_bytes()
            self.assertNotIn(fake_key, offline_html)

            with patch.object(package_windows.sys, "argv", [
                "package_windows.py", "--refresh-index", "--include-key", str(key_file)]):
                with self.assertRaises(SystemExit):
                    package_windows.main()
