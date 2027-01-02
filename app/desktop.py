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
from runtime_paths import FROZEN, ROOT, SETTINGS, ScriptUnavailable, read_script, script_path
from story_index import PREVIEW_SCRIPT, publish, write_atomic


VERSION = "1.0.3"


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
        for row, name, label, value, button in (
                (2, "SCRIPT_PCK", "剧本文件", guide.SCRIPT_FILE, "选择文件…"),
                (4, "SAVES", "存档目录", guide.SAVES, "选择目录…")):
            ttk.Label(main, text=label).grid(row=row, column=0, sticky="w")
            self.paths[name] = tk.StringVar(value=str(value))
            ttk.Entry(main, textvariable=self.paths[name], state="readonly", width=62).grid(
                row=row, column=1, sticky="ew", padx=10, pady=4)
            ttk.Button(main, text=button, command=lambda k=name: self.choose(k)).grid(row=row, column=2)
        tools = ttk.Frame(main)
        tools.grid(row=3, column=1, columnspan=2, sticky="ew", padx=(10, 0), pady=(0, 6))
        ttk.Button(tools, text="选择游戏目录…", command=lambda: self.choose("GAME")).pack(side="left")
        ttk.Button(tools, text="自动检测", command=lambda: self.choose("AUTO")).pack(side="left", padx=8)
        self.script_status = tk.StringVar()
        ttk.Label(tools, textvariable=self.script_status).pack(side="left")
        actions = ttk.Frame(main)
        actions.grid(row=5, columnspan=3, sticky="ew", pady=(14, 10))
        self.buttons = {}
        for i, (name, label) in enumerate((("guide", "打开流程图"), ("live", "启动实时服务"),
                                             ("assistant", "启动存档助手"))):
            actions.columnconfigure(i, weight=1, uniform="action")
            button = self.buttons[name] = ttk.Button(actions, text=label, padding=8)
            button.configure(command=lambda k=name, b=button: self.action(k, b))
            button.grid(row=0, column=i, sticky="ew", padx=3)
        self.status = tk.StringVar()
        self.sync = tk.StringVar()
        try:
            read_script(guide.SCRIPT_FILE)
        except ScriptUnavailable as error:
            self.script_state(error)
        else:
            self.script_state()
        for row, var in enumerate((self.status, self.sync), 6):
            ttk.Label(main, textvariable=var, wraplength=570).grid(row=row, columnspan=3, sticky="w", pady=2)
        ttk.Separator(main).grid(row=8, columnspan=3, sticky="ew", pady=12)
        ttk.Label(main, text="浏览与同步只读。确认生成或恢复会覆盖对应槽位，请先备份。").grid(
            row=9, columnspan=2, sticky="w")
        ttk.Button(main, text="数据目录", command=lambda: os.startfile(ROOT)).grid(row=9, column=2)
        window.update_idletasks()
        window.minsize(window.winfo_reqwidth(), window.winfo_reqheight())

    def script_state(self, error=None):
        if error:
            self.script_status.set("离线模式")
            self.status.set(str(error) + " 仍可浏览、手动标记和推演。")
            self.sync.set("选择匹配的剧本文件或游戏目录后，可启用存档同步、实时服务和存档助手。")
        else:
            self.script_status.set("中文版剧本 · 版本匹配")
            self.status.set("打开流程图后自动同步存档。实时跟随不需要存档掩码。")
            self.sync.set(self.key_hint())
        self.buttons["guide"].configure(text="打开离线手册" if error else "打开流程图")
        for name in ("live", "assistant"):
            blocked = error and name not in self.services
            self.buttons[name].configure(state="disabled" if blocked else "normal")

    @staticmethod
    def key_hint():
        from watch_saves import load_key
        try:
            load_key()
        except FileNotFoundError:
            location = "EXE 旁" if FROZEN else "项目根目录"
            return f"存档同步和模板功能需要在{location}放置已有的 hadp_key_full.bin。"
        except (OSError, ValueError) as exc:
            return f"无法使用 hadp_key_full.bin：{exc}"
        return "已检测到 hadp_key_full.bin，存档同步和模板功能可用。"

    def choose(self, name):
        if self.services or self.prepared:
            messagebox.showinfo("切换目录", "为避免混用存档，请重启启动器后先选择目录。")
            return
        config = guide.PATHS.copy()
        if name != "SAVES":
            config.pop("GAME", None)
            config.pop("SCRIPT_PCK", None)
        if name != "AUTO":
            if name == "SCRIPT_PCK":
                selected = filedialog.askopenfilename(title="选择中文版 Script.pck",
                                                       filetypes=[("剧本文件", "*.pck")])
            else:
                selected = filedialog.askdirectory(title="选择游戏安装目录" if name == "GAME" else "选择存档目录",
                                                   mustexist=True)
            if not selected:
                return
            config[name] = Path(selected)
        if name != "SAVES":
            candidate = script_path(config)
            try:
                read_script(candidate)
            except ScriptUnavailable as exc:
                messagebox.showerror("剧本校验失败", f"{exc}\n{candidate}\n已保留原来的设置。")
                return
        try:
            SETTINGS.parent.mkdir(parents=True, exist_ok=True)
            write_atomic(SETTINGS, json.dumps(config, default=str, ensure_ascii=False, indent=2).encode())
        except OSError as exc:
            messagebox.showerror("无法记住目录", str(exc))
            return
        guide.PATHS = config
        if name == "SAVES":
            guide.SAVES = config[name]
            self.paths[name].set(str(guide.SAVES))
        else:
            guide.SCRIPT_FILE = candidate
            self.paths["SCRIPT_PCK"].set(str(candidate))
            self.script_state()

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
            return guide.OUT
        try:
            page, _, _, feed = guide.prepare_guide(session=self.session)
        except ScriptUnavailable as error:
            self.script_state(error)
            return guide.write_offline_page()
        self.script_state()
        # These modules bind the selected directories on import.
        from watch_saves import SaveWatcher
        write_atomic(guide.OUT, page.encode("utf-8"))
        if not (ROOT / PREVIEW_SCRIPT).exists():
            publish(ROOT, [])
        self.watcher = SaveWatcher(guide.SAVES, feed)
        self.prepared = True
        self.refresh()
        return guide.OUT

    def action(self, name, button):
        if name in self.services:
            self.services.pop(name).close()
            button.configure(text="启动实时服务" if name == "live" else "启动存档助手")
            self.status.set("实时服务已停止。" if name == "live" else "存档助手已停止。")
            return
        self.status.set("正在核对中文版剧本并加载资源…")
        self.window.update_idletasks()
        try:
            if name == "guide":
                os.startfile(self.prepare())
                if self.prepared:
                    self.status.set("已打开手册。选项默认隐藏，可在页面上方取消勾选。")
                return
            with ExitStack() as stack:
                if name == "live":
                    opened = self.prepared
                    if self.prepare() != guide.OUT:
                        return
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
        except ScriptUnavailable as error:
            self.script_state(error)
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
