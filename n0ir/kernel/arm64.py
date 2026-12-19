# n0ir - checkm8/PongoOS boot framework for the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Just enough AArch64 decoding to find string cross-references.

Patch finders anchor on constant C-strings (e.g. "AppleMobileFileIntegrity"):
find the string in a data segment, then find the code that references its
address via the usual ADRP + ADD/LDR pair. This is the technique every iOS
kernel patcher relies on, and it is robust across builds because it keys on
stable strings rather than fixed offsets.

Only the instructions needed for that are decoded (ADRP, ADD immediate, LDR
immediate-unsigned). This is not a general disassembler.
"""
from __future__ import annotations

import struct

from .macho import KernelCache, Segment


def _sign_extend(value: int, bits: int) -> int:
    if value & (1 << (bits - 1)):
        return value - (1 << bits)
    return value


def decode_adrp(insn: int, pc: int):
    """Return (rd, target_page_va) if `insn` at `pc` is ADRP, else None."""
    if (insn & 0x9F000000) != 0x90000000:
        return None
    rd = insn & 0x1F
    immlo = (insn >> 29) & 0x3
    immhi = (insn >> 5) & 0x7FFFF
    imm = _sign_extend((immhi << 2) | immlo, 21) << 12
    return rd, (pc & ~0xFFF) + imm


def decode_adr(insn: int, pc: int):
    """Return (rd, target_va) if `insn` at `pc` is ADR (PC-relative), else None.

    ADR reaches ±1 MB directly, so the compiler uses it for references between
    code and data that sit close together — e.g. a kext and its own C-strings.
    """
    if (insn & 0x9F000000) != 0x10000000:
        return None
    rd = insn & 0x1F
    immlo = (insn >> 29) & 0x3
    immhi = (insn >> 5) & 0x7FFFF
    imm = _sign_extend((immhi << 2) | immlo, 21)
    return rd, pc + imm


def decode_add_imm(insn: int):
    """Return (rd, rn, imm) if `insn` is a 64-bit ADD (immediate), else None."""
    if (insn & 0xFF800000) != 0x91000000:
        return None
    rd = insn & 0x1F
    rn = (insn >> 5) & 0x1F
    imm = (insn >> 10) & 0xFFF
    shift = (insn >> 22) & 0x3
    if shift == 1:
        imm <<= 12
    return rd, rn, imm


def decode_ldr_imm(insn: int):
    """Return (rt, rn, byte_offset) if `insn` is LDR Xt,[Xn,#imm] (unsigned), else None."""
    if (insn & 0xFFC00000) != 0xF9400000:  # LDR 64-bit unsigned offset
        return None
    rt = insn & 0x1F
    rn = (insn >> 5) & 0x1F
    imm = ((insn >> 10) & 0xFFF) * 8
    return rt, rn, imm


def exec_segments(kc: KernelCache) -> list[Segment]:
    """Executable text segments to scan (kernel + prelinked kexts)."""
    names = ("__TEXT", "__TEXT_EXEC", "__PLK_TEXT_EXEC", "__PRELINK_TEXT")
    return [s for s in kc.segments if s.name in names and s.filesize]


def find_cstring(kc: KernelCache, needle: bytes) -> int | None:
    """Virtual address of a NUL-terminated C string, or None. Searches data segments."""
    probe = needle if needle.endswith(b"\0") else needle + b"\0"
    # Search every mapped segment: in this kernelcache layout the prelinked
    # kexts (AMFI and friends) keep their C-strings inside __PRELINK_TEXT.
    for seg in kc.segments:
        if seg.name in ("__PAGEZERO", "__LINKEDIT") or not seg.filesize:
            continue
        blob = bytes(kc.data[seg.fileoff:seg.fileoff + seg.filesize])
        start = 0
        while True:
            idx = blob.find(probe, start)
            if idx == -1:
                break
            if idx == 0 or blob[idx - 1] == 0:  # starts a string
                return seg.vmaddr + idx
            start = idx + 1
    return None


def find_cstring_prefix(kc: KernelCache, prefix: bytes) -> int | None:
    """VA of a C string that *starts with* `prefix` (NUL-preceded), or None.

    Unlike find_cstring, this matches a prefix of a longer string — useful for
    anchoring on a panic/format string by its stable leading text.
    """
    for seg in kc.segments:
        if seg.name in ("__PAGEZERO", "__LINKEDIT") or not seg.filesize:
            continue
        blob = bytes(kc.data[seg.fileoff:seg.fileoff + seg.filesize])
        start = 0
        while True:
            idx = blob.find(prefix, start)
            if idx == -1:
                break
            if idx == 0 or blob[idx - 1] == 0:
                return seg.vmaddr + idx
            start = idx + 1
    return None


def xrefs_to_va(kc: KernelCache, target: int, *, limit: int = 32) -> list[int]:
    """Code addresses that form `target` via ADRP + ADD/LDR. Returns the ADRP PCs.

    A single linear pass over the executable segments, tracking the most recent
    ADRP result per destination register and matching a following ADD/LDR that
    lands on `target`.
    """
    hits: list[int] = []
    page = target & ~0xFFF
    for seg in exec_segments(kc):
        base = seg.vmaddr
        blob = bytes(kc.data[seg.fileoff:seg.fileoff + seg.filesize])
        adrp_page = {}   # reg -> (page_va, adrp_pc)
        for i in range(0, len(blob) - 3, 4):
            insn = struct.unpack_from("<I", blob, i)[0]
            pc = base + i
            adr = decode_adr(insn, pc)
            if adr is not None:
                if adr[1] == target:          # ADR reaches the target directly
                    hits.append(pc)
                    if len(hits) >= limit:
                        return hits
                continue
            a = decode_adrp(insn, pc)
            if a is not None:
                rd, tp = a
                adrp_page[rd] = (tp, pc)
                continue
            add = decode_add_imm(insn)
            if add is not None:
                rd, rn, imm = add
                src = adrp_page.get(rn)
                if src and src[0] == page and src[0] + imm == target:
                    hits.append(src[1])
                    if len(hits) >= limit:
                        return hits
                continue
            ldr = decode_ldr_imm(insn)
            if ldr is not None:
                rt, rn, imm = ldr
                src = adrp_page.get(rn)
                if src and src[0] == page and src[0] + imm == target:
                    hits.append(src[1])
                    if len(hits) >= limit:
                        return hits
    return hits


def find_string_refs(kc: KernelCache, needle: bytes, *, limit: int = 32):
    """Convenience: (string_va, [ref_pcs]). Empty refs if the string is absent."""
    va = find_cstring(kc, needle)
    if va is None:
        return None, []
    return va, xrefs_to_va(kc, va, limit=limit)
