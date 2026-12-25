# n0ir - iOS 6 on the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Ad-hoc code signatures for thin 32-bit libraries, as Apple's `codesign -f -s -` makes them, and `lipo -thin`."""
from __future__ import annotations

import hashlib
import os
import struct

from .errors import N0irError

LC_SEGMENT, LC_UUID, LC_CODE_SIGNATURE = 1, 0x1B, 0x1D
PAGE = 4096


def _commands(data) -> list[tuple[int, int, int]]:
    """(command, offset, size) of each load command."""
    if data[:4] != b"\xce\xfa\xed\xfe":
        raise N0irError("not a 32-bit Mach-O file")
    out, at = [], 28
    for _ in range(struct.unpack_from("<I", data, 16)[0]):
        cmd, size = struct.unpack_from("<II", data, at)
        out.append((cmd, at, size))
        at += size
    return out


def _linkedit(data) -> int:
    return next(at for cmd, at, _ in _commands(data) if cmd == LC_SEGMENT and data[at + 8:at + 24].rstrip(b"\0") == b"__LINKEDIT")


def _resize(data: bytearray, end: int) -> None:
    """Let __LINKEDIT, the last segment, reach to `end` in the file."""
    at = _linkedit(data)
    start = struct.unpack_from("<I", data, at + 32)[0]
    struct.pack_into("<I", data, at + 36, end - start)
    struct.pack_into("<I", data, at + 28, max(struct.unpack_from("<I", data, at + 28)[0], -(-(end - start) // 0x4000) * 0x4000))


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


def _directory(data: bytes, ident: bytes, text: int, kind: int) -> bytes:
    new = (hashlib.sha1, hashlib.sha256)[kind - 1]
    size = new().digest_size
    special = bytes(size) + b""                                     # slot 1: Info.plist, none
    special = new(REQUIREMENTS).digest() + special                  # slot 2: requirements
    pages = b"".join(new(data[i:i + PAGE]).digest() for i in range(0, len(data), PAGE))
    head = 88
    hashes = head + len(ident) + 1 + len(special)
    total = hashes + len(pages)
    return struct.pack(">IIIIIIIIIBBBBIIIIQQQQ", 0xFADE0C02, total, 0x20400, 2, hashes, head, 2, len(pages) // size, len(data),
                       size, kind, 0, 12, 0, 0, 0, 0, 0, 0, text, 0) + ident + b"\0" + special + pages


REQUIREMENTS = struct.pack(">III", 0xFADE0C01, 12, 0)


def signed(data: bytes, name: str) -> bytes:
    data = unsigned(data)
    commands = _commands(data)
    uuid = next((bytes(data[at + 8:at + 24]) for cmd, at, _ in commands if cmd == LC_UUID), None)
    unique = (b"UUID" + uuid).hex() if uuid else hashlib.sha1(data[:commands[-1][1] + commands[-1][2]]).hexdigest()
    ident = f"{name}-{unique}".encode()
    text = next(struct.unpack_from("<I", data, at + 36)[0] for cmd, at, _ in commands
                if cmd == LC_SEGMENT and data[at + 8:at + 24].rstrip(b"\0") == b"__TEXT")
    data += bytes(-len(data) % 16)
    where, end = len(data), commands[-1][1] + commands[-1][2]
    if any(data[end:end + 16]):
        raise N0irError(f"{name} has no room for a signature")
    pages = -(-where // PAGE)
    size = 12 + 8 * 4 + 12 + 8 + sum(88 + len(ident) + 1 + (2 + pages) * n for n in (20, 32))
    room = -(-(size + 18) // 16) * 16
    count, length = struct.unpack_from("<II", data, 16)
    struct.pack_into("<II", data, 16, count + 1, length + 16)
    struct.pack_into("<IIII", data, end, LC_CODE_SIGNATURE, 16, where, room)
    _resize(data, where + room)
    blobs = [(0, _directory(data, ident, text, 1)), (2, REQUIREMENTS), (0x1000, _directory(data, ident, text, 2)),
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


def sign(path: str) -> None:
    with open(path, "rb") as f:
        data = f.read()
    _rewrite(path, signed(data, os.path.splitext(os.path.basename(path))[0]))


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
