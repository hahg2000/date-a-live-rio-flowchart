"""Experimental patcher for transfer slot #017 (Game_016.dat) only.

Step-1 static verification against the installed game exe confirmed:
  * HADP has no checksum. The reader only checks magic "HADP" and the declared
    size at +0x04, then XOR-decrypts payload bytes 0x18..end.
  * Header +0x0E (word) is a random key-offset seed from the game's LCG PRNG.
    Header +0x17 is the low byte of GetLocalTime().wMilliseconds.
  * Header bytes 0x00..0x17 are plaintext. When the source template comes from
    another slot (for example Game_005.dat -> slot 6), writing #017 sets the
    header slot at 0x0C to 17, keeps every other header byte, and re-encodes
    payload bytes 0x18..end with the new slot delta. The source template file
    or node copy is never modified.

This script NEVER touches System.dat or Game_000..015.dat. It reads an existing
real checkpoint or save-assistant node copy as a template, only modifies
whitelisted Prm[] int32 fields (base 0x1210) and 0x8100 flag bits (base 0x11B0,
LSB-first), re-encodes with hadp_key_full.bin, and (with --write) backs up the
current Game_016.dat to checkpoints/_last_before_patch.dat before an atomic
write + readback check.

Examples:
  # Preview only (default; writes nothing):
  python -B -X utf8 app/patch_slot17.py --template "1st/day02_01a#0" --set-prm 3=2
  # Apply after preview:
  python -B -X utf8 app/patch_slot17.py --template "1st/day02_01a#0" --set-prm 3=2 --write
"""
from __future__ import annotations

import argparse
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import struct
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CHECKPOINT_DIR = ROOT / "checkpoints"
CHECKPOINT_INDEX = ROOT / "checkpoints.json"
PATCH_BACKUP_NAME = "_last_before_patch.dat"
DEFAULT_BACKUP_PATH = CHECKPOINT_DIR / PATCH_BACKUP_NAME
DEFAULT_SAVE_DIR = Path.home() / "Documents/Idea Factory/DATE A LIVE  RIO-REINCARNATION"
DEFAULT_SLOT_PATH = DEFAULT_SAVE_DIR / "Game_016.dat"

SIZE = 0x2038
HEADER = struct.Struct("<4sIIH2xHBBBBB")
HEADER_PREFIX_SIZE = 0x18
TRANSFER_SLOT = 17
KEY_PERIOD = 0x2000
KEY_SHIFT = 0xBA
KEY_SHA256 = "353b318ca68984f3b0dc901cb659c39c968081528e586e2f528e9e0547a7c11b"

FLAG_BASE = 0x11B0
FLAG_BITS = 756
MAX_FLAG_ID = FLAG_BITS - 1
PRM_BASE = 0x1210
PRM_DAY_INDEX = 10
SCRIPT_BASE = 0x1DF0
SCRIPT_END = 0x1E30
PREVIEW_BASE = 0xC0
PREVIEW_END = 0x3E4

