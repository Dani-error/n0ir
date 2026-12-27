# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Ad-hoc code signatures for thin ARM programs and libraries, as Apple's `codesign -f -s -` makes them, and `lipo -thin`.

By hand: python -m n0ir.sign <file> [entitlements.plist]
"""
from __future__ import annotations

import hashlib
import os
import plistlib
import struct
import sys

from .errors import N0irError

LC_SEGMENT, LC_SEGMENT_64, LC_UUID, LC_CODE_SIGNATURE = 1, 0x19, 0x1B, 0x1D
PAGE = 4096


def _commands(data) -> list[tuple[int, int, int]]:
    """(command, offset, size) of each load command."""
    if data[:4] not in (b"\xce\xfa\xed\xfe", b"\xcf\xfa\xed\xfe"):
        raise N0irError("not a thin ARM Mach-O file")
    out, at = [], 32 if data[0] == 0xCF else 28
    for _ in range(struct.unpack_from("<I", data, 16)[0]):
        cmd, size = struct.unpack_from("<II", data, at)
        out.append((cmd, at, size))
        at += size
    return out


def _segment(data, name: bytes) -> tuple[int, str]:
    """Where a segment's address, size, file offset and file size are, and their format."""
    for cmd, at, _ in _commands(data):
        if cmd in (LC_SEGMENT, LC_SEGMENT_64) and data[at + 8:at + 24].rstrip(b"\0") == name:
            return at + 24, "<4Q" if cmd == LC_SEGMENT_64 else "<4I"
    raise N0irError(f"no {name.decode()} segment")


