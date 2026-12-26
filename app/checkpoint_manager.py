"""Checkpoint archive, transfer-slot restore and #017 helper engine for live_server.py.

Never sends keyboard or mouse input and never writes game memory. Restore and
template patches only back up and atomically overwrite the dedicated transfer
slot Game_016.dat (#017); System.dat and Game_000..015.dat are never written.
"""
from __future__ import annotations

from datetime import datetime
import json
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
INDEX_NAME = "checkpoints.json"
CHECKPOINT_DIR_NAME = "checkpoints"
LAST_BACKUP_NAME = "_last_before_restore.dat"
SAFE_FILE = re.compile(r"^[A-Za-z0-9_.-]+\.dat$")
TRANSFER_SLOT = 17
TRANSFER_NAME = "Game_016.dat"
MIN_RESTORE_COOLDOWN = 3.0

DEFAULT_CONFIG = {
    "version": 4,
    "transfer_slot": TRANSFER_SLOT,
    "transfer_slot_path": "",
    "restore_cooldown_seconds": 4.0,    # never below 3 seconds
}


class CheckpointError(Exception):
    def __init__(self, message, status=400, code=None, extra=None):
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code
        self.extra = dict(extra or {})


class CheckpointNotFound(CheckpointError):
    def __init__(self, message="没有找到该检查点。", code=None, extra=None):
        super().__init__(message, 404, code=code, extra=extra)


# ---------------------------------------------------------------------------
# Config / save decoding


def default_slot_path():
    return str(Path(SAVES) / TRANSFER_NAME)


def default_config():
    config = json.loads(json.dumps(DEFAULT_CONFIG))
    config["transfer_slot_path"] = default_slot_path()
    return config


def _normalize_config(config):
    config["version"] = 4
    config["transfer_slot"] = TRANSFER_SLOT
    path = config.get("transfer_slot_path")
    if not isinstance(path, str) or not path.strip():
        path = default_slot_path()
    config["transfer_slot_path"] = os.path.expanduser(path.strip())
    try:
        cooldown = float(config.get("restore_cooldown_seconds", 4.0))
    except (TypeError, ValueError):
        cooldown = 4.0
    config["restore_cooldown_seconds"] = max(MIN_RESTORE_COOLDOWN, cooldown)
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


class CheckpointManager:
    """Manage archived checkpoints and the #017 transfer slot without touching the game."""

    def __init__(self, index=None, *, root=ROOT, config_path=None,
                 checkpoint_dir=None, index_path=None, key=None, addresses=None,
                 clock=time.monotonic, overrides=None, vault_path=None):
        self.root = Path(root)
        self.config_path = Path(config_path) if config_path else self.root / CONFIG_NAME
        self.checkpoint_dir = Path(checkpoint_dir) if checkpoint_dir else self.root / CHECKPOINT_DIR_NAME
        self.index_path = Path(index_path) if index_path else self.root / INDEX_NAME
        self.vault_path = (Path(vault_path) if vault_path is not None
                           else self.root / "存档副本" / "节点存档.sqlite3")
        self.clock = clock
        self.lock = threading.RLock()
        self._op_lock = threading.RLock()
        self._op_active = None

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

        self.cooldown_until = 0.0
        self.last_status = "ready" if self.ready() else "not_ready"
        self.last_restore = None

    # -- status / helpers -------------------------------------------------

    def transfer_configured(self):
        if self.config.get("transfer_slot") != TRANSFER_SLOT:
            return False
        try:
            self._transfer_path()
        except CheckpointError:
            return False
        return True

    def _transfer_path(self):
        return transfer_path(self.config)

    def ready(self):
        return (self.key is not None and self.addresses is not None
                and self.transfer_configured())

    def _error_message(self):
        if self._load_error:
            return self._load_error
        if self.config.get("transfer_slot") != TRANSFER_SLOT:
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
                "key_loaded": self.key is not None,
                "transfer_slot": TRANSFER_SLOT,
                "transfer_slot_file": TRANSFER_NAME,
                "transfer_slot_path": slot_path,
                "restore_cooldown_seconds": self.config["restore_cooldown_seconds"],
                "restore_cooldown_remaining": round(max(0.0, self.cooldown_until - self.clock()), 2),
                "last_status": self.last_status,
                "last_restore": self.last_restore,
                "count": len(self.entries),
                "checkpoints": json.loads(json.dumps(self.entries, ensure_ascii=False)),
                "error": error,
            }

    def _save_index(self):
        self.index_path.parent.mkdir(parents=True, exist_ok=True)
        payload = (json.dumps(self.entries, ensure_ascii=False, indent=1) + "\n").encode("utf-8")
        _atomic_write(self.index_path, payload)

    # -- restore / delete -------------------------------------------------

    def restore(self, checkpoint_id):
        if not isinstance(checkpoint_id, str) or not checkpoint_id:
            raise CheckpointError("缺少检查点 id。")
        with self._op_lock:
            with self.lock:
                self._op_active = "restore"
            try:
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
                try:
                    self._save_index()
                except OSError as exc:
                    raise CheckpointError(f"索引写入失败：{exc}") from exc
            return entry