# Default safe whitelist: character scores / route progress counters only.
ALLOWED_PRM_INDICES = frozenset(
    list(range(2, 8))       # 1st: 十香/折纸/四糸乃/狂三/琴里/凛祢 分数
    + [13]                  # 1st: 凛祢二级计数
    + list(range(17, 22))   # 1st: day04-05 各角色进度
    + list(range(258, 265))  # 2nd: 七位角色路线评分
    + list(range(266, 273))  # 2nd: 七位角色个人线进度
)
FIRST_CAST = ("十香", "折纸", "四糸乃", "狂三", "琴里")
SECOND_CAST = ("十香", "折纸", "四糸乃", "狂三", "琴里", "八舞", "美九")
PRM_LABELS = {
    0: "公共系统 / 演出条件参数",
    1: "1st 地图流程状态（0 开始 / 1 结束）",
    2: "十香路线分 / 好感",
    3: "折纸路线分 / 好感",
    4: "四糸乃路线分 / 好感",
    5: "狂三路线分 / 好感",
    6: "琴里路线分 / 好感",
    7: "凛祢首日事件分",
    8: "1st 前次约会角色代码",
    9: "1st 前次地图 / 角色代码（镜像）",
    10: "1st 天数 / 章节编号（禁止修改）",
    11: "1st 地图地点 / 事件索引",
    12: "1st 地图事件索引（辅助）",
    13: "凛祢路线二级计数",
    14: "1st 个人线代码 / 99 哨兵",
    15: "1st 日期事件选项标记",
    16: "1st 6/27 加油对象（1 十香 / 2 折纸 / 6 凛祢，4 狂三）",
    17: "十香 6/29–30 约会进度",
    18: "折纸 6/29–30 约会进度",
    19: "四糸乃 6/29–30 约会进度",
    20: "狂三 6/29–30 约会进度",
    21: "琴里 6/29–30 约会进度",
    22: "A2[6] 镜像剧情 / 系统计数",
    23: "A2[7] 镜像剧情 / 系统计数",
    24: "1st 地图 1 已完成事件计数",
    25: "1st 地图 2 已完成事件计数",
    26: "1st day04 角色 / 路线选择代码",
    27: "1st day04 角色 / 路线选择代码（辅助）",
    28: "A2[3] 镜像 / 周目地图变体参数",
    **{258 + i: f"2nd {name}路线评分" for i, name in enumerate(SECOND_CAST)},
    **{266 + i: f"2nd {name}个人线进度" for i, name in enumerate(SECOND_CAST)},
    522: "3rd 结局分歧计数 A",
    523: "3rd 结局分歧计数 B",
}
PRM_SHORT_LABELS = {
    0: "公共参数", 1: "地图状态",
    2: "十香", 3: "折纸", 4: "四糸乃", 5: "狂三", 6: "琴里",
    7: "凛祢事件", 8: "前次角色", 9: "前次代码",
    10: "天数", 11: "地点索引", 12: "事件索引",
    13: "凛祢二级", 14: "个人线代码", 15: "选项标记", 16: "加油对象",
    17: "十香进度", 18: "折纸进度", 19: "四糸乃进度", 20: "狂三进度", 21: "琴里进度",
    22: "A2[6]计数", 23: "A2[7]计数", 24: "地图 1 计数", 25: "地图 2 计数",
    26: "角色选择", 27: "路线选择", 28: "周目变体",
    **{258 + i: f"{name}评分" for i, name in enumerate(SECOND_CAST)},
    **{266 + i: f"{name}进度" for i, name in enumerate(SECOND_CAST)},
    522: "结局计数 A", 523: "结局计数 B",
}
PRM_GROUPS = {
    **{i: "first_scores" for i in range(2, 7)},
    7: "first_extra", 13: "first_extra",
    **{i: "first_progress" for i in range(17, 22)},
    **{i: "first_runtime" for i in (0, 1, 8, 9, 11, 12, 14, 15, 16, 22, 23, 24, 25, 26, 27, 28)},
    **{i: "second_scores" for i in range(258, 265)},
    **{i: "second_progress" for i in range(266, 273)},
    522: "third", 523: "third",
}
KEY_FLAG_IDS = (22, 23, 24, 25, 26, 28, 29, 32, 33)
FLAG_LABELS = {
    1: "1st 地图 1 / 十香事件标记",
    2: "1st 地图 1 / 折纸事件标记",
    3: "1st 地图 1 / 四糸乃事件标记",
    4: "1st 地图 1 / 狂三事件标记",
    5: "1st 地图 1 / 琴里事件标记",
    6: "1st 地图 1 / 凛祢事件标记",
    7: "剧本分支 / 周目路线标记",
    8: "1st 地图 1 / 地图 2 访问标记",
    9: "1st 地图引导 / 返回标记",
    10: "1st 地图 1 地点 10 访问标记",
    11: "1st 地图 1 地点 11 访问标记",
    12: "1st 地图 1 地点 12 访问标记",
    13: "1st 地图 1 地点 13 访问标记",
    14: "1st 地图 1 地点 14 访问标记",
    15: "1st 地图 1 地点 15 访问标记",
    16: "十香 day01 事件完成标记",
    17: "凛祢 6/27 门铃 / 加油分支标记",
    18: "6/27 剧情已见标记（跟随 0x8200[7]）",
    22: "6/29 候选 · 十香",
    23: "6/29 候选 · 折纸",
    24: "6/29 候选 · 四糸乃",
    25: "6/29 候选 · 狂三",
    26: "6/29 候选 · 琴里",
    27: "6/27 狂三分支标记",
    28: "后续周目解锁 / 凛祢地图入口前置（来自 0x8200[6]）",
    29: "后续周目开放（琴里 / 狂三前置）",
    30: "6/27 狂三事件标记",
    31: "6/27 狂三分支辅助标记",
    32: "凛祢线前置 A（day01 教室 · 凛祢）",
    33: "凛祢线前置 B（day02 楼梯平台 · 凛祢）",
    36: "6/27 十香事件标记",
    160: "1st 序章 / 演出标记 160",
    161: "1st 序章 / 演出标记 161",
    162: "1st 序章 / 演出标记 162",
    163: "1st 序章 / 演出标记 163",
}
FLAG_SHORT_LABELS = {
    1: "十香事件", 2: "折纸事件", 3: "四糸乃事件", 4: "狂三事件", 5: "琴里事件", 6: "凛祢事件",
    7: "分支标记", 8: "地图访问", 9: "地图引导", 10: "地点10", 11: "地点11", 12: "地点12",
    13: "地点13", 14: "地点14", 15: "地点15", 16: "十香 day01", 17: "凛祢门铃", 18: "6/27 已见",
    22: "十香候选", 23: "折纸候选", 24: "四糸乃候选", 25: "狂三候选", 26: "琴里候选",
    27: "狂三分支", 28: "后续周目 / 凛祢入口", 29: "二周目开放", 30: "狂三事件", 31: "狂三辅助",
    32: "凛祢前置 A", 33: "凛祢前置 B", 36: "十香事件", 160: "序章标记160", 161: "序章标记161",
    162: "序章标记162", 163: "序章标记163",
}


