"""Separate bundled read-only resources from the player's persistent files."""
import hashlib
import json
import os
from pathlib import Path
import re
import sys


FROZEN = getattr(sys, "frozen", False)
APP_DIR = Path(sys._MEIPASS) / "app" if FROZEN else Path(__file__).resolve().parent
EXE_DIR = Path(sys.executable).resolve().parent if FROZEN else APP_DIR.parent
ROOT = EXE_DIR / "手册数据" if FROZEN else APP_DIR.parent
SETTINGS = EXE_DIR / "手册数据/paths.json"
KEY_DIRS = (EXE_DIR, ROOT) if FROZEN else (ROOT, APP_DIR, ROOT.parent / "date-a-live-kimi")
MISSING_KEY = ("请将已有的 hadp_key_full.bin 放在 DALGuide.exe 旁。" if FROZEN else
               "请将已有的 hadp_key_full.bin 放在项目根目录或 app 目录。")
GAME_NAME = "DATE A LIVE Rio Reincarnation"
SCRIPT = Path("Data/CHN/Script/Script.pck")
SAVE_FOLDER = Path("Idea Factory/DATE A LIVE  RIO-REINCARNATION")


class ScriptUnavailable(ValueError):
    """Only missing, inaccessible or mismatched game data permits offline fallback."""


def read_script(path):
    """Check the exact bytes used by the index, including manually selected files."""
    try:
        archive = path.read_bytes()
    except FileNotFoundError as exc:
        raise ScriptUnavailable("未找到 Script.pck。") from exc
    except OSError as exc:
        raise ScriptUnavailable("无法读取 Script.pck，请检查文件和访问权限。") from exc
    mapping = json.loads((APP_DIR / "prm_map.json").read_text(encoding="utf-8-sig"))
    if hashlib.sha256(archive).hexdigest() != mapping["metadata"]["pck_sha256"]:
        raise ScriptUnavailable("Script.pck 版本不匹配，请选择支持的 Steam 中文版剧本。")
    return archive, mapping


def read_paths():
    # Older source launchers stored paths.json at the repository root.
    path = SETTINGS if FROZEN or SETTINGS.exists() else ROOT / "paths.json"
    try:
        config = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    if not isinstance(config, dict):
        return {}
    return {key: Path(value) for key, value in config.items()
            if key in ("GAME", "SCRIPT_PCK", "SAVES") and isinstance(value, str)
            and "\0" not in value and Path(value).is_absolute()}


def steam_libraries(steam):
    yield steam
    try:
        text = (steam / "steamapps/libraryfolders.vdf").read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        return
    for value in re.findall(r'^\s*"path"\s+"([^"]+)"', text, re.I | re.M):
        folder = Path(value.replace("\\\\", "\\"))
        if folder.is_absolute() and folder != steam:
            yield folder


def windows_path(subkey, field, fallback):
    if os.name == "nt":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey) as key:
                value = winreg.QueryValueEx(key, field)[0]
                if isinstance(value, str) and value:
                    return Path(os.path.expandvars(value))
        except OSError:
            pass
    return fallback


def detect_game():
    steam = windows_path(r"Software\Valve\Steam", "SteamPath",
                         Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Steam")
    unmatched = None
    for library in steam_libraries(steam):
        game = library / "steamapps/common" / GAME_NAME
        if (game / SCRIPT).is_file():
            try:
                read_script(game / SCRIPT)
            except ScriptUnavailable:
                unmatched = unmatched or game
                continue
            return game
    # Show a version error for an installed but unsupported copy.
    return unmatched or steam / "steamapps/common" / GAME_NAME


def script_path(paths):
    return paths.get("SCRIPT_PCK") or (paths.get("GAME") or detect_game()) / SCRIPT


def detect_saves():
    docs = windows_path(r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
                        "Personal", Path.home() / "Documents")
    return docs / SAVE_FOLDER
