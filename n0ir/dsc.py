# n0ir - checkm8/PongoOS boot framework for the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Stage 4 (phase B): align an iOS 6 armv7 dyld_shared_cache to 16 KB.

The A8 (iPod7,1) kernel uses 16 KB pages, so XNU's shared_region_map_and_slide_np
rejects a cache whose mappings do not start on a 16 KB boundary. The iOS 6 armv7
cache is built for 4 KB pages, so its __LINKEDIT mapping typically lands on a
4 KB (not 16 KB) boundary.

Unlike Skeuse's `patch_dyld_cache_16k.py`, which hardcodes the mapping table of
one specific 6.1.4 armv7s cache (whose boundaries happened to already be 16 KB
aligned), this computes the realignment from the *actual* header:

  * each unaligned mapping start is rounded UP to 16 KB: the previous mapping is
    grown to absorb this mapping's unaligned head, and this mapping's start is
    pushed up to meet it (so no file bytes move and the addr - fileOffset
    invariant is preserved);
  * the absorbed head bytes take the UNION of the two mappings' protections, so
    no live byte ever loses a permission it needs;
  * slideInfo is zeroed (tethered boot maps the cache at its fixed base, no ASLR,
    so dyld performs no rebase writes);
  * codeSignatureOffset is pushed to a 16 KB boundary at/after end-of-file.

