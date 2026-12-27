"""Win32 reader adapted from the verified DALRR live_probe.py.
Only the exact game executable is eligible. No process writes or injection.
"""
import ctypes
from ctypes import wintypes
import hashlib
from pathlib import Path
import struct

from save_metadata import FLAG_BITS

EXPECTED_EXE_SHA256 = "3a1a042460789109738a4d3df466a6430c47548e3b1993282fbf78eedbe020df"
PATCH_VA = 0x0048A5C2
PATCH_FILE_OFFSET = 0x899C2          # VA 0x0048A5C2 in the verified exe (ImageBase 0x400000)
PATCH_ORIGINAL = b"\x73\x59"          # jae 0x48A61D (IP bounds check)

PROCESS_VM_READ = 0x0010
PROCESS_QUERY_INFORMATION = 0x0400
READ_ONLY_ACCESS = PROCESS_VM_READ | PROCESS_QUERY_INFORMATION   # 0x0410

PROCESS_NAME_HINT = "DATE A LIVE RIO-REINCARNATION"
ROOT_GLOBAL = 0x005D5644
BANK8100_FLAGS_FALLBACK = 0x005C5F2C
BANK8100_PRM_FALLBACK = 0x005C5F8C
BANK8200_FLAGS_FALLBACK = 0x005AAB78

FLAG_BYTES = 96
STILL_ACTIVE = 259

TH32CS_SNAPPROCESS = 0x00000002
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value


class ProbeError(Exception):
    pass


class FatalProbeError(ProbeError):
    """This process fails verification. Never use its data."""


class IdleSignal(Exception):
    """Process is alive, but no usable active script context right now."""


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


k32 = ctypes.WinDLL("kernel32", use_last_error=True)
k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
k32.OpenProcess.restype = wintypes.HANDLE
k32.CloseHandle.argtypes = [wintypes.HANDLE]
k32.CloseHandle.restype = wintypes.BOOL
k32.ReadProcessMemory.argtypes = [
    wintypes.HANDLE, wintypes.LPCVOID, wintypes.LPVOID,
    ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t),
]
k32.ReadProcessMemory.restype = wintypes.BOOL
k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
k32.GetExitCodeProcess.restype = wintypes.BOOL
k32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD),
]
k32.QueryFullProcessImageNameW.restype = wintypes.BOOL
k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
k32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
k32.Process32FirstW.restype = wintypes.BOOL
k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
k32.Process32NextW.restype = wintypes.BOOL

def find_processes() -> list[tuple[int, str]]:
    snapshot = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snapshot or snapshot == INVALID_HANDLE_VALUE:
        raise ProbeError(f"CreateToolhelp32Snapshot 失败: {ctypes.WinError(ctypes.get_last_error())}")
    found: list[tuple[int, str]] = []
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(entry)
        ok = k32.Process32FirstW(snapshot, ctypes.byref(entry))
        while ok:
            name = entry.szExeFile
            if name.upper() == PROCESS_NAME_HINT + ".EXE":
                found.append((int(entry.th32ProcessID), name))
            ok = k32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        k32.CloseHandle(snapshot)
    return found


def process_image_path(handle) -> str:
    buf = ctypes.create_unicode_buffer(32768)
    size = wintypes.DWORD(len(buf))
    if not k32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
        raise ProbeError(f"QueryFullProcessImageNameW 失败: {ctypes.WinError(ctypes.get_last_error())}")
    return buf.value


def process_alive(handle) -> bool:
    code = wintypes.DWORD(0)
    if not k32.GetExitCodeProcess(handle, ctypes.byref(code)):
        return False
    return code.value == STILL_ACTIVE


def verify_exe(image_path: str) -> str:
    try:
        data = Path(image_path).read_bytes()
    except OSError as exc:
        raise FatalProbeError(f"无法读取目标 exe: {image_path}: {exc}") from exc
    sha = hashlib.sha256(data).hexdigest()
    if sha != EXPECTED_EXE_SHA256:
        raise FatalProbeError(
            f"exe SHA-256 不匹配，拒绝读取。\n  实际: {sha}\n  预期: {EXPECTED_EXE_SHA256}"
        )
    actual_patch = data[PATCH_FILE_OFFSET:PATCH_FILE_OFFSET + len(PATCH_ORIGINAL)]
    if actual_patch != PATCH_ORIGINAL:
        raise FatalProbeError(
            f"exe 关键字节不匹配 (VA 0x{PATCH_VA:08X}, 文件偏移 0x{PATCH_FILE_OFFSET:X}): "
            f"{actual_patch.hex(' ')} != {PATCH_ORIGINAL.hex(' ')}"
        )
    return sha


class ProcessMemory:
    def __init__(self, handle):
        self.handle = handle

    def read(self, address: int, size: int) -> bytes:
        if size <= 0 or address <= 0 or address + size > 0x1_0000_0000:
            raise ProbeError(f"非法读取范围: 0x{address:08X} + {size}")
        buf = ctypes.create_string_buffer(size)
        got = ctypes.c_size_t(0)
        ok = k32.ReadProcessMemory(
            self.handle, ctypes.c_void_p(address), buf, size, ctypes.byref(got)
        )
        if not ok or got.value != size:
            raise ProbeError(
                f"ReadProcessMemory(0x{address:08X}, {size}) 失败: "
                f"{ctypes.WinError(ctypes.get_last_error())}"
            )
        return buf.raw[:size]

    def u32(self, address: int) -> int:
        return struct.unpack("<I", self.read(address, 4))[0]


