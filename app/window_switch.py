"""Switch between the game and its local guide. No save or game input actions."""
import ctypes as c
from ctypes import wintypes as w
import os
from pathlib import Path
import subprocess
import threading
import time
import webbrowser


GAME_CLASS = "Date A Live RR"
GAME_TITLE = "Date A Live: Rio Reincarnation"
GUIDE_TITLE = "约战 · 存档助手"
WM_HOTKEY, MOD_NOREPEAT, VK_F10 = 0x0312, 0x4000, 0x79
HOTKEY_ID = 1


def open_guide(url):
    # A separate window keeps the chart reachable when another tab is active.
    # Use the default browser's existing profile so local records stay available.
    if os.name == "nt":
        import winreg
        try:
            key = r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\http\UserChoice"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as choice:
                browser = winreg.QueryValueEx(choice, "ProgId")[0]
            app = {"ChromeHTML": "Google/Chrome/Application/chrome.exe",
                   "MSEdgeHTM": "Microsoft/Edge/Application/msedge.exe"}.get(browser)
            if app:
                for root in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
                    if root in os.environ:
                        exe = Path(os.environ[root]) / app
                        if exe.is_file():
                            subprocess.Popen([str(exe), "--app=" + url])
                            return
        except OSError:
            pass
    webbrowser.open(url)


class Desktop:
    def __init__(self, title):
        self.title = title
        self.user = u = c.WinDLL("user32", use_last_error=True)
        self.callback = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
        u.FindWindowW.argtypes = [w.LPCWSTR, w.LPCWSTR]
        u.FindWindowW.restype = u.GetForegroundWindow.restype = w.HWND
        u.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, c.c_int]
        u.IsWindowVisible.argtypes = u.IsIconic.argtypes = [w.HWND]
        u.SetForegroundWindow.argtypes = [w.HWND]
        u.ShowWindowAsync.argtypes = [w.HWND, c.c_int]
        u.EnumWindows.argtypes = [self.callback, w.LPARAM]
        u.RegisterHotKey.argtypes = [w.HWND, c.c_int, w.UINT, w.UINT]
        u.UnregisterHotKey.argtypes = [w.HWND, c.c_int]
        u.PeekMessageW.argtypes = [c.POINTER(w.MSG), w.HWND, w.UINT, w.UINT, w.UINT]

    def caption(self, hwnd):
        buf = c.create_unicode_buffer(256)
        self.user.GetWindowTextW(hwnd, buf, len(buf))
        return buf.value

    def is_guide(self, hwnd):
        return bool(hwnd and self.user.IsWindowVisible(hwnd) and
                    self.caption(hwnd).startswith(self.title))

    def guide(self):
        found = []

        @self.callback
        def visit(hwnd, _):
            if self.is_guide(hwnd):
                found.append(hwnd)
                return False
            return True

        self.user.EnumWindows(visit, 0)
        return found[0] if found else None

    def active_pair(self):
        game = self.user.FindWindowW(GAME_CLASS, None)
        if not game or not self.user.IsWindowVisible(game):
            return None
        front = self.user.GetForegroundWindow()
        if front != game and not self.is_guide(front):
            return None
        if self.caption(game).startswith(GAME_TITLE):
            return front, game
        return None

    def focus(self, hwnd):
        if self.user.IsIconic(hwnd):
            self.user.ShowWindowAsync(hwnd, 9)  # SW_RESTORE
        self.user.SetForegroundWindow(hwnd)

    def register(self):
        return bool(self.user.RegisterHotKey(None, HOTKEY_ID, MOD_NOREPEAT, VK_F10))

    def unregister(self):
        self.user.UnregisterHotKey(None, HOTKEY_ID)

    def pressed(self):
        msg = w.MSG()
        hit = False
        while self.user.PeekMessageW(c.byref(msg), None, WM_HOTKEY, WM_HOTKEY, 1):
            hit |= msg.wParam == HOTKEY_ID
        return hit


class WindowSwitch:
    def __init__(self, url, title=GUIDE_TITLE):
        self.url = url
        self.title = title
        self.status = "off"
        self.done = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.opened = -float("inf")

    def start(self):
        self.thread.start()

    def stop(self):
        self.done.set()
        self.thread.join(timeout=1)

    def toggle(self, desktop, pair):
        front, game = pair
        target = game if front != game else desktop.guide()
        if target:
            desktop.focus(target)
        elif time.monotonic() - self.opened > 3:
            self.opened = time.monotonic()
            open_guide(self.url)

    def run(self):
        if os.name != "nt":
            return
        desktop = Desktop(self.title)
        registered = False
        try:
            while not self.done.is_set():
                pair = desktop.active_pair()
                if pair and not registered:
                    registered = desktop.register()
                elif not pair and registered:
                    desktop.unregister()
                    registered = False
                self.status = "busy" if pair and not registered else "ready"
                # Discard any queued event if focus changed since registration.
                if desktop.pressed() and registered and pair == desktop.active_pair():
                    self.toggle(desktop, pair)
                self.done.wait(0.06 if pair else 0.12)
        finally:
            if registered:
                desktop.unregister()
            self.status = "off"
