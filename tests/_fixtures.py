# n0ir - checkm8/PongoOS boot framework for the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Synthetic fixtures so the kernel tooling is testable without Apple firmware.

`build_macho` lays out a minimal but real arm64 Mach-O (MH_MAGIC_64 +
LC_SEGMENT_64 commands) that n0ir.kernel.macho parses exactly like a
kernelcache. The arm64 encoders emit the handful of instructions the patch
finders key on, so a tiny hand-built "kernel" can exercise the finders.
"""
from __future__ import annotations

import struct

MH_MAGIC_64 = 0xFEEDFACF
LC_SEGMENT_64 = 0x19
_HDR = 32            # mach_header_64
_SEG_CMD = 72        # LC_SEGMENT_64 with no sections


def build_macho(segments: list[tuple[str, int, bytes]]) -> bytes:
    """Build a Mach-O from (segname, vmaddr, data) tuples.

    File layout: header, then one LC_SEGMENT_64 per segment, then each
    segment's data concatenated. fileoff/filesize are filled in to match, so
    va_to_off / off_to_va / read round-trip.
    """
    ncmds = len(segments)
    cmds_size = ncmds * _SEG_CMD
    data_start = _HDR + cmds_size

    out = bytearray()
    # mach_header_64: magic, cputype(ARM64=0x0100000c), subtype, filetype(MH_EXECUTE=2),
    # ncmds, sizeofcmds, flags, reserved
    out += struct.pack("<IiiIIIII", MH_MAGIC_64, 0x0100000C, 0, 2,
                       ncmds, cmds_size, 0, 0)

    blobs = bytearray()
    off = data_start
    for name, vmaddr, data in segments:
        segname = name.encode().ljust(16, b"\0")[:16]
        out += struct.pack("<II", LC_SEGMENT_64, _SEG_CMD)
        out += segname
        out += struct.pack("<QQQQ", vmaddr, len(data), off, len(data))
        out += struct.pack("<iiII", 7, 5, 0, 0)   # maxprot, initprot, nsects, flags
        blobs += data
        off += len(data)
    out += blobs
    return bytes(out)


# ---------------------------------------------------------------- arm64 encoders
def _se_check(val: int, bits: int) -> int:
    lo, hi = -(1 << (bits - 1)), (1 << (bits - 1)) - 1
    if not (lo <= val <= hi):
        raise ValueError(f"imm {val} out of range for {bits}-bit field")
    return val & ((1 << bits) - 1)


def adr(pc: int, rd: int, target: int) -> int:
    """ADR Xd, target  (PC-relative, ±1 MB)."""
    imm = _se_check(target - pc, 21)
    return 0x10000000 | ((imm & 3) << 29) | (((imm >> 2) & 0x7FFFF) << 5) | rd


def adrp(pc: int, rd: int, target_page: int) -> int:
    """ADRP Xd, page(target)."""
    imm = _se_check(((target_page & ~0xFFF) - (pc & ~0xFFF)) >> 12, 21)
    return 0x90000000 | ((imm & 3) << 29) | (((imm >> 2) & 0x7FFFF) << 5) | rd


def add_imm(rd: int, rn: int, imm: int) -> int:
    """ADD Xd, Xn, #imm  (64-bit, no shift)."""
    return 0x91000000 | ((imm & 0xFFF) << 10) | (rn << 5) | rd


def cbnz_w(rt: int, off: int) -> int:
    """CBNZ Wt, #off."""
    imm19 = _se_check(off >> 2, 19)
    return 0x35000000 | ((imm19 & 0x7FFFF) << 5) | rt


def cbz_w(rt: int, off: int) -> int:
    """CBZ Wt, #off."""
    imm19 = _se_check(off >> 2, 19)
    return 0x34000000 | ((imm19 & 0x7FFFF) << 5) | rt


def cbz_x(rt: int, off: int) -> int:
    """CBZ Xt, #off  (64-bit)."""
    imm19 = _se_check(off >> 2, 19)
    return 0xB4000000 | ((imm19 & 0x7FFFF) << 5) | rt


def ldr_w(rt: int, rn: int, imm: int) -> int:
    """LDR Wt, [Xn, #imm]  (32-bit, unsigned scaled offset)."""
    return 0xB9400000 | ((imm >> 2) << 10) | (rn << 5) | rt


def movz(rd: int, imm16: int, shift: int = 0) -> int:
    """MOVZ Xd, #imm16, lsl #shift  (shift in {0,16,32,48})."""
    hw = (shift // 16) & 3
    return 0xD2800000 | (hw << 21) | ((imm16 & 0xFFFF) << 5) | rd


def movk(rd: int, imm16: int, shift: int = 0) -> int:
    """MOVK Xd, #imm16, lsl #shift  (shift in {0,16,32,48})."""
    hw = (shift // 16) & 3
    return 0xF2800000 | (hw << 21) | ((imm16 & 0xFFFF) << 5) | rd


# AND (immediate) top-22 bits taken verbatim from the real iOS 8.4 kernel, so
# the synthetic instructions decode to the genuine immediates and match the
# finders' register-independent signatures.
_AND_UPDATE_TOP = 0x12100000   # and Wd, Wn, #0x10000      (MNT_UPDATE)
_AND_RDONLY_TOP = 0x121F7800   # and Wd, Wn, #0xfffffffe   (clear MNT_RDONLY)


def and_update(rd: int, rn: int) -> int:
    """AND Wd, Wn, #0x10000  (tests flags & MNT_UPDATE)."""
    return _AND_UPDATE_TOP | (rn << 5) | rd


def and_rdonly(rd: int, rn: int) -> int:
    """AND Wd, Wn, #0xfffffffe  (clears MNT_RDONLY bit 0)."""
    return _AND_RDONLY_TOP | (rn << 5) | rd


NOP = 0xD503201F
RET = 0xD65F03C0


def words(*insns: int) -> bytes:
    return b"".join(struct.pack("<I", w) for w in insns)
