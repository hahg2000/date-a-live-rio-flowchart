"""Standalone loopback template library. Capture only after explicit opt-in."""
from contextlib import closing, contextmanager
from dataclasses import dataclass
import ctypes
from ctypes import wintypes
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import sqlite3
import tempfile
from threading import Lock, Timer, Event, Thread
import time

from build_guide import ROOT, SAVES, WEB_DIR
from runtime_paths import ScriptUnavailable
from save_metadata import SIZE, SLOT, parse_header
from template_catalog import TemplateCatalog
from template_store import default_vault_path
from window_switch import WindowSwitch, open_guide

PORT = 17846


class SaveError(Exception):
    pass


def game_open():
    """Identify the game by its exact executable name. Unknown state blocks restore."""
    if os.name != "nt":
        return None

    class Entry(ctypes.Structure):
        _fields_ = [
            ("size", wintypes.DWORD), ("usage", wintypes.DWORD), ("pid", wintypes.DWORD),
            ("heap", ctypes.c_size_t), ("module", wintypes.DWORD), ("threads", wintypes.DWORD),
            ("parent", wintypes.DWORD), ("priority", wintypes.LONG), ("flags", wintypes.DWORD),
            ("exe", wintypes.WCHAR * 260),
        ]

    dll = ctypes.WinDLL("kernel32", use_last_error=True)
    snap = dll.CreateToolhelp32Snapshot
    snap.argtypes = (wintypes.DWORD, wintypes.DWORD)
    snap.restype = wintypes.HANDLE
    first, nxt = dll.Process32FirstW, dll.Process32NextW
    for proc in (first, nxt):
        proc.argtypes = (wintypes.HANDLE, ctypes.POINTER(Entry))
        proc.restype = wintypes.BOOL
    dll.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = snap(2, 0)
    if handle == ctypes.c_void_p(-1).value:
        return None
    try:
        row = Entry()
        row.size = ctypes.sizeof(row)
        more = first(handle, ctypes.byref(row))
        while more:
            if row.exe.casefold() == "date a live rio-reincarnation.exe":
                return True
            more = nxt(handle, ctypes.byref(row))
        return False if ctypes.get_last_error() == 18 else None
    finally:
        dll.CloseHandle(handle)


def check_content(name, content):
    meta = parse_header(name, content, len(content))
    if not meta:
        raise SaveError("普通存档的格式或槽位不匹配，已停止。")
    return meta


@dataclass(frozen=True)
class Save:
    path: Path
    modified: int
    content: bytes

    @property
    def digest(self):
        return hashlib.sha256(self.content).hexdigest()

    @property
    def version(self):
        return f"{self.modified}-{self.digest}"

    def info(self):
        return dict(name=self.path.name, time=self.modified // 1_000_000, version=self.version,
                    **check_content(self.path.name, self.content))


