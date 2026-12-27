"""Optional read-only DALRR monitor + checkpoint/patch server. Run with python -B app/live_server.py on Windows.

/live reads game memory with PROCESS_VM_READ | PROCESS_QUERY_INFORMATION only.
Never sends keyboard or mouse input and never writes game memory.
/checkpoint/* and /patch/* only read archived checkpoint files and save-assistant
node copies (the SQLite vault is opened read-only) and, when the user explicitly
requests restore, synthesize or patch, overwrite the dedicated transfer slot
Game_016.dat (#017) after backing it up. Source templates from ordinary slots
have their header 0x0C normalized to 17 and their payload re-encoded for #017.
/checkpoint/synthesize replays real STSC scripts to compute legal Prm[]/0x8100
values and only accepts a template whose script/node matches the replay frontier.
System.dat is only read for 0x8200 reference; Game_000..015.dat, original copies
and System.dat are never touched.
"""
import argparse
from bisect import bisect_right
from contextlib import contextmanager
from datetime import datetime
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import struct
import sys
from threading import Lock
from urllib.parse import urlsplit

from build_guide import APP_DIR, GAME, ROOT, SAVES, index_blocks, scripts, u32
from runtime_paths import SCRIPT
from live_probe import GameReader, IdleSignal, ProbeError
from story_index import StoryIndex
from stsc import instructions
from checkpoint_manager import (CheckpointError, CheckpointManager, CheckpointNotFound,
                                decode_save)
from state_replay import ReplayEngine, ReplayError, node_label
from watch_saves import (SYSTEM_SIZE, decode as decode_hadp,
                         flags as read_flags, load_addresses)
import patch_slot17
import template_store

ADDRESS = ("127.0.0.1", 8765)
ENTRY = 0x3C
KINDS = {0x01: "Exit", 0x0F: "FileJump", 0x50: "Mes", 0x53: "SetChoice", 0x54: "ShowChoices",
         0x56: "MapPlace", 0x5A: "MapStart", 0x5B: "MapInit", 0x8E: "Ending"}
MAX_BODY = 64 * 1024


class LiveIndex:
    """Use the same script pack, menu IDs and condition trees as the offline page."""
    def __init__(self):
        mapping = json.loads((APP_DIR / "prm_map.json").read_text(encoding="utf-8-sig"))
        archive = (GAME / SCRIPT).read_bytes()
        if hashlib.sha256(archive).hexdigest() != mapping["metadata"]["pck_sha256"]:
            raise ValueError("Script.pck 与参数表不匹配")
        blocks = dict(scripts(archive, include_memory=True))
        memory = blocks.pop("memory")
        nodes = index_blocks(blocks)
        self.story = StoryIndex(blocks, nodes, memory)
        self.nodes = nodes
        self.indices = tuple(v["index"] for v in mapping["parameters"])
        if len(self.indices) != 59 or set(self.indices) != self.story.conditions.parameters:
            raise ValueError("Prm 索引与当前剧本不匹配")
        self.headers = {(b[12:44].split(b"\0")[0].decode("ascii").lower(), u32(b, 56)): path
                        for path, b in blocks.items()}
        self.cache = {}

    def anchors(self, path):
        if path not in self.cache:
            pcs, anchors = [ENTRY], [dict(kind="ScriptStart", offset=ENTRY)]
            for pc, op, text in instructions(self.story.blocks[path]):
                if op in KINDS:
                    pcs.append(pc)
                    anchor = dict(kind=KINDS[op], offset=pc)
                    if op == 0x50:
                        anchor["text"] = text.replace("\\n", "\n").strip()
                    anchors.append(anchor)
            self.cache[path] = pcs, anchors
        return self.cache[path]

    def locate(self, path, anchor, pc, prm):
        nodes = self.story.by_path.get(path)
        if not nodes:
            # A Friday replay can reuse a Thursday scene. Prefer Friday's map.
            places = self.story.event_maps.get(path, [])
            if len(places) > 1:
                day = prm.get("10")
                matches = [n for n, _ in places if n["id"].startswith(f"1st/day0{day}_mp")]
                if len(matches) == 1:
                    return matches[0], "事件所在地图"
                return None, "地图入口不唯一"
            return self.story.nearby(path)
        if len(nodes) == 1:
            return nodes[0], anchor["kind"]
        # A choice list belongs to the following ShowChoices. Otherwise stay
        # with the preceding question, including the answer dialogue.
        # Two nested menus sit physically inside answer A. Answer B skips
        # the inner menu entirely, despite having a higher program counter.
        bypass = {"1st/day03_ORIGAMI1": 0x630, "1st/day03_TOUKA2": 0xE43}
        if path in bypass and pc >= bypass[path]:
            return nodes[0], "外层分支"
        if anchor["kind"] == "SetChoice":
            return next((n for n in nodes if n["menuOffset"] >= anchor["offset"]), nodes[-1]), "选项菜单"
        return next((n for n in reversed(nodes) if n["menuOffset"] <= pc), nodes[0]), anchor["kind"]

    def project(self, raw):
        path = self.headers.get((raw["script_raw"].lower(), raw["script_id"]))
        # The probe reports IP relative to the entry point. STSC instructions
        # and the guide's menu/condition offsets are relative to the header.
        pc = ENTRY + raw["code_off"]
        if not path or not ENTRY <= pc < u32(self.story.blocks[path], 61):
            raise IdleSignal("等待有效剧本")
        pcs, anchors = self.anchors(path)
        anchor = anchors[bisect_right(pcs, pc)-1]
        node, method = self.locate(path, anchor, pc, raw["prm"])
        if path.startswith("1st/day04_") and raw["prm"]["10"] == 5 and path in self.story.event_maps:
            node = self.story.by_path["1st/day05_mp2"][0]
            method = "6/30 补看事件"
        row = dict(script=path, code_off=raw["code_off"], anchor=anchor, prm=raw["prm"],
                   flags_8100=raw["flags_8100"], flags_8200=raw["flags_8200"],
                   nodeId=node["id"] if node else None, method=method)
        conditions = self.story.conditions
        row.update(refs=conditions.refs[path], checks=conditions.checks(path, row))
        return row


