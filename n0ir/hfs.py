# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Apple disk images and HFS+ without macOS: read the files out, or replace one in an unpacked image.

Image    an UDIF image (.dmg), or a plain one, as one long run of bytes
Volume   the HFS+ file system in it
"""
from __future__ import annotations

import bisect
import contextlib
import mmap
import os
import plistlib
import shutil
import stat
import struct
import zlib
from dataclasses import dataclass, field

from .errors import N0irError

EPOCH = 2082844800                  # HFS+ counts from 1904
COMPRESSED = 0x20                   # UF_COMPRESSED
PRIVATE = "\0\0\0\0HFS+ Private Data"
CHUNK = 1 << 16                     # a compressed file is cut into pieces of this size


class Image:
    """Read-only bytes of the disk inside a .dmg."""

    def __init__(self, path: str):
        self._file = open(path, "rb")
        self._map = mmap.mmap(self._file.fileno(), 0, access=mmap.ACCESS_READ)
        self._starts: list[int] = []
        self._runs: list[tuple[int, int, int, int]] = []        # kind, length on the disk, offset and length in the file
        self._last = (-1, b"")
        tail = self._map[-512:]
        if tail[:4] != b"koly":
            self.size = len(self._map)
            self._starts, self._runs = [0], [(1, self.size, 0, self.size)]
            return
        base, = struct.unpack_from(">Q", tail, 24)
        at, size = struct.unpack_from(">QQ", tail, 0xD8)
        runs = []
        for part in plistlib.loads(self._map[at:at + size])["resource-fork"]["blkx"]:
            table = part["Data"]
            first, _, data = struct.unpack_from(">QQQ", table, 8)
            for i in range(struct.unpack_from(">I", table, 200)[0]):
                kind, _, sector, count, where, length = struct.unpack_from(">IIQQQQ", table, 204 + 40 * i)
                if count and kind < 0xFFFFFFFE and kind != 0x7FFFFFFE:
                    if kind not in (0, 1, 2, 0x80000005):
                        raise N0irError(f"{os.path.basename(path)} is packed in a way n0ir cannot read ({kind:#x})")
                    runs.append(((first + sector) * 512, (kind, count * 512, base + data + where, length)))
        runs.sort()
        self._starts, self._runs = [r[0] for r in runs], [r[1] for r in runs]
        self.size = self._starts[-1] + self._runs[-1][1]

    def _run(self, i: int, skip: int, n: int) -> bytes:
        kind, size, at, length = self._runs[i]
        if kind == 1:
            return self._map[at + skip:at + skip + n]
        if kind in (0, 2):
            return bytes(n)
        if self._last[0] != i:
            self._last = (i, zlib.decompress(self._map[at:at + length]))
        return self._last[1][skip:skip + n]

    def read(self, at: int, n: int) -> bytes:
        out, i = [], bisect.bisect_right(self._starts, at) - 1
        while n > 0:
            if not 0 <= i < len(self._runs) or not self._starts[i] <= at < self._starts[i] + self._runs[i][1]:
                raise N0irError("the disk image ends too early")
            skip = at - self._starts[i]
            part = self._run(i, skip, min(n, self._runs[i][1] - skip))
            if not part:
                raise N0irError("the disk image is damaged")
            out.append(part)
            at, n, i = at + len(part), n - len(part), i + 1
        return b"".join(out)

    def close(self) -> None:
        self._map.close()
        self._file.close()


@dataclass
class Fork:
    size: int
    extents: list[tuple[int, int]]


@dataclass
class Entry:
    name: str
    ident: int
    mode: int
    uid: int
    gid: int
    flags: int
    mtime: int
    data: Fork | None = None        # None: a folder
    resource: Fork | None = None
    link: int = 0                   # a hard link's number
    record: int = 0                 # where its catalog record is on the disk
    children: dict[str, "Entry"] = field(default_factory=dict)


def _fork(raw: bytes, at: int) -> Fork:
    size, _clump, _blocks, *ext = struct.unpack_from(">QII16I", raw, at)
    return Fork(size, [(s, n) for s, n in zip(ext[::2], ext[1::2]) if n])


class Volume:
    def __init__(self, image):
        self.image = image
        self.start = self._find()
        self.header = h = image.read(self.start + 1024, 512)
        self.block, self.blocks = struct.unpack_from(">II", h, 40)
        self._more: dict[tuple[int, int], list[tuple[int, int]]] = {}
        for raw, _ in self._leaves(_fork(h, 192)):
            kind, _, ident, _first = struct.unpack_from(">BBII", raw, 2)
            ext = struct.unpack_from(">16I", raw, 12)
            self._more.setdefault((ident, kind), []).extend((s, n) for s, n in zip(ext[::2], ext[1::2]) if n)
        self._packed: dict[int, bytes] = {}         # file: its com.apple.decmpfs attribute
        for raw, _ in self._leaves(self._whole(_fork(h, 352), 8, 0)):
            size, _, ident, _first, n = struct.unpack_from(">HHIIH", raw)
            if raw[14:14 + 2 * n].decode("utf-16-be") == "com.apple.decmpfs":
                kind, _, _, length = struct.unpack_from(">IIII", raw, 2 + size)
                if kind == 0x10:
                    self._packed[ident] = raw[18 + size:18 + size + length]
        self.root = self._catalog()

    def _find(self) -> int:
        """Where the file system starts: at the front, or in one of the partitions of a GPT or Apple map."""
        def is_hfs(at: int) -> bool:
            with contextlib.suppress(N0irError):
                return self.image.read(at + 1024, 2) in (b"H+", b"HX")
            return False
        if is_hfs(0):
            return 0
        head = self.image.read(0, 512)
        unit = struct.unpack_from(">H", head, 2)[0] if head[:2] == b"ER" else 512         # Apple's map can count in 2048
        for i in range(1, 64):
            raw = self.image.read(i * unit, 512)
            if raw[:2] == b"PM":
                starts = [struct.unpack_from(">I", raw, 8)[0]]
            else:
                starts = [struct.unpack_from("<Q", raw, o + 32)[0] for o in range(0, 512, 128)] if 1 < i < 34 else []
            for first in starts:
                if 0 < first * unit < self.image.size and is_hfs(first * unit):
                    return first * unit
        raise N0irError("there is no HFS+ file system in this image")

    # -- forks and trees
    def _whole(self, fork: Fork, ident: int, kind: int) -> Fork:
        return Fork(fork.size, fork.extents + self._more.get((ident, kind), []))

    def _where(self, fork: Fork, at: int) -> int:
        for first, count in fork.extents:
            if at < count * self.block:
                return self.start + first * self.block + at
            at -= count * self.block
        raise N0irError("the file system is damaged (a file ends too early)")

    def _read(self, fork: Fork) -> bytes:
        out, left = [], fork.size
        for first, count in fork.extents:
            n = min(left, count * self.block)
            if n:
                out.append(self.image.read(self.start + first * self.block, n))
                left -= n
        if left:
            raise N0irError("the file system is damaged (a file ends too early)")
        return b"".join(out)

    def _leaves(self, fork: Fork):
        """(key and data, place on the disk) of every record, in order."""
        if not fork.size:
            return
        raw = self._read(fork)
        node, size = struct.unpack_from(">I", raw, 24)[0], struct.unpack_from(">H", raw, 32)[0]
        while node:
            at = node * size
            following, _, _, _, count = struct.unpack_from(">IIbBH", raw, at)
            for i in range(count):
                end, begin = struct.unpack_from(">HH", raw, at + size - 2 * (i + 2))
                yield raw[at + begin:at + end], self._where(fork, at + begin)
            node = following

    def _catalog(self) -> Entry:
        folders: dict[int, Entry] = {}
        found: list[tuple[int, Entry]] = []
        for raw, place in self._leaves(self._whole(_fork(self.header, 272), 4, 0)):
            size, parent, n = struct.unpack_from(">HIH", raw)
            at = 2 + size
            kind, _, _, ident = struct.unpack_from(">HHII", raw, at)
            if kind not in (1, 2):
                continue
            uid, gid, _, flags, mode, special = struct.unpack_from(">IIBBHI", raw, at + 32)
            e = Entry(raw[8:8 + 2 * n].decode("utf-16-be").replace("/", ":"), ident, mode, uid, gid, flags,
                      struct.unpack_from(">I", raw, at + 16)[0] - EPOCH, record=place + at)
            if kind == 2:
                e.data = self._whole(_fork(raw, at + 88), ident, 0)
                e.resource = self._whole(_fork(raw, at + 168), ident, 0xFF)
                e.link = special if raw[at + 48:at + 56] == b"hlnkhfs+" else 0
            else:
                folders[ident] = e
            found.append((parent, e))
        for parent, e in found:
            if parent != 1:
                folders[parent].children[e.name] = e
        root = folders[2]
        self._links = root.children.pop(PRIVATE, None)
        root.children.pop(".HFS+ Private Directory Data\r", None)
        for name in (".journal", ".journal_info_block"):
            root.children.pop(name, None)
        return root

    # -- files
    def entry(self, path: str) -> Entry:
        e = self.root
        for part in path.strip("/").split("/"):
            if part not in e.children:
                raise N0irError(f"the image has no /{path.strip('/')}")
            e = e.children[part]
        return e

    def target(self, e: Entry) -> Entry:
        """The file behind a hard link."""
        if e.link:
            return self._links.children[f"iNode{e.link}"]
        return e

    def read(self, e: Entry) -> bytes:
        e = self.target(e)
        if not e.flags & COMPRESSED or e.ident not in self._packed:
            return self._read(e.data)
        head = self._packed[e.ident]
        kind, size = struct.unpack_from("<IQ", head, 4)
        if kind == 3:
            pieces = [head[16:]]
        elif kind == 4:
            raw = self._read(e.resource)
            at = struct.unpack_from(">I", raw)[0] + 4
            table = struct.unpack_from(f"<{2 * struct.unpack_from('<I', raw, at)[0]}I", raw, at + 4)
            pieces = [raw[at + o:at + o + n] for o, n in zip(table[::2], table[1::2])]
        else:
            raise N0irError(f"{e.name} is compressed in a way n0ir cannot read (type {kind})")
        out = b"".join(p[1:] if p[:1] and p[0] & 0x0F == 0x0F else zlib.decompress(p) if p else b"" for p in pieces)
        if len(out) != size:
            raise N0irError(f"{e.name} did not unpack to its size")
        return out

    def extract(self, to: str, only: tuple[str, ...] = ()) -> None:
        """Write the files to a folder. `only`: just these paths and what is inside them."""
        def wanted(rel: str, inside: bool) -> bool:
            return not only or any(rel == o or rel.startswith(o + "/") or (inside and o.startswith(rel + "/")) for o in only)

        def put(folder: Entry, rel: str) -> None:
            here = os.path.join(to, rel)
            os.makedirs(here, exist_ok=True)
            for name, e in folder.children.items():
                path = f"{rel}/{name}" if rel else name
                out = os.path.join(to, path)
                if not wanted(path, e.data is None):
                    continue
                if e.data is None:
                    put(e, path)
                    continue
                real = self.target(e)
                if stat.S_ISLNK(real.mode):
                    os.symlink(self.read(real).decode(), out)
                    os.utime(out, (real.mtime, real.mtime), follow_symlinks=False)
                elif stat.S_ISREG(real.mode) or not real.mode:
                    with open(out, "wb") as f:
                        f.write(self.read(real))
                    os.chmod(out, stat.S_IMODE(real.mode))
                    os.utime(out, (real.mtime, real.mtime))
            os.utime(here, (folder.mtime, folder.mtime))
            os.chmod(here, stat.S_IMODE(folder.mode) or 0o755)

        put(self.root, "")


def remove(folder: str) -> None:
    """Delete what `extract` made. Some of the folders are read-only."""
    os.chmod(folder, 0o700)
    for base, folders, _ in os.walk(folder):
        for name in folders:
            if not os.path.islink(os.path.join(base, name)):
                os.chmod(os.path.join(base, name), 0o700)
    shutil.rmtree(folder)


def replace(path: str, name: str, contents: bytes, mode: int = 0o755) -> None:
    """Put `contents` in the place of a file of an unpacked HFS+ image, which may be full and the file compressed."""
    image = Image(path)
    try:
        v = Volume(image)
        e = v.entry(name)
        if v.start or e.data is None or e.link:
            raise N0irError(f"cannot replace {name} in this image")
        bitmap_fork = _fork(v.header, 112)
        bitmap = bytearray(v._read(bitmap_fork))
        places = [(v._where(bitmap_fork, at), at) for at in range(0, len(bitmap), v.block)]
    finally:
        image.close()

    def mark(block: int, used: bool) -> None:
        bit = 0x80 >> block % 8
        bitmap[block // 8] = bitmap[block // 8] | bit if used else bitmap[block // 8] & ~bit

    before = [b for f in (e.data, e.resource) for first, n in f.extents for b in range(first, first + n)]
    for b in before:
        mark(b, False)
    need, runs = -(-len(contents) // v.block), []
    for b in range(v.blocks):
        if len(runs) and sum(n for _, n in runs) == need:
            break
        if not bitmap[b // 8] & 0x80 >> b % 8:
            if runs and runs[-1][0] + runs[-1][1] == b:
                runs[-1][1] += 1
            else:
                runs.append([b, 1])
    if sum(n for _, n in runs) < need or len(runs) > 8:
        raise N0irError(f"there is no room for {name} in the image")
    for first, n in runs:
        for b in range(first, first + n):
            mark(b, True)
    fork = struct.pack(">QII", len(contents), 0, need) + b"".join(struct.pack(">II", *r) for r in runs) + bytes(8 * (8 - len(runs)))
    free = struct.unpack_from(">I", v.header, 48)[0] + len(before) - need
    with open(path, "r+b") as f:
        at = 0
        for first, n in runs:
            f.seek(first * v.block)
            f.write(contents[at:at + n * v.block].ljust(n * v.block, b"\0"))
            at += n * v.block
        for where, at in places:
            f.seek(where)
            f.write(bitmap[at:at + v.block])
        f.seek(e.record + 41)
        f.write(struct.pack(">BH", e.flags & ~COMPRESSED, stat.S_IFREG | mode))
        f.seek(e.record + 88)
        f.write(fork + bytes(80))
        for header in (1024, v.image.size - 1024):          # and its copy at the end
            f.seek(header + 48)
            f.write(struct.pack(">I", free))