class PatchError(Exception):
    pass


def find_key(key_path=None):
    if key_path:
        candidates = [Path(key_path)]
    else:
        candidates = [
            ROOT / "hadp_key_full.bin",
            ROOT / "app" / "hadp_key_full.bin",
            ROOT.parent / "date-a-live-kimi" / "hadp_key_full.bin",
        ]
    for path in candidates:
        if not path.is_file():
            continue
        key = path.read_bytes()
        if len(key) != KEY_PERIOD:
            raise PatchError(f"掩码长度错误：{path}（需要 {KEY_PERIOD} 字节）")
        if hashlib.sha256(key).hexdigest() != KEY_SHA256:
            raise PatchError(f"掩码 SHA-256 校验失败：{path}")
        return key, path.resolve()
    raise PatchError(
        "找不到 hadp_key_full.bin；请放在项目根目录、app/ 或 ../date-a-live-kimi/，"
        "或用 --key 指定路径。")


def parse_header(data):
    if len(data) != SIZE:
        raise PatchError(f"存档长度不是 0x{SIZE:X}（实际 {len(data)}）")
    if data[:4] != b"HADP":
        raise PatchError("不是 HADP 存档（魔数不符）")
    (tag, declared, version, slot, year_month, day, _pad,
     hour, minute, second) = HEADER.unpack_from(data)
    if tag != b"HADP" or declared != SIZE or version != 2:
        raise PatchError(
            f"HADP 头无效：version={version} declared=0x{declared:X}")
    try:
        saved_at = datetime(year_month & 0xFFF, year_month >> 12,
                            day, hour, minute, second).isoformat(" ")
    except ValueError:
        saved_at = None
    word_0e = struct.unpack_from("<H", data, 0x0E)[0]
    return {
        "slot": slot,
        "version": version,
        "saved_at": saved_at,
        "word_0e": word_0e,
        "ms_0x17": data[0x17],
        "delta": KEY_SHIFT - (slot + word_0e),
    }


def _xor_payload_body(data, key, slot):
    word_0e = struct.unpack_from("<H", data, 0x0E)[0]
    delta = KEY_SHIFT - (slot + word_0e)
    return bytes(
        value ^ key[(index - delta) % KEY_PERIOD]
        for index, value in enumerate(data[HEADER_PREFIX_SIZE:]))


def xor_payload(data, key):
    """XOR payload 0x18..end with the game's key stream; header stays plaintext."""
    if len(data) != SIZE:
        raise PatchError("payload 长度无效")
    slot = struct.unpack_from("<H", data, 0x0C)[0]
    return data[:HEADER_PREFIX_SIZE] + _xor_payload_body(data, key, slot)


def encode_for_transfer(plain, key, target_slot=TRANSFER_SLOT):
    """Encode a decoded template payload for transfer slot #017.

    Only the slot word at 0x0C changes; all other header bytes stay identical.
    The key stream is recomputed from the target slot and the template's 0x0E
    word, matching the game's (and watch_saves.decode's) delta formula.
    """
    if len(plain) != SIZE:
        raise PatchError("payload 长度无效")
    if not 1 <= target_slot <= TRANSFER_SLOT:
        raise PatchError(f"目标槽号 #{target_slot} 无效。")
    header = bytearray(plain[:HEADER_PREFIX_SIZE])
    struct.pack_into("<H", header, 0x0C, target_slot)
    return bytes(header) + _xor_payload_body(plain, key, target_slot)