class LiveMonitor:
    def __init__(self, index, reader):
        self.index, self.reader = index, reader
        self.lock = Lock()
        self.last_valid = None
        self.last_state = "disconnected"
        self.error = None

    def poll(self):
        with self.lock:
            now = datetime.now().astimezone().isoformat(timespec="milliseconds")
            try:
                raw = self.reader.read()
                if raw is not None:
                    row = self.index.project(raw)
                    self.last_valid = dict(state="active", updated_at=now, **row)
                    self.last_state = "active"
                    self.error = None
                    return self.last_valid
            except IdleSignal:
                self.last_state = "idle"
                return dict(state="idle", updated_at=now, last_valid=self.last_valid)
            except (ProbeError, OSError) as exc:
                self.reader.close()
                if self.error != str(exc):
                    self.error = str(exc)
                    print(self.error, file=sys.stderr, flush=True)
            self.last_valid = None
            self.last_state = "disconnected"
            return dict(state="disconnected", updated_at=now)


def _patch_backup_path(manager):
    return manager.checkpoint_dir / patch_slot17.PATCH_BACKUP_NAME


def _patch_key(manager):
    if manager.key is not None:
        return manager.key
    return patch_slot17.find_key()[0]


def _vault_path(manager):
    path = getattr(manager, "vault_path", None)
    if path is not None:
        return path
    return template_store.default_vault_path(getattr(manager, "root", ROOT))


def _all_template_entries(manager):
    """Archived checkpoints plus save-assistant node copies (read-only)."""
    with manager.lock:
        entries = list(manager.entries)
    entries.extend(template_store.list_node_copies(_vault_path(manager)))
    return entries


def _template_raw(manager, entry):
    if template_store.copy_id_of(entry) is not None:
        try:
            return template_store.read_copy(_vault_path(manager), entry)["content"]
        except template_store.TemplateStoreError as exc:
            raise CheckpointError(str(exc)) from exc
    path = manager._checkpoint_path(entry.get("file"))
    if not path.is_file():
        raise CheckpointNotFound("模板检查点文件不存在。")
    return path.read_bytes()


def _template_label(entry, replay=None):
    label = entry.get("label") or ""
    if label:
        return str(label)
    target = _template_target_id(entry)[0]
    if replay is not None:
        node = replay.node_by_id.get(target)
        if node:
            return node_label(node)
    return target or str(entry.get("id") or "")


def _template_when(entry, header=None):
    return (str((header or {}).get("saved_at") or "")
            or str(entry.get("saved_at") or "")
            or str(entry.get("captured_at") or ""))


def _patch_template_summary(manager, entry, key, replay=None):
    try:
        raw = _template_raw(manager, entry)
        header, plain, script, _preview = patch_slot17.decode_template(raw, key)
    except (CheckpointError, patch_slot17.PatchError, OSError, ValueError):
        return None
    prm = {str(index): patch_slot17.read_prm(plain, index)
           for index in patch_slot17.ALLOWED_PRM_INDICES}
    flags_set = [flag_id for flag_id in range(patch_slot17.FLAG_BITS)
                 if patch_slot17.read_flag(plain, flag_id)]
    source = entry.get("source") or ""
    return {
        "id": entry.get("id"),
        "file": entry.get("file"),
        "target_id": entry.get("target_id") or entry.get("node_id") or "",
        "node_id": entry.get("node_id") or entry.get("target_id") or "",
        "script": script or entry.get("script") or "",
        "saved_at": header.get("saved_at") or entry.get("saved_at") or "",
        "captured_at": entry.get("captured_at") or "",
        "source": source,
        "source_label": "存档助手节点副本" if source == "save_assistant" else "检查点",
        "source_slot": header.get("slot"),
        "type": entry.get("type") or "",
        "label": _template_label(entry, replay),
        "note": entry.get("note") or "",
        "prm": prm,
        "flags_set": flags_set,
    }


def load_system_flags_readonly(key, max_system, path=None):
    """Read System.dat 0x8200 as a reference only; never open it for writing."""
    path = Path(path) if path is not None else Path(SAVES) / "System.dat"
    if key is None:
        return [0] * (max_system + 1), str(path), "未加载存档掩码；0x8200 按 0 处理"
    if not path.is_file():
        return [0] * (max_system + 1), str(path), "未找到 System.dat；0x8200 按 0 处理"
    try:
        plain = decode_hadp(path.read_bytes(), key, system=True)
        values = read_flags(plain, 0x0508, max_system, SYSTEM_SIZE)
        return values, str(path), None
    except (OSError, ValueError, struct.error) as exc:
        return [0] * (max_system + 1), str(path), f"读取 System.dat 0x8200 失败：{exc}；按 0 处理"


def build_replay_engine(index, manager=None):
    key = getattr(manager, "key", None)
    max_system = index.story.conditions.max_system
    values, path, warning = load_system_flags_readonly(key, max_system)
    engine = ReplayEngine(index.story.blocks, index.nodes, index.indices, values,
                          system_source="System.dat 0x8200（只读）")
    engine.system_path = path
    engine.system_warning = warning
    return engine


def _template_target_id(entry):
    target = entry.get("target_id") if isinstance(entry.get("target_id"), str) else ""
    node = entry.get("node_id") if isinstance(entry.get("node_id"), str) else ""
    return (target or node).strip(), target.strip(), node.strip()


def _template_display(entry, node_id=None, replay=None, header=None):
    label = _template_label(entry, replay)
    when = _template_when(entry, header) or "时间未知"
    node = node_id or _template_target_id(entry)[0]
    if label:
        return f"{label} · {when}"
    return f"{node or entry.get('id')} · {when}"


