#!/usr/bin/env python3
"""Assemble passcode_stub.s and print the shared-cache edits for n0ir/data/ios6_10B350.json (needs Xcode).

usage: passcode_stub.py <stock dyld_shared_cache_armv7s of 10B350>
"""
import hashlib
import json
import os
import struct
import subprocess
import sys
import tempfile

STUB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ipod/system/passcode_stub.s")
BASE = 0x3554DF90                               # MobileKeyBag's "get lock state"
CHANGE, BLOB = 0x3554B2DC, 0x3554B34C           # MKBKeyBagChangeSystemSecret, MKBKeyBagCopySytemSecretBlob
FILE_OFFSET = 0x30000000                        # text mapping: address - file offset


def branch(pc: int, to: int) -> bytes:
    """Thumb-2 b.w"""
    off = to - (pc + 4)
    s = int(off < 0)
    j1, j2 = (1 - (off >> 23 & 1)) ^ s, (1 - (off >> 22 & 1)) ^ s
    return struct.pack("<HH", 0xF000 | s << 10 | off >> 12 & 0x3FF, 0x9000 | j1 << 13 | j2 << 11 | off >> 1 & 0x7FF)


def edits() -> list[tuple[int, bytes, str]]:
    with tempfile.TemporaryDirectory() as d:
        obj = os.path.join(d, "s.o")
        subprocess.run(["xcrun", "clang", "-target", "armv7s-apple-ios6.0", "-c", STUB,
                        "-o", obj], check=True)
        raw = open(obj, "rb").read()
    text = raw.index(b"__text\0")               # first section header: name, segment, address, size, offset
    size, off = struct.unpack_from("<II", raw, text + 36)
    code = raw[off:off + size]
    assert size <= 0xEC, "overruns the next function"
    jump = lambda n, at: struct.pack("<H", 0x2300 | n) + branch(at + 2, BASE + 2)
    return [(BASE, code, "MobileKeyBag lock state, lock and unlock: n0ir_passcode.dylib"),
            (CHANGE, jump(3, CHANGE), "MKBKeyBagChangeSystemSecret: n0ir_passcode.dylib"),
            (BLOB, jump(4, BLOB), "MKBKeyBagCopySytemSecretBlob: n0ir_passcode.dylib")]


if __name__ == "__main__":
    with open(sys.argv[1], "rb") as f:
        for addr, new, note in edits():
            f.seek(addr - FILE_OFFSET)
            old = hashlib.sha256(f.read(len(new))).hexdigest()[:16]
            print(json.dumps({"off": hex(addr - FILE_OFFSET), "new": new.hex(), "old": [old], "note": note}))