def resolve_template(value):
    direct = Path(value)
    if direct.is_file():
        return direct.resolve(), None
    if not direct.is_absolute():
        candidate = ROOT / direct
        if candidate.is_file():
            return candidate.resolve(), None
    if not CHECKPOINT_INDEX.is_file():
        raise PatchError(f"找不到模板文件 {value!r}，且 checkpoints.json 不存在。")
    try:
        entries = json.loads(CHECKPOINT_INDEX.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise PatchError(f"读取 checkpoints.json 失败：{exc}") from exc
    if isinstance(entries, dict):
        entries = entries.get("checkpoints", [])
    if not isinstance(entries, list):
        raise PatchError("checkpoints.json 不是数组。")
    matches = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        filename = entry.get("file")
        if not isinstance(filename, str):
            continue
        ids = {entry.get("id"), entry.get("target_id"), entry.get("node_id"),
               Path(filename).stem}
        if value in ids:
            path = (CHECKPOINT_DIR / filename).resolve()
            if path.is_file():
                matches[str(path)] = (path, entry)
    if len(matches) == 1:
        path, entry = next(iter(matches.values()))
        return path, entry
    if not matches:
        raise PatchError(
            f"模板 {value!r} 既不是存在的 .dat 文件，也没有匹配的检查点记录。")
    details = "；".join(
        f"{entry.get('id')} ({entry.get('saved_at') or '时间未知'})"
        for _path, entry in matches.values())
    raise PatchError(
        f"模板 {value!r} 匹配到多个检查点：{details}。请改用具体 .dat 路径或检查点 ID。")


def decode_template(raw, key):
    header = parse_header(raw)
    if not 1 <= header["slot"] <= TRANSFER_SLOT:
        raise PatchError(
            f"模板槽号为 #{header['slot']}，不在普通存档/中转槽 #001..#017 范围内；拒绝使用。")
    plain = xor_payload(raw, key)
    script_raw = plain[SCRIPT_BASE:SCRIPT_END].split(b"\0", 1)[0]
    if not script_raw:
        raise PatchError("模板明文中的剧本名为空，解码失败。")
    try:
        script = script_raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise PatchError("模板剧本名解码失败，可能密钥或模板不符。") from exc
    if any(plain[-24:]):
        raise PatchError("模板明文尾部 24 字节非零，疑似解码失败。")
    preview = plain[PREVIEW_BASE:PREVIEW_END].split(b"\0", 1)[0].decode(
        "utf-8", "replace")
    return header, plain, script, preview


def _parse_int(text, label):
    text = str(text).strip()
    if not text:
        raise PatchError(f"{label} 不能为空。")
    try:
        return int(text, 0)
    except ValueError:
        try:
            return int(text, 10)
        except ValueError as exc:
            raise PatchError(f"{label} 不是整数：{text!r}") from exc


def _parse_prm_index(text):
    text = str(text).strip()
    if text.lower().startswith("prm[") and text.endswith("]"):
        text = text[4:-1].strip()
    elif text.startswith("[") and text.endswith("]"):
        text = text[1:-1].strip()
    return _parse_int(text, "Prm 索引")


def _parse_flag_index(text):
    text = str(text).strip()
    lower = text.lower()
    if ((lower.startswith("0x8100[") or lower.startswith("8100["))
            and text.endswith("]")):
        text = text[text.index("[") + 1:-1].strip()
    elif text.startswith("[") and text.endswith("]"):
        text = text[1:-1].strip()
    return _parse_int(text, "0x8100 旗标编号")


def whitelist_meta():
    """Metadata shared by the CLI/HTTP UI: allowed fields + Chinese labels."""
    prm_fields = []
    for index in sorted(ALLOWED_PRM_INDICES):
        prm_fields.append({
            "index": index,
            "label": PRM_LABELS.get(index, f"Prm[{index}]"),
            "short": PRM_SHORT_LABELS.get(index, f"Prm[{index}]"),
            "group": PRM_GROUPS.get(index, "other"),
            "address": f"0x{prm_address(index):04X}",
            "value_type": "int32",
        })
    flag_fields = []
    for flag_id in KEY_FLAG_IDS:
        flag_fields.append({
            "id": flag_id,
            "label": FLAG_LABELS.get(flag_id, f"0x8100[{flag_id}]"),
            "short": FLAG_SHORT_LABELS.get(flag_id, f"#{flag_id}"),
            "address": f"0x{flag_address(flag_id):04X}",
            "bit": flag_id % 8,
        })
    return {
        "prm_fields": prm_fields,
        "flag_fields": flag_fields,
        "allowed_prm_indices": sorted(ALLOWED_PRM_INDICES),
        "allowed_flag_range": {"min": 0, "max": MAX_FLAG_ID},
        "forbidden": {
            "prm_indices": [PRM_DAY_INDEX],
            "script_offset": "0x1DF0",
            "note": "禁止修改天数 Prm[10]、0x1DF0 剧本名、画面/图层/文本区域；来源模板槽号不是 #017 时写入只把 header 0x0C 归一为 17，其余 header 字节与来源模板一致。",
        },
    }


def _assignment_tokens(values, option_name):
    tokens = []
    for raw in values or []:
        for part in str(raw).split(","):
            part = part.strip()
            if not part:
                continue
            if "=" not in part:
                raise PatchError(f"{option_name} 格式应为 INDEX=VALUE：{part!r}")
            left, right = part.split("=", 1)
            tokens.append((left.strip(), right.strip()))
    return tokens


def validate_prm_index(index, allowed=None):
    if isinstance(index, bool) or not isinstance(index, int):
        raise PatchError(f"Prm 索引必须是整数：{index!r}")
    if index == PRM_DAY_INDEX:
        raise PatchError(
            f"禁止修改 Prm[{PRM_DAY_INDEX}]（天数/章节编号，0x{PRM_BASE + 4 * index:04X}）。")
    allowed_set = ALLOWED_PRM_INDICES if allowed is None else set(allowed)
    if index not in allowed_set:
        allowed_text = ", ".join(str(i) for i in sorted(allowed_set))
        if allowed is None:
            raise PatchError(
                f"Prm[{index}] 不在默认白名单中，拒绝修改。允许的索引：{allowed_text}")
        raise PatchError(
            f"Prm[{index}] 不在推演重放白名单中，拒绝修改。允许的索引：{allowed_text}")
    return index


def validate_prm_update(index, value, allowed=None):
    index = validate_prm_index(index, allowed)
    if isinstance(value, bool) or not isinstance(value, int):
        raise PatchError(f"Prm[{index}] 的值必须是整数：{value!r}")
    if not -(1 << 31) <= value <= (1 << 31) - 1:
        raise PatchError(f"Prm[{index}] 超出 int32 范围：{value}")
    return index, value


def validate_flag_update(flag_id, value, allowed=None):
    if isinstance(flag_id, bool) or not isinstance(flag_id, int):
        raise PatchError(f"0x8100 旗标编号必须是整数：{flag_id!r}")
    if not 0 <= flag_id <= MAX_FLAG_ID:
        raise PatchError(
            f"0x8100 旗标编号必须在 0..{MAX_FLAG_ID} 之间：{flag_id}")
    if allowed is not None and flag_id not in set(allowed):
        raise PatchError(
            f"0x8100[{flag_id}] 不在推演重放白名单中，拒绝修改。")
    if isinstance(value, bool):
        value = int(value)
    if value not in (0, 1):
        raise PatchError(f"0x8100[{flag_id}] 的值只能是 0 或 1：{value!r}")
    return flag_id, value


def normalize_prm_updates(raw, allowed=None):
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise PatchError('prm 必须是对象，如 {"3": 2}。')
    updates = {}
    for raw_key, raw_value in raw.items():
        index = _parse_prm_index(raw_key) if isinstance(raw_key, str) else raw_key
        index, value = validate_prm_update(index, raw_value, allowed)
        if index in updates and updates[index] != value:
            raise PatchError(f"Prm[{index}] 指定了冲突的值。")
        updates[index] = value
    return updates


def normalize_flag_updates(raw, allowed=None):
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise PatchError('flags_8100 必须是对象，如 {"28": 1}。')
    updates = {}
    for raw_key, raw_value in raw.items():
        flag_id = _parse_flag_index(raw_key) if isinstance(raw_key, str) else raw_key
        flag_id, value = validate_flag_update(flag_id, raw_value, allowed)
        if flag_id in updates and updates[flag_id] != value:
            raise PatchError(f"0x8100[{flag_id}] 指定了冲突的值。")
        updates[flag_id] = value
    return updates


def collect_prm_updates(values):
    updates = {}
    for index_text, value_text in _assignment_tokens(values, "--set-prm"):
        index = _parse_prm_index(index_text)
        value = _parse_int(value_text, f"Prm[{index}] 的值")
        index, value = validate_prm_update(index, value)
        if index in updates and updates[index] != value:
            raise PatchError(f"--set-prm 对 Prm[{index}] 指定了冲突的值。")
        updates[index] = value
    return updates


def collect_flag_updates(values):
    updates = {}
    for index_text, value_text in _assignment_tokens(values, "--set-flag"):
        flag_id = _parse_flag_index(index_text)
        value = _parse_int(value_text, f"0x8100[{flag_id}] 的值")
        flag_id, value = validate_flag_update(flag_id, value)
        if flag_id in updates and updates[flag_id] != value:
            raise PatchError(f"--set-flag 对 0x8100[{flag_id}] 指定了冲突的值。")
        updates[flag_id] = value
    return updates


def prm_address(index):
    return PRM_BASE + index * 4


def flag_address(flag_id):
    return FLAG_BASE + flag_id // 8


def read_prm(plain, index):
    return struct.unpack_from("<i", plain, prm_address(index))[0]


def read_flag(plain, flag_id):
    address = flag_address(flag_id)
    return (plain[address] >> (flag_id % 8)) & 1


def build_patch(template_raw, key, prm_updates, flag_updates, replay_whitelist=None):
    template_raw = bytes(template_raw)
    prm_allowed = None
    flag_allowed = None
    if replay_whitelist is not None:
        if not isinstance(replay_whitelist, dict):
            raise PatchError("推演重放白名单格式无效。")
        prm_allowed = replay_whitelist.get("prm")
        flag_allowed = replay_whitelist.get("flags")
        if prm_allowed is None or flag_allowed is None:
            raise PatchError("推演重放白名单缺少 prm 或 flags。")
    prm_updates = normalize_prm_updates(dict(prm_updates or {}), prm_allowed)
    flag_updates = normalize_flag_updates(dict(flag_updates or {}), flag_allowed)
    header, before_plain, script, preview = decode_template(template_raw, key)
    after = bytearray(before_plain)
    allowed_offsets = set()
    changes = []

    for index in sorted(prm_updates):
        value = prm_updates[index]
        address = prm_address(index)
        old = read_prm(before_plain, index)
        if old != value:
            struct.pack_into("<i", after, address, value)
            allowed_offsets.update(range(address, address + 4))
            changes.append(f"Prm[{index}] (0x{address:04X}): {old} -> {value}")
        else:
            changes.append(f"Prm[{index}] (0x{address:04X}): 保持 {old}")

    for flag_id in sorted(flag_updates):
        value = flag_updates[flag_id]
        address = flag_address(flag_id)
        old = read_flag(before_plain, flag_id)
        if old != value:
            mask = 1 << (flag_id % 8)
            if value:
                after[address] |= mask
            else:
                after[address] &= ~mask & 0xFF
            allowed_offsets.add(address)
            changes.append(
                f"0x8100[{flag_id}] (0x{address:04X} bit{flag_id % 8}): {old} -> {value}")
        else:
            changes.append(
                f"0x8100[{flag_id}] (0x{address:04X} bit{flag_id % 8}): 保持 {old}")

    after_plain = bytes(after)
    changed_offsets = {
        offset for offset, (before, now) in enumerate(zip(before_plain, after_plain))
        if before != now
    }
    if not changed_offsets.issubset(allowed_offsets):
        extra = sorted(changed_offsets - allowed_offsets)
        raise PatchError(
            "内部安全检查失败：白名单之外出现字节变化："
            + ", ".join(f"0x{offset:04X}" for offset in extra[:8]))
    if after_plain[:HEADER_PREFIX_SIZE] != before_plain[:HEADER_PREFIX_SIZE]:
        raise PatchError("内部安全检查失败：header 0x0000..0x0017 被改动。")
    if after_plain[SCRIPT_BASE:SCRIPT_END] != before_plain[SCRIPT_BASE:SCRIPT_END]:
        raise PatchError("内部安全检查失败：0x1DF0 剧本名区域被改动。")
    day_address = prm_address(PRM_DAY_INDEX)
    if (after_plain[day_address:day_address + 4]
            != before_plain[day_address:day_address + 4]):
        raise PatchError("内部安全检查失败：Prm[10] 天数区域被改动。")

    source_slot = header["slot"]
    new_raw = encode_for_transfer(after_plain, key, TRANSFER_SLOT)
    expected_header = bytearray(template_raw[:HEADER_PREFIX_SIZE])
    struct.pack_into("<H", expected_header, 0x0C, TRANSFER_SLOT)
    if new_raw[:HEADER_PREFIX_SIZE] != bytes(expected_header):
        raise PatchError("内部安全检查失败：除槽号 0x0C..0x0D 外 header 发生变化。")
    new_header = parse_header(new_raw)
    expected_delta = KEY_SHIFT - (TRANSFER_SLOT + header["word_0e"])
    if (new_header["slot"] != TRANSFER_SLOT
            or new_header["word_0e"] != header["word_0e"]
            or new_header["delta"] != expected_delta
            or new_header["ms_0x17"] != header["ms_0x17"]):
        raise PatchError("重新编码后 header 的 slot/0x0E/delta/0x17 不符合目标 #017。")
    expected_plain = bytearray(after_plain)
    struct.pack_into("<H", expected_plain, 0x0C, TRANSFER_SLOT)
    plain_check = xor_payload(new_raw, key)
    if plain_check != bytes(expected_plain):
        raise PatchError("重新编码后回读明文与预期不一致。")

    # Final decode-level assertions.
    for index, value in prm_updates.items():
        if read_prm(plain_check, index) != value:
            raise PatchError(f"回读校验失败：Prm[{index}] 未达到预期值 {value}。")
    for flag_id, value in flag_updates.items():
        if read_flag(plain_check, flag_id) != value:
            raise PatchError(
                f"回读校验失败：0x8100[{flag_id}] 未达到预期值 {value}。")
    changed_raw = {
        offset for offset, (before, now) in enumerate(zip(template_raw, new_raw))
        if before != now
    }
    if source_slot == TRANSFER_SLOT:
        # Same-slot templates keep byte-for-byte header and only change the
        # whitelisted ciphertext bytes.
        if not changed_raw.issubset(allowed_offsets):
            raise PatchError("重新编码后原始文件在非白名单偏移处发生变化。")
    else:
        changed_header = {
            offset for offset, (before, now) in enumerate(
                zip(template_raw[:HEADER_PREFIX_SIZE], expected_header))
            if before != now
        }
        if not changed_header.issubset({0x0C, 0x0D}):
            raise PatchError("重新编码后原始 header 在槽号之外发生变化。")

    return {
        "header": new_header,
        "template_header": header,
        "template_slot": source_slot,
        "script": script,
        "preview": preview,
        "before_plain": before_plain,
        "after_plain": after_plain,
        "new_raw": new_raw,
        "changes": changes,
        "changed_offsets": sorted(changed_offsets),
        "changed_raw_offsets": sorted(changed_raw),
        "header_hex": new_raw[:HEADER_PREFIX_SIZE].hex(" "),
        "template_header_hex": template_raw[:HEADER_PREFIX_SIZE].hex(" "),
    }


def atomic_write_bytes(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    temp = Path(temp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if temp.read_bytes() != data:
            raise PatchError(f"临时文件写入校验失败：{path.name}")
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def validate_slot_path(slot_path):
    path = Path(slot_path)
    if path.name.lower() != "game_016.dat":
        raise PatchError(
            f"只允许写入中转槽 Game_016.dat（#017）；拒绝目标：{path.name}")
    if path.name.lower() == "system.dat":
        raise PatchError("拒绝写入 System.dat。")
    if path.exists() and path.is_symlink():
        raise PatchError("中转槽路径是符号链接，已拒绝。")
    return path


def backup_current_slot(slot_path, backup_path):
    slot_path = Path(slot_path)
    backup_path = Path(backup_path)
    if not slot_path.is_file():
        raise PatchError(
            f"找不到当前中转槽 {slot_path}；没有原 #017 可备份，已中止。")
    current = slot_path.read_bytes()
    if len(current) != SIZE or current[:4] != b"HADP":
        raise PatchError("当前 Game_016.dat 不是有效的 HADP 存档，已中止且未写入。")
    parse_header(current)
    if backup_path.exists() and backup_path.is_symlink():
        raise PatchError("备份路径是符号链接，已拒绝。")
    atomic_write_bytes(backup_path, current)
    if backup_path.read_bytes() != current:
        raise PatchError("备份回读校验失败，未写入中转槽。")
    return current


def apply_patch(patch, slot_path, backup_path):
    slot_path = validate_slot_path(slot_path)
    backup_path = Path(backup_path)
    old_slot = backup_current_slot(slot_path, backup_path)
    atomic_write_bytes(slot_path, patch["new_raw"])
    readback = slot_path.read_bytes()
    if readback != patch["new_raw"]:
        try:
            atomic_write_bytes(slot_path, old_slot)
        except Exception:
            pass
        raise PatchError(
            f"Game_016.dat 写入后回读不一致，已尝试恢复原槽；备份在 {backup_path}")
    if backup_path.read_bytes() != old_slot:
        raise PatchError("备份文件回读校验失败。")
    return old_slot, readback


def restore_patch_backup(slot_path, backup_path):
    """One-click undo: restore checkpoints/_last_before_patch.dat to #017 only."""
    slot_path = validate_slot_path(slot_path)
    backup_path = Path(backup_path)
    if not backup_path.is_file():
        raise PatchError(f"没有可撤销的补丁备份：{backup_path}")
    if backup_path.is_symlink():
        raise PatchError("补丁备份路径是符号链接，已拒绝。")
    data = backup_path.read_bytes()
    if len(data) != SIZE or data[:4] != b"HADP":
        raise PatchError("补丁备份不是有效的 HADP 存档，已中止还原。")
    header = parse_header(data)
    if header["slot"] != TRANSFER_SLOT:
        raise PatchError(
            f"补丁备份槽号为 #{header['slot']}，不是 #017，已中止还原。")
    atomic_write_bytes(slot_path, data)
    if slot_path.read_bytes() != data:
        raise PatchError("还原后回读校验失败，请检查补丁备份。")
    return data


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="只针对中转槽 #017（Game_016.dat）的实验性 Prm/0x8100 修补脚本")
    parser.add_argument(
        "--template", required=True,
        help="模板检查点：.dat 路径，或 checkpoints.json 的节点 ID/检查点 ID，例如 1st/day02_01a#0")
    parser.add_argument(
        "--set-prm", action="append", default=[], metavar="INDEX=VALUE",
        help="修改白名单内的 Prm[INDEX]（基址 0x1210）；可重复或逗号分隔，如 3=2")
    parser.add_argument(
        "--set-flag", "--set-8100", dest="set_flags", action="append", default=[],
        metavar="ID=0|1",
        help="修改 0x8100[ID]（基址 0x11B0，LSB-first）；可重复或逗号分隔，如 28=1")
    parser.add_argument(
        "--write", action="store_true",
        help="确认预览无误后备份并原子写入 Game_016.dat；不加时只校验和预览，不写任何文件")
    parser.add_argument(
        "--slot-path", default=str(DEFAULT_SLOT_PATH),
        help=f"中转槽路径（只允许文件名 Game_016.dat；默认 {DEFAULT_SLOT_PATH}）")
    parser.add_argument(
        "--backup-path", default=str(DEFAULT_BACKUP_PATH),
        help=f"原 #017 备份路径（默认 {DEFAULT_BACKUP_PATH}）")
    parser.add_argument(
        "--key", default=None, help="hadp_key_full.bin 路径（默认自动查找）")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    try:
        prm_updates = collect_prm_updates(args.set_prm)
        flag_updates = collect_flag_updates(args.set_flags)
        if not prm_updates and not flag_updates:
            raise PatchError("至少指定一个 --set-prm 或 --set-flag/--set-8100。")
        template_path, entry = resolve_template(args.template)
        key, key_path = find_key(args.key)
        template_raw = template_path.read_bytes()
        patch = build_patch(template_raw, key, prm_updates, flag_updates)
        header = patch["header"]
        source_header = patch["template_header"]
        slot_path = validate_slot_path(args.slot_path)

        print(f"模板：{template_path}")
        if entry:
            print(f"检查点记录：{entry.get('id')} · target={entry.get('target_id')} · "
                  f"script={entry.get('script')}")
        print(f"模板信息：script={patch['script']} · 来源槽=#{source_header['slot']:03d} · "
              f"saved_at={source_header['saved_at'] or '未知'}")
        print(f"输出槽号：#{header['slot']:03d}（Game_016.dat 中转槽）")
        print(f"模板 Header：{patch['template_header_hex']}")
        print(f"输出 Header：{patch['header_hex']}")
        print(f"保留字段：0x0E=0x{header['word_0e']:04X} · "
              f"delta={header['delta']} · 0x17=0x{header['ms_0x17']:02X}"
              "（除 0x0C 槽号外均与模板一致，并按目标槽号重新编码）")
        print(f"密钥：{key_path}（SHA-256 校验通过）")
        print("修改项：")
        for line in patch["changes"]:
            print("  " + line)
        if patch["changed_offsets"]:
            offsets = ", ".join(f"0x{o:04X}" for o in patch["changed_offsets"])
            print(f"明文变更字节：{offsets}")
        else:
            print("明文变更字节：无（所有字段已是目标值）")
        print("安全检查：仅白名单字段发生变化；0x1DF0 剧本名、Prm[10] 天数、"
              "header 与画面/图层/文本区域均未改动。")
        print("重新编码与明文回读：通过")

        if not args.write:
            print("未加 --write：仅预览校验，未修改任何文件。")
            return 0

        old_slot, readback = apply_patch(patch, slot_path, Path(args.backup_path))
        print(f"已备份原 #017 → {Path(args.backup_path)}（{len(old_slot)} 字节，"
              f"sha256={hashlib.sha256(old_slot).hexdigest()[:16]}…）")
        print(f"已原子写入 {slot_path} 并回读校验通过"
              f"（sha256={hashlib.sha256(readback).hexdigest()[:16]}…）")
        final_plain = xor_payload(readback, key)
        for index, value in prm_updates.items():
            actual = read_prm(final_plain, index)
            print(f"回读确认：Prm[{index}] == {actual}")
        for flag_id, value in flag_updates.items():
            actual = read_flag(final_plain, flag_id)
            print(f"回读确认：0x8100[{flag_id}] == {actual}")
        print("下一步：切回游戏 Load #017，并用实时探针确认画面正常、参数符合预期。")
        return 0
    except PatchError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