def _template_full(manager, entry, key):
    if not isinstance(entry, dict) or not entry.get("id"):
        raise CheckpointError("模板记录无效。")
    try:
        raw = _template_raw(manager, entry)
        header, plain, script, preview = patch_slot17.decode_template(raw, key)
    except patch_slot17.PatchError as exc:
        raise CheckpointError(f"模板无法解码：{exc}") from exc
    if entry.get("script") and str(entry["script"]).strip().casefold() != script.casefold():
        raise CheckpointError(
            f"模板记录的 script（{entry.get('script')}）与文件内剧本（{script}）不一致，已拒绝。")
    if not manager.addresses:
        raise CheckpointError("参数地址表未加载，无法读取模板参数。")
    prm = {str(index): struct.unpack_from("<i", plain, int(address))[0]
           for index, address in manager.addresses.items()}
    local = read_flags(plain, 0x11B0, patch_slot17.FLAG_BITS - 1, 0x1210)
    return {
        "entry": entry,
        "raw": raw,
        "header": header,
        "plain": plain,
        "script": script,
        "preview": preview,
        "prm": prm,
        "flags_8100": local,
    }


def _template_summary_public(entry, script, replay=None, header=None):
    source = entry.get("source") or ""
    return {
        "id": entry.get("id"),
        "file": entry.get("file"),
        "target_id": entry.get("target_id") or entry.get("node_id") or "",
        "node_id": entry.get("node_id") or entry.get("target_id") or "",
        "script": script,
        "saved_at": _template_when(entry, header) or "",
        "captured_at": entry.get("captured_at") or "",
        "source": source,
        "source_label": "存档助手节点副本" if source == "save_assistant" else "检查点",
        "source_slot": (header or {}).get("slot"),
        "type": entry.get("type") or "",
        "label": _template_label(entry, replay),
        "note": entry.get("note") or "",
    }


def _source_text(source, trace_label=""):
    if not source:
        return ""
    if source.get("kind") == "base_template":
        return f"推演基线 {source.get('label') or source.get('template_id')}（{source.get('script')}）"
    parts = [f"步骤 {source.get('step', 0)}"]
    if source.get("after"):
        parts.append(str(source["after"]))
    if source.get("script"):
        parts.append(f"{source['script']} @{source.get('pc')} {source.get('op', '')}".strip())
    if trace_label:
        parts.append(trace_label)
    return " · ".join(parts)


def _load_local_save_base(manager, replay, key, spec, save_dir=None):
    """Read a regular local save (Game_000..016.dat) as a trusted baseline."""
    if not isinstance(spec, dict):
        raise CheckpointError("base_save 必须是对象。", code="invalid_request")
    slot = spec.get("slot")
    if isinstance(slot, bool) or not isinstance(slot, int) or slot < 1:
        raise CheckpointError("base_save.slot 必须是有效的存档槽号。", code="invalid_request")
    filename = f"Game_{slot - 1:03d}.dat"
    folder = Path(save_dir) if save_dir is not None else Path(SAVES)
    path = folder / filename
    if path.name.lower() == "system.dat" or not path.is_file() or path.is_symlink():
        raise CheckpointError(
            f"找不到本机存档 #{slot:02d}（{filename}），请重新选择基线或先同步存档。",
            code="base_save_missing")
    if not manager.addresses:
        raise CheckpointError("参数地址表未加载，无法读取本机存档基线。")
    try:
        decoded = decode_save(path.read_bytes(), key, manager.addresses)
    except (CheckpointError, OSError, ValueError) as exc:
        raise CheckpointError(f"读取本机存档 #{slot:02d} 失败：{exc}",
                              code="base_save_invalid") from exc
    if decoded["slot"] != slot:
        raise CheckpointError(
            f"本机存档槽号不一致（文件为 #{decoded['slot']:02d}，请求为 #{slot:02d}），已拒绝。",
            code="base_save_mismatch")
    requested_saved = spec.get("saved_at")
    if isinstance(requested_saved, str) and requested_saved.strip():
        if decoded["saved_at"] != requested_saved:
            raise CheckpointError(
                f"本机存档 #{slot:02d} 已更新（当前 {decoded['saved_at']}，基线 {requested_saved}），"
                "请重新选择基线。", code="base_save_changed")
    requested_script = spec.get("script")
    if isinstance(requested_script, str) and requested_script.strip():
        if decoded["script"].casefold() != requested_script.strip().casefold():
            raise CheckpointError(
                f"本机存档 #{slot:02d} 的剧本已变化，请重新选择基线。",
                code="base_save_changed")
    script = decoded["script"]
    script_name = replay.block_name(script)
    if not script_name:
        raise CheckpointError(f"本机存档剧本不存在：{script}", code="base_save_invalid")
    node_id = spec.get("node_id") if isinstance(spec.get("node_id"), str) else ""
    node = replay.node_by_id.get(node_id) if node_id else None
    line_offset = spec.get("line_offset")
    anchor_pc = None
    anchor_kind = None
    if not isinstance(line_offset, bool) and isinstance(line_offset, int):
        try:
            replay.instruction(script_name, line_offset)
            anchor_pc, anchor_kind = line_offset, "line"
        except ReplayError:
            anchor_pc = None
    if anchor_pc is None and node and node_id:
        node_script = node_id.split("#", 1)[0]
        if script_name.casefold() == node_script.casefold():
            if node.get("menuOffset") is not None and not node.get("scene"):
                anchor_pc, anchor_kind = int(node["menuOffset"]), "menu"
            elif node.get("map"):
                anchor_pc, anchor_kind = ENTRY, "map"
            elif node.get("scene"):
                anchor_pc, anchor_kind = ENTRY, "scene"
    if anchor_pc is None:
        raise CheckpointError(
            "无法确定本机存档基线在剧本中的继续位置（缺少可用台词偏移或菜单锚点），"
            "请重新保存该存档或选择其他基线。", code="base_save_anchor_missing",
            extra={"slot": slot, "script": script, "node_id": node_id})
    label = f"本机存档 #{slot:02d} · {decoded['saved_at'] or '时间未知'}"
    return {
        "kind": "save",
        "slot": slot,
        "file": filename,
        "script": script_name,
        "pc": anchor_pc,
        "anchor_kind": anchor_kind,
        "prm": {int(k): int(v) for k, v in decoded["prm"].items()},
        "flags_8100": decoded["flags_8100"],
        "template_id": f"save#{slot}",
        "label": label,
        "node_id": node_id,
        "saved_at": decoded["saved_at"],
    }


