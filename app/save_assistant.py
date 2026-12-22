"""Optional loopback companion. Only user-selected ordinary saves are archived."""
from contextlib import closing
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
from threading import Lock, Timer
import time

from build_guide import ROOT, SAVES, prepare_guide
from save_metadata import HEADER, SIZE, SLOT, parse_header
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
    def __init__(self, directory, database, node_ids, running=game_open):
        self.directory = Path(directory).resolve(strict=True)
        self.database = Path(database)
        self.nodes = set(node_ids)
        self.running = running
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

    def status(self):
        slots, skipped = [], []
        for path in sorted(self.directory.glob("Game_*.dat")):
            if not SLOT.fullmatch(path.name):
                continue
            try:
                slots.append(self.read(path.name).info())
            except (OSError, SaveError):
                skipped.append(path.name)
        with closing(self.connect()) as db:
            copies = []
            for row in db.execute("""SELECT id AS copyId, node AS id, name,
                modified / 1000000 AS time, digest, note, kind, created, trial != '' AS hasTrial,
                substr(content, 1, ?) AS header, length(content) AS size
                FROM copies ORDER BY copies.id DESC""", (HEADER.size,)):
                item = dict(row)
                meta = parse_header(item["name"], item.pop("header"), item.pop("size"))
                copies.append({**item, **(meta or {})})
        return dict(slots=slots, copies=copies, skipped=skipped, running=self.running())

    def put(self, node, save, note, kind, trial=None):
        if not isinstance(node, str) or node not in self.nodes:
            raise SaveError("请在流程图中选择一个有效节点。")
        if not isinstance(note, str) or len(note)>100:
            raise SaveError("存档备注过长。")
        with closing(self.connect()) as db, db:
            db.execute("""INSERT INTO copies (node,name,modified,digest,content,note,kind,created,trial)
                VALUES (?,?,?,?,?,?,?,?,?)""", (node, save.path.name, save.modified, save.digest,
                save.content, note, kind, time.time_ns() // 1_000_000, json.dumps(trial) if trial else ""))

    def archive(self, req):
        save = self.read(req.get("name"))
        if save.version != req.get("version"):
            raise SaveError("存档已变化，请核对时间后重新选择。")
        self.put(req.get("id"), save, req.get("note", ""), "node", req.get("trial"))
        return "已在本机保存独立副本，原槽之后可以继续使用。"

    def restore(self, req):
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
            elif action == "restore":
                message = self.restore(req)
            else:
                raise SaveError("不支持这项操作。")
            return dict(self.status(), message=message)


def make_server(vault, page, port=PORT, switcher=None, feed=None):
    token = secrets.token_hex(24)
    html = page.replace("/*local-session*/null", json.dumps(token)).encode()

    class Handler(BaseHTTPRequestHandler):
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
                if not 0 < length < 16384:
                    return self.send(400, b"{}")
                req = json.loads(self.rfile.read(length))
                if isinstance(req, dict) and req.get("action") == "previews":
                    result = feed.refresh() if feed else {"records": []}
                else:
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


def main():
    page, nodes, _, feed = prepare_guide(assistant=True)
    feed.refresh()
    vault = Vault(SAVES, ROOT/"存档副本"/"节点存档.sqlite3", [n["id"] for n in nodes])
    url = f"http://127.0.0.1:{PORT}/"
    switcher = WindowSwitch(url)
    with make_server(vault, page, switcher=switcher, feed=feed) as server:
        print("存档助手只在本机运行。保持此窗口打开，结束时关闭它。")
        print("游戏打开后按 F10 在游戏和流程图之间切换。切换窗口不会存档或读档。")
        print("若浏览器未打开，请访问", url)
        switcher.start()
        try:
            Timer(0.3, open_guide, args=[url]).start()
            server.serve_forever()
        finally:
            switcher.stop()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except (OSError, sqlite3.Error, ValueError) as e:
        print("无法启动。请检查存档目录、游戏安装位置及是否已有助手运行。", e)
        raise SystemExit(1)
