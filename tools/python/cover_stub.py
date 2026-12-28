#!/usr/bin/env python3
"""Assemble cover_stub.s and print the shared-cache edit for n0ir/data/ios6_10B350.json (needs Xcode).

usage: cover_stub.py <stock dyld_shared_cache_armv7s of 10B350>
"""
import hashlib
import json
import os
import struct
import subprocess
import sys
import tempfile

STUB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "device/system/cover_stub.s")
START, END = 0x31FF3B62, 0x31FF3C32             # in MediaPlayer: wrapping the data for the GPU; ordinary pictures
# CFDataGetLength, CFDataCreateMutableCopy, objc_msgSend (an ARM stub), CFDataGetMutableBytePtr, CFDataGetBytePtr
CALLS = (0x310B3450, 0x311334A0, 0x32124ACC, 0x310EFC2C, 0x310B34A4)
ARM = {0x32124ACC}
AUTORELEASE = 0x31FF3C0E                        # movw, (movw,) movt, add r1, pc: where the function itself loads the selector
FILE_OFFSET = 0x30000000                        # text mapping: address - file offset


def call(pc: int, to: int) -> bytes:
    """Thumb-2 bl, or blx to ARM code"""
    off = to - ((pc + 4) & ~3 if to in ARM else pc + 4)
    assert -(1 << 24) <= off < 1 << 24
    s = int(off < 0)
    j1, j2 = (1 - (off >> 23 & 1)) ^ s, (1 - (off >> 22 & 1)) ^ s
    return struct.pack("<HH", 0xF000 | s << 10 | off >> 12 & 0x3FF,
                       (0xC000 if to in ARM else 0xD000) | j1 << 13 | j2 << 11 | off >> 1 & 0x7FF)


def immediate(code: bytes) -> int:
    """The number in a movw or movt"""
    a, b = struct.unpack("<HH", code)
    return (a & 15) << 12 | (a >> 10 & 1) << 11 | (b >> 12 & 7) << 8 | b & 255


def load(top: bool, reg: int, value: int) -> bytes:
    """movw or movt"""
    return struct.pack("<HH", (0xF2C0 if top else 0xF240) | (value >> 11 & 1) << 10 | value >> 12,
                       (value >> 8 & 7) << 12 | reg << 8 | value & 255)


def selector(function: bytes) -> int:
    """The address of the reference to "autorelease", from the function's own code"""
    at = AUTORELEASE - START
    assert function[at + 8:at + 10] == b"\x79\x44", "not add r1, pc"
    return (immediate(function[at:at + 4]) | immediate(function[at + 4:at + 8]) << 16) + AUTORELEASE + 8 + 4 & 0xFFFFFFFF


def assemble(function: bytes) -> bytes:
    with tempfile.TemporaryDirectory() as d:
        obj = os.path.join(d, "s.o")
        subprocess.run(["xcrun", "clang", "-target", "armv7s-apple-ios6.0", "-c", STUB, "-o", obj], check=True)
        raw = open(obj, "rb").read()
    text = raw.index(b"__text\0")               # first section header: name, segment, address, size, offset
    size, off = struct.unpack_from("<II", raw, text + 36)
    code = bytearray(raw[off:off + size])
    for n, to in enumerate(CALLS):
        at = code.index(struct.pack("<HH", 0xDE00 + n, 0xBF00))
        code[at:at + 4] = call(START + at, to)
    add = code.index(b"\x79\x44")
    value = selector(function) - (START + add + 4) & 0xFFFFFFFF
    code[add - 8:add] = load(False, 1, value & 0xFFFF) + load(True, 1, value >> 16)
    room = END - START - len(code)
    assert room >= 0, "overruns the function's next part"
    skip = struct.pack("<H", 0xE000 | (room - 4) // 2) if room >= 4 else b""      # b END
    return bytes(code) + skip + b"\x00\xbf" * ((room - len(skip)) // 2)


if __name__ == "__main__":
    with open(sys.argv[1], "rb") as f:
        f.seek(START - FILE_OFFSET)
        stock = f.read(END - START)
    print(json.dumps({"off": hex(START - FILE_OFFSET), "new": assemble(stock).hex(),
                      "old": [hashlib.sha256(stock).hexdigest()[:16]],
                      "note": "MediaPlayer: album covers in rows, not in the order of iPhone5,1's GPU"}))