def synthesize_checkpoint_patch(manager, replay, data, save_dir=None):
    """Replay ordered route decisions and preview/apply a strict #017 patch."""
    if not isinstance(data, dict):
        raise CheckpointError("请求 JSON 必须是对象。")
    if any(key in data for key in ("prm", "flags_8100")):
        raise CheckpointError("推演生成只接受路径决策，不接受直接传入 prm/flags_8100。",
                              code="invalid_decisions")
    dry_run = data.get("dry_run", True)
    if not isinstance(dry_run, bool):
        raise CheckpointError("dry_run 必须是 true 或 false。", code="invalid_request")
    decisions = data.get("decisions", [])
    requested_template = data.get("template_id")
    if requested_template is not None:
        if not isinstance(requested_template, str) or not requested_template.strip():
            raise CheckpointError("template_id 必须是非空字符串。", code="invalid_request")
        requested_template = requested_template.strip()
    raw_base = data.get("base_template_id", "start01")
    base_save = data.get("base_save")
    if base_save is not None:
        try:
            key = _patch_key(manager)
        except Exception as exc:
            raise CheckpointError(f"无法读取模板补丁密钥：{exc}") from exc
        base = _load_local_save_base(manager, replay, key, base_save, save_dir=save_dir)
        base_id = f"save#{base['slot']}"
        base_record = None
    elif raw_base is None or (isinstance(raw_base, str) and raw_base.strip().lower() in
                            ("", "start01", "start", "1st/start01")):
        base_id = "start01"
        base = None
        base_record = None
    else:
        if not isinstance(raw_base, str):
            raise CheckpointError("base_template_id 必须是字符串。", code="invalid_request")
        base_id = raw_base.strip()
        base_entry = next((item for item in _all_template_entries(manager)
                           if item.get("id") == base_id), None)
        if base_entry is None:
            raise CheckpointNotFound("找不到基点模板检查点或节点副本。",
                                     code="base_template_not_found")
        try:
            key = _patch_key(manager)
        except Exception as exc:
            raise CheckpointError(f"无法读取模板补丁密钥：{exc}") from exc
        base_record = _template_full(manager, base_entry, key)
        anchor = base_entry.get("anchor_offset")
        if isinstance(anchor, bool) or not isinstance(anchor, int):
            node_id = _template_target_id(base_entry)[0]
            node = replay.node_by_id.get(node_id)
            if (node and node.get("menuOffset") is not None and
                    base_record["script"].casefold() == node_id.split("#", 1)[0].casefold()):
                anchor = int(node["menuOffset"])
            else:
                raise CheckpointError(
                    "基点模板缺少可用的 anchor_offset，无法从该模板继续推演。",
                    code="base_anchor_missing")
        base = {
            "kind": "template",
            "script": base_record["script"],
            "pc": anchor,
            "prm": {int(k): int(v) for k, v in base_record["prm"].items()},
            "flags_8100": base_record["flags_8100"],
            "template_id": base_entry.get("id"),
            "label": _template_display(base_entry, replay=replay,
                                       header=base_record["header"]),
        }

    try:
        result = replay.simulate(decisions, base=base)
    except ReplayError as exc:
        raise CheckpointError(exc.message, status=exc.status, code=exc.code,
                              extra=exc.details) from exc

    frontier = result["frontier"]
    target_node_id = frontier["node_id"]
    snapshots = frontier["snapshots"]
    snapshot_scripts = {snap["script"].casefold(): snap for snap in snapshots}
    try:
        key = _patch_key(manager)
    except Exception as exc:
        raise CheckpointError(f"无法读取模板补丁密钥：{exc}") from exc

    entries = _all_template_entries(manager)
    if requested_template is not None:
        requested_entry = next((e for e in entries if e.get("id") == requested_template), None)
        if requested_entry is None:
            raise CheckpointNotFound("找不到所选模板检查点或节点副本。")
        candidates = [requested_entry]
    else:
        def matches_node(entry):
            canonical, target, node = _template_target_id(entry)
            return bool(canonical == target_node_id and
                        (not target or target == target_node_id) and
                        (not node or node == target_node_id))
        candidates = [entry for entry in entries if matches_node(entry)]
        candidates.sort(key=lambda item: (_template_when(item),
                                          str(item.get("id") or "")), reverse=True)
        if not candidates:
            available = {}
            for item in entries:
                canonical, _target, _node = _template_target_id(item)
                if not canonical:
                    continue
                slot = available.setdefault(canonical, {
                    "target_node_id": canonical,
                    "target_node_label": (node_label(replay.node_by_id[canonical])
                                          if canonical in replay.node_by_id
                                          else (_template_label(item, replay) or canonical)),
                    "count": 0,
                    "scripts": [],
                })
                slot["count"] += 1
                script = item.get("script")
                if isinstance(script, str) and script and script not in slot["scripts"]:
                    slot["scripts"].append(script)
            raise CheckpointError(
                "缺少该节点的真实模板档，请先用存档助手归档该节点的节点副本，"
                "或在游戏内保存 1 份模板并归档到 checkpoints/。",
                status=404, code="template_missing",
                extra={"target_node_id": target_node_id,
                       "target_node_label": frontier["node_label"],
                       "available_templates": sorted(
                           available.values(),
                           key=lambda item: item["target_node_label"])})

    decoded_candidates = []
    for entry in candidates:
        try:
            rec = _template_full(manager, entry, key)
        except CheckpointError:
            if requested_template is not None:
                raise
            continue
        decoded_candidates.append((entry, rec))

    matching = [(entry, rec) for entry, rec in decoded_candidates
                if rec["script"].casefold() in snapshot_scripts]
    if requested_template is None and matching:
        def diff_count(pair):
            rec = pair[1]
            state = snapshot_scripts[rec["script"].casefold()]["state"]
            count = sum(1 for index in replay.prm_indices
                        if rec["prm"].get(str(index)) != state["prm"].get(index))
            count += sum(1 for bit in range(patch_slot17.FLAG_BITS)
                         if bool(rec["flags_8100"][bit]) != bool(state["flags_8100"][bit]))
            return count
        matching.sort(key=lambda pair: (_template_when(pair[0], pair[1].get("header")),
                                         str(pair[0].get("id") or "")), reverse=True)
        matching.sort(key=diff_count)
    if not matching:
        details = {
            "target_node_id": target_node_id,
            "target_node_label": frontier["node_label"],
            "replay_scripts": [snap["script"] for snap in snapshots],
            "templates": [{
                "id": entry.get("id"), "script": rec["script"],
                "target_id": entry.get("target_id") or entry.get("node_id") or "",
            } for entry, rec in decoded_candidates],
        }
        if requested_template is not None:
            raise CheckpointError(
                f"模板与推演目标不一致：推演到达 {target_node_id}"
                f"（可用脚本 {', '.join(details['replay_scripts'])}），"
                f"但所选模板的目标/脚本不匹配，已拒绝写入 #017。",
                status=400, code="template_mismatch", extra=details)
        raise CheckpointError(
            "该节点存在模板，但没有任何一份的 script 与推演重放路径严格一致，"
            "已拒绝写入 #017。", status=400, code="template_script_mismatch",
            extra=details)

    entry, template = matching[0]
    snapshot = snapshot_scripts[template["script"].casefold()]
    replay_state = snapshot["state"]
    matching_public = [
        _template_summary_public(e, r["script"], replay, r["header"])
        for e, r in matching
    ]

    # Compare decoded template state with the replay state at the exact matched
    # script snapshot. Every differing field must have an explicit provenance
    # (a replay write or the trusted base template); otherwise refuse.
    prm_updates = {}
    flag_updates = {}
    changes = []
    unexpected = []
    last_source = result["last_source"]
    base_sources = result["base_sources"]
    for index in replay.prm_indices:
        old = template["prm"].get(str(index))
        new = replay_state["prm"].get(index)
        if old is None or new is None or old == new:
            continue
        if index == patch_slot17.PRM_DAY_INDEX:
            raise CheckpointError(
                f"Prm[10] 天数不一致（模板 {old}，推演 {new}），该字段禁止修改，已拒绝写入 #017。",
                code="prm10_mismatch",
                extra={"template_prm10": old, "replay_prm10": new})
        source = last_source.get(("prm", index)) or base_sources.get(("prm", index))
        if source is None:
            unexpected.append(f"Prm[{index}] {old} → {new}")
            continue
        prm_updates[index] = new
        label = patch_slot17.PRM_LABELS.get(index, f"Prm[{index}]")
        changes.append({
            "kind": "prm",
            "index": index,
            "field": f"Prm[{index}]",
            "label": label,
            "short": patch_slot17.PRM_SHORT_LABELS.get(index, f"Prm[{index}]"),
            "address": f"0x{patch_slot17.prm_address(index):04X}",
            "old": old,
            "new": new,
            "source": source,
            "source_text": _source_text(source),
        })
    for bit in range(patch_slot17.FLAG_BITS):
        old = 1 if template["flags_8100"][bit] else 0
        new = 1 if replay_state["flags_8100"][bit] else 0
        if old == new:
            continue
        source = last_source.get(("flag_8100", bit)) or base_sources.get(("flag_8100", bit))
        if source is None:
            unexpected.append(f"0x8100[{bit}] {old} → {new}")
            continue
        flag_updates[bit] = new
        label = patch_slot17.FLAG_LABELS.get(bit, f"0x8100[{bit}]")
        changes.append({
            "kind": "flag_8100",
            "index": bit,
            "field": f"0x8100[{bit}]",
            "label": label,
            "short": patch_slot17.FLAG_SHORT_LABELS.get(bit, f"#{bit}"),
            "address": f"0x{patch_slot17.flag_address(bit):04X}",
            "bit": bit % 8,
            "old": old,
            "new": new,
            "source": source,
            "source_text": _source_text(source),
        })
    if unexpected:
        raise CheckpointError(
            "模板与推演结果存在差异，但涉及推演路径未写入/无法溯源的字段，"
            "为避免旗标不一致已拒绝写入 #017：" + "；".join(unexpected[:8]),
            status=400, code="template_state_mismatch",
            extra={"unexpected_fields": unexpected,
                   "target_node_id": target_node_id})

    allowed_prm = {idx for (kind, idx) in last_source if kind == "prm"} | {
        idx for (kind, idx) in base_sources if kind == "prm"}
    allowed_flags = {bit for (kind, bit) in last_source if kind == "flag_8100"} | {
        bit for (kind, bit) in base_sources if kind == "flag_8100"}

    trace_public = []
    for item in result["trace"]:
        entry_trace = dict(item)
        entry_trace["label"] = (
            patch_slot17.PRM_LABELS.get(item["index"], f"Prm[{item['index']}]")
            if item["kind"] == "prm" else
            patch_slot17.FLAG_LABELS.get(item["index"], f"0x8100[{item['index']}]"))
        entry_trace["field"] = (
            f"Prm[{item['index']}]" if item["kind"] == "prm"
            else f"0x8100[{item['index']}]")
        trace_public.append(entry_trace)

    if base and base.get("kind") == "save":
        base_public = {
            "kind": "save",
            "id": base_id,
            "slot": base.get("slot"),
            "file": base.get("file"),
            "saved_at": base.get("saved_at"),
            "node_id": base.get("node_id"),
            "anchor_kind": base.get("anchor_kind"),
            "label": base.get("label"),
            "script": base["script"],
            "pc": base["pc"],
        }
    else:
        base_public = {
            "kind": "template" if base else "start01",
            "id": base_id,
            "label": (_template_display(base_record["entry"], replay=replay,
                                        header=base_record["header"])
                      if base_record else "start01 初始态（新周目）"),
            "script": base["script"] if base else "1st/start",
            "pc": base["pc"] if base else 0x3C,
        }

    assumption_notes = list(result.get("assumptions") or [])
    if getattr(replay, "system_warning", None):
        assumption_notes.append(replay.system_warning)
    preview = {
        "ok": True,
        "dry_run": dry_run,
        "applied": False,
        "scope": "《凛祢乌托邦》1st · 正向重放至当前路径的下一个菜单或地图",
        "base": base_public,
        "decisions": result["decisions"],
        "path_summary": [
            f"{d['node_label']} → {d['option_text']}" for d in result["decisions"]
        ],
        "target_node_id": target_node_id,
        "target_node_label": frontier["node_label"],
        "target_script": template["script"],
        "frontier": {
            "node_id": frontier["node_id"],
            "node_label": frontier["node_label"],
            "script": frontier["script"],
            "pc": f"0x{frontier['pc']:X}",
            "kind": frontier["kind"],
            "snapshot_scripts": [
                {"script": snap["script"], "pc": f"0x{snap['pc']:X}",
                 "kind": snap["kind"]} for snap in snapshots
            ],
        },
        "template": _template_summary_public(entry, template["script"],
                                             replay, template["header"]),
        "matching_templates": matching_public,
        "changes": changes,
        "unchanged": not changes,
        "prm_updates": {str(k): v for k, v in sorted(prm_updates.items())},
        "flags_8100_updates": {str(k): v for k, v in sorted(flag_updates.items())},
        "replay_state": {
            "prm": {str(i): replay_state["prm"].get(i) for i in replay.prm_indices},
            "flags_8100_set": [i for i, value in enumerate(replay_state["flags_8100"]) if value],
            "system_writes": result.get("system_writes") or [],
            "a2_writes": result.get("a2_writes") or [],
            "assumptions": assumption_notes,
        },
        "trace": trace_public,
        "touched_prm": result["touched_prm"],
        "touched_flags": result["touched_flags"],
        "uncovered": result.get("uncovered") or [],
        "checks": {
            "node_match": True,
            "script_match": True,
            "prm10_preserved": True,
            "forbidden_untouched": True,
        },
        "backup_available": _patch_backup_path(manager).is_file(),
        "backup_name": patch_slot17.PATCH_BACKUP_NAME,
    }
    if dry_run:
        return preview

    if not manager.transfer_configured():
        raise CheckpointError("检查点服务未就绪：中转槽 Game_016.dat 配置无效。",
                              status=503, code="not_ready")
    with manager._op_lock:
        with manager.lock:
            manager._op_active = "synthesize"
        try:
            try:
                patch = patch_slot17.build_patch(
                    template["raw"], key, prm_updates, flag_updates,
                    replay_whitelist={
                        "prm": sorted(allowed_prm),
                        "flags": sorted(allowed_flags),
                    })
                transfer = manager._transfer_path()
                backup_path = _patch_backup_path(manager)
                old_slot, readback = patch_slot17.apply_patch(patch, transfer, backup_path)
            except patch_slot17.PatchError as exc:
                raise CheckpointError(str(exc)) from exc
            except OSError as exc:
                raise CheckpointError(f"读取或写入模板补丁失败：{exc}") from exc
            with manager.lock:
                cooldown = max(3.0, float(manager.config.get(
                    "restore_cooldown_seconds", 4.0)))
                manager.cooldown_until = max(
                    manager.cooldown_until, manager.clock() + cooldown)
                manager.last_status = "patched"
            message = "已写入 #017，切回游戏 Load #017 即可（原 #017 可一键撤销）"
            status = manager.status()
            status.update(preview)
            status.update(
                ok=True,
                dry_run=False,
                applied=True,
                message=message,
                slot=patch_slot17.TRANSFER_SLOT,
                backed_up=True,
                backup=backup_path.name,
                backup_available=backup_path.is_file(),
                template_id=entry.get("id"),
                changed_offsets=patch["changed_offsets"],
            )
            return status
        finally:
            with manager.lock:
                if manager._op_active == "synthesize":
                    manager._op_active = None


