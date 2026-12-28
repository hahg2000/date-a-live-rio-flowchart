"""Export read-only DALRR save snapshots for 约战流程图.html (Python 3.10+)."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import struct
import sys
import time

from build_guide import APP_DIR, OUT, ROOT, SAVES, offline_fallback, prepare_guide
from save_metadata import SIZE, SLOT, parse_header
from runtime_paths import KEY_DIRS, MISSING_KEY, ScriptUnavailable
from story_index import PREVIEW_SCRIPT, match_records, publish, write_atomic

SYSTEM_SIZE = 0x1AC60
KEY_HASH = "353b318ca68984f3b0dc901cb659c39c968081528e586e2f528e9e0547a7c11b"


def load_key_file(path):
    path = Path(path)
    key = path.read_bytes()
    if len(key) != 0x2000 or hashlib.sha256(key).hexdigest() != KEY_HASH:
        raise ValueError(f"完整 HADP 掩码校验失败：{path}")
    return key


def load_key():
    for directory in KEY_DIRS:
        path = directory / "hadp_key_full.bin"
        if path.is_file():
            return load_key_file(path)
    raise FileNotFoundError(MISSING_KEY)


def load_addresses(indices):
    # The bundled projection retains the 59 original addresses and labels.
    mapping = json.loads((APP_DIR / "prm_map.json").read_text(encoding="utf-8-sig"))
    addresses = {p["index"]: int(p["save_address"], 16) for p in mapping["parameters"]}
    if (len(addresses) != 59 or addresses.keys() != indices or
            any(address != 0x1210 + i * 4 or not 0x1210 <= address <= 0x1DF0 - 4
                for i, address in addresses.items())):
        raise ValueError("prm_map.json 地址或索引与剧本不符")
    return addresses


def decode(data, key, system=False):
    size, version = (SYSTEM_SIZE, 1) if system else (SIZE, 2)
    if len(data) != size or struct.unpack_from("<4sII", data) != (b"HADP", size, version):
        raise ValueError("HADP 长度或版本不符")
    slot = struct.unpack_from("<H", data, 0x0C)[0]
    if system and slot != 0:
        raise ValueError("System.dat 槽号不符")
    delta = 0xBA - (slot + data[0x0E])
    return data[:0x18] + bytes(b ^ key[(i - delta) % 0x2000] for i, b in enumerate(data[0x18:]))


def flags(data, start, maximum, stop):
    if maximum < 0 or start + maximum // 8 >= min(len(data), stop):
        raise ValueError(f"旗标 ID {maximum} 超出 {start:#x} 位图区间")
    return [(data[start + i // 8] >> (i % 8)) & 1 for i in range(maximum + 1)]


def text_at(data, start, end):
    return data[start:data.index(0, start, end)].decode("utf-8")


def fingerprint(directory):
    # Enumerate explicitly so a missing/locked directory cannot look like no saves.
    try:
        paths = sorted(directory.iterdir())
    except FileNotFoundError:
        return None
    result = {}
    for path in paths:
        if path.name != "System.dat" and not SLOT.fullmatch(path.name):
            continue
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"无法读取常规文件 {path.name}")
        stat = path.stat()
        result[path.name] = stat.st_mtime_ns, stat.st_size
    return result


def ordinary_record(name, data, mtime, key, addresses, max_local, shared=None):
    """Read one verified snapshot in memory, independent of the export files."""
    meta = parse_header(name, data, len(data))
    if not meta or not meta["savedAt"]:
        raise ValueError(f"{name} 文件头或保存时间无效")
    plain = decode(data, key)
    script = text_at(plain, 0x1DF0, 0x1E30)
    if not script or any(plain[-24:]):
        raise ValueError(f"{name} 剧本名或尾部校验失败")
    return dict(slot=meta["slotNumber"], file=name, saved_at=meta["savedAt"],
                script=script, preview=text_at(plain, 0xC0, 0x3E4),
                prm={str(i): struct.unpack_from("<i", plain, addr)[0]
                     for i, addr in addresses.items()},
                flags_8100=flags(plain, 0x11B0, max_local, 0x1210),
                flags_8200=shared, mtime_ms=mtime // 1_000_000)


class SaveWatcher:
    def __init__(self, directory, feed):
        self.directory = directory
        self.feed = feed
        self.scan = feed.index.conditions
        self.addresses = load_addresses(self.scan.parameters)
        self.key = None
        self.previous = None
        self.waiting = False

    def snapshot(self, files):
        if not any(name != "System.dat" for name in files):
            return []
        if self.key is None:
            self.key = load_key()
        shared = None
        if "System.dat" in files:
            data = decode((self.directory / "System.dat").read_bytes(), self.key, system=True)
            shared = flags(data, 0x0508, self.scan.max_system, SYSTEM_SIZE)
        rows = []
        for name, (mtime, size) in files.items():
            if name == "System.dat":
                continue
            data = (self.directory / name).read_bytes()
            if len(data) != size:
                raise ValueError(f"{name} 读取过程中长度变化")
            rows.append(ordinary_record(name, data, mtime, self.key, self.addresses,
                                        self.scan.max_local, shared))
        return rows

    def refresh(self):
        files = fingerprint(self.directory)
        self.waiting = files is None
        if self.waiting:
            # Only bootstrap a fresh installation. A missing directory could
            # also be a disconnected drive, so never overwrite a good export.
            if self.feed.source.exists() or (self.feed.folder / PREVIEW_SCRIPT).exists():
                return None
        elif files == self.previous:
            return None
        rows = self.snapshot(files or {})
        records = match_records(self.feed.index, rows)
        if files != fingerprint(self.directory):
            raise ValueError("读取过程中存档发生变化")
        payload = json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        write_atomic(self.feed.source, payload)
        publish(self.feed.folder, records)
        self.previous = files
        return records


def main():
    parser = argparse.ArgumentParser(description="只读监听本机普通存档和 System.dat")
    parser.add_argument("--once", action="store_true", help="立即导出一次并退出")
    parser.add_argument("--open", action="store_true", help="刷新并打开流程图")
    args = parser.parse_args()
    try:
        page, _, _, feed = prepare_guide()
    except ScriptUnavailable as error:
        if not args.open:
            raise
        offline_fallback(error, open_page=True)
        return 0
    watcher = SaveWatcher(SAVES, feed)
    print(f"只读 · {SAVES}\nPrm 共 {len(watcher.addresses)} 项，0x8100 最大 ID "
          f"{watcher.scan.max_local}，0x8200 最大 ID {watcher.scan.max_system}。")
    if not args.once:
        print("每 1.5 秒检查一次，按 Ctrl+C 停止。")
    last_error = None
    while True:
        try:
            records = watcher.refresh()
            if watcher.waiting:
                message = "尚未找到存档目录，请核对路径或先在游戏内保存。已有快照会保留。"
                if last_error != message:
                    print(message, flush=True)
                last_error = message
            elif records is not None:
                located = sum(bool(r["nodeId"]) for r in records)
                print(f"{time.strftime('%H:%M:%S')}  定位 {located}/{len(records)}，"
                      f"已同步 saves.json、{PREVIEW_SCRIPT.as_posix()} 和核对表。", flush=True)
                if records and "System.dat" not in watcher.previous:
                    print("未找到 System.dat，系统旗标标记为未知。")
            if args.open:
                write_atomic(OUT, page.encode("utf-8"))
                os.startfile(OUT)
                args.open = False
            if not watcher.waiting:
                last_error = None
            if args.once:
                return 0
        except (OSError, ValueError, struct.error) as error:
            if args.once:
                raise
            if str(error) != last_error:
                print(f"同步未完成，稍后重试。{error}", file=sys.stderr)
                last_error = str(error)
        time.sleep(1.5)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError, struct.error) as exc:
        sys.exit(f"导出失败。{exc}")
