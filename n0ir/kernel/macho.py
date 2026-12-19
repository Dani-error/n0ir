# n0ir - checkm8/PongoOS boot framework for the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""A minimal arm64 Mach-O reader for the decrypted kernelcache.

Enough to map virtual addresses to file offsets and back, read segments, and
apply verified byte patches. The kernelcache is a single arm64 Mach-O
(MH_MAGIC_64) once decrypted and LZSS-decompressed (see n0ir.images). Patching
is done in pure Python — each write checks the current bytes first, so a wrong
offset fails loudly instead of corrupting the image.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass

from ..errors import N0irError

MH_MAGIC_64 = 0xFEEDFACF
LC_SEGMENT_64 = 0x19


@dataclass(frozen=True)
class Segment:
    name: str
    vmaddr: int
    vmsize: int
    fileoff: int
    filesize: int

    def contains_va(self, va: int) -> bool:
        return self.vmaddr <= va < self.vmaddr + self.vmsize

    def contains_off(self, off: int) -> bool:
        return self.fileoff <= off < self.fileoff + self.filesize


class KernelCache:
    """A decrypted, decompressed arm64 kernelcache, open for reading/patching."""

    def __init__(self, data: bytes):
        self.data = bytearray(data)
        magic, = struct.unpack_from("<I", self.data, 0)
        if magic != MH_MAGIC_64:
            raise N0irError(
                f"not an arm64 Mach-O kernelcache (magic {magic:#x}); "
                "decrypt and decompress it first"
            )
        self.segments = self._parse_segments()
        self.page_size = self._infer_page_size()

    def _parse_segments(self) -> list[Segment]:
        ncmds, = struct.unpack_from("<I", self.data, 16)
        off, out = 32, []
        for _ in range(ncmds):
            cmd, size = struct.unpack_from("<II", self.data, off)
            if cmd == LC_SEGMENT_64:
                name = self.data[off + 8:off + 24].rstrip(b"\0").decode("ascii", "replace")
                vmaddr, vmsize, fileoff, filesize = struct.unpack_from("<QQQQ", self.data, off + 24)
                out.append(Segment(name, vmaddr, vmsize, fileoff, filesize))
            off += size
        if not out:
            raise N0irError("no segments found in kernelcache")
        return out

    def _infer_page_size(self) -> int:
        """4K or 16K, from the finest segment vmaddr alignment."""
        aligns = [s.vmaddr for s in self.segments if s.name != "__PAGEZERO" and s.vmaddr]
        finest = min((a & -a) for a in aligns)
        return 0x4000 if finest % 0x4000 == 0 else 0x1000

    # ---------------------------------------------------------------- mapping
    def va_to_off(self, va: int) -> int:
        for s in self.segments:
            if s.name != "__TEXT" and s.contains_va(va):
                return s.fileoff + (va - s.vmaddr)
        # __TEXT last, since __PAGEZERO/others may overlap va 0.
        for s in self.segments:
            if s.contains_va(va):
                return s.fileoff + (va - s.vmaddr)
        raise N0irError(f"VA {va:#x} is not mapped by any segment")

    def off_to_va(self, off: int) -> int:
        for s in self.segments:
            if s.contains_off(off):
                return s.vmaddr + (off - s.fileoff)
        raise N0irError(f"file offset {off:#x} is not in any segment")

    # ---------------------------------------------------------------- reads
    def u32(self, va: int) -> int:
        return struct.unpack_from("<I", self.data, self.va_to_off(va))[0]

    def read(self, va: int, length: int) -> bytes:
        off = self.va_to_off(va)
        return bytes(self.data[off:off + length])

    # ---------------------------------------------------------------- writes
    def write_u32(self, va: int, old: int, new: int, *, label: str) -> None:
        """Replace one 32-bit word at `va`, asserting it currently equals `old`."""
        off = self.va_to_off(va)
        cur, = struct.unpack_from("<I", self.data, off)
        if cur == new:
            return  # already applied (idempotent)
        if cur != old:
            raise N0irError(
                f"[{label}] {va:#x}: expected {old:#010x}, found {cur:#010x} — "
                "wrong kernel build or patch site moved"
            )
        struct.pack_into("<I", self.data, off, new)

    def output(self) -> bytes:
        return bytes(self.data)