def patch_meta(manager, replay=None):
    """Template list, whitelist fields and undo availability for the web UI."""
    key_error = ""
    key = None
    try:
        key = _patch_key(manager)
    except Exception as exc:
        key_error = str(exc)
    templates = []
    if key is not None:
        for entry in _all_template_entries(manager):
            summary = _patch_template_summary(manager, entry, key, replay=replay)
            if summary is not None:
                templates.append(summary)
        templates.sort(
            key=lambda item: (item.get("saved_at") or item.get("captured_at") or "",
                              item.get("id") or ""),
            reverse=True)
    backup_path = _patch_backup_path(manager)
    backup_available = backup_path.is_file()
    backup_updated_at = None
    if backup_available:
        try:
            backup_updated_at = datetime.fromtimestamp(
                backup_path.stat().st_mtime).isoformat(" ", timespec="seconds")
        except OSError:
            pass
    result = {
        "ok": True,
        "ready": bool(manager.transfer_configured() and key is not None),
        "transfer_slot": patch_slot17.TRANSFER_SLOT,
        "templates": templates,
        "template_sources": {
            "checkpoints": sum(1 for item in templates
                               if item.get("source") != "save_assistant"),
            "save_assistant": sum(1 for item in templates
                                  if item.get("source") == "save_assistant"),
        },
        "backup_available": backup_available,
        "backup_name": backup_path.name,
        "backup_updated_at": backup_updated_at,
    }
    result.update(patch_slot17.whitelist_meta())
    if key_error:
        result["key_error"] = key_error
    return result