def ptr_ok(value: int) -> bool:
    return 0x0001_0000 <= value < 0x8000_0000


def idle_or_bad(condition: bool, message: str) -> None:
    if condition:
        raise IdleSignal(message)


def read_active_snapshot(mem: ProcessMemory, indices) -> dict:
    """Read the live script context.  Raises IdleSignal for title/load/transition states."""
    a = mem.u32(ROOT_GLOBAL)
    idle_or_bad(a == 0, "A == 0x00000000 (标题/读档/切换过渡)")
    if not ptr_ok(a):
        raise IdleSignal(f"根指针 A 无效: 0x{a:08X}")

    b = mem.u32(a + 0x14)
    idle_or_bad(b == 0, "A+0x14 == 0x00000000 (标题/读档/切换过渡)")
    if not ptr_ok(b):
        raise IdleSignal(f"中间指针 B (A+0x14) 无效: 0x{b:08X}")

    c = mem.u32(b + 0x08)
    idle_or_bad(c == 0, "B+0x08 == 0x00000000 (标题/读档/切换过渡)")
    if not ptr_ok(c):
        raise IdleSignal(f"解释器上下文 C (B+0x08) 无效: 0x{c:08X}")

    header = mem.u32(c + 0x00)
    entry = mem.u32(c + 0x04)
    ip = mem.u32(c + 0x08)
    code_size = mem.u32(c + 0x1DC)

    if not ptr_ok(header):
        raise IdleSignal(f"Header_addr 无效: 0x{header:08X}")
    magic = mem.read(header, 4)
    if magic != b"STSC":
        raise IdleSignal(f"Header 0x{header:08X} 前 4 字节不是 STSC: {magic!r}")
    if not (0x3D <= code_size <= 64 * 1024 * 1024):
        raise IdleSignal(f"代码范围大小异常: 0x{code_size:X}")
    if entry != header + 0x3C:
        raise IdleSignal(f"EntryPoint 0x{entry:08X} != Header+0x3C (0x{header + 0x3C:08X})")
    if not (entry <= ip < header + code_size):
        raise IdleSignal(
            f"IP 0x{ip:08X} 超出合法代码范围 [0x{entry:08X}, 0x{header + code_size:08X})"
        )
    code_off = ip - entry

    raw_name = mem.read(header + 0x0C, 0x20).split(b"\x00", 1)[0]
    script_name = raw_name.decode("ascii", errors="replace")
    if not script_name.strip():
        raise IdleSignal(f"剧本名为空 (Header 0x{header:08X})")
    script_id = mem.u32(header + 0x38)

    g = mem.u32(c + 0x340)
    h = mem.u32(c + 0x344)
    if g and not ptr_ok(g):
        raise IdleSignal(f"G 指针 (C+0x340) 无效: 0x{g:08X}")
    if h and not ptr_ok(h):
        raise IdleSignal(f"H 指针 (C+0x344) 无效: 0x{h:08X}")

    # Handlers use the container pointers when non-null; otherwise static roots.
    flags_8100_base = g + 0xDA4 if g else BANK8100_FLAGS_FALLBACK
    prm_base = g + 0xE04 if g else BANK8100_PRM_FALLBACK
    flags_8200_base = h + 0x0FC if h else BANK8200_FLAGS_FALLBACK

    def flags(address):
        raw = mem.read(address, FLAG_BYTES)
        return [(raw[i >> 3] >> (i & 7)) & 1 for i in range(FLAG_BITS)]

    local = flags(flags_8100_base)
    shared = flags(flags_8200_base)
    prm = {str(i): struct.unpack("<i", mem.read(prm_base + 4*i, 4))[0] for i in indices}
    # Discard mixed frames if the interpreter or its banks changed mid-read.
    if (mem.u32(ROOT_GLOBAL) != a or mem.u32(a + 0x14) != b or mem.u32(b + 8) != c
            or mem.u32(c) != header or mem.u32(header + 0x38) != script_id
            or mem.u32(c + 0x340) != g or mem.u32(c + 0x344) != h):
        raise IdleSignal("切换剧本中")
    return dict(script_raw=script_name, script_id=script_id, code_off=code_off, prm=prm,
                flags_8100=local, flags_8200=shared)


class GameReader:
    """Own one verified read-only handle. Losing the game is recoverable."""
    def __init__(self, indices):
        self.indices = tuple(indices)
        self.mem = None

    def close(self):
        if self.mem is not None:
            k32.CloseHandle(self.mem.handle)
            self.mem = None

    def connect(self):
        for pid, _ in find_processes():
            handle = k32.OpenProcess(READ_ONLY_ACCESS, False, pid)
            if not handle:
                continue
            try:
                verify_exe(process_image_path(handle))
                reader = ProcessMemory(handle)
                if reader.read(PATCH_VA, len(PATCH_ORIGINAL)) != PATCH_ORIGINAL:
                    raise FatalProbeError("游戏内存关键字节不匹配，拒绝读取。")
                self.mem = reader
                return True
            finally:
                if self.mem is None:
                    k32.CloseHandle(handle)
        return False

    def read(self):
        if self.mem is None and not self.connect():
            return None
        try:
            return read_active_snapshot(self.mem, self.indices)
        except (ProbeError, IdleSignal) as exc:
            if process_alive(self.mem.handle):
                raise IdleSignal("标题或读档过渡中") from exc
            self.close()
            return None
