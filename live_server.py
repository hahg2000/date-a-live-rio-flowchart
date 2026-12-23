"""Optional read-only DALRR monitor + auto-checkpoint server. Run with python -B live_server.py on Windows.

/live reads game memory with PROCESS_VM_READ | PROCESS_QUERY_INFORMATION only.
/checkpoint/* runs the fixed keyboard macro (I -> L -> L -> Left -> L -> K,
one second apart) to write only the dedicated transfer slot Game_016.dat
(#017), and restore overwrites only that same slot after backing it up.
Game_000..015.dat and System.dat are never touched.
"""
import argparse
from bisect import bisect_right
from datetime import datetime
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
from threading import Event, Lock, Thread
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "app"))
from build_guide import APP_DIR, GAME, index_blocks, scripts, u32
from live_probe import GameReader, IdleSignal, ProbeError
from story_index import StoryIndex
from stsc import instructions
from checkpoint_manager import (CheckpointConflict, CheckpointError, CheckpointManager,
                                CheckpointNotFound)

ADDRESS = ("127.0.0.1", 8765)
ENTRY = 0x3C
KINDS = {0x01: "Exit", 0x0F: "FileJump", 0x50: "Mes", 0x53: "SetChoice", 0x54: "ShowChoices",
         0x56: "MapPlace", 0x5A: "MapStart", 0x5B: "MapInit", 0x8E: "Ending"}
MAX_BODY = 64 * 1024


class LiveIndex:
    """Use the same script pack, menu IDs and condition trees as the offline page."""
    def __init__(self):
        mapping = json.loads((APP_DIR / "prm_map.json").read_text(encoding="utf-8-sig"))
        archive = (GAME / "Data/CHN/Script/Script.pck").read_bytes()
        if hashlib.sha256(archive).hexdigest() != mapping["metadata"]["pck_sha256"]:
            raise ValueError("Script.pck 与参数表不匹配")
        blocks = dict(scripts(archive, include_memory=True))
        memory = blocks.pop("memory")
        self.story = StoryIndex(blocks, index_blocks(blocks), memory)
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
    def __init__(self, index, reader, checkpoints=None):
        self.index, self.reader = index, reader
        self.checkpoints = checkpoints
        self.lock = Lock()
        self.last_valid = None
        self.last_state = "disconnected"
        self.error = None
        self._background = None
        self._background_stop = Event()

    def start_background(self, interval=0.18):
        """Poll memory independently of browser timers while auto-checkpoint is on.

        The webpage is normally in the background exactly while the game window
        is foreground, so browser timers can be throttled.  This read-only loop
        keeps the live state and auto-checkpoint triggers reliable.
        """
        if self._background is not None:
            return
        def run():
            while not self._background_stop.wait(interval):
                try:
                    if self.checkpoints is not None and self.checkpoints.auto_enabled:
                        self.poll()
                except Exception:
                    pass
        self._background = Thread(target=run, name="live-monitor", daemon=True)
        self._background.start()

    def stop_background(self):
        self._background_stop.set()
        if self._background is not None:
            self._background.join(timeout=1)
            self._background = None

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
                    if self.checkpoints is not None:
                        try:
                            self.checkpoints.observe(self.last_valid, "active")
                        except Exception as exc:  # never break live following
                            print(f"checkpoint observe: {exc}", file=sys.stderr, flush=True)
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

    def snapshot(self):
        """Return the latest polled active frame without forcing a new read."""
        with self.lock:
            state = self.last_state
            row = json.loads(json.dumps(self.last_valid, ensure_ascii=False)) if self.last_valid else None
        return state, row


class LiveHandler(BaseHTTPRequestHandler):
    def reply(self, status, data=b"", content_type="application/json; charset=utf-8"):
        self.send_response(status)
        if status != 204:
            self.send_header("Content-Type", content_type)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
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

    def do_OPTIONS(self):
        try:
            self.reply(204)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        try:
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
            path = self.route_path()
            manager = getattr(self.server, "checkpoints", None)
            if manager is None and path.startswith("/checkpoint/"):
                self.json_reply(503, {"ok": False, "error": "检查点模块未启用。"})
                return
            if path == "/checkpoint/toggle":
                data = self.read_json()
                enabled = data.get("enabled")
                if enabled is None:
                    with manager.lock:
                        enabled = not manager.auto_enabled
                if not isinstance(enabled, bool):
                    raise CheckpointError("enabled 必须是布尔值。")
                status = manager.set_auto(enabled)
                self.json_reply(200, status)
            elif path == "/checkpoint/manual":
                self.read_json()
                state, row = self.server.monitor.snapshot()
                if state != "active" or not row:
                    raise CheckpointConflict("游戏当前不在可保存的活动状态（标题或读档过渡中）。")
                entry = manager.manual_capture(row)
                result = manager.status()
                result.update(ok=True, checkpoint=entry, message="已手动抓拍检查点。")
                self.json_reply(200, result)
            elif path == "/checkpoint/restore":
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
            else:
                self.json_reply(404, {"ok": False, "error": "未知接口。"})
        except CheckpointError as exc:
            try:
                self.json_reply(exc.status, {"ok": False, "error": exc.message})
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
    parser = argparse.ArgumentParser(description="只读实时服务与自动检查点（固定键盘宏 / #017 中转槽）")
    parser.add_argument("--auto", dest="auto", action="store_true", default=None,
                        help="本次运行开启自动检查点（默认读配置）")
    parser.add_argument("--no-auto", dest="auto", action="store_false",
                        help="本次运行关闭自动检查点")
    parser.add_argument("--transfer-slot-path", help="临时覆盖中转槽路径（文件名必须为 Game_016.dat）")
    parser.add_argument("--map-mode", choices=("auto", "mes", "map"), help="地图触发模式")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    index = LiveIndex()
    reader = GameReader(index.indices)
    overrides = {}
    if args.auto is not None:
        overrides["auto_enabled"] = args.auto
    for key, value in (("transfer_slot_path", args.transfer_slot_path),
                       ("map_mode", args.map_mode)):
        if value is not None:
            overrides[key] = value
    checkpoints = CheckpointManager(index, overrides=overrides)
    try:
        with ThreadingHTTPServer(ADDRESS, LiveHandler) as server:
            server.monitor = LiveMonitor(index, reader, checkpoints)
            server.checkpoints = checkpoints
            checkpoints.active_check = server.monitor.snapshot
            server.monitor.start_background()
            print("只读实时服务 http://127.0.0.1:8765/live  ·  在手册右栏选择“实时跟随游戏”。", flush=True)
            print("自动检查点：http://127.0.0.1:8765/checkpoints  ·  仅用普通 Save 宏写入中转槽 Game_016.dat（#017）。", flush=True)
            status = checkpoints.status()
            if status["error"]:
                print("自动检查点待配置：" + status["error"], flush=True)
            else:
                print(f"坐标已校准 · 中转槽 #{status['transfer_slot']} {status['transfer_slot_path']} · "
                      f"已归档 {status['count']} 个 · 自动检查点{'开' if status['auto_enabled'] else '关'}。",
                      flush=True)
            print("仅限本机监听，允许跨来源读取游戏状态。按 Ctrl+C 停止。", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
    finally:
        if "server" in locals():
            server.monitor.stop_background()
        checkpoints.close()
        reader.close()


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as exc:
        sys.exit(f"实时服务启动失败，请检查游戏路径、版本和端口 8765。{exc}")