def apply_checkpoint_patch(manager, data):
    """Patch a whitelisted checkpoint or node copy into #017 and archive the old slot."""
    if not isinstance(data, dict):
        raise CheckpointError("请求 JSON 必须是对象。")
    template_id = data.get("template_id")
    if not isinstance(template_id, str) or not template_id.strip():
        raise CheckpointError("缺少 template_id（请选择模板检查点或存档助手节点副本）。")
    template_id = template_id.strip()
    try:
        prm_updates = patch_slot17.normalize_prm_updates(data.get("prm"))
        flag_updates = patch_slot17.normalize_flag_updates(data.get("flags_8100"))
    except patch_slot17.PatchError as exc:
        raise CheckpointError(str(exc)) from exc
    if "prm" not in data and "flags_8100" not in data:
        raise CheckpointError("至少指定 prm 或 flags_8100 字段（即使与模板相同也可写入模板）。")
    with manager._op_lock:
        entry = next((item for item in _all_template_entries(manager)
                      if item.get("id") == template_id), None)
        if entry is None:
            raise CheckpointNotFound("找不到模板检查点或存档助手节点副本。")
        with manager.lock:
            manager._op_active = "patch"
        try:
            try:
                key = _patch_key(manager)
                template_raw = _template_raw(manager, entry)
                patch = patch_slot17.build_patch(
                    template_raw, key, prm_updates, flag_updates)
                transfer = manager._transfer_path()
                backup_path = _patch_backup_path(manager)
                old_slot, readback = patch_slot17.apply_patch(
                    patch, transfer, backup_path)
            except patch_slot17.PatchError as exc:
                raise CheckpointError(str(exc)) from exc
            except OSError as exc:
                raise CheckpointError(f"读取或写入模板补丁失败：{exc}") from exc
            with manager.lock:
                cooldown = max(3.0, float(manager.config.get(
                    "restore_cooldown_seconds", 4.0)))
                manager.cooldown_until = max(
                    manager.cooldown_until, manager.clock() + cooldown)
                manager.last_status = "patched"
            message = "已写入 #017，切回游戏 Load #017 即可（原 #017 可一键撤销）"
            status = manager.status()
            status.update(
                ok=True,
                message=message,
                slot=patch_slot17.TRANSFER_SLOT,
                backed_up=True,
                backup=backup_path.name,
                backup_available=backup_path.is_file(),
                template_id=template_id,
                template_source=entry.get("source") or "",
                template_slot=patch["template_slot"],
                changes=patch["changes"],
                changed_offsets=patch["changed_offsets"],
                prm={str(key): value for key, value in prm_updates.items()},
                flags_8100={str(key): value for key, value in flag_updates.items()},
            )
            return status
        finally:
            with manager.lock:
                if manager._op_active == "patch":
                    manager._op_active = None


