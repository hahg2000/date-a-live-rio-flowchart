"""Independent read-only probe + deterministic keyboard auto-runner.

This helper NEVER writes game memory and never touches System.dat or
Game_000~015.dat.  It reads live game state through app/live_probe.py
(PROCESS_VM_READ | PROCESS_QUERY_INFORMATION), sends configurable keyboard input
via checkpoint_manager.WindowsInput (KEYEVENTF_SCANCODE), and reuses
CheckpointManager's fixed macro + archive/dedup logic for slot #017 only.

Usage:
    python -B -X utf8 auto_runner.py --route routes/test_one_choice.json
    python -B -X utf8 auto_runner.py --route routes/test_one_choice.json --dry-run
"""
from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path
import re
import sys
import time

ROOT = Path(__file__).resolve().parent
APP_DIR = ROOT / "app"
for entry in (str(ROOT), str(APP_DIR)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from checkpoint_manager import (CheckpointError, CheckpointManager, VK_ESCAPE,
                                WindowsInput, checkpoint_state_hash)
from live_probe import GameReader, IdleSignal, ProbeError
from live_server import LiveIndex

VK_F12 = 0x7B
STSC_HEADER_SIZE = 0x3C
CONFIG_NAME = "runner_config.json"
ROUTES_DIR = ROOT / "routes"

KEY_ALIASES = {
    "ENTER": 0x0D, "RETURN": 0x0D,
    "SPACE": 0x20, "SPACEBAR": 0x20,
    "ESC": 0x1B, "ESCAPE": 0x1B,
    "TAB": 0x09, "BACKSPACE": 0x08,
    "UP": 0x26, "UP_ARROW": 0x26, "ARROWUP": 0x26,
    "DOWN": 0x28, "DOWN_ARROW": 0x28, "ARROWDOWN": 0x28,
    "LEFT": 0x25, "LEFT_ARROW": 0x25, "ARROWLEFT": 0x25,
    "RIGHT": 0x27, "RIGHT_ARROW": 0x27, "ARROWRIGHT": 0x27,
    "DELETE": 0x2E, "INSERT": 0x2D, "HOME": 0x24, "END": 0x23,
    "PAGEUP": 0x21, "PAGEDOWN": 0x22,
}
for _f_index in range(1, 13):
    KEY_ALIASES[f"F{_f_index}"] = 0x6F + _f_index

KEY_FIELDS = ("advance_key", "confirm_key", "cancel_key",
              "up_key", "down_key", "left_key", "right_key")

DEFAULT_RUNNER_CONFIG = {
    "version": 1,
    "advance_key": "",
    "confirm_key": "",
    "cancel_key": "",
    "up_key": "UP",
    "down_key": "DOWN",
    "left_key": "LEFT",
    "right_key": "RIGHT",
    "advance_interval_ms": 250,
    "key_hold_ms": 60,
    "choice_key_delay_ms": 180,
    "choose_verify_seconds": 8.0,
    "checkpoint_stability_ms": 500,
    "default_checkpoints": True,
    "max_steps": 500,
    "stuck_seconds": 15,
    "idle_seconds": 5,
    "beep": True,
}

ACTIONS = ("checkpoint", "choose", "pause", "stop")


class ConfigError(ValueError):
    pass


class RouteError(ValueError):
    pass


class EmergencyStop(Exception):
    pass


class RunnerStop(Exception):
    def __init__(self, message, code=0, already_reported=False):
        super().__init__(message)
        self.message = message
        self.code = code
        self.already_reported = already_reported


def code_off_to_file_off(code_off):
    """Convert probe/interpreter body offset to STSC header-relative file_off."""
    return int(code_off) + STSC_HEADER_SIZE


def file_off_to_code_off(file_off):
    """Convert STSC header-relative file_off to interpreter body offset."""
    return int(file_off) - STSC_HEADER_SIZE


def row_file_off(row):
    """Return the canonical header-relative offset for an active live row."""
    if not isinstance(row, dict):
        return None
    code_off = row.get("code_off")
    if isinstance(code_off, int) and not isinstance(code_off, bool):
        return code_off_to_file_off(code_off)
    anchor = row.get("anchor") if isinstance(row.get("anchor"), dict) else {}
    offset = anchor.get("offset")
    return offset if isinstance(offset, int) and not isinstance(offset, bool) else None


def row_signature(row):
    anchor = row.get("anchor") if isinstance(row, dict) and isinstance(row.get("anchor"), dict) else {}
    return (row.get("script") if isinstance(row, dict) else None,
            row_file_off(row), row.get("nodeId") if isinstance(row, dict) else None,
            anchor.get("kind"), anchor.get("offset"))


def normalize_prm_key(key):
    if isinstance(key, bool):
        return None
    text = str(key).strip()
    if text.startswith("Prm[") and text.endswith("]"):
        text = text[4:-1].strip()
    try:
        return str(int(text))
    except ValueError:
        return None


def parse_key(value):
    """Parse a key name such as 'I', 'K', 'LEFT', 'ENTER' or '0x4B'."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if 0 < value < 256 else None
    text = str(value).strip()
    if not text:
        return None
    upper = text.upper()
    if upper.startswith("0X"):
        try:
            vk = int(upper, 16)
        except ValueError:
            return None
        return vk if 0 < vk < 256 else None
    if len(upper) == 1 and (upper.isalpha() or upper.isdigit()):
        return ord(upper)
    return KEY_ALIASES.get(upper)


def key_display(value):
    text = str(value).strip() if value is not None else ""
    if not text:
        return "<未设置>"
    vk = parse_key(value)
    return f"{text} (0x{vk:02X})" if vk is not None else f"{text} (无效)"


def _int_value(raw, default, low, high):
    try:
        value = int(raw)
    except (TypeError, ValueError):
        value = default
    return min(high, max(low, value))


def _float_value(raw, default, low, high):
    try:
        value = float(raw)
    except (TypeError, ValueError):
        value = default
    return min(high, max(low, value))


def load_runner_config(path):
    path = Path(path)
    if not path.exists():
        raise ConfigError(f"缺少 {path.name}，请先创建并填写按键配置。")
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise ConfigError(f"读取 {path.name} 失败：{exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigError(f"{path.name} 必须是 JSON 对象。")
    config = json.loads(json.dumps(DEFAULT_RUNNER_CONFIG))
    for key in config:
        if key in raw:
            config[key] = raw[key]
    config["version"] = 1
    for field in KEY_FIELDS:
        value = config.get(field)
        config[field] = "" if value is None else str(value).strip()
        if config[field] and parse_key(config[field]) is None:
            raise ConfigError(f"{path.name} 的 {field} 按键无效：{value!r}")
    config["advance_interval_ms"] = _int_value(
        config.get("advance_interval_ms"), 250, 50, 5000)
    config["key_hold_ms"] = _int_value(config.get("key_hold_ms"), 60, 10, 1000)
    config["choice_key_delay_ms"] = _int_value(
        config.get("choice_key_delay_ms"), 180, 20, 2000)
    config["choose_verify_seconds"] = _float_value(
        config.get("choose_verify_seconds"), 8.0, 1.0, 60.0)
    config["checkpoint_stability_ms"] = _int_value(
        config.get("checkpoint_stability_ms"), 500, 0, 5000)
    config["default_checkpoints"] = bool(config.get("default_checkpoints", True))
    config["max_steps"] = _int_value(config.get("max_steps"), 500, 1, 100000)
    config["stuck_seconds"] = _float_value(config.get("stuck_seconds"), 15.0, 1.0, 600.0)
    config["idle_seconds"] = _float_value(config.get("idle_seconds"), 5.0, 1.0, 120.0)
    config["beep"] = bool(config.get("beep", True))
    if config["cancel_key"] and parse_key(config["cancel_key"]) == VK_ESCAPE:
        raise ConfigError(
            f"{path.name} 的 cancel_key 不能设为 Esc：Esc 已用作急停键；请留空或换其他键。")
    return config


def load_route(path):
    path = Path(path)
    if not path.exists():
        raise RouteError(f"找不到路线文件：{path}")
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise RouteError(f"读取路线文件失败：{exc}") from exc
    if not isinstance(raw, dict):
        raise RouteError("路线文件必须是 JSON 对象。")
    steps = raw.get("steps")
    if not isinstance(steps, list) or not steps:
        raise RouteError("路线文件缺少非空 steps 数组。")
    normalized = []
    for index, step in enumerate(steps):
        if not isinstance(step, dict):
            raise RouteError(f"steps[{index}] 必须是对象。")
        action = step.get("action")
        if action not in ACTIONS:
            raise RouteError(f"steps[{index}].action 必须是 {', '.join(ACTIONS)}。")
        match = step.get("match")
        if not isinstance(match, dict) or not match:
            raise RouteError(f"steps[{index}].match 必须是非空对象。")
        known_match = {"target_id", "script", "anchor", "anchor_kind",
                       "anchor_offset", "file_off", "code_off"}
        if not any(key in match for key in known_match):
            raise RouteError(f"steps[{index}].match 需要 target_id 或 script/anchor 等条件。")
        item = json.loads(json.dumps(step, ensure_ascii=False))
        if action == "choose":
            choice_index = item.get("index")
            if isinstance(choice_index, bool) or not isinstance(choice_index, int) or choice_index < 0:
                raise RouteError(f"steps[{index}].index 必须是非负整数。")
            item["index"] = choice_index
            if "expected_script" in item and item["expected_script"] is not None:
                expected_script = item["expected_script"]
                if not isinstance(expected_script, str) or not expected_script.strip():
                    raise RouteError(f"steps[{index}].expected_script 必须是非空字符串。")
                item["expected_script"] = expected_script.strip().replace("\\", "/")
            if "expected_prm" in item and item["expected_prm"] is not None:
                raw_prm = item["expected_prm"]
                if not isinstance(raw_prm, dict) or not raw_prm:
                    raise RouteError(f"steps[{index}].expected_prm 必须是非空对象，如 {{\"16\": 1}}。")
                expected_prm = {}
                for raw_key, raw_value in raw_prm.items():
                    prm_key = normalize_prm_key(raw_key)
                    if prm_key is None:
                        raise RouteError(f"steps[{index}].expected_prm 含无效参数键：{raw_key!r}")
                    if isinstance(raw_value, bool) or not isinstance(raw_value, int):
                        raise RouteError(f"steps[{index}].expected_prm[{raw_key!r}] 必须是整数。")
                    expected_prm[prm_key] = raw_value
                item["expected_prm"] = expected_prm
        elif action == "pause":
            then = item.get("then")
            if then is not None and then not in ("continue", "stop"):
                raise RouteError(f"steps[{index}].then 只能是 \"continue\" 或 \"stop\"。")
        normalized.append(item)
    route = dict(raw)
    route["steps"] = normalized
    route["name"] = str(route.get("name") or path.stem)
    return route


def match_summary(match):
    if not isinstance(match, dict):
        return "?"
    parts = []
    if match.get("target_id") is not None:
        parts.append(f"target_id={match['target_id']}")
    if match.get("script") is not None:
        parts.append(f"script={match['script']}")
    anchor = match.get("anchor")
    if isinstance(anchor, dict):
        kind = anchor.get("kind")
        offset = anchor.get("offset")
        if kind is not None and offset is not None:
            parts.append(f"anchor={kind}@{offset}")
        elif offset is not None:
            parts.append(f"anchor@{offset}")
        elif kind is not None:
            parts.append(f"anchor={kind}")
    elif anchor is not None:
        parts.append(f"anchor={anchor}")
    if match.get("anchor_kind") is not None:
        parts.append(f"anchor_kind={match['anchor_kind']}")
    if match.get("anchor_offset") is not None:
        parts.append(f"anchor_offset={match['anchor_offset']}")
    if match.get("file_off") is not None:
        parts.append(f"file_off={match['file_off']}")
    if match.get("code_off") is not None:
        parts.append(f"code_off={match['code_off']}→file_off="
                     f"{code_off_to_file_off(match['code_off'])}")
    return " ".join(parts) or "?"


def match_row(match, row, target_book=None):
    if not isinstance(row, dict) or not isinstance(match, dict):
        return False
    wanted_id = match.get("target_id")
    if wanted_id is not None:
        if target_book is not None and wanted_id in target_book.by_id:
            target, _mode = target_book.find(row)
            if target and target.get("target_id") == wanted_id:
                return True
            # A save made while the choice menu is already open (for example
            # Game_005.dat at 1st/day02_01a) sits on ShowChoices/SetChoice
            # instead of the preceding Mes trigger.  Treat both as the same
            # planned choice point.
            planned = target_book.by_id[wanted_id]
            anchor = row.get("anchor") if isinstance(row.get("anchor"), dict) else {}
            if (planned.get("type") == "choice"
                    and row.get("script") == planned.get("script")
                    and row.get("nodeId") == wanted_id
                    and anchor.get("kind") in ("ShowChoices", "SetChoice")):
                return True
            return False
        if row.get("nodeId") != wanted_id:
            return False
    script = match.get("script")
    if script is not None and row.get("script") != script:
        return False
    anchor = row.get("anchor") if isinstance(row.get("anchor"), dict) else {}
    expected = match.get("anchor")
    if expected is not None:
        if isinstance(expected, dict):
            if expected.get("kind") is not None and anchor.get("kind") != expected["kind"]:
                return False
            if expected.get("offset") is not None and anchor.get("offset") != expected["offset"]:
                return False
        elif isinstance(expected, int) and not isinstance(expected, bool):
            if anchor.get("offset") != expected:
                return False
        else:
            return False
    if match.get("anchor_kind") is not None and anchor.get("kind") != match["anchor_kind"]:
        return False
    if match.get("anchor_offset") is not None and anchor.get("offset") != match["anchor_offset"]:
        return False
    canonical_off = row_file_off(row)
    if match.get("file_off") is not None:
        if not isinstance(match["file_off"], int) or isinstance(match["file_off"], bool):
            return False
        if canonical_off != match["file_off"]:
            return False
    if match.get("code_off") is not None:
        if not isinstance(match["code_off"], int) or isinstance(match["code_off"], bool):
            return False
        # Legacy route field: converted to the same STSC file_off base before compare.
        if canonical_off != code_off_to_file_off(match["code_off"]):
            return False
    return True


def row_summary(row):
    if not isinstance(row, dict):
        return "（无活动剧情位置）"
    anchor = row.get("anchor") if isinstance(row.get("anchor"), dict) else {}
    text = str(anchor.get("text") or "").replace("\n", " ").strip()
    if len(text) > 32:
        text = text[:32] + "…"
    parts = [
        f"script={row.get('script')}",
        f"file_off={row_file_off(row)}",
        f"anchor={anchor.get('kind')}@{anchor.get('offset')}",
        f"node={row.get('nodeId')}",
    ]
    if text:
        parts.append(f"text={text}")
    return " · ".join(parts)


class ReadOnlyProbe:
    """Read-only live game probe.  Never opens a writable process handle."""

    def __init__(self, index=None, reader=None):
        self.index = index if index is not None else LiveIndex()
        self.reader = reader if reader is not None else GameReader(self.index.indices)

    def poll(self):
        try:
            raw = self.reader.read()
            if raw is None:
                return "disconnected", None, "游戏未启动或进程不可读"
            return "active", self.index.project(raw), ""
        except IdleSignal as exc:
            return "idle", None, str(exc)
        except (ProbeError, OSError) as exc:
            self.reader.close()
            return "disconnected", None, str(exc)

    def close(self):
        self.reader.close()


def default_beep():
    try:
        import winsound
        winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
    except Exception:
        try:
            sys.stdout.write("\a")
            sys.stdout.flush()
        except Exception:
            pass


class AutoRunner:
    def __init__(self, route, config, manager, probe, window, *, max_steps=None,
                 dry_run=False, no_default_checkpoints=False,
                 sleep=time.sleep, clock=time.monotonic,
                 beep=default_beep, input_func=input, out=print):
        self.route = route
        self.config = config
        self.manager = manager
        self.probe = probe
        self.window = window
        self.max_steps = int(max_steps if max_steps is not None else config["max_steps"])
        self.dry_run = bool(dry_run)
        self.default_checkpoints = (bool(config.get("default_checkpoints", True))
                                    and not no_default_checkpoints)
        self.sleep = sleep
        self.clock = clock
        self.beep = beep
        self.input = input_func
        self.out = out
        self.cursor = 0
        self.steps_used = 0
        self.exit_code = 0
        self.focus_paused = False
        self.idle_since = None
        self.last_sig = None
        self.last_change_at = clock()
        self.alarm_kind = None
        self.last_script = None
        self.last_node = None
        self.last_position = "（未知）"
        self.advance_vk = parse_key(config.get("advance_key"))
        self.confirm_vk = parse_key(config.get("confirm_key"))
        self.down_vk = parse_key(config.get("down_key"))
        self.hold_ms = int(config["key_hold_ms"])
        self.advance_delay = float(config["advance_interval_ms"]) / 1000.0
        self.choice_delay = float(config["choice_key_delay_ms"]) / 1000.0
        self.stability = float(config["checkpoint_stability_ms"]) / 1000.0
        self.verify_timeout = float(config["choose_verify_seconds"])

    # -- logging / safety -------------------------------------------------

    def _emit(self, message):
        try:
            self.out(message, flush=True)
        except TypeError:
            self.out(message)

    def log(self, message):
        self._emit(f"[{datetime.now().strftime('%H:%M:%S')}] {message}")

    def _beep(self):
        if self.config.get("beep", True):
            self.beep()

    def _emergency_now(self):
        try:
            return bool(self.window.is_key_down(VK_ESCAPE)
                        or self.window.is_key_down(VK_F12))
        except Exception:
            return False

    def _check_stop(self):
        if self._emergency_now():
            raise EmergencyStop("检测到 Esc / F12 紧急停止，已立即中止发送按键。")

    def _macro_guard(self):
        if self._emergency_now():
            return ("stopped", None)
        return ("active", None)

    def _wait_foreground(self):
        """Stop sending keys while game is not foreground; resume automatically."""
        try:
            foreground = self.window.is_game_foreground()
        except Exception:
            foreground = False
        if foreground:
            if self.focus_paused:
                self.focus_paused = False
                self.log("[恢复] 游戏回到前台，继续执行。")
                return True
            return False
        if not self.focus_paused:
            self.focus_paused = True
            self.log("[暂停] 游戏不在前台，已停止发送按键；切回前台自动恢复。")
        while True:
            self._check_stop()
            try:
                if self.window.is_game_foreground():
                    break
            except Exception:
                pass
            self.sleep(0.05)
        self.focus_paused = False
        self.log("[恢复] 游戏回到前台，继续执行。")
        return True

    def _sleep_interruptible(self, seconds):
        end = self.clock() + max(0.0, float(seconds))
        while True:
            self._check_stop()
            if not self.window.is_game_foreground():
                return False
            remaining = end - self.clock()
            if remaining <= 0:
                return True
            self.sleep(min(0.03, remaining))

    def _reset_timer(self):
        self.last_sig = None
        self.last_change_at = self.clock()

    def _consume_steps(self, count, description):
        if self.steps_used + count > self.max_steps:
            raise RunnerStop(
                f"达到 --max-steps={self.max_steps} 上限，已停止（下一步原本是：{description}）。",
                2)
        self.steps_used += count

    def _validate_route(self):
        book = getattr(self.manager, "target_book", None)
        map_anchors = ("MapPlace", "MapStart", "MapInit")
        for index, step in enumerate(self.route["steps"]):
            if step.get("action") != "choose":
                continue
            match = step.get("match") or {}
            target_id = match.get("target_id")
            script = match.get("script")
            anchor = match.get("anchor")
            anchor_kind = match.get("anchor_kind")
            if isinstance(anchor, dict) and anchor.get("kind") is not None:
                anchor_kind = anchor.get("kind")
            is_map = False
            if book is not None:
                if isinstance(target_id, str) and target_id in book.by_id:
                    is_map = book.by_id[target_id].get("type") == "map"
                elif isinstance(script, str):
                    is_map = any(t.get("type") == "map" and t.get("script") == script
                                 for t in book.targets)
            if not is_map and isinstance(target_id, str):
                is_map = bool(re.search(r"_mp\d+(?:#|$)", target_id))
            if not is_map and isinstance(script, str):
                is_map = bool(re.search(r"/[^/]*_mp\d+$", script))
            if not is_map and anchor_kind in map_anchors:
                is_map = True
            if is_map:
                raise RouteError(
                    f"steps[{index}] 的 choose 目标是地图节点，已禁止自动按 down_key × index 选择。"
                    "地图节点必须改为 checkpoint + pause，由玩家手动点选地点。")

    def _validate_keys(self):
        errors = []
        if self.advance_vk is None:
            errors.append("advance_key 未设置或无效")
        for step in self.route["steps"]:
            if step["action"] != "choose":
                continue
            if self.confirm_vk is None:
                errors.append("confirm_key 未设置或无效（choose 需要）")
            if step["index"] > 0 and self.down_vk is None:
                errors.append("down_key 未设置或无效（choose index > 0 需要）")
        if errors:
            unique = list(dict.fromkeys(errors))
            raise ConfigError("runner_config.json 配置错误：" + "；".join(unique))

    # -- state helpers ----------------------------------------------------

    def _find_target(self, row):
        book = getattr(self.manager, "target_book", None)
        if book is None:
            return None, None
        return book.find(row)

    def _is_special(self, row, target, mode=None):
        # A map's fallback trigger is the last dialogue line before the map.
        # It should be allowed to advance into the map screen (after any
        # planned checkpoint step on that trigger has executed).
        if target and target.get("type") == "map" and mode == "fallback":
            return False
        if target and target.get("type") in ("choice", "map"):
            return True
        anchor = row.get("anchor") if isinstance(row.get("anchor"), dict) else {}
        return anchor.get("kind") in (
            "ShowChoices", "SetChoice", "MapPlace", "MapStart", "MapInit", "Ending")

    @staticmethod
    def _row_has_choice_menu(row):
        anchor = row.get("anchor") if isinstance(row, dict) and isinstance(row.get("anchor"), dict) else {}
        return anchor.get("kind") in ("ShowChoices", "SetChoice")

    def _resolve_target(self, row, step=None):
        target, _mode = self._find_target(row)
        match = step.get("match") if isinstance(step, dict) else None
        wanted_id = match.get("target_id") if isinstance(match, dict) else None
        book = getattr(self.manager, "target_book", None)
        if wanted_id and book is not None and wanted_id in book.by_id:
            return book.by_id[wanted_id]
        if target and (not wanted_id or target.get("target_id") == wanted_id):
            return target
        target_id = wanted_id or row.get("nodeId")
        anchor = row.get("anchor") if isinstance(row.get("anchor"), dict) else {}
        if not target_id:
            target_id = f"{row.get('script')}@{anchor.get('kind', '?')}@{anchor.get('offset', 0)}"
        node_index = None
        if "#" in str(target_id):
            node_index = str(target_id).rsplit("#", 1)[-1]
        script = row.get("script") or ""
        return {
            "target_id": target_id,
            "node_id": target_id,
            "work": script.split("/")[0] if "/" in script else "",
            "script": script,
            "node_index": node_index,
            "type": "choice" if anchor.get("kind") in ("ShowChoices", "SetChoice") else "manual",
            "label": (step or {}).get("note") or "",
        }

    def _dedup_key(self, row, target):
        state_hash = checkpoint_state_hash(row.get("prm") or {}, row.get("flags_8100") or [])
        return (target["target_id"], state_hash)

    def _current_step(self):
        if self.cursor < len(self.route["steps"]):
            return self.route["steps"][self.cursor]
        return None

    def _step_matches(self, step, row):
        book = getattr(self.manager, "target_book", None)
        return match_row(step.get("match") or {}, row, book)

    # -- actions ----------------------------------------------------------

    def _wait_stable(self, step=None):
        deadline = self.clock() + max(3.0, self.stability + 4.0)
        last_sig = None
        since = self.clock()
        while True:
            self._check_stop()
            resumed = self._wait_foreground()
            if resumed:
                last_sig = None
                since = self.clock()
            state, row, _info = self.probe.poll()
            now = self.clock()
            if state != "active":
                return None
            sig = row_signature(row)
            if sig == last_sig:
                if now - since >= self.stability:
                    if step is not None and not self._step_matches(step, row):
                        return None
                    return row
            else:
                last_sig = sig
                since = now
            if now >= deadline:
                self._beep()
                raise RunnerStop(
                    f"等待画面稳定超时（{self.stability:g} 秒）：{row_summary(row)}",
                    1)
            self.sleep(0.05)

    def _do_checkpoint(self, row, step=None):
        stable_row = self._wait_stable(step)
        if stable_row is None:
            self._reset_timer()
            return "interrupted"
        target = self._resolve_target(stable_row, step)
        key = self._dedup_key(stable_row, target)
        if key in getattr(self.manager, "handled", set()):
            self.log(f"[检查点] 已存在，跳过保存：{target['target_id']}")
            return "continue"
        if self.dry_run:
            self.log(f"[dry-run] 将等待 {self.stability:g}s 稳定后保存检查点：{target['target_id']} → #017")
            return "continue"
        self._consume_steps(1, f"checkpoint {target['target_id']}")
        self.log(f"[检查点] 画面稳定，执行键盘宏 → #017：{target['target_id']}")
        self.manager.active_check = self._macro_guard
        try:
            with self.manager._op_lock:
                entry = self.manager._capture(
                    stable_row, target, "runner",
                    state_hash=key[1], dedup_key=key, auto=False, mode=None)
        except CheckpointError as exc:
            self._beep()
            raise RunnerStop(f"检查点保存失败：{exc.message}", 1) from exc
        if entry is None:
            reason = self.manager.status().get("last_skip_reason") or "未知原因"
            if (self._emergency_now() or "Esc" in reason
                    or "活动状态" in reason):
                raise EmergencyStop("检测到 Esc / F12 紧急停止，已立即中止发送按键。")
            self._beep()
            raise RunnerStop(f"检查点保存失败：{reason}", 1)
        self.log(f"[检查点] 已归档 #{entry.get('slot')}：{entry['id']} · "
                 f"保存时间 {entry.get('saved_at') or '未知'}")
        self._reset_timer()
        return "continue"

    def _wait_for_choice_menu(self, start_row, step):
        deadline = self.clock() + self.verify_timeout
        last_row = start_row
        while self.clock() < deadline:
            self._check_stop()
            self._wait_foreground()
            state, current, _info = self.probe.poll()
            if state != "active":
                self.sleep(0.05)
                continue
            last_row = current
            if self._row_has_choice_menu(current):
                if current.get("script") != start_row.get("script"):
                    self._choose_mismatch(step, current, "打开选项菜单时进入了错误剧本")
                return current
            self.sleep(0.05)
        self._beep()
        raise RunnerStop(
            f"发送 advance_key 打开选项菜单后 {self.verify_timeout:g} 秒内未出现菜单，"
            f"已暂停发键：{row_summary(last_row)}", 1)

    def _do_choose(self, step, row):
        choice_index = int(step["index"])
        if self.confirm_vk is None:
            raise ConfigError("runner_config.json 未设置有效的 confirm_key。")
        if self.advance_vk is None:
            raise ConfigError("runner_config.json 未设置有效的 advance_key。")
        if choice_index > 0 and self.down_vk is None:
            raise ConfigError("runner_config.json 未设置有效的 down_key。")
        menu_open = self._row_has_choice_menu(row)
        sequence = [("down_key", self.down_vk)] * choice_index
        sequence.append(("confirm_key", self.confirm_vk))
        extra = 0 if menu_open else 1
        plan = (f"choose index={choice_index}（down×{choice_index} + confirm）"
                + ("" if menu_open else "，先 advance_key 打开选项菜单"))
        self._consume_steps(extra + len(sequence), plan)
        menu_row = row
        if not menu_open:
            self.log("[选择] 当前停在选项前对话，先发送 advance_key 打开选项菜单。")
            self._wait_foreground()
            self._check_stop()
            self.window.key_press(self.advance_vk, hold_ms=self.hold_ms)
            menu_row = self._wait_for_choice_menu(row, step)
        self.log(f"[选择] index={choice_index}：down_key × {choice_index} → confirm_key")
        for position, (name, vk) in enumerate(sequence):
            self._wait_foreground()
            self._check_stop()
            self.window.key_press(vk, hold_ms=self.hold_ms)
            if position + 1 < len(sequence):
                self._sleep_interruptible(self.choice_delay)
        self._verify_choose(step, menu_row)
        self._reset_timer()
        return "continue"

    def _format_choose_expected(self, step):
        parts = []
        if step.get("expected_script"):
            parts.append(f"script={step['expected_script']}")
        for key, value in (step.get("expected_prm") or {}).items():
            parts.append(f"Prm[{key}]={value}")
        return "，".join(parts) or "无额外校验"

    def _format_choose_actual(self, step, row):
        prm = row.get("prm") or {}
        parts = [f"script={row.get('script')}"]
        for key in (step.get("expected_prm") or {}):
            parts.append(f"Prm[{key}]={prm.get(key)}")
        if not step.get("expected_prm"):
            parts.append(f"file_off={row_file_off(row)}")
            parts.append(f"node={row.get('nodeId')}")
        return "，".join(parts)

    def _choose_mismatch(self, step, row, reason):
        expected = self._format_choose_expected(step)
        actual = self._format_choose_actual(step, row)
        message = (f"选择后路线校验失败（{reason}）：预期 {expected}；实际 {actual}。"
                   f"已暂停发键并停止。位置：{row_summary(row)}")
        self._beep()
        self.log("[报警] " + message)
        raise RunnerStop(message, 1, already_reported=True)

    def _verify_choose(self, step, row):
        expected_script = step.get("expected_script")
        expected_prm = step.get("expected_prm") or {}
        start_script = row.get("script")
        start_prm = row.get("prm") or {}
        start_sig = row_signature(row)
        deadline = self.clock() + self.verify_timeout
        last_row = row
        while self.clock() < deadline:
            self._check_stop()
            self._wait_foreground()
            state, current, _info = self.probe.poll()
            if state != "active":
                self.sleep(0.05)
                continue
            last_row = current
            actual_script = current.get("script")
            actual_prm = current.get("prm") or {}
            prm_changed = any(actual_prm.get(key) != start_prm.get(key)
                              for key in expected_prm)
            prm_matches = all(actual_prm.get(key) == value
                              for key, value in expected_prm.items())
            sig_changed = row_signature(current) != start_sig
            if expected_script:
                if actual_script != start_script:
                    if actual_script != expected_script:
                        self._choose_mismatch(step, current, "进入错误剧本")
                    if expected_prm and not prm_matches:
                        self._choose_mismatch(step, current, "预期参数不符")
                    self.log(f"[选择] 校验通过：已进入预期剧本 {actual_script}")
                    return
                if actual_script == expected_script:
                    if expected_prm:
                        if prm_changed:
                            if not prm_matches:
                                self._choose_mismatch(step, current, "预期参数不符")
                            self.log(f"[选择] 校验通过：{actual_script} 参数符合预期")
                            return
                        if prm_matches and sig_changed:
                            self.log(f"[选择] 校验通过：仍在预期剧本 {actual_script}，画面已切换")
                            return
                    elif sig_changed:
                        self.log(f"[选择] 校验通过：仍在预期剧本 {actual_script}，画面已切换")
                        return
                elif expected_prm and prm_changed:
                    if not prm_matches:
                        self._choose_mismatch(step, current, "预期参数不符")
                    # Expected Prm hit but still waiting for expected_script transition.
            elif expected_prm:
                if prm_changed:
                    if not prm_matches:
                        self._choose_mismatch(step, current, "预期参数不符")
                    self.log("[选择] 校验通过：预期参数已命中")
                    return
            else:
                if sig_changed:
                    self.log("[选择] 画面已切换。")
                    return
            self.sleep(0.05)
        if expected_script or expected_prm:
            self._choose_mismatch(step, last_row, f"等待 {self.verify_timeout:g} 秒未达到预期")
        self._beep()
        raise RunnerStop(
            f"发送选择按键后画面 {self.verify_timeout:g} 秒内未变化，已暂停发键："
            f"{row_summary(last_row)}", 1)

    def _do_advance(self):
        if self.advance_vk is None:
            raise ConfigError("runner_config.json 未设置有效的 advance_key。")
        self._wait_foreground()
        self._check_stop()
        self._consume_steps(1, "advance_key")
        self.window.key_press(self.advance_vk, hold_ms=self.hold_ms)
        self._sleep_interruptible(self.advance_delay)
        return "continue"

    def _do_pause(self, step, row):
        message = step.get("message") or step.get("prompt") or "已到达计划暂停点"
        if step.get("beep", True):
            self._beep()
        self.log(f"[暂停] {message} · {row_summary(row)}")
        if self.dry_run:
            return "continue"
        if not step.get("wait_enter", True):
            self._reset_timer()
            return "continue"
        self._emit("按 Enter 继续，或按 Esc/F12 终止（可 Ctrl+C 关闭）。")
        try:
            self.input()
        except EOFError:
            self.log("[停止] 无标准输入，暂停后安全退出。")
            self.exit_code = 0
            return "stop"
        self._reset_timer()
        return "continue"

    def _do_stop(self, step, row):
        message = step.get("message") or "路线完成"
        if step.get("beep", True):
            self._beep()
        self.log(f"[停止] {message} · {row_summary(row)}")
        self.exit_code = 0
        return "stop"

    # -- decision / main loop --------------------------------------------

    def _execute_step(self, step, row):
        action = step["action"]
        if action == "checkpoint":
            result = self._do_checkpoint(row, step)
            if result == "stop":
                return "stop"
            if result == "continue":
                self.cursor += 1
            return "continue"
        if action == "choose":
            if step.get("checkpoint_before") or step.get("save_first") or step.get("checkpoint"):
                result = self._do_checkpoint(row, step)
                if result == "stop":
                    return "stop"
                if result == "interrupted":
                    return "continue"
            target, _mode = self._find_target(row)
            if (self.default_checkpoints and target and target.get("type") == "choice"
                    and self._dedup_key(row, target) not in getattr(self.manager, "handled", set())):
                result = self._do_checkpoint(row, step)
                if result == "stop":
                    return "stop"
                if result == "interrupted":
                    return "continue"
            result = self._do_choose(step, row)
            if result == "stop":
                return "stop"
            self.cursor += 1
            return "continue"
        if action == "pause":
            result = self._do_pause(step, row)
            if result == "stop":
                return "stop"
            if step.get("then") == "stop":
                stop_step = {
                    "message": step.get("stop_message") or "路线完成（手动步骤已结束）",
                    "beep": step.get("stop_beep", False),
                }
                return self._do_stop(stop_step, row)
            self.cursor += 1
            return "continue"
        if action == "stop":
            return self._do_stop(step, row)
        raise RouteError(f"未知动作：{action}")

    def _step(self, row):
        step = self._current_step()
        if step is not None and self._step_matches(step, row):
            return self._execute_step(step, row)
        target, mode = self._find_target(row)
        if self.default_checkpoints and target and target.get("type") == "choice":
            key = self._dedup_key(row, target)
            if key not in getattr(self.manager, "handled", set()):
                result = self._do_checkpoint(row, None)
                return "stop" if result == "stop" else "continue"
        if self._is_special(row, target, mode):
            self._beep()
            raise RunnerStop(
                f"遇到未规划的选项/地图界面，已暂停发键并安全停止：{row_summary(row)}", 2)
        if step is None:
            self._beep()
            raise RunnerStop(
                f"路线步骤已执行完但未遇到 stop 动作，已安全停止：{row_summary(row)}", 2)
        return self._do_advance()

    def run(self):
        if self.dry_run:
            return self.run_dry()
        self._validate_route()
        self._validate_keys()
        self.log(f"[启动] 路线 {self.route['name']} · 最多 {self.max_steps} 步 · "
                 f"Esc/F12 急停 · 失焦暂停 · 偏移基准 file_off(=code_off+0x3C)")
        if not self.manager.ready():
            raise RunnerStop("检查点模块未就绪：" + (self.manager._error_message() or "未知原因"), 1)
        while True:
            self._check_stop()
            resumed = self._wait_foreground()
            if resumed:
                self.idle_since = None
                self._reset_timer()
                self.alarm_kind = None
            state, row, info = self.probe.poll()
            now = self.clock()
            if state != "active":
                if self.idle_since is None:
                    self.idle_since = now
                if now - self.idle_since >= float(self.config["idle_seconds"]):
                    if self.alarm_kind != "idle":
                        self._beep()
                        self.log(f"[报警] 游戏处于 {state} 超过 {self.config['idle_seconds']:g} 秒，"
                                 f"已暂停发键。最后位置：{self.last_position}"
                                 + (f"（{info}）" if info else ""))
                        self.alarm_kind = "idle"
                    self.last_sig = None
                    self.last_change_at = now
                self.sleep(0.1)
                continue
            if self.alarm_kind == "idle":
                self.log("[恢复] 游戏状态恢复为 active，继续执行。")
                self.alarm_kind = None
            self.idle_since = None
            self.last_position = row_summary(row)
            sig = (row.get("script"), row.get("code_off"))
            if sig != self.last_sig:
                self.last_sig = sig
                self.last_change_at = now
                if self.alarm_kind == "stuck":
                    self.log("[恢复] 检测到位置变化，继续执行。")
                    self.alarm_kind = None
            elif now - self.last_change_at >= float(self.config["stuck_seconds"]):
                if self.alarm_kind != "stuck":
                    self._beep()
                    self.log(f"[报警] 同一位置超过 {self.config['stuck_seconds']:g} 秒无变化，"
                             f"已暂停发键：{row_summary(row)}")
                    self.alarm_kind = "stuck"
                self.sleep(0.1)
                continue
            script = row.get("script")
            node = row.get("nodeId")
            if script != self.last_script or node != self.last_node:
                self.log(f"[位置] {row_summary(row)}")
                self.last_script = script
                self.last_node = node
            result = self._step(row)
            if result == "stop":
                return self.exit_code

    def run_dry(self):
        self._validate_route()
        self._emit(f"[dry-run] 路线：{self.route['name']} · 最多 {self.max_steps} 步 · "
                 f"默认选项前自动存档={'开' if self.default_checkpoints else '关'}")
        self._emit("[dry-run] 按键配置：" + " · ".join(
            f"{field}={key_display(self.config.get(field))}" for field in KEY_FIELDS))
        self._emit(f"[dry-run] 节奏：advance_interval_ms={self.config['advance_interval_ms']} · "
                 f"key_hold_ms={self.config['key_hold_ms']} · "
                 f"stability_ms={self.config['checkpoint_stability_ms']} · "
                 f"choose_verify_seconds={self.config['choose_verify_seconds']:g}")
        self._emit("[dry-run] 偏移基准：file_off（STSC 文件头基准 = code_off + 0x3C）")
        for index, step in enumerate(self.route["steps"], 1):
            extra = ""
            if step["action"] == "choose":
                extra = f" · index={step['index']}"
                expected = self._format_choose_expected(step)
                if expected != "无额外校验":
                    extra += f" · 校验预期 {expected}（{self.verify_timeout:g}s）"
            elif step["action"] in ("pause", "stop"):
                extra = f" · message={step.get('message') or step.get('prompt') or ''}"
                if step["action"] == "pause" and step.get("then") == "stop":
                    extra += " · Enter 后停止"
            self._emit(f"[dry-run] 计划 {index}：{step['action']}{extra} · "
                     f"{match_summary(step.get('match') or {})}")
        errors = []
        if self.advance_vk is None:
            errors.append("advance_key 未设置")
        for step in self.route["steps"]:
            if step["action"] == "choose":
                if self.confirm_vk is None:
                    errors.append("confirm_key 未设置")
                if step["index"] > 0 and self.down_vk is None:
                    errors.append("down_key 未设置")
        if errors:
            self._emit("[dry-run] 配置提醒：" + "；".join(dict.fromkeys(errors)))
        state, row, info = self.probe.poll()
        if state != "active":
            self._emit(f"[dry-run] 当前状态：{state}"
                     + (f"（{info}）" if info else "")
                     + "；真实运行时会等待/按超时报警。")
            return 0
        self._emit(f"[dry-run] 当前位置：{row_summary(row)}")
        step = self._current_step()
        if step is not None and self._step_matches(step, row):
            self._dry_preview_step(step, row)
        else:
            target, mode = self._find_target(row)
            if (self.default_checkpoints and target and target.get("type") == "choice"
                    and self._dedup_key(row, target) not in getattr(self.manager, "handled", set())):
                self._emit(f"[dry-run] 将执行：自动保存选项前检查点 → {target['target_id']} → #017")
            elif self._is_special(row, target, mode):
                self._emit(f"[dry-run] 将执行：发现未规划的选项/地图界面，暂停发键并报警停止 · "
                         f"{row_summary(row)}")
            elif step is None:
                self._emit("[dry-run] 将执行：路线步骤已用完，暂停发键并安全停止")
            else:
                self._emit(f"[dry-run] 将执行：发送 advance_key={key_display(self.config.get('advance_key'))} "
                         f"推进对话（每 {self.config['advance_interval_ms']} ms 一次）")
        return 0

    def _dry_preview_step(self, step, row):
        action = step["action"]
        if action == "checkpoint":
            target = self._resolve_target(row, step)
            key = self._dedup_key(row, target)
            if key in getattr(self.manager, "handled", set()):
                self._emit(f"[dry-run] 将执行：checkpoint {target['target_id']}（已存在，跳过保存）")
            else:
                self._emit(f"[dry-run] 将执行：等待 {self.stability:g}s 稳定后 checkpoint "
                         f"{target['target_id']} → #017 并归档")
        elif action == "choose":
            down_text = key_display(self.config.get("down_key"))
            confirm_text = key_display(self.config.get("confirm_key"))
            expected = self._format_choose_expected(step)
            suffix = (f"；校验预期 {expected}（最多等 {self.verify_timeout:g}s）"
                      if expected != "无额外校验" else "")
            open_menu = "" if self._row_has_choice_menu(row) else "（若停在选项前对话，先 advance_key 打开菜单）"
            self._emit(f"[dry-run] 将执行：choose index={step['index']} → down_key × {step['index']} "
                     f"({down_text}) + confirm_key ({confirm_text}){suffix}{open_menu}")
        elif action == "pause":
            ending = " · Enter 后停止" if step.get("then") == "stop" else ""
            self._emit(f"[dry-run] 将执行：pause · {step.get('message') or step.get('prompt') or '暂停并提示音'}{ending}")
        elif action == "stop":
            self._emit(f"[dry-run] 将执行：stop · {step.get('message') or '安全停止'}")


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="只读探测 + 键盘推进的挂机建库脚本")
    parser.add_argument("--route", required=True, help="路线文件，例如 routes/test_one_choice.json")
    parser.add_argument("--config", default=CONFIG_NAME, help=f"按键配置文件（默认 {CONFIG_NAME}）")
    parser.add_argument("--max-steps", type=int, default=None,
                        help="最多发送/执行的操作步数（默认读配置，500）")
    parser.add_argument("--dry-run", action="store_true", help="只打印将要执行的动作，不发键、不写检查点")
    parser.add_argument("--no-default-checkpoints", action="store_true",
                        help="关闭“所有选项前节点自动存档”")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    route_path = Path(args.route)
    if not route_path.is_absolute() and not route_path.exists():
        route_path = ROOT / route_path
    config_path = Path(args.config)
    if not config_path.is_absolute() and not config_path.exists():
        config_path = ROOT / config_path
    try:
        config = load_runner_config(config_path)
        route = load_route(route_path)
        index = LiveIndex()
        probe = ReadOnlyProbe(index=index)
        window = WindowsInput()
        manager = CheckpointManager(index, overrides={"auto_enabled": False})
        runner = AutoRunner(
            route, config, manager, probe, window,
            max_steps=args.max_steps, dry_run=args.dry_run,
            no_default_checkpoints=args.no_default_checkpoints)
        try:
            return runner.run()
        finally:
            manager.close()
            probe.close()
    except (ConfigError, RouteError) as exc:
        print(f"配置/路线错误：{exc}", file=sys.stderr)
        return 1
    except EmergencyStop as exc:
        print(f"\n[紧急停止] {exc}", file=sys.stderr)
        return 130
    except RunnerStop as exc:
        if not exc.already_reported:
            print(f"\n[停止] {exc.message}", file=sys.stderr)
        return exc.code
    except KeyboardInterrupt:
        print("\n[停止] 收到 Ctrl+C，已安全退出。")
        return 130


if __name__ == "__main__":
    sys.exit(main())