Rounding UP (rather than down) matters on the __DATA(rw) -> __LINKEDIT(r)
boundary: the iPod5,1 6.1.3 armv7 cache ends __DATA on a 4 KB (not 16 KB)
boundary, so its last __DATA page holds live pointer tables. Rounding the
__LINKEDIT start DOWN would pull that page into the read-only __LINKEDIT mapping
and fault dyld/libSystem the instant launchd writes it (a deterministic SIGSEGV,
observed on hardware). Rounding up keeps every live __DATA byte in the writable
__DATA mapping; the <=16 KB of __LINKEDIT head that joins __DATA merely becomes
readable-and-writable, which dyld never minds (it only reads __LINKEDIT).
"""
from __future__ import annotations

import os
import struct
from dataclasses import dataclass

from . import console
from .errors import N0irError

PAGE16 = 0x4000


@dataclass
class Mapping:
    address: int
    size: int
    file_offset: int
    max_prot: int
    init_prot: int


@dataclass
class CacheHeader:
    magic: bytes
    mapping_offset: int
    mapping_count: int
    cs_offset: int
    cs_size: int
    slide_offset: int
    slide_size: int
    mappings: list[Mapping]


def read_header(data: bytes) -> CacheHeader:
    """Parse the dyld_cache_header + mapping_info table."""
    if len(data) < 0x48:
        raise N0irError("file too small to be a dyld_shared_cache")
    magic = data[:16]
    if not magic.startswith(b"dyld_v1"):
        raise N0irError(f"not a dyld_shared_cache (magic {magic!r})")
    mapping_offset, mapping_count = struct.unpack_from("<II", data, 0x10)
    cs_offset, cs_size, slide_offset, slide_size = struct.unpack_from("<QQQQ", data, 0x28)
    mappings = []
    for i in range(mapping_count):
        a, s, fo, mx, ip = struct.unpack_from("<QQQII", data, mapping_offset + i * 32)
        mappings.append(Mapping(a, s, fo, mx, ip))
    return CacheHeader(magic, mapping_offset, mapping_count,
                       cs_offset, cs_size, slide_offset, slide_size, mappings)


def plan_alignment(hdr: CacheHeader, file_size: int) -> tuple[list[Mapping], int, list[tuple[int, int]]]:
    """Compute 16 KB-aligned mappings without moving file bytes.

    Returns (new_mappings, new_cs_offset, reclassified_gaps) where each gap is a
    (file_offset, length) span whose protection changes and should be checked for
    live (non-zero) content by the caller.
    """
    maps = [Mapping(m.address, m.size, m.file_offset, m.max_prot, m.init_prot) for m in hdr.mappings]
    gaps: list[tuple[int, int]] = []
    for i, m in enumerate(maps):
        if m.address % PAGE16 == 0 and m.file_offset % PAGE16 == 0:
            continue
        if m.address % PAGE16 != m.file_offset % PAGE16:
            raise N0irError(
                f"mapping[{i}] address {m.address:#x} and fileOffset {m.file_offset:#x} "
                "are not congruent mod 16K; a header-only realignment is impossible "
                "(needs a full cache rebuild)")
        if i == 0:
            raise N0irError("mapping[0] is not 16K-aligned; cannot align past the cache base")
        prev = maps[i - 1]
        if prev.file_offset + prev.size != m.file_offset:
            raise N0irError(f"mapping[{i-1}] and mapping[{i}] are not contiguous; cannot align")
        # Round the boundary UP to 16K: extend the previous mapping to absorb this
        # mapping's unaligned head, so this mapping starts 16K-aligned while the
        # previous mapping keeps every one of its live tail bytes. Rounding DOWN
        # (shrinking prev) would move prev's tail into this mapping's protection,
        # which on a __DATA(rw) -> __LINKEDIT(r) boundary turns the last live page
        # of __DATA read-only and faults dyld/libSystem at launch. The reclassified
        # head bytes join prev with the UNION of both protections, so no live byte
        # of either mapping ever loses a permission it needs.
        up = PAGE16 - (m.address % PAGE16)
        gaps.append((m.file_offset, up))     # these head bytes move from m's prot to prev's (union)
        prev.size += up
        prev.max_prot |= m.max_prot
        prev.init_prot |= m.init_prot
        m.address += up
        m.file_offset += up
        m.size -= up
    # codeSignatureOffset: 16K boundary at/after EOF
    new_cs = (file_size + PAGE16 - 1) & ~(PAGE16 - 1)
    return maps, new_cs, gaps


def align_shared_cache_16k(path: str, *, quiet: bool = False) -> None:
    """Rewrite a dyld_shared_cache's header in place so every mapping is 16 K-aligned.

    Idempotent: a cache that is already 16 K-aligned with slideInfo cleared is left
    unchanged (only re-asserts the header). Warns on any non-padding reclassified
    gap. See the module docstring for the EXPERIMENTAL caveat.
    """
    file_size = os.path.getsize(path)
    with open(path, "r+b") as f:
        head = bytearray(f.read(max(0x48, 0x100)))
        hdr = read_header(head)
        if not quiet:
            console.step("Aligning iOS 6 dyld_shared_cache to 16K")
            console.field("cache", os.path.basename(path))
            console.field("magic", hdr.magic.rstrip(b"\0").decode("ascii", "replace"))

        maps, new_cs, gaps = plan_alignment(hdr, file_size)

        # Each reclassified head moved into the previous mapping with the UNION of
        # both protections, so no live byte loses a permission. Report it for the
        # record (these bytes are widened, never narrowed).
        if not quiet:
            for foff, length in gaps:
                f.seek(foff)
                nz = sum(1 for b in f.read(length) if b)
                console.field("widened", f"@{foff:#x} (+{length:#x}), {nz} live bytes -> union prot")

        # write the realigned mapping table
        for i, m in enumerate(maps):
            struct.pack_into("<QQQII", head, hdr.mapping_offset + i * 32,
                             m.address, m.size, m.file_offset, m.max_prot, m.init_prot)
        # cs offset -> 16K; zero code signature size + slide info (no ASLR on tethered boot)
        struct.pack_into("<QQQQ", head, 0x28, new_cs, 0, 0, 0)

        f.seek(0)
        f.write(head)
        f.flush()

    if not quiet:
        for i, m in enumerate(maps):
            console.field(f"map[{i}]",
                          f"addr={m.address:#012x} size={m.size:#010x} foff={m.file_offset:#010x} "
                          f"prot={m.init_prot}")
        console.field("csOff", f"{new_cs:#x} (slideInfo cleared)")
        console.ok("cache header 16K-aligned (EXPERIMENTAL: validate on device)")