def undo_checkpoint_patch(manager):
    """Restore checkpoints/_last_before_patch.dat back into #017 only."""
    with manager._op_lock:
        backup_path = _patch_backup_path(manager)
        if not backup_path.is_file():
            raise CheckpointNotFound(
                "没有可撤销的补丁备份（checkpoints/_last_before_patch.dat 不存在）。")
        with manager.lock:
            manager._op_active = "undo_patch"
        try:
            try:
                transfer = manager._transfer_path()
                restored = patch_slot17.restore_patch_backup(transfer, backup_path)
            except patch_slot17.PatchError as exc:
                raise CheckpointError(str(exc)) from exc
            except OSError as exc:
                raise CheckpointError(f"还原补丁备份失败：{exc}") from exc
            with manager.lock:
                cooldown = max(3.0, float(manager.config.get(
                    "restore_cooldown_seconds", 4.0)))
                manager.cooldown_until = max(
                    manager.cooldown_until, manager.clock() + cooldown)
                manager.last_status = "patch_undone"
            message = "已还原原 #017（_last_before_patch.dat），切回游戏 Load #017 即可"
            status = manager.status()
            status.update(
                ok=True,
                message=message,
                slot=patch_slot17.TRANSFER_SLOT,
                backup=backup_path.name,
                backup_available=backup_path.is_file(),
                restored_bytes=len(restored),
            )
            return status
        finally:
            with manager.lock:
                if manager._op_active == "undo_patch":
                    manager._op_active = None


