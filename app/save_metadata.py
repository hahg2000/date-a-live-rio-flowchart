"""Read plain metadata from ordinary Steam saves. Never open a file for writing."""
from datetime import datetime
import re
import struct


SLOT = re.compile(r"Game_([0-9]{3})\.dat")
SIZE = 0x2038
FLAG_BITS = 756  # Logical capacity, separate from the script-specific high-water marks.
HEADER = struct.Struct("<4sIIH2xHBBBBB")


def parse_header(name, header, size):
    """Return verified slot metadata, or None for a different file format.

    savedAt is the local wall time stored by the game. Keep it separate from
    the filesystem mtime, which can change on restore or cloud sync.
    """
    match = SLOT.fullmatch(name)
    if not match or size != SIZE or len(header) < HEADER.size:
        return None
    tag, declared, version, slot, year_month, day, _, hour, minute, second = HEADER.unpack_from(header)
    if (tag, declared, version, slot) != (b"HADP", SIZE, 2, int(match[1]) + 1):
        return None
    try:
        date = datetime(year_month & 0xfff, year_month >> 12, day, hour, minute, second)
        saved_at = date.isoformat(" ")
    except ValueError:
        # An unknown timestamp must not invalidate a previously usable backup.
        saved_at = None
    return {"slotNumber": slot, "savedAt": saved_at}


def scan_metadata(directory):
    """Read a snapshot for the offline chart without loading the save body."""
    for path in sorted(directory.glob("Game_[0-9][0-9][0-9].dat")):
        try:
            if path.is_symlink() or not path.is_file():
                continue
            stat = path.stat()
            with path.open("rb") as file:
                meta = parse_header(path.name, file.read(HEADER.size), stat.st_size)
            if path.stat().st_mtime_ns != stat.st_mtime_ns:
                continue
        except OSError:
            continue
        # Keep the original time-only bookmark support for unknown formats.
        yield {"name": path.name, "time": stat.st_mtime_ns // 1_000_000, **(meta or {})}
