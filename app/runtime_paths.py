"""Separate bundled read-only resources from the player's persistent files."""
import os
from pathlib import Path
import re
import sys


FROZEN = getattr(sys, "frozen", False)
APP_DIR = Path(sys._MEIPASS) / "app" if FROZEN else Path(__file__).resolve().parent
EXE_DIR = Path(sys.executable).resolve().parent if FROZEN else APP_DIR.parent
ROOT = EXE_DIR / "手册数据" if FROZEN else APP_DIR.parent
KEY_DIRS = (EXE_DIR, ROOT) if FROZEN else (ROOT, APP_DIR, ROOT.parent / "date-a-live-kimi")
MISSING_KEY = ("请将已有的 hadp_key_full.bin 放在 DALGuide.exe 旁。" if FROZEN else
               "请将已有的 hadp_key_full.bin 放在项目根目录或 app 目录。")
GAME_NAME = "DATE A LIVE Rio Reincarnation"
SCRIPT = Path("Data/CHN/Script/Script.pck")
SAVE_FOLDER = Path("Idea Factory/DATE A LIVE  RIO-REINCARNATION")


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
    for library in steam_libraries(steam):
        game = library / "steamapps/common" / GAME_NAME
        if (game / SCRIPT).is_file():
            return game
    return steam / "steamapps/common" / GAME_NAME


def detect_saves():
    docs = windows_path(r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
                        "Personal", Path.home() / "Documents")
    return docs / SAVE_FOLDER