class LiveHandler(BaseHTTPRequestHandler):
    timeout = 5

    def reply(self, status, data=b"", content_type="application/json; charset=utf-8"):
        self.send_response(status)
        if status != 204:
            self.send_header("Content-Type", content_type)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Live-Session")
        self.send_header("Access-Control-Max-Age", "600")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if data:
            self.wfile.write(data)

    def json_reply(self, status, data):
        self.reply(status, json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))

    def route_path(self):
        return urlsplit(self.path).path

    def authorized(self):
        # The EXE and its generated local page share a fresh token per launch.
        # Keep the standalone command-line server's existing file:// API.
        session = getattr(self.server, "session", None)
        if session is None or secrets.compare_digest(
                self.headers.get("X-Live-Session", "").encode(), session.encode()):
            return True
        self.json_reply(403, {"ok": False, "error": "请从当前启动器重新打开流程图。"})
        return False

    def do_OPTIONS(self):
        try:
            self.reply(204)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        try:
            if not self.authorized():
                return
            path = self.route_path()
            if path == "/live":
                data = self.server.monitor.poll()
                self.json_reply(200, data)
            elif path == "/checkpoints":
                manager = getattr(self.server, "checkpoints", None)
                if manager is None:
                    self.json_reply(503, {"ok": False, "error": "检查点模块未启用。"})
                else:
                    self.json_reply(200, manager.status())
            elif path == "/patch/meta":
                manager = getattr(self.server, "checkpoints", None)
                if manager is None:
                    self.json_reply(503, {"ok": False, "error": "检查点模块未启用。"})
                else:
                    self.json_reply(200, patch_meta(
                        manager, getattr(self.server, "replay", None)))
            else:
                self.json_reply(404, {"ok": False, "error": "未知接口。"})
        except (BrokenPipeError, ConnectionResetError):
            pass  # Browser switched modes during a poll.

    def read_json(self):
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
        except ValueError:
            raise CheckpointError("Content-Length 无效。")
        if length < 0 or length > MAX_BODY:
            raise CheckpointError("请求体过大。", 413)
        raw = self.rfile.read(length) if length else b""
        if not raw.strip():
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise CheckpointError("请求 JSON 无效。") from exc
        if not isinstance(data, dict):
            raise CheckpointError("请求 JSON 必须是对象。")
        return data

    def do_POST(self):
        try:
            if not self.authorized():
                return
            path = self.route_path()
            manager = getattr(self.server, "checkpoints", None)
            if manager is None and (path.startswith("/checkpoint/") or path.startswith("/patch/")):
                self.json_reply(503, {"ok": False, "error": "检查点模块未启用。"})
                return
            if path == "/checkpoint/restore":
                data = self.read_json()
                result = manager.restore(data.get("id"))
                status = manager.status()
                status.update(ok=True, message=result["message"],
                              backed_up=result["backed_up"],
                              slot=result["slot"],
                              restored=result["checkpoint"])
                self.json_reply(200, status)
            elif path == "/checkpoint/delete":
                data = self.read_json()
                removed = manager.delete(data.get("id"))
                status = manager.status()
                status.update(ok=True, deleted=removed["id"], message="已删除检查点。")
                self.json_reply(200, status)
            elif path == "/checkpoint/patch":
                data = self.read_json()
                self.json_reply(200, apply_checkpoint_patch(manager, data))
            elif path == "/checkpoint/undo_patch":
                self.read_json()
                self.json_reply(200, undo_checkpoint_patch(manager))
            elif path == "/checkpoint/synthesize":
                data = self.read_json()
                replay = getattr(self.server, "replay", None)
                if replay is None:
                    raise CheckpointError("推演引擎未启用。", 503, code="replay_unavailable")
                self.json_reply(200, synthesize_checkpoint_patch(manager, replay, data))
            else:
                self.json_reply(404, {"ok": False, "error": "未知接口。"})
        except CheckpointError as exc:
            try:
                payload = {"ok": False, "error": exc.message}
                if getattr(exc, "code", None):
                    payload["code"] = exc.code
                payload.update(getattr(exc, "extra", None) or {})
                self.json_reply(exc.status, payload)
            except (BrokenPipeError, ConnectionResetError):
                pass
        except patch_slot17.PatchError as exc:
            try:
                self.json_reply(400, {"ok": False, "error": str(exc)})
            except (BrokenPipeError, ConnectionResetError):
                pass
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:
            try:
                self.json_reply(500, {"ok": False, "error": f"服务内部错误：{exc}"})
            except (BrokenPipeError, ConnectionResetError):
                pass

    def log_message(self, *args):
        pass


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="只读实时服务、检查点回溯与测试档补丁（#017 中转槽）")
    parser.add_argument("--transfer-slot-path", help="临时覆盖中转槽路径（文件名必须为 Game_016.dat）")
    return parser.parse_args(argv)


@contextmanager
def live_service(overrides=None, *, session=None):
    index = LiveIndex()
    reader = GameReader(index.indices)
    try:
        with ThreadingHTTPServer(ADDRESS, LiveHandler) as server:
            server.session = session
            if session:
                server.daemon_threads = False
            server.monitor = LiveMonitor(index, reader)
            server.checkpoints = CheckpointManager(index, overrides=overrides)
            server.replay = build_replay_engine(index, server.checkpoints)
            yield server
    finally:
        reader.close()


def main(argv=None):
    args = parse_args(argv)
    with live_service(vars(args)) as server:
        checkpoints, replay = server.checkpoints, server.replay
        print("只读实时服务 http://127.0.0.1:8765/live  ·  在手册右栏选择“实时跟随游戏”。", flush=True)
        print("检查点回溯：http://127.0.0.1:8765/checkpoints  ·  仅写入中转槽 Game_016.dat（#017），不操作游戏。", flush=True)
        print("测试档补丁：GET /patch/meta · POST /checkpoint/patch · POST /checkpoint/undo_patch（仅写 #017）。", flush=True)
        print("路线推演补丁：POST /checkpoint/synthesize（dry_run=true 预览 / false 写入 #017）。", flush=True)
        if getattr(replay, "system_warning", None):
            print("System.dat 0x8200 参考：" + replay.system_warning, flush=True)
        status = checkpoints.status()
        if status["error"]:
            print("检查点服务未就绪：" + status["error"], flush=True)
        else:
            print(f"中转槽 #{status['transfer_slot']} {status['transfer_slot_path']} · "
                  f"已归档 {status['count']} 个。", flush=True)
        print("仅限本机监听，允许跨来源读取游戏状态。按 Ctrl+C 停止。", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as exc:
        sys.exit(f"实时服务启动失败，请检查游戏路径、版本和端口 8765。{exc}")