class Vault:
    def __init__(self, directory, database, node_ids, running=game_open, *, catalog=None):
        self.directory = Path(directory).resolve(strict=True)
        self.database = Path(database)
        self.nodes = set(node_ids)
        self.running = running
        self.catalog = catalog
        self.capture = None
        self.capture_target = None
        self.capture_note = ""
        self.capture_log = []
        self.lock = Lock()
        self.database.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS copies (
                id INTEGER PRIMARY KEY, node TEXT NOT NULL, name TEXT NOT NULL,
                modified INTEGER NOT NULL, digest TEXT NOT NULL, content BLOB NOT NULL,
                note TEXT NOT NULL, kind TEXT NOT NULL, created INTEGER NOT NULL,
                trial TEXT NOT NULL DEFAULT ''
            )""")
            if "trial" not in {col["name"] for col in db.execute("PRAGMA table_info(copies)")}:
                db.execute("ALTER TABLE copies ADD COLUMN trial TEXT NOT NULL DEFAULT ''")

    def connect(self):
        db = sqlite3.connect(self.database)
        db.row_factory = sqlite3.Row
        return db

    def read(self, name):
        if not isinstance(name, str) or not SLOT.fullmatch(name):
            raise SaveError("仅支持 Game_000.dat 这类普通存档。")
        path = self.directory / name
        if not path.is_file() or path.is_symlink() or path.resolve() != path:
            raise SaveError("找不到原槽位或路径已变化。请更新列表。")
        before = path.stat()
        if before.st_size != SIZE:
            raise SaveError("存档仍在写入或版本不匹配。")
        content = path.read_bytes()
        if path.stat().st_mtime_ns != before.st_mtime_ns:
            raise SaveError("存档正在变化，请稍后重试。")
        check_content(name, content)
        return Save(path, before.st_mtime_ns, content)

    def scan(self):
        saves, skipped = [], []
        for path in sorted(self.directory.glob("Game_*.dat")):
            if not SLOT.fullmatch(path.name):
                continue
            try:
                saves.append(self.read(path.name))
            except (OSError, SaveError):
                skipped.append(path.name)
        return saves, skipped

    def identify(self, save):
        return self.catalog.identify(save.path.name, save.content) if self.catalog else {}

    def status(self):
        saves, skipped = self.scan()
        slots = [{**s.info(), **self.identify(s)} for s in saves]
        copies = []
        with closing(self.connect()) as db:
            for row in db.execute("""SELECT id AS copyId, node AS id, name,
                    modified / 1000000 AS time, digest, note, kind, created,
                    trial != '' AS hasTrial, content FROM copies ORDER BY copies.id DESC"""):
                item = dict(row)
                raw = item.pop("content")
                meta = (parse_header(item["name"], raw, len(raw))
                        if isinstance(raw, bytes) and isinstance(item["name"], str) else None)
                intact = bool(meta and hashlib.sha256(raw).hexdigest() == item["digest"])
                item.update(meta or {}, intact=intact, valid=False)
                if intact and self.catalog and item["kind"] != "rollback":
                    hit = self.catalog.identify(item["name"], raw)
                    item.update(hit, valid=item["kind"] == "node" and
                                item["id"] in hit["candidates"])
                elif not intact:
                    item["method"] = "副本格式或校验值异常"
                copies.append(item)
        if self.catalog:
            copies.extend(self.catalog.checkpoints())
        return dict(slots=slots, copies=copies, skipped=skipped, running=self.running(),
                    capturing=self.capture is not None, captureTarget=self.capture_target,
                    events=list(self.capture_log))

    def put(self, node, save, note, kind, trial=None, *, db=None):
        if db is None:
            with closing(self.connect()) as conn, conn:
                return self.put(node, save, note, kind, trial, db=conn)
        if not isinstance(node, str) or (node not in self.nodes and kind not in ("pending", "rollback")):
            raise SaveError("请选择一个有效节点。")
        if not isinstance(note, str) or len(note)>100:
            raise SaveError("存档备注过长。")
        if kind != "rollback" and db.execute(
                "SELECT 1 FROM copies WHERE node=? AND kind=? AND digest=? AND content=?",
                (node, kind, save.digest, save.content)).fetchone():
            return False
        db.execute("""INSERT INTO copies (node,name,modified,digest,content,note,kind,created,trial)
            VALUES (?,?,?,?,?,?,?,?,?)""", (node, save.path.name, save.modified, save.digest,
            save.content, note, kind, time.time_ns() // 1_000_000, json.dumps(trial) if trial else ""))
        return True

    def checked_source(self, req, *, batch=False):
        if not isinstance(req, dict):
            raise SaveError("无效存档来源。")
        if "copyId" in req:
            if batch or type(req["copyId"]) is not int:
                raise SaveError("无效副本来源。")
            with closing(self.connect()) as db:
                row = db.execute("SELECT * FROM copies WHERE id=? AND kind IN ('pending','node')",
                                 (req["copyId"],)).fetchone()
            if not row:
                raise SaveError("找不到待核对的副本。")
            check_content(row["name"], row["content"])
            save = Save(self.directory / row["name"], row["modified"], row["content"])
            if save.digest != row["digest"] or save.digest != req.get("digest"):
                raise SaveError("副本已变化或校验失败。")
        else:
            save = self.read(req.get("name"))
            if save.version != req.get("version"):
                raise SaveError("存档已变化，请核对时间后重新选择。")
        if self.catalog:
            hit = self.identify(save)
            if req.get("id") not in hit["candidates"]:
                raise SaveError("剧本或节点不匹配，请核对存档预览。")
            if req["id"] != hit["target"] and (batch or req.get("confirm") is not True):
                raise SaveError("无法唯一定位，请先核对选项和台词。")
            if batch and (save.path.name == "Game_016.dat" or
                          self.catalog.nodes[req["id"]]["kind"] == "scene"):
                raise SaveError("批量归档仅支持普通槽的菜单和地图。")
        return save

    def archive(self, req):
        save = self.checked_source(req)
        if not self.put(req.get("id"), save, req.get("note", ""), "node", req.get("trial")):
            return "该节点已有相同内容，已跳过重复副本。"
        return "已归档到本机模板库，原槽内容保持不变。"

    def batch(self, req):
        items = req.get("items")
        if not isinstance(items, list) or not items or not self.catalog:
            raise SaveError("请选择要归档的存档。")
        with closing(self.connect()) as db, db:
            count = 0
            for item in items:
                save = self.checked_source(item, batch=True)
                count += self.put(item["id"], save, "", "node", db=db)
        return f"已归档 {count} 份模板，跳过 {len(items)-count} 份重复副本。"

    def set_capture(self, enabled, target=None, note=""):
        if type(enabled) is not bool or not self.catalog:
            raise SaveError("无法切换捕获状态。")
        if not enabled:
            self.capture = None
            self.capture_target = None
            self.capture_note = ""
            return "已停止捕获。"
        if target is not None and (not isinstance(target, str) or target not in self.nodes):
            raise SaveError("请选择要捕获的节点。")
        if not isinstance(note, str) or len(note) > 100:
            raise SaveError("模板备注过长。")
        if self.capture is not None:
            raise SaveError("已有捕获任务，请先停止捕获。")
        saves, skipped = self.scan()
        if any(name != "Game_016.dat" for name in skipped):
            raise SaveError("部分存档仍在写入或无法读取，请稍后开启。")
        self.capture = {s.path.name: (s.digest, None) for s in saves}
        self.capture_target = target
        self.capture_note = note
        self.capture_log = []
        if target:
            return "等待下一次普通存档，跳过中转槽 #017。"
        return "已开始捕获新存档，跳过中转槽 #017。"

    def capture_tick(self):
        # Two identical reads on separate ticks. The worker runs even while
        # the game is in front and the browser throttles background tabs.
        with self.lock:
            if self.capture is None:
                return
            saves, skipped = self.scan()
            if self.capture_target and sum(s.path.name != "Game_016.dat" and
                    self.capture.get(s.path.name, (None, None))[0] != s.digest for s in saves) > 1:
                self.set_capture(False)
                self.capture_log.insert(0, dict(result="多个槽位同时变化，请在批量扫描中核对。"))
                return
            for name in skipped:
                self.capture[name] = (self.capture.get(name, (None, None))[0], None)
            for save in saves:
                name = save.path.name
                if name == "Game_016.dat":
                    continue
                old, pending = self.capture.get(name, (None, None))
                if save.digest == old:
                    self.capture[name] = (old, None)
                    continue
                if save.version != pending:
                    self.capture[name] = (old, save.version)
                    continue
                hit = self.identify(save)
                target = hit["target"]
                if self.capture_target and self.capture_target != target:
                    target = None
                if not hit["script"]:
                    result = hit["method"]
                else:
                    added = self.put(target or "", save, self.capture_note,
                                     "node" if target else "pending")
                    result = ("已归档" if target else "待核对") if added else "已有相同副本"
                self.capture[name] = (save.digest, None)
                self.capture_log.insert(0, dict(slot=save.info()["slotNumber"], id=target,
                                                script=hit["script"], result=result))
                del self.capture_log[20:]
                if self.capture_target:
                    self.set_capture(False)
                    return

    def monitor(self, stop):
        while not stop.wait(0.7):
            try:
                self.capture_tick()
            except (OSError, sqlite3.Error, SaveError, ValueError) as exc:
                with self.lock:
                    self.set_capture(False)
                    self.capture_log.insert(0, dict(result="捕获已暂停，请检查模板库并重新开启。"))
                print("捕获暂停", exc)

    def restore(self, req):
        if self.capture is not None:
            raise SaveError("请先停止连续捕获。")
        if self.running() is not False:
            raise SaveError("游戏正在运行或状态未知。请完全退出游戏，等 Steam 同步结束再恢复。")
        if type(req.get("copyId")) is not int or req.get("confirm") is not True:
            raise SaveError("请先确认恢复的副本和原槽位。")
        with closing(self.connect()) as db:
            row = db.execute("SELECT * FROM copies WHERE id=?", (req["copyId"],)).fetchone()
        if not row or row["node"] != req.get("id"):
            raise SaveError("没有找到该节点的副本。")
        before = self.read(row["name"])
        if before.version != req.get("version"):
            raise SaveError("原槽内容在选择后发生变化，已停止。请更新列表。")
        check_content(row["name"], row["content"])
        if row["digest"] != hashlib.sha256(row["content"]).hexdigest():
            raise SaveError("副本校验失败，未修改游戏存档。")
        if row["digest"] == before.digest:
            return "副本与原槽一致，可以直接回游戏读档。"
        # Commit the rollback copy before touching the target. Never rename a save
        # to another slot, and never write System.dat or Steam metadata.
        self.put(row["node"], before, "恢复前自动备份 · 未识别剧情", "rollback")
        path = before.path
        with tempfile.NamedTemporaryFile(dir=self.directory, prefix=".dal-", delete=False) as f:
            staging = Path(f.name)
        try:
            with staging.open("wb") as output:
                output.write(row["content"])
                output.flush()
                os.fsync(output.fileno())
            if staging.read_bytes() != row["content"]:
                raise SaveError("写入校验失败，未覆盖存档。")
            if self.running() is not False or self.read(row["name"]).version != before.version:
                raise SaveError("游戏状态或原槽已变化，取消本次恢复。")
            os.replace(staging, path)
            if self.read(row["name"]).digest != row["digest"]:
                raise SaveError("原槽内容意外变化，请检查自动备份。")
        finally:
            staging.unlink(missing_ok=True)
        return "已备份原内容并恢复到 "+row["name"]+"。请启动游戏，按副本的原时间核对后读档。"

    def perform(self, req):
        if not isinstance(req, dict):
            raise SaveError("无效请求。")
        with self.lock:
            action = req.get("action")
            if action == "status":
                return self.status()
            if action == "trial":
                with closing(self.connect()) as db:
                    row = db.execute("SELECT trial FROM copies WHERE id=? AND node=?",
                                     (req.get("copyId"), req.get("id"))).fetchone()
                if not row or not row["trial"]:
                    raise SaveError("这份副本没有推演记录。")
                return dict(trial=json.loads(row["trial"]))
            if action == "archive":
                message = self.archive(req)
            elif action == "batch":
                message = self.batch(req)
            elif action == "capture":
                message = self.set_capture(req.get("enabled"), req.get("id"), req.get("note", ""))
            elif action == "restore":
                message = self.restore(req)
            else:
                raise SaveError("不支持这项操作。")
            return dict(self.status(), message=message)


def assistant_page(catalog):
    page = (WEB_DIR / "assistant.html").read_text(encoding="utf-8")
    for name in ("tokens.css", "assistant.css", "assistant.js"):
        page = page.replace(f"/*{name}*/", (WEB_DIR / name).read_text(encoding="utf-8"))
    nodes = json.dumps(list(catalog.nodes.values()), ensure_ascii=False,
                       separators=(",", ":")).replace("<", r"\u003c")
    return page.replace("/*nodes*/[]", nodes)


def make_server(vault, page, port=PORT, switcher=None):
    token = secrets.token_hex(24)
    html = page.replace("/*local-session*/null", json.dumps(token)).encode()

    class Handler(BaseHTTPRequestHandler):
        timeout = 5

        def log_message(self, *args):
            pass

        def send(self, status, content, mime="application/json"):
            self.send_response(status)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Type", mime+"; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'")
            self.end_headers()
            self.wfile.write(content)

        def do_GET(self):
            if self.path != "/" or self.headers.get("Host") != address:
                return self.send(404, b"{}")
            self.send(200, html, "text/html")

        def do_POST(self):
            if (self.path != "/saves" or self.headers.get("Host") != address or
                    self.headers.get("Origin") != "http://"+address or
                    self.headers.get("X-Guide-Session") != token):
                return self.send(403, b"{}")
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length < 262144:
                    return self.send(400, b"{}")
                req = json.loads(self.rfile.read(length))
                result = vault.perform(req)
                if "slots" in result:
                    result["hotkey"] = switcher.status if switcher else "off"
            except SaveError as exc:
                result = {"error": str(exc)}
            except (OSError, ValueError, sqlite3.Error):
                result = {"error": "读写失败。请检查文件是否被占用，并刷新列表核对。"}
            self.send(200, json.dumps(result).encode())

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    address = "127.0.0.1:"+str(server.server_port)
    return server


@contextmanager
def assistant_service(directory=SAVES):
    catalog = TemplateCatalog()
    page = assistant_page(catalog)
    vault = Vault(directory, default_vault_path(ROOT), catalog.nodes, catalog=catalog)
    url = f"http://127.0.0.1:{PORT}/"
    switcher = WindowSwitch(url)
    with make_server(vault, page, switcher=switcher) as server:
        server.daemon_threads = False
        switcher.start()
        stop = Event()
        worker = Thread(target=vault.monitor, args=(stop,), daemon=True)
        worker.start()
        try:
            yield server, url
        finally:
            stop.set()
            worker.join()
            switcher.stop()


def main():
    with assistant_service() as (server, url):
        print("存档助手只在本机运行。保持此窗口打开，结束时关闭它。")
        print("按 F10 在游戏和模板管理页之间切换。关闭此窗口会停止连续捕获。")
        print("若浏览器未打开，请访问", url)
        Timer(0.3, open_guide, args=[url]).start()
        server.serve_forever()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except ScriptUnavailable as exc:
        raise SystemExit(f"{exc} 可运行 python app/desktop.py 选择剧本文件。")
    except (OSError, sqlite3.Error, ValueError) as e:
        print("无法启动。请检查存档目录、游戏安装位置及是否已有助手运行。", e)
        raise SystemExit(1)
