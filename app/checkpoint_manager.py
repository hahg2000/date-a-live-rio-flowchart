"""Auto-checkpoint (Plan B) and transfer-slot restore engine for live_server.py.

Zero memory writes.  New checkpoints are produced by a fixed keyboard macro
(I -> L -> L -> Left -> L -> K, one second apart) that writes only the dedicated
transfer slot Game_016.dat (#017).  Restore only backs up and atomically
overwrites that same Game_016.dat; System.dat and Game_000..015.dat are never
written.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
from datetime import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import re
import struct
import sys
import tempfile
import threading
import time

APP_DIR = Path(__file__).resolve().parent
ROOT = APP_DIR.parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from build_guide import SAVES
from live_probe import FLAG_BITS
from save_metadata import HEADER, SIZE as SAVE_SIZE
from watch_saves import decode, flags, load_addresses, load_key, text_at

CONFIG_NAME = "checkpoint_config.json"
TARGETS_NAME = "checkpoint_targets.json"
INDEX_NAME = "checkpoints.json"
CHECKPOINT_DIR_NAME = "checkpoints"
LAST_BACKUP_NAME = "_last_before_restore.dat"
CALIBRATING_NAME = ".checkpoint_calibrating"
ENTRY = 0x3C
SAVE_SUFFIX = ".dat"
SAFE_FILE = re.compile(r"^[A-Za-z0-9_.-]+\.dat$")
GAME_FILE = re.compile(r"^Game_([0-9]{3})\.dat$", re.I)
TRANSFER_SLOT = 17
TRANSFER_NAME = "Game_016.dat"
MIN_RESTORE_COOLDOWN = 3.0
DEFAULT_WAIT_SECONDS = 2.5
DEFAULT_KEY_INTERVAL_MS = 1000
DEFAULT_KEY_HOLD_MS = 60
SAVE_KEY_SEQUENCE = (
    ("I", 0x49),
    ("L", 0x4C),
    ("L", 0x4C),
    ("左方向键", 0x25),
    ("L", 0x4C),
    ("K", 0x4B),
)
KEYEVENTF_SCANCODE = 0x0008

DEFAULT_CONFIG = {
    "version": 3,
    "transfer_slot": TRANSFER_SLOT,
    "transfer_slot_path": "",
    "key_interval_ms": DEFAULT_KEY_INTERVAL_MS,
    "key_hold_ms": DEFAULT_KEY_HOLD_MS,
    "auto_enabled": False,
    "map_mode": "auto",                 # auto: try map, fall back to Mes; mes: always Mes; map: map only
    "restore_cooldown_seconds": 4.0,    # never below 3 seconds
    "wait_seconds": DEFAULT_WAIT_SECONDS,
    "map_fallback_targets": [],
    "calibrated_at": "",
}


class CheckpointError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.message = message
        self.status = status


class CheckpointNotFound(CheckpointError):
    def __init__(self, message="没有找到该检查点。"):
        super().__init__(message, 404)


class CheckpointConflict(CheckpointError):
    def __init__(self, message):
        super().__init__(message, 409)


class MacroAborted(CheckpointError):
    def __init__(self, message):
        super().__init__(message, 409)


# ---------------------------------------------------------------------------
# Config / save decoding / targets


def default_slot_path():
    return str(Path(SAVES) / TRANSFER_NAME)


def default_config():
    config = json.loads(json.dumps(DEFAULT_CONFIG))
    config["transfer_slot_path"] = default_slot_path()
    return config


def _normalize_config(config):
    config["version"] = 3
    config["transfer_slot"] = TRANSFER_SLOT
    path = config.get("transfer_slot_path")
    if not isinstance(path, str) or not path.strip():
        path = default_slot_path()
    config["transfer_slot_path"] = os.path.expanduser(path.strip())
    try:
        interval = int(config.get("key_interval_ms", DEFAULT_KEY_INTERVAL_MS))
    except (TypeError, ValueError):
        interval = DEFAULT_KEY_INTERVAL_MS
    config["key_interval_ms"] = min(5000, max(50, interval))
    try:
        hold = int(config.get("key_hold_ms", DEFAULT_KEY_HOLD_MS))
    except (TypeError, ValueError):
        hold = DEFAULT_KEY_HOLD_MS
    config["key_hold_ms"] = min(1000, max(10, hold))
    try:
        cooldown = float(config.get("restore_cooldown_seconds", 4.0))
    except (TypeError, ValueError):
        cooldown = 4.0
    config["restore_cooldown_seconds"] = max(MIN_RESTORE_COOLDOWN, cooldown)
    try:
        wait = float(config.get("wait_seconds", DEFAULT_WAIT_SECONDS))
    except (TypeError, ValueError):
        wait = DEFAULT_WAIT_SECONDS
    config["wait_seconds"] = min(10.0, max(0.3, wait))
    if config.get("map_mode") not in ("auto", "mes", "map"):
        config["map_mode"] = "auto"
    if not isinstance(config.get("map_fallback_targets"), list):
        config["map_fallback_targets"] = []
    config["map_fallback_targets"] = [str(x) for x in config["map_fallback_targets"] if isinstance(x, str)]
    config["auto_enabled"] = bool(config.get("auto_enabled", False))
    if not isinstance(config.get("calibrated_at"), str):
        config["calibrated_at"] = ""
    return config


def load_config(path):
    path = Path(path)
    config = default_config()
    if not path.exists():
        return config
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return config
    if isinstance(raw, dict):
        for key in config:
            if key in raw:
                config[key] = raw[key]
    return _normalize_config(config)


def save_config(path, config):
    data = json.dumps(_normalize_config(config), ensure_ascii=False, indent=2) + "\n"
    _atomic_write(Path(path), data.encode("utf-8"))


def calibrated_steps(config):
    """Kept for compatibility: the fixed key sequence needs no coordinate calibration."""
    return bool(SAVE_KEY_SEQUENCE)


def transfer_path(config):
    """Only Game_016.dat (#017) is ever allowed as the transfer slot."""
    if config.get("transfer_slot") != TRANSFER_SLOT:
        raise CheckpointError("中转槽配置必须为 #017（transfer_slot = 17）。")
    path = Path(config.get("transfer_slot_path") or default_slot_path())
    if path.name.lower() != TRANSFER_NAME.lower():
        raise CheckpointError("中转槽文件必须为 Game_016.dat；拒绝写入 Game_000~015 或 System.dat。")
    if path.name.lower() == "system.dat":
        raise CheckpointError("拒绝写入 System.dat。")
    if path.exists() and path.is_symlink():
        raise CheckpointError("中转槽路径是符号链接，已拒绝。")
    return path


def save_header(data):
    """Parse and verify an ordinary HADP *2 save header."""
    if len(data) != SAVE_SIZE or data[:4] != b"HADP":
        raise CheckpointError("存档大小或 HADP 魔数不匹配。")
    tag, declared, version, slot, year_month, day, _pad, hour, minute, second = HEADER.unpack_from(data)
    if tag != b"HADP" or declared != SAVE_SIZE or version != 2:
        raise CheckpointError("存档头版本或声明长度不匹配。")
    try:
        saved_at = datetime(year_month & 0xFFF, year_month >> 12, day, hour, minute, second).isoformat(" ")
    except ValueError:
        saved_at = None
    return {"slot": slot, "saved_at": saved_at}


def slot_from_filename(name):
    match = GAME_FILE.fullmatch(str(name))
    return int(match[1]) + 1 if match else None


def decode_save(data, key, addresses):
    header = save_header(data)
    plain = decode(data, key)
    script = text_at(plain, 0x1DF0, 0x1E30).strip()
    if not script or any(plain[-24:]):
        raise ValueError("存档剧本名或尾部校验失败")
    preview = text_at(plain, 0xC0, 0x3E4)
    prm = {str(i): struct.unpack_from("<i", plain, addr)[0] for i, addr in addresses.items()}
    local = flags(plain, 0x11B0, FLAG_BITS - 1, 0x1210)
    return {
        "slot": header["slot"],
        "saved_at": header["saved_at"],
        "script": script,
        "preview": preview,
        "prm": prm,
        "flags_8100": local,
    }


def checkpoint_state_hash(prm, flags_8100):
    """sha256(prm + flags_8100) with a stable canonical encoding."""
    prm = prm or {}
    ordered = {str(k): int(prm[k]) for k in sorted(prm, key=lambda x: int(x))}
    left = json.dumps(ordered, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
    right = json.dumps([int(v) for v in (flags_8100 or [])], separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(left + right).hexdigest()


def _atomic_write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(dir=path.parent, prefix=".dal-cp-", suffix=".tmp")
    temp = Path(temp_name)
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        if temp.read_bytes() != data:
            raise OSError("写入校验失败")
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def file_fingerprint(path):
    path = Path(path)
    try:
        stat = path.stat()
        data = path.read_bytes()
    except OSError:
        return None
    return stat.st_mtime_ns, len(data), hashlib.sha256(data).hexdigest()


def wait_for_transfer_update(path, before, timeout, sleep=time.sleep, clock=time.monotonic):
    """Poll Game_016.dat for a stable valid HADP save whose slot is exactly 17.

    Returns (data, None, None) or (None, failure_code, observed_slot).
    failure_code is 'unchanged', 'invalid', or 'slot'.
    """
    deadline = clock() + timeout
    changed = False
    last_valid = None
    last_mtime = None
    wrong_data = None
    wrong_mtime = None
    observed_slot = None
    while clock() < deadline:
        sleep(0.05)
        try:
            stat = Path(path).stat()
            data = Path(path).read_bytes()
        except OSError:
            continue
        current = (stat.st_mtime_ns, len(data), hashlib.sha256(data).hexdigest())
        if before is None or current != before:
            changed = True
        if not changed or len(data) != SAVE_SIZE or data[:4] != b"HADP":
            continue
        try:
            header = save_header(data)
        except CheckpointError:
            last_valid = None
            continue
        if header["slot"] != TRANSFER_SLOT:
            observed_slot = header["slot"]
            if wrong_data == data and wrong_mtime == stat.st_mtime_ns:
                return None, "slot", observed_slot
            wrong_data, wrong_mtime = data, stat.st_mtime_ns
            continue
        if last_valid == data and last_mtime == stat.st_mtime_ns:
            return data, None, None
        last_valid, last_mtime = data, stat.st_mtime_ns
    if not changed:
        return None, "unchanged", None
    if observed_slot is not None:
        return None, "slot", observed_slot
    return None, "invalid", None


class TargetBook:
    """Lookup live rows against checkpoint_targets.json triggers."""

    def __init__(self, targets):
        self.targets = list(targets)
        self.by_id = {t["target_id"]: t for t in self.targets}
        self.choice_by_anchor = {}
        self.choice_by_code = {}
        self.map_by_script = {}
        self.fallback_by_anchor = {}
        self.fallback_by_code = {}
        for target in self.targets:
            if target.get("type") == "map":
                self.map_by_script[target["script"]] = target
                for item in target.get("fallback_triggers") or []:
                    anchor = (item["script"], item.get("trigger_kind", "Mes"), item["anchor_offset"])
                    self.fallback_by_anchor[anchor] = target
                    self.fallback_by_code[(item["script"], item["trigger_off"])] = target
            else:
                anchor = (target["script"], target.get("trigger_kind", "Mes"), target["anchor_offset"])
                self.choice_by_anchor[anchor] = target
                self.choice_by_code[(target["script"], target["trigger_off"])] = target

    def find(self, row):
        if not isinstance(row, dict):
            return None, None
        script = row.get("script")
        anchor = row.get("anchor") if isinstance(row.get("anchor"), dict) else {}
        kind = anchor.get("kind")
        offset = anchor.get("offset")
        code_off = row.get("code_off")
        target = self.map_by_script.get(script)
        if target:
            return target, "map"
        if isinstance(offset, int):
            target = self.choice_by_anchor.get((script, kind, offset))
            if target:
                return target, "primary"
        if code_off is not None:
            target = self.choice_by_code.get((script, code_off))
            if target:
                return target, "primary"
        if isinstance(offset, int):
            target = self.fallback_by_anchor.get((script, kind, offset))
            if target:
                return target, "fallback"
        if code_off is not None:
            target = self.fallback_by_code.get((script, code_off))
            if target:
                return target, "fallback"
        return None, None


def load_targets(path):
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"缺少 {path.name}，请先运行 app/build_checkpoint_targets.py")
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    items = data.get("targets") if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise ValueError("checkpoint_targets.json 格式错误")
    return TargetBook(items)


# ---------------------------------------------------------------------------
# Win32 window checks and deterministic keyboard macro


VK_ESCAPE = 0x1B
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
INPUT_KEYBOARD = 1
GA_ROOT = 2
SW_RESTORE = 9
EXTENDED_VKS = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E}


class _MOUSEINPUT(ctypes.Structure):
    # Kept so sizeof(_INPUT) matches the Win32 INPUT union (40 bytes on x64).
    _fields_ = [
        ("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_void_p),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_void_p),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("union", _INPUTUNION)]


class WindowsInput:
    """Foreground checks and SendInput keyboard primitives."""

    def __init__(self):
        self.ok = os.name == "nt"
        self.user32 = ctypes.WinDLL("user32", use_last_error=True) if self.ok else None
        self.kernel32 = ctypes.WinDLL("kernel32", use_last_error=True) if self.ok else None
        if not self.ok:
            return
        u = self.user32
        u.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
        u.FindWindowW.restype = wintypes.HWND
        u.GetForegroundWindow.restype = wintypes.HWND
        u.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        u.GetAncestor.restype = wintypes.HWND
        u.IsWindowVisible.argtypes = [wintypes.HWND]
        u.IsWindowVisible.restype = wintypes.BOOL
        u.IsIconic.argtypes = [wintypes.HWND]
        u.IsIconic.restype = wintypes.BOOL
        u.ShowWindowAsync.argtypes = [wintypes.HWND, ctypes.c_int]
        u.ShowWindowAsync.restype = wintypes.BOOL
        u.SetForegroundWindow.argtypes = [wintypes.HWND]
        u.SetForegroundWindow.restype = wintypes.BOOL
        u.BringWindowToTop.argtypes = [wintypes.HWND]
        u.BringWindowToTop.restype = wintypes.BOOL
        u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        u.GetWindowThreadProcessId.restype = wintypes.DWORD
        u.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
        u.AttachThreadInput.restype = wintypes.BOOL
        u.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        u.GetAsyncKeyState.argtypes = [ctypes.c_int]
        u.GetAsyncKeyState.restype = ctypes.c_short
        u.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_INPUT), ctypes.c_int]
        u.SendInput.restype = wintypes.UINT
        u.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
        u.MapVirtualKeyW.restype = wintypes.UINT
        self.kernel32.GetCurrentThreadId.argtypes = []
        self.kernel32.GetCurrentThreadId.restype = wintypes.DWORD
        try:
            u.SwitchToThisWindow.argtypes = [wintypes.HWND, wintypes.BOOL]
            u.SwitchToThisWindow.restype = None
        except AttributeError:
            pass
        try:
            self._enum_callback_type = ctypes.WINFUNCTYPE(
                wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
            u.EnumWindows.argtypes = [self._enum_callback_type, wintypes.LPARAM]
            u.EnumWindows.restype = wintypes.BOOL
        except Exception:
            self._enum_callback_type = None

    def _require(self):
        if not self.ok:
            raise CheckpointError("自动检查点键盘宏仅支持 Windows。")

    def game_window(self):
        self._require()
        u = self.user32
        hwnd = u.FindWindowW("Date A Live RR", None)
        if hwnd and u.IsWindowVisible(hwnd):
            return hwnd
        found = []
        callback_type = self._enum_callback_type
        if callback_type is None:
            callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        @callback_type
        def visit(window, _):
            if not u.IsWindowVisible(window):
                return True
            buf = ctypes.create_unicode_buffer(256)
            u.GetWindowTextW(window, buf, len(buf))
            if buf.value.startswith("Date A Live: Rio Reincarnation"):
                found.append(window)
                return False
            return True

        u.EnumWindows(visit, 0)
        return found[0] if found else None

    def foreground(self):
        self._require()
        return self.user32.GetForegroundWindow()

    def root(self, hwnd):
        self._require()
        return self.user32.GetAncestor(hwnd, GA_ROOT) or hwnd

    def is_game_foreground(self):
        if not self.ok:
            return False
        hwnd = self.game_window()
        if not hwnd:
            return False
        front = self.user32.GetForegroundWindow()
        return bool(front) and self.root(front) == self.root(hwnd)

    def focus(self, hwnd, sleep=time.sleep):
        self._require()
        u = self.user32
        if u.IsIconic(hwnd):
            u.ShowWindowAsync(hwnd, SW_RESTORE)
            sleep(0.12)
        u.SetForegroundWindow(hwnd)
        sleep(0.08)
        if self.root(u.GetForegroundWindow()) == self.root(hwnd):
            return True
        current = self.kernel32.GetCurrentThreadId()
        target_thread = u.GetWindowThreadProcessId(hwnd, None)
        front = u.GetForegroundWindow()
        front_thread = u.GetWindowThreadProcessId(front, None) if front else 0
        attached = []
        if target_thread:
            attached.append(u.AttachThreadInput(current, target_thread, True))
        if front_thread:
            attached.append(u.AttachThreadInput(current, front_thread, True))
        try:
            u.BringWindowToTop(hwnd)
            u.SetForegroundWindow(hwnd)
            try:
                u.SwitchToThisWindow(hwnd, True)
            except AttributeError:
                pass
            sleep(0.12)
        finally:
            for thread_id in (target_thread, front_thread):
                if thread_id:
                    u.AttachThreadInput(current, thread_id, False)
        return self.root(u.GetForegroundWindow()) == self.root(hwnd)

    def _send_key(self, vk, flags):
        scan = self.user32.MapVirtualKeyW(int(vk), 0)
        if scan == 0:
            raise CheckpointError(f"无法获取按键 {vk:#x} 的扫描码。")
        entry = _INPUT(type=INPUT_KEYBOARD)
        entry.union.ki = _KEYBDINPUT(
            0, int(scan), int(flags) | KEYEVENTF_SCANCODE, 0, None
        )
        if self.user32.SendInput(1, ctypes.byref(entry), ctypes.sizeof(_INPUT)) != 1:
            err = ctypes.get_last_error()
            raise CheckpointError(f"SendInput 键盘事件发送失败（WinError {err}）。")

    def key_press(self, vk, hold_ms=DEFAULT_KEY_HOLD_MS):
        self._require()
        vk = int(vk)
        try:
            hold = min(1000, max(0, int(hold_ms))) / 1000.0
        except (TypeError, ValueError):
            hold = DEFAULT_KEY_HOLD_MS / 1000.0
        flags = KEYEVENTF_EXTENDEDKEY if vk in EXTENDED_VKS else 0
        self._send_key(vk, flags)
        time.sleep(hold)
        self._send_key(vk, flags | KEYEVENTF_KEYUP)

    def is_key_down(self, vk):
        if not self.ok:
            return False
        return bool(self.user32.GetAsyncKeyState(int(vk)) & 0x8000)

    def escape_down(self):
        return self.is_key_down(VK_ESCAPE)


def run_save_macro(window, config, *, sleep=time.sleep, guard=None, on_step=None):
    """Send the fixed checkpoint key sequence to the transfer slot #017.

    Sequence: I -> L -> L -> Left -> L -> K, one second apart.  Before every key
    press the game must still be foreground and Esc must not be down.  No mouse
    movement or mouse clicks are performed.
    """
    hwnd = window.game_window()
    if not hwnd:
        raise MacroAborted("未找到游戏窗口，无法执行键盘宏。")
    try:
        interval_ms = min(5000, max(50, int(config.get(
            "key_interval_ms", DEFAULT_KEY_INTERVAL_MS))))
    except (TypeError, ValueError):
        interval_ms = DEFAULT_KEY_INTERVAL_MS
    try:
        hold_ms = min(1000, max(10, int(config.get(
            "key_hold_ms", DEFAULT_KEY_HOLD_MS))))
    except (TypeError, ValueError):
        hold_ms = DEFAULT_KEY_HOLD_MS

    def check():
        if window.escape_down():
            raise MacroAborted("检测到用户按下 Esc，已立即中止键盘宏。")
        if not window.is_game_foreground():
            raise MacroAborted("游戏窗口失去前台焦点，已立即中止键盘宏。")
        if guard is not None and not guard():
            raise MacroAborted("游戏当前不在可保存的活动状态，已中止键盘宏。")

    def pause(seconds):
        remaining = max(0.0, float(seconds))
        while remaining > 0:
            check()
            chunk = min(0.025, remaining)
            sleep(chunk)
            remaining -= chunk
        check()

    total = len(SAVE_KEY_SEQUENCE)
    for index, (label, vk) in enumerate(SAVE_KEY_SEQUENCE):
        check()
        window.key_press(vk, hold_ms=hold_ms)
        if on_step:
            on_step("key", {
                "index": index + 1,
                "total": total,
                "key": label,
                "vk": vk,
                "hold_ms": hold_ms,
                "interval_ms": interval_ms,
            })
        if index + 1 < total:
            pause(interval_ms / 1000.0)
    return {"keys": total, "clicks": 0}


# ---------------------------------------------------------------------------
# Checkpoint manager


class CheckpointManager:
    def __init__(self, index=None, *, root=ROOT, config_path=None, targets_path=None,
                 checkpoint_dir=None, index_path=None, key=None, addresses=None,
                 window=None, sleep=time.sleep, clock=time.monotonic, overrides=None):
        self.root = Path(root)
        self.config_path = Path(config_path) if config_path else self.root / CONFIG_NAME
        self.targets_path = Path(targets_path) if targets_path else self.root / TARGETS_NAME
        self.checkpoint_dir = Path(checkpoint_dir) if checkpoint_dir else self.root / CHECKPOINT_DIR_NAME
        self.index_path = Path(index_path) if index_path else self.root / INDEX_NAME
        self.sleep = sleep
        self.clock = clock
        self.window = window if window is not None else WindowsInput()
        self.lock = threading.RLock()
        self._op_lock = threading.RLock()
        self._cond = threading.Condition(self.lock)
        self._pending = None
        self._closed = False
        self._worker = None
        self._op_active = None
        self.active_check = None  # optional callable -> (state, row) from LiveMonitor

        self.config = load_config(self.config_path)
        if overrides:
            for k, v in overrides.items():
                if v is not None and k in self.config:
                    self.config[k] = v
            self.config = _normalize_config(self.config)

        self.key = key
        self._load_error = None
        if self.key is None:
            try:
                self.key = load_key()
            except (OSError, ValueError) as exc:
                self.key = None
                self._load_error = f"未加载存档掩码 hadp_key_full.bin：{exc}"

        self.addresses = addresses
        if self.addresses is None and index is not None:
            try:
                self.addresses = load_addresses(set(index.indices))
            except (OSError, ValueError, KeyError) as exc:
                self.addresses = None
                if not self._load_error:
                    self._load_error = f"参数地址表无效：{exc}"

        self.target_book = None
        self._targets_error = None
        try:
            self.target_book = load_targets(self.targets_path)
        except (OSError, ValueError, KeyError) as exc:
            self._targets_error = str(exc)

        self.entries = []
        self._index_error = None
        if self.index_path.exists():
            try:
                raw = json.loads(self.index_path.read_text(encoding="utf-8-sig"))
                if isinstance(raw, dict):
                    raw = raw.get("checkpoints", [])
                if not isinstance(raw, list):
                    raise ValueError("索引不是数组")
                self.entries = [e for e in raw if isinstance(e, dict) and isinstance(e.get("id"), str)
                                and isinstance(e.get("file"), str)]
            except (OSError, ValueError) as exc:
                self._index_error = f"检查点索引读取失败：{exc}"

        self.auto_enabled = bool(self.config.get("auto_enabled", False))
        self.cooldown_until = 0.0
        self.last_status = "ready" if self.ready() else "not_ready"
        self.last_skip_reason = ""
        self.last_success = None
        self.last_restore = None
        self.handled = set()
        self.skipped = set()
        self.inflight_key = None
        for entry in self.entries:
            tid = entry.get("target_id")
            sh = entry.get("state_hash")
            if isinstance(tid, str) and isinstance(sh, str):
                self.handled.add((tid, sh))

        self._worker = threading.Thread(target=self._worker_loop, name="checkpoint-worker", daemon=True)
        self._worker.start()

    # -- status / helpers -------------------------------------------------

    def close(self):
        with self._cond:
            self._closed = True
            self._pending = None
            self._cond.notify_all()
        if self._worker and self._worker.is_alive():
            self._worker.join(timeout=2)

    def calibrating(self):
        marker = self.config_path.parent / CALIBRATING_NAME
        try:
            if not marker.exists():
                return False
            return (time.time() - marker.stat().st_mtime) < 300
        except OSError:
            return False

    def calibrated(self):
        return self.config.get("transfer_slot") == TRANSFER_SLOT

    def _transfer_path(self):
        return transfer_path(self.config)

    def ready(self):
        if (self.key is None or self.addresses is None or self.target_book is None
                or not self.calibrated()):
            return False
        try:
            self._transfer_path()
        except CheckpointError:
            return False
        return True

    def _error_message(self):
        if self._load_error:
            return self._load_error
        if self._targets_error:
            return self._targets_error
        if not self.calibrated():
            return "中转槽配置无效：必须固定为 #017（Game_016.dat）。"
        try:
            self._transfer_path()
        except CheckpointError as exc:
            return exc.message
        return None

    def _checkpoint_path(self, filename):
        if not isinstance(filename, str) or not SAFE_FILE.fullmatch(filename):
            raise CheckpointError("检查点文件名无效。")
        if filename == LAST_BACKUP_NAME:
            raise CheckpointError("不能使用回溯前备份作为检查点。")
        base = self.checkpoint_dir.resolve()
        path = (self.checkpoint_dir / filename).resolve()
        if path.parent != base or path.name != filename:
            raise CheckpointError("检查点路径不在 checkpoints/ 目录内。")
        return path

    def status(self):
        with self.lock:
            error = self._error_message() or self._index_error
            try:
                slot_path = str(self._transfer_path())
            except CheckpointError:
                slot_path = str(self.config.get("transfer_slot_path") or default_slot_path())
            return {
                "ok": True,
                "available": self.key is not None and self.addresses is not None,
                "ready": self.ready(),
                "calibrated": self.calibrated(),
                "key_loaded": self.key is not None,
                "targets_loaded": self.target_book is not None,
                "auto_enabled": self.auto_enabled,
                "transfer_slot": TRANSFER_SLOT,
                "transfer_slot_file": TRANSFER_NAME,
                "transfer_slot_path": slot_path,
                "key_sequence": [label for label, _vk in SAVE_KEY_SEQUENCE],
                "key_interval_ms": self.config["key_interval_ms"],
                "key_hold_ms": self.config["key_hold_ms"],
                "step_delay_ms": self.config["key_interval_ms"],
                "steps_count": len(SAVE_KEY_SEQUENCE),
                "calibrated_at": self.config.get("calibrated_at", ""),
                "map_mode": self.config["map_mode"],
                "map_fallback_targets": list(self.config.get("map_fallback_targets", [])),
                "restore_cooldown_seconds": self.config["restore_cooldown_seconds"],
                "restore_cooldown_remaining": round(max(0.0, self.cooldown_until - self.clock()), 2),
                "last_status": self.last_status,
                "last_skip_reason": self.last_skip_reason,
                "last_success": self.last_success,
                "last_restore": self.last_restore,
                "target_count": len(self.target_book.targets) if self.target_book else 0,
                "count": len(self.entries),
                "checkpoints": json.loads(json.dumps(self.entries, ensure_ascii=False)),
                "error": error,
            }

    def set_auto(self, enabled):
        if not isinstance(enabled, bool):
            raise CheckpointError("enabled 必须是布尔值。")
        with self.lock:
            if enabled and not self.ready():
                raise CheckpointConflict(self._error_message() or "自动检查点尚未就绪。")
            self.auto_enabled = enabled
            self.config["auto_enabled"] = enabled
            if not self._op_active:
                self.last_status = "ready" if enabled else "disabled"
            try:
                save_config(self.config_path, self.config)
            except OSError as exc:
                raise CheckpointError(f"无法保存配置：{exc}") from exc
            return self.status()

    # -- trigger observation ---------------------------------------------

    def observe(self, row, state="active"):
        """Called by LiveMonitor on every active poll.  Never blocks."""
        if state != "active" or not isinstance(row, dict):
            return
        if not self.auto_enabled or not self.ready():
            return
        if self._op_active is not None or self.inflight_key is not None or self.calibrating():
            return
        if self.clock() < self.cooldown_until:
            return
        try:
            if not self.window.is_game_foreground():
                return
        except Exception:
            return
        target, mode = self.target_book.find(row)
        if not target:
            return
        if target.get("type") == "map" and not self._map_trigger_allowed(target, mode):
            return
        state_hash = checkpoint_state_hash(row.get("prm") or {}, row.get("flags_8100") or [])
        key = (target["target_id"], state_hash)
        with self.lock:
            if self._pending is not None or self.inflight_key is not None:
                return
            if key in self.handled or key in self.skipped:
                return
            self._pending = {
                "row": _snapshot_row(row),
                "target": target,
                "mode": mode,
                "state_hash": state_hash,
                "key": key,
                "source": "auto",
                "queued_at": self.clock(),
            }
            self._cond.notify_all()

    def _map_trigger_allowed(self, target, mode):
        fallback_active = (self.config.get("map_mode") == "mes"
                           or target["target_id"] in self.config.get("map_fallback_targets", []))
        if mode == "map":
            return not fallback_active and self.config.get("map_mode") != "mes"
        if mode == "fallback":
            return fallback_active
        return True

    def _worker_loop(self):
        while True:
            with self._cond:
                while not self._closed and self._pending is None:
                    self._cond.wait()
                if self._closed:
                    return
                item = self._pending
                self._pending = None
                self.inflight_key = item["key"]
            try:
                with self._op_lock:
                    self._run_auto(item)
            except Exception as exc:  # never kill the monitor because of one save
                with self.lock:
                    self.last_status = "error"
                    self.last_skip_reason = str(exc)
            finally:
                with self.lock:
                    self.inflight_key = None
                    self._cond.notify_all()

    def _run_auto(self, item):
        with self.lock:
            if not self.auto_enabled or not self.ready() or self.calibrating():
                return
            if self.clock() < self.cooldown_until:
                return
            if self._op_active is not None:
                return
        try:
            foreground = self.window.is_game_foreground()
        except Exception:
            foreground = False
        if not foreground:
            return  # retry on a later poll while still on the trigger
        with self.lock:
            self._op_active = "auto"
        try:
            self._capture(item["row"], item["target"], item["source"],
                          state_hash=item["state_hash"], dedup_key=item["key"],
                          auto=True, mode=item["mode"])
        finally:
            with self.lock:
                if self._op_active == "auto":
                    self._op_active = None

    # -- capture ----------------------------------------------------------

    def _record_skip(self, reason, dedup_key, *, status="skipped", target=None, mode=None, auto=False):
        with self.lock:
            self.last_status = status
            self.last_skip_reason = reason
            if dedup_key is not None:
                self.skipped.add(dedup_key)
            if auto and target is not None and target.get("type") == "map" and mode == "map":
                fallback = target.get("fallback_trigger")
                if fallback:
                    if target["target_id"] not in self.config["map_fallback_targets"]:
                        self.config["map_fallback_targets"].append(target["target_id"])
                        try:
                            save_config(self.config_path, self.config)
                        except OSError:
                            pass
                    self.last_status = "map_fallback"
                    if dedup_key is not None:
                        self.skipped.discard(dedup_key)
                    self.last_skip_reason = (reason + " 已自动回退：改为在进入地图前最后一句台词触发。")
                else:
                    self.last_skip_reason = (reason + " 该地图没有可用的进入前台词回退触发点。")
            elif auto and target is not None and target.get("type") == "map" and mode == "fallback":
                # A map fallback failure is logged once and not retried in a loop.
                pass

    def _capture(self, row, target, source, *, state_hash=None, dedup_key=None, auto=False, mode=None):
        """Run the keyboard macro once and archive the resulting Game_016.dat.  Caller holds _op_lock."""
        if not self.ready():
            raise CheckpointConflict(self._error_message() or "自动检查点尚未就绪。")
        if self.calibrating():
            raise CheckpointConflict("正在进行键盘宏测试，已暂缓检查点操作。")
        transfer = self._transfer_path()
        before = file_fingerprint(transfer)
        key_name = self.config.get("transfer_slot_path") or str(transfer)
        with self.lock:
            self.last_status = "saving"
            self.last_skip_reason = ""

        def active_guard():
            if self.active_check is None:
                return True
            try:
                state, _row = self.active_check()
            except Exception:
                return False
            return state == "active"

        try:
            run_save_macro(self.window, self.config, sleep=self.sleep, guard=active_guard)
        except MacroAborted as exc:
            self._record_skip(exc.message, dedup_key, status="aborted",
                              target=target, mode=mode, auto=False)
            return None
        except CheckpointError as exc:
            self._record_skip(exc.message, dedup_key, status="skipped",
                              target=target, mode=mode, auto=False)
            return None

        timeout = float(self.config.get("wait_seconds", DEFAULT_WAIT_SECONDS))
        data, failure, observed_slot = wait_for_transfer_update(
            transfer, before, timeout, sleep=self.sleep, clock=self.clock)
        if data is None:
            if failure == "unchanged":
                reason = (f"键盘宏已执行，但 {transfer.name} 在 {timeout:g} 秒内未更新"
                          f"（当前画面可能无法使用固定保存按键序列）。")
            elif failure == "slot":
                reason = (f"{transfer.name} 已更新，但头部 0x0C 槽号为 {observed_slot}，"
                          f"与期望的中转槽 #{TRANSFER_SLOT} 不符，已丢弃本次归档。")
            else:
                reason = f"{transfer.name} 已变化，但未在 {timeout:g} 秒内稳定为合法的 HADP 存档。"
            self._record_skip(reason, dedup_key, status="skipped", target=target, mode=mode, auto=auto)
            return None

        try:
            header = save_header(data)
            if header["slot"] != TRANSFER_SLOT:
                raise CheckpointError(f"槽号 {header['slot']} 不是 {TRANSFER_SLOT}")
            decoded = decode_save(data, self.key, self.addresses)
            if decoded["slot"] != TRANSFER_SLOT:
                raise CheckpointError(f"解码槽号 {decoded['slot']} 不是 {TRANSFER_SLOT}")
        except (CheckpointError, ValueError, KeyError, UnicodeError) as exc:
            reason = f"{transfer.name} 解析失败：{exc}"
            self._record_skip(reason, dedup_key, status="skipped", target=target, mode=mode, auto=auto)
            return None

        script = decoded["script"] or row.get("script") or target.get("script") or ""
        work = script.split("/")[0] if "/" in script else (target.get("work") or "")
        script_stem = script.split("/")[-1] if "/" in script else script
        target_id = target.get("target_id") or row.get("nodeId") or script or "manual"
        node_index = target.get("node_index")
        if node_index is None and "#" in str(target_id):
            node_index = str(target_id).rsplit("#", 1)[-1]
        target_slug = str(node_index) if node_index is not None else "manual"
        timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        sha = hashlib.sha256(data).hexdigest()
        safe = lambda text: re.sub(r"[^A-Za-z0-9_-]+", "_", str(text)).strip("_") or "x"
        stem = f"{safe(work)}_{safe(script_stem)}_{safe(target_slug)}_{timestamp}_{sha[:8]}"
        self.checkpoint_dir.mkdir(parents=True, exist_ok=True)
        filename = stem + ".dat"
        counter = 1
        while (self.checkpoint_dir / filename).exists():
            filename = f"{stem}-{counter}.dat"
            counter += 1
        destination = self._checkpoint_path(filename)
        try:
            _atomic_write(destination, data)
        except OSError as exc:
            reason = f"写入检查点文件失败：{exc}"
            self._record_skip(reason, dedup_key, status="error", target=target, mode=mode, auto=False)
            raise CheckpointError(reason, 500) from exc

        if state_hash is None:
            state_hash = checkpoint_state_hash(row.get("prm") or {}, row.get("flags_8100") or [])
        saved_at = decoded["saved_at"]
        if not saved_at:
            try:
                saved_at = datetime.fromtimestamp(transfer.stat().st_mtime).isoformat(" ")
            except OSError:
                saved_at = datetime.now().isoformat(" ", timespec="seconds")
        anchor = row.get("anchor") if isinstance(row.get("anchor"), dict) else {}
        entry = {
            "id": filename[:-4],
            "file": filename,
            "target_id": target_id,
            "node_id": target_id,
            "work": work,
            "type": target.get("type") or "manual",
            "label": target.get("label") or "",
            "source": source,
            "script": script,
            "code_off": row.get("code_off"),
            "trigger_off": target.get("trigger_off"),
            "anchor_offset": anchor.get("offset"),
            "slot": TRANSFER_SLOT,
            "saved_at": saved_at,
            "captured_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "preview": decoded["preview"],
            "prm": decoded["prm"],
            "flags_8100": decoded["flags_8100"],
            "state_hash": state_hash,
            "save_sha256": sha,
        }
        with self.lock:
            self.entries.append(entry)
            self.handled.add((target_id, state_hash))
            if dedup_key is not None:
                self.skipped.discard(dedup_key)
            self.last_success = {
                "id": entry["id"],
                "target_id": target_id,
                "saved_at": saved_at,
                "source": source,
                "captured_at": entry["captured_at"],
            }
            self.last_status = "saved"
            self.last_skip_reason = ""
            try:
                self._save_index()
            except OSError as exc:
                self.last_skip_reason = f"检查点已生成，但索引写入失败：{exc}"
        return entry

    def _save_index(self):
        self.index_path.parent.mkdir(parents=True, exist_ok=True)
        payload = (json.dumps(self.entries, ensure_ascii=False, indent=1) + "\n").encode("utf-8")
        _atomic_write(self.index_path, payload)

    def manual_capture(self, row):
        """Immediately save current live state to #017 and archive it."""
        if not isinstance(row, dict):
            raise CheckpointConflict("当前没有可用的活动游戏状态。")
        with self._op_lock:
            if not self.ready():
                raise CheckpointConflict(self._error_message() or "自动检查点尚未就绪。")
            if self.calibrating():
                raise CheckpointConflict("正在进行键盘宏测试，请稍后再试。")
            with self.lock:
                self._op_active = "manual"
            previous = None
            focused_here = False
            try:
                target, mode = (self.target_book.find(row) if self.target_book else (None, None))
                if target is None:
                    target_id = row.get("nodeId") or row.get("script") or "manual"
                    target = {
                        "target_id": target_id,
                        "node_id": target_id,
                        "type": "manual",
                        "label": "",
                        "script": row.get("script"),
                        "work": (row.get("script") or "").split("/")[0],
                        "node_index": (str(target_id).rsplit("#", 1)[-1]
                                       if "#" in str(target_id) else None),
                    }
                state_hash = checkpoint_state_hash(row.get("prm") or {}, row.get("flags_8100") or [])
                if not self.window.is_game_foreground():
                    hwnd = self.window.game_window()
                    if not hwnd:
                        raise CheckpointConflict("未找到游戏窗口。")
                    previous = self.window.foreground()
                    if not self.window.focus(hwnd, sleep=self.sleep):
                        raise CheckpointConflict("无法将游戏窗口切到前台，请先手动切回游戏再试。")
                    focused_here = True
                entry = self._capture(row, target, "manual", state_hash=state_hash,
                                      dedup_key=None, auto=False, mode=mode)
            finally:
                if focused_here and previous:
                    try:
                        self.window.focus(previous, sleep=self.sleep)
                    except Exception:
                        pass
                with self.lock:
                    if self._op_active == "manual":
                        self._op_active = None
            if entry is None:
                raise CheckpointConflict(self.last_skip_reason or "保存到中转槽 #017 未成功。")
            return entry

    # -- restore / delete -------------------------------------------------

    def restore(self, checkpoint_id):
        if not isinstance(checkpoint_id, str) or not checkpoint_id:
            raise CheckpointError("缺少检查点 id。")
        with self._op_lock:
            with self.lock:
                self._op_active = "restore"
            try:
                if self.calibrating():
                    raise CheckpointConflict("正在进行键盘宏测试，已暂缓回溯。")
                transfer = self._transfer_path()
                with self.lock:
                    entry = next((e for e in self.entries if e.get("id") == checkpoint_id), None)
                if not entry:
                    raise CheckpointNotFound()
                source = self._checkpoint_path(entry["file"])
                if not source.is_file():
                    raise CheckpointNotFound("检查点文件已不存在。")
                data = source.read_bytes()
                if len(data) != SAVE_SIZE or data[:4] != b"HADP":
                    raise CheckpointError("检查点大小或 HADP 魔数不匹配，已阻止恢复。")
                try:
                    header = save_header(data)
                except CheckpointError as exc:
                    raise CheckpointError(f"检查点头部无效：{exc.message}")
                if header["slot"] != TRANSFER_SLOT:
                    raise CheckpointError(
                        f"检查点头部槽号 {header['slot']} 不是 #{TRANSFER_SLOT}，已阻止恢复。")
                # Only Game_016.dat can ever be overwritten here.
                if transfer.name.lower() != TRANSFER_NAME.lower():
                    raise CheckpointError("中转槽路径不是 Game_016.dat，已阻止恢复。")
                current_bytes = None
                if transfer.exists():
                    try:
                        current_bytes = transfer.read_bytes()
                        if len(current_bytes) != SAVE_SIZE or current_bytes[:4] != b"HADP":
                            raise CheckpointError("当前 Game_016.dat 格式异常")
                    except (OSError, CheckpointError) as exc:
                        raise CheckpointError(f"当前中转槽 Game_016.dat 无法读取或格式异常：{exc}") from exc
                backed_up = False
                if current_bytes is not None:
                    backup_path = self.checkpoint_dir / LAST_BACKUP_NAME
                    try:
                        self.checkpoint_dir.mkdir(parents=True, exist_ok=True)
                        _atomic_write(backup_path, current_bytes)
                        backed_up = True
                    except OSError as exc:
                        raise CheckpointError(f"备份当前中转槽失败，未覆盖：{exc}") from exc
                temp_path = None
                try:
                    transfer.parent.mkdir(parents=True, exist_ok=True)
                    fd, temp_name = tempfile.mkstemp(dir=transfer.parent, prefix=".dal-quick-", suffix=".tmp")
                    temp_path = Path(temp_name)
                    with os.fdopen(fd, "wb") as output:
                        output.write(data)
                        output.flush()
                        os.fsync(output.fileno())
                    if temp_path.read_bytes() != data:
                        raise CheckpointError("写入校验失败，未覆盖中转槽。")
                    os.replace(temp_path, transfer)
                    if transfer.read_bytes() != data:
                        raise CheckpointError("中转槽写入后校验失败，请检查自动备份。")
                except CheckpointError:
                    raise
                except OSError as exc:
                    raise CheckpointError(f"写入中转槽失败：{exc}") from exc
                finally:
                    if temp_path is not None:
                        temp_path.unlink(missing_ok=True)
                with self.lock:
                    self.cooldown_until = max(
                        self.cooldown_until,
                        self.clock() + max(MIN_RESTORE_COOLDOWN,
                                           float(self.config.get("restore_cooldown_seconds", 4.0))),
                    )
                    self._pending = None
                    self.last_status = "restored"
                    self.last_restore = {
                        "id": checkpoint_id,
                        "at": datetime.now().astimezone().isoformat(timespec="seconds"),
                        "backed_up": backed_up,
                    }
                message = "已写入中转槽 #017，切回游戏 Load 读取 #017 即可（原 #017 已备份）"
                return {
                    "backed_up": backed_up,
                    "slot": TRANSFER_SLOT,
                    "message": message,
                    "checkpoint": entry,
                }
            finally:
                with self.lock:
                    if self._op_active == "restore":
                        self._op_active = None

    def delete(self, checkpoint_id):
        if not isinstance(checkpoint_id, str) or not checkpoint_id:
            raise CheckpointError("缺少检查点 id。")
        with self._op_lock:
            with self.lock:
                entry = next((e for e in self.entries if e.get("id") == checkpoint_id), None)
                if not entry:
                    raise CheckpointNotFound()
                source = self._checkpoint_path(entry["file"])
            try:
                source.unlink(missing_ok=True)
            except OSError as exc:
                raise CheckpointError(f"删除检查点文件失败：{exc}") from exc
            with self.lock:
                self.entries = [e for e in self.entries if e.get("id") != checkpoint_id]
                self.handled.discard((entry.get("target_id"), entry.get("state_hash")))
                try:
                    self._save_index()
                except OSError as exc:
                    raise CheckpointError(f"索引写入失败：{exc}") from exc
            return entry


def _snapshot_row(row):
    return {
        "script": row.get("script"),
        "code_off": row.get("code_off"),
        "nodeId": row.get("nodeId"),
        "anchor": dict(row.get("anchor") or {}),
        "prm": dict(row.get("prm") or {}),
        "flags_8100": list(row.get("flags_8100") or []),
        "updated_at": row.get("updated_at"),
    }
