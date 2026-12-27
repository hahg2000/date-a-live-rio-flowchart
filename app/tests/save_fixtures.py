"""Ordinary test saves built entirely in memory, including invalid slot fixtures."""
import struct

from patch_slot17 import PREVIEW_BASE, SCRIPT_BASE, flag_address, xor_payload
from save_metadata import HEADER, SIZE


def make_save(slot, key, script, preview, prm, bits=(), year=2026, month=12, day=23,
              hour=10, minute=30, second=0, data0e=0x9e, ms17=0x91, addresses=None):
    plain = bytearray(SIZE)
    HEADER.pack_into(plain, 0, b"HADP", SIZE, 2, slot,
                     ((month & 0xF) << 12) | (year & 0xFFF), day, 0, hour, minute, second)
    plain[0x0E], plain[0x17] = data0e, ms17
    for start, text in ((PREVIEW_BASE, preview), (SCRIPT_BASE, script)):
        raw = text.encode()
        plain[start:start + len(raw)] = raw
    for bit in bits:
        plain[flag_address(bit)] |= 1 << (bit % 8)
    for index, value in prm.items():
        struct.pack_into("<i", plain, addresses[int(index)], int(value))
    return xor_payload(bytes(plain), key)
