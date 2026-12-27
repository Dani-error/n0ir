# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The device's partition table (GPT): reading it, and building the iOS 6 layout.

iOS 12 has one APFS container over the whole storage. iOS 6 needs two HFS+ partitions in its place:
entry 0 (disk0s1) is Data and entry 1 (disk0s2) is the system, which sits first on the storage.
"""
from __future__ import annotations

import struct
import uuid
import zlib
from dataclasses import dataclass

from .errors import N0irError

HFS = uuid.UUID("48465300-0000-11AA-AA11-00306543ECAC")
APFS = uuid.UUID("7C3457EF-0000-11AA-AA11-00306543ECAC")
KINDS = {HFS: "HFS+", APFS: "APFS"}
SYSTEM_BYTES = 3 << 30
MIN_DATA_BYTES = 2 << 30
_HEADER = struct.Struct("<8sIIIIQQQQ16sQIII")
_ENTRY = struct.Struct("<16s16sQQQ72s")
_COUNT = 128


@dataclass(frozen=True)
class Partition:
    kind: uuid.UUID
    first: int
    last: int
    name: str = ""

    @property
    def blocks(self) -> int:
        return self.last - self.first + 1


@dataclass(frozen=True)
class Disk:
    block: int              # bytes per block
    count: int              # blocks

    @property
    def table(self) -> int:         # blocks the 128 entries take
        return -(-_COUNT * _ENTRY.size // self.block)

    @property
    def usable(self) -> tuple[int, int]:
        return 2 + self.table, self.count - 2 - self.table

    @property
    def backup(self) -> int:        # where the backup copy starts (entries, then header)
        return self.count - 1 - self.table


def layout(disk: Disk) -> list[Partition]:
    """The iOS 6 partitions, in entry order: Data, system."""
    first, last = disk.usable
    system = SYSTEM_BYTES // disk.block
    if disk.block != 4096 or (last - first + 1 - system) * disk.block < MIN_DATA_BYTES:
        raise N0irError(f"unexpected storage: {disk.count} blocks of {disk.block} bytes")
    return [Partition(HFS, first + system, last, "Data"), Partition(HFS, first, first + system - 1, "n0ir_Root")]


def _header(disk: Disk, at: int, other: int, entries_at: int, guid: bytes, entries: bytes) -> bytes:
    def pack(crc: int) -> bytes:
        return _HEADER.pack(b"EFI PART", 0x10000, _HEADER.size, crc, 0, at, other, *disk.usable, guid,
                            entries_at, _COUNT, _ENTRY.size, zlib.crc32(entries))
    return pack(zlib.crc32(pack(0))).ljust(disk.block, b"\0")


def build(disk: Disk, parts: list[Partition], guid: bytes | None = None) -> tuple[bytes, bytes, bytes]:
    """(protective MBR for block 0, primary table for block 1, backup table for `disk.backup`)."""
    guid = guid or uuid.uuid4().bytes_le
    entries = b"".join(_ENTRY.pack(p.kind.bytes_le, uuid.uuid4().bytes_le, p.first, p.last, 0,
                                   p.name.encode("utf-16-le")) for p in parts)
    entries = entries.ljust(_COUNT * _ENTRY.size, b"\0")
    padded = entries.ljust(disk.table * disk.block, b"\0")
    mbr = bytearray(disk.block)
    mbr[446:462] = struct.pack("<8BII", 0, 0, 2, 0, 0xEE, 0xFF, 0xFF, 0xFF, 1, min(disk.count - 1, 0xFFFFFFFF))
    mbr[510:512] = b"\x55\xaa"
    primary = _header(disk, 1, disk.count - 1, 2, guid, entries) + padded
    backup = padded + _header(disk, disk.count - 1, 1, disk.backup, guid, entries)
    return bytes(mbr), primary, backup


def parse(disk: Disk, table: bytes) -> list[Partition]:
    """The partitions in a primary table (blocks 1 on). Raises when it is damaged."""
    f = _HEADER.unpack_from(table)
    size, crc = f[2], f[3]
    if f[0] != b"EFI PART" or not _HEADER.size <= size <= disk.block:
        raise N0irError("no partition table on the storage")
    plain = bytearray(table[:size])
    plain[16:20] = bytes(4)
    entries = table[disk.block:disk.block + f[11] * f[12]]
    if zlib.crc32(plain) != crc or f[12] != _ENTRY.size or zlib.crc32(entries) != f[13]:
        raise N0irError("the partition table is damaged")
    out = []
    for i in range(f[11]):
        kind, _id, first, last, _flags, name = _ENTRY.unpack_from(entries, i * _ENTRY.size)
        if any(kind):
            out.append(Partition(uuid.UUID(bytes_le=kind), first, last,
                                 name.decode("utf-16-le", "replace").split("\0")[0]))
    return out


def is_ios6(disk: Disk, parts: list[Partition]) -> bool:
    """Whether the partitions are where iOS 6 needs them, whatever they are called."""
    return [(p.kind, p.first, p.last) for p in parts] == [(p.kind, p.first, p.last) for p in layout(disk)]