def _resize(data: bytearray, end: int) -> None:
    """Let __LINKEDIT, the last segment, reach to `end` in the file."""
    at, form = _segment(data, b"__LINKEDIT")
    address, size, start, _ = struct.unpack_from(form, data, at)
    struct.pack_into(form, data, at, address, max(size, -(-(end - start) // 0x4000) * 0x4000), start, end - start)


def unsigned(data: bytes) -> bytearray:
    """The file without its signature."""
    data, last = bytearray(data), _commands(data)[-1]
    if last[0] != LC_CODE_SIGNATURE:
        if any(c == LC_CODE_SIGNATURE for c, _, _ in _commands(data)):
            raise N0irError("the signature is not the last load command")
        return data
    where = struct.unpack_from("<I", data, last[1] + 8)[0]
    count, size = struct.unpack_from("<II", data, 16)
    struct.pack_into("<II", data, 16, count - 1, size - last[2])
    data[last[1]:last[1] + last[2]] = bytes(last[2])
    del data[where:]
    _resize(data, len(data))
    return data


def _der(tag: int, body: bytes) -> bytes:
    size = len(body)
    long = size.to_bytes((size.bit_length() + 7) // 8, "big")
    return bytes([tag, size]) + body if size < 128 else bytes([tag, 0x80 | len(long)]) + long + body


def _entitlements(plist: bytes) -> list[tuple[int, bytes]]:
    """(slot, blob) of the entitlements: as they are, and in the form newer systems read."""
    rights = plistlib.loads(plist)
    if not all(isinstance(v, bool) for v in rights.values()):
        raise N0irError("only entitlements that are true or false are supported")
    pairs = b"".join(_der(0x30, _der(0x0C, k.encode()) + _der(1, b"\xff" if v else b"\0")) for k, v in sorted(rights.items()))
    der = _der(0x70, _der(2, b"\1") + _der(0xB0, pairs))
    return [(5, struct.pack(">II", 0xFADE7171, 8 + len(plist)) + plist), (7, struct.pack(">II", 0xFADE7172, 8 + len(der)) + der)]


def _directory(data: bytes, ident: bytes, text: int, flags: int, blobs: list[tuple[int, bytes]], kind: int) -> bytes:
    new = (hashlib.sha1, hashlib.sha256)[kind - 1]
    size, known = new().digest_size, dict(blobs)
    count = max(known)
    special = b"".join(new(known[i]).digest() if i in known else bytes(size) for i in range(count, 0, -1))
    pages = b"".join(new(data[i:i + PAGE]).digest() for i in range(0, len(data), PAGE))
    head = 88
    hashes = head + len(ident) + 1 + len(special)
    total = hashes + len(pages)
    return struct.pack(">IIIIIIIIIBBBBIIIIQQQQ", 0xFADE0C02, total, 0x20400, 2, hashes, head, count, len(pages) // size, len(data),
                       size, kind, 0, 12, 0, 0, 0, 0, 0, 0, text, flags) + ident + b"\0" + special + pages


REQUIREMENTS = struct.pack(">III", 0xFADE0C01, 12, 0)


def signed(data: bytes, name: str, entitlements: bytes | None = None) -> bytes:
    data = unsigned(data)
    commands = _commands(data)
    uuid = next((bytes(data[at + 8:at + 24]) for cmd, at, _ in commands if cmd == LC_UUID), None)
    unique = (b"UUID" + uuid).hex() if uuid else hashlib.sha1(data[:commands[-1][1] + commands[-1][2]]).hexdigest()
    ident = f"{name}-{unique}".encode()
    at, form = _segment(data, b"__TEXT")
    text = struct.unpack_from(form, data, at)[3]
    blobs = [(2, REQUIREMENTS)] + (_entitlements(entitlements) if entitlements else [])
    # A program is its own main binary, and one that others may debug says so here too.
    flags = int(data[12] == 2)
    if flags and entitlements and plistlib.loads(entitlements).get("get-task-allow"):
        flags |= 0x10
    data += bytes(-len(data) % 16)
    where, end = len(data), commands[-1][1] + commands[-1][2]
    if any(data[end:end + 16]):
        raise N0irError(f"{name} has no room for a signature")
    slots = max(n for n, _ in blobs) - (-where // PAGE)
    size = 12 + 8 * (len(blobs) + 3) + sum(len(b) for _, b in blobs) + 8 + sum(88 + len(ident) + 1 + slots * n for n in (20, 32))
    room = -(-size // 16) * 16 + 16
    count, length = struct.unpack_from("<II", data, 16)
    struct.pack_into("<II", data, 16, count + 1, length + 16)
    struct.pack_into("<IIII", data, end, LC_CODE_SIGNATURE, 16, where, room)
    _resize(data, where + room)
    blobs = [(0, _directory(data, ident, text, flags, blobs, 1)), *blobs, (0x1000, _directory(data, ident, text, flags, blobs, 2)),
             (0x10000, struct.pack(">II", 0xFADE0B01, 8))]
    index, body, at = b"", b"", 12 + 8 * len(blobs)
    for slot, blob in blobs:
        index += struct.pack(">II", slot, at + len(body))
        body += blob
    return bytes(data) + (struct.pack(">III", 0xFADE0CC0, at + len(body), len(blobs)) + index + body).ljust(room, b"\0")


def _rewrite(path: str, data: bytes) -> None:
    with open(path, "r+b") as f:
        f.write(data)
        f.truncate()


def sign(path: str, entitlements: bytes | None = None) -> None:
    with open(path, "rb") as f:
        data = f.read()
    _rewrite(path, signed(data, os.path.splitext(os.path.basename(path))[0], entitlements))


def unsign(path: str) -> None:
    with open(path, "rb") as f:
        data = f.read()
    _rewrite(path, unsigned(data))


def thin(data: bytes, cputype: int) -> bytes:
    """One architecture of a fat file."""
    if data[:4] == b"\xca\xfe\xba\xbe":
        for i in range(struct.unpack_from(">I", data, 4)[0]):
            kind, _, at, size, _ = struct.unpack_from(">5I", data, 8 + 20 * i)
            if kind == cputype:
                return data[at:at + size]
    raise N0irError("the file does not hold this architecture")


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        sys.exit(__doc__)
    rights = None
    if len(sys.argv) == 3:
        with open(sys.argv[2], "rb") as f:
            rights = f.read()
    sign(sys.argv[1], rights)
