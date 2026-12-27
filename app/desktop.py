"""Windows launcher. All bundled resources are read-only, including after restart."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import secrets
import sys
from threading import Thread
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import build_guide as guide
from runtime_paths import ROOT, SCRIPT
from story_index import PREVIEW_SCRIPT, publish, write_atomic


VERSION = "1.0.0"
SETTINGS = ROOT / "paths.json"


def read_paths():
    try:
        config = json.loads(SETTINGS.read_text(encoding="utf-8-sig"))
        for name in ("GAME", "SAVES"):
            value = config.get(name) if isinstance(config, dict) else None
            if isinstance(value, str) and Path(value).is_absolute():
                setattr(guide, name, Path(value))
    except (OSError, ValueError):
        pass


def serve(stack, server):
    """Stop accepting requests before the service releases its resources."""
    worker = Thread(target=server.serve_forever, args=(0.15,), daemon=True)
    worker.start()
    stack.callback(worker.join)
    stack.callback(server.shutdown)


class Launcher:
    def __init__(self, window):
        self.window = window
        self.session = secrets.token_hex(24)
        self.watcher = None
        self.prepared = False
        self.services = {}
        self.paths = {}
        window.title("约战 · 分支手册    v" + VERSION)
        window.resizable(True, False)
        window.protocol("WM_DELETE_WINDOW", self.close)
        main = ttk.Frame(window, padding=20)
        main.pack(fill="both", expand=True)
        main.columnconfigure(1, weight=1)
        ttk.Label(main, text="约战 · 分支手册", font=("Microsoft YaHei UI", 16, "bold")).grid(
            row=0, columnspan=3, sticky="w")
        ttk.Label(main, text="Steam 中文版    /    运行时请保持此窗口开启").grid(
            row=1, columnspan=3, sticky="w", pady=(2, 14))
        for row, (name, label) in enumerate((("GAME", "游戏目录"), ("SAVES", "存档目录")), 2):
            ttk.Label(main, text=label).grid(row=row, column=0, sticky="w")
            value = self.paths[name] = tk.StringVar(value=str(getattr(guide, name)))
            ttk.Entry(main, textvariable=value, state="readonly", width=62).grid(
                row=row, column=1, sticky="ew", padx=10, pady=4)
            ttk.Button(main, text="选择…", command=lambda k=name: self.choose(k)).grid(row=row, column=2)
        actions = ttk.Frame(main)
        actions.grid(row=4, columnspan=3, sticky="ew", pady=(14, 10))
        for i, (name, label) in enumerate((("guide", "打开流程图"), ("live", "启动实时服务"),
                                             ("assistant", "启动存档助手"))):
            actions.columnconfigure(i, weight=1, uniform="action")
            button = ttk.Button(actions, text=label, padding=8)
            button.configure(command=lambda k=name, b=button: self.action(k, b))
            button.grid(row=0, column=i, sticky="ew", padx=3)
        self.status = tk.StringVar(value="打开流程图后自动同步存档。实时跟随不需要存档掩码。")
        self.sync = tk.StringVar(value="存档同步和模板功能需要在 EXE 旁放置已有的 hadp_key_full.bin。")
        for row, var in enumerate((self.status, self.sync), 5):
            ttk.Label(main, textvariable=var, wraplength=570).grid(row=row, columnspan=3, sticky="w", pady=2)
        ttk.Separator(main).grid(row=7, columnspan=3, sticky="ew", pady=12)
        ttk.Label(main, text="浏览与同步只读。确认生成或恢复会覆盖对应槽位，请先备份。").grid(
            row=8, columnspan=2, sticky="w")
        ttk.Button(main, text="数据目录", command=lambda: os.startfile(ROOT)).grid(row=8, column=2)
        window.update_idletasks()
        window.minsize(window.winfo_reqwidth(), window.winfo_reqheight())

    def choose(self, name):
        if self.services or self.prepared:
            messagebox.showinfo("切换目录", "为避免混用存档，请重启启动器后先选择目录。")
            return
        directory = filedialog.askdirectory(title="选择游戏安装目录" if name == "GAME" else "选择存档目录",
                                            mustexist=True)
        if not directory:
            return
        path = Path(directory)
        if name == "GAME" and not (path / SCRIPT).is_file():
            messagebox.showerror("未找到中文剧本", f"请选择包含 {SCRIPT} 的游戏安装目录。")
            return
        self.paths[name].set(str(path))
        setattr(guide, name, path)
        config = {key: var.get() for key, var in self.paths.items()}
        try:
            write_atomic(SETTINGS, json.dumps(config, ensure_ascii=False, indent=2).encode())
        except OSError as exc:
            messagebox.showerror("无法记住目录", str(exc))

    def refresh(self):
        if not self.watcher:
            return
        try:
            rows = self.watcher.refresh()
            if self.watcher.waiting:
                self.sync.set("尚未找到存档目录。请核对路径或在游戏内首次保存。")
            elif rows is not None:
                self.sync.set(f"已同步 {len(rows)} 个存档 · 每 1.5 秒自动检查" if rows else "等待首次保存。")
        except (OSError, ValueError) as exc:
            self.sync.set(f"暂未同步，将自动重试。{exc}")
        self.window.after(1500, self.refresh)

    def prepare(self):
        if self.prepared:
            return
        # These modules bind the selected directories on import.
        from watch_saves import SaveWatcher
        page, _, _, feed = guide.prepare_guide(session=self.session)
        write_atomic(guide.OUT, page.encode("utf-8"))
        if not (ROOT / PREVIEW_SCRIPT).exists():
            publish(ROOT, [])
        self.watcher = SaveWatcher(guide.SAVES, feed)
        self.prepared = True
        self.refresh()

    def action(self, name, button):
        if name in self.services:
            self.services.pop(name).close()
            button.configure(text="启动实时服务" if name == "live" else "启动存档助手")
            self.status.set("实时服务已停止。" if name == "live" else "存档助手已停止。")
            return
        if not (guide.GAME / SCRIPT).is_file():
            messagebox.showerror("未找到游戏", f"请先选择包含 {SCRIPT} 的游戏安装目录。")
            return
        self.status.set("正在核对中文版剧本并加载资源…")
        self.window.update_idletasks()
        try:
            if name == "guide":
                self.prepare()
                os.startfile(guide.OUT)
                self.status.set("已打开手册。选项默认隐藏，可在页面上方取消勾选。")
                return
            with ExitStack() as stack:
                if name == "live":
                    opened = self.prepared
                    self.prepare()
                    from live_server import live_service
                    server = stack.enter_context(live_service(session=self.session))
                    serve(stack, server)
                    if not opened:
                        os.startfile(guide.OUT)
                    self.status.set("实时服务已启动。请在手册右栏选择「实时跟随游戏」。")
                    button.configure(text="停止实时服务")
                else:
                    if not guide.SAVES.is_dir():
                        raise ValueError("尚未找到存档目录，请先保存一次并核对路径。")
                    from save_assistant import assistant_service, open_guide
                    server, url = stack.enter_context(assistant_service(guide.SAVES))
                    serve(stack, server)
                    open_guide(url)
                    self.status.set(f"存档助手已启动 · {url}    按 F10 切换窗口。")
                    button.configure(text="停止存档助手")
                self.services[name] = stack.pop_all()
        except Exception as exc:
            self.status.set("启动失败，请核对所选目录、游戏版本与本机服务。")
            messagebox.showerror("约战 · 分支手册", str(exc))

    def close(self):
        for stack in self.services.values():
            stack.close()
        self.window.destroy()


def main():
    once = "--prepare-only" in sys.argv
    window = tk.Tk()
    window.withdraw()
    try:
        ROOT.mkdir(exist_ok=True)
        read_paths()
        launcher = Launcher(window)
        if once:
            launcher.prepare()
            launcher.close()
            return
        window.deiconify()
        window.mainloop()
    except Exception as exc:
        if once:
            raise
        messagebox.showerror("启动器无法启动", f"请将程序解压至可写的独立文件夹。\n{exc}")
        sys.exit(1)


if __name__ == "__main__":
    main()
