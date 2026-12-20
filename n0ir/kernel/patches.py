# n0ir - checkm8/PongoOS boot framework for the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Kernel patch finders for the iOS 8.4 T7000 kernelcache.

Each patch locates its site by cross-referencing a stable C-string (see
arm64.py), never a fixed offset, so it survives rebuilds and fails loudly on
the wrong kernel. A finder returns a ``PatchResult``:

  * ``applied``  — the edit is derived from the instructions at the site and
                   asserts the original bytes before writing;
  * ``located``  — the anchor is found but the exact edit still needs
                   disassembly/on-device work (reported, not written);
  * ``not_found``— the anchor string is absent (wrong kernel).

Locating a site is verified here against the real kernel. Whether an applied
edit achieves its *semantic* goal (e.g. a modified ramdisk boots) is confirmed
only on hardware — see AI_POLICY.md and docs/stage2-plan.md.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field

from . import arm64
from .macho import KernelCache


@dataclass
class Edit:
    va: int
    old: int          # expected original word (asserted before writing)
    new: int          # replacement word
    note: str = ""


@dataclass
class PatchResult:
    name: str
    status: str                       # applied | located | not_found
    description: str
    anchor_va: int | None = None
    edits: list[Edit] = field(default_factory=list)
    note: str = ""
    stage: int = 2                    # 2 = boot/mount relaxations; 3 = iOS 6 ABI


# ---------------------------------------------------------------- helpers
NOP = 0xD503201F


def _is_cbnz_w(word: int, rt: int | None = None) -> bool:
    """CBNZ Wt (32-bit): opcode 0x35000000 (sf=0, op=1). Optionally fix Rt."""
    if (word & 0xFF000000) != 0x35000000:
        return False
    return rt is None or (word & 0x1F) == rt


def _is_cbz_w(word: int, rt: int | None = None) -> bool:
    """CBZ Wt (32-bit): opcode 0x34000000 (sf=0, op=0). Optionally fix Rt."""
    if (word & 0xFF000000) != 0x34000000:
        return False
    return rt is None or (word & 0x1F) == rt


def _cb_to_branch(word: int) -> int:
    """Turn a CBZ/CBNZ Wt,#off into an unconditional B with the same offset."""
    imm19 = (word >> 5) & 0x7FFFF
    return 0x14000000 | (imm19 & 0x3FFFFFF)


RET = 0xD65F03C0


def _is_cbz_x(word: int) -> bool:
    """CBZ Xt (64-bit): opcode 0xB4000000."""
    return (word & 0xFF000000) == 0xB4000000


def _cbz_target(va: int, word: int) -> int:
    return va + (((word >> 5) & 0x7FFFF) << 2)


def _func_bounds(kc: KernelCache, pc: int, span: int = 0x3000) -> tuple[int, int]:
    """Bounds of the function containing `pc`, delimited by RET instructions."""
    start = pc
    for i in range(pc, pc - span, -4):
        if kc.u32(i) == RET:
            start = i + 4
            break
    end = pc
    for i in range(pc, pc + span, 4):
        if kc.u32(i) == RET:
            end = i + 4
            break
    return start, end


# ---------------------------------------------------------------- patches
def amfi_get_out_of_my_way(kc: KernelCache) -> PatchResult:
    """Force AMFI's 'amfi_get_out_of_my_way' gate so the relaxed path is always taken.

    At the boot-arg parse site the kernel does:
        adr  x0, "amfi_get_out_of_my_way"
        bl   PE_parse_boot_argn
        cbz  w0, skip          ; boot-arg not present
        ldur w8, [parsed]
        cbnz w8, out_of_my_way ; <-- taken only if the value is non-zero
    Making that CBNZ unconditional takes the relaxed path whenever the arg is
    present (n0ir passes amfi_get_out_of_my_way=1 in the ramdisk boot-args).
    """
    name = "amfi_get_out_of_my_way"
    desc = "force AMFI relaxed path (entitlement/codesign relaxations)"
    sva = arm64.find_cstring(kc, b"amfi_get_out_of_my_way")
    if sva is None:
        return PatchResult(name, "not_found", desc)
    refs = arm64.xrefs_to_va(kc, sva, limit=1)
    if not refs:
        return PatchResult(name, "not_found", desc, anchor_va=sva,
                           note="string present but unreferenced")
    ref = refs[0]
    # The gate CBNZ Wt sits a few instructions past the string load; find it.
    for delta in range(0x10, 0x28, 4):
        va = ref + delta
        word = kc.u32(va)
        if _is_cbnz_w(word):
            return PatchResult(name, "applied", desc, anchor_va=ref,
                               edits=[Edit(va, word, _cb_to_branch(word),
                                           "CBNZ -> unconditional B (always relax)")])
    return PatchResult(name, "located", desc, anchor_va=ref,
                       note="gate CBNZ not found in the expected window; needs review")


def cs_enforcement_disable(kc: KernelCache) -> PatchResult:
    """Force the 'cs_enforcement_disable' flag whenever the boot-arg is present.

    The site mirrors the AMFI one:
        adr  x0, "cs_enforcement_disable"
        bl   PE_parse_boot_argn
        cbz  w0, skip          ; boot-arg not present
        ldur w8, [parsed]
        cbz  w8, skip          ; <-- parsed value is 0: don't set the flag
        ... strb #1, [x20, #1] ; the cs-enforcement-disable flag AMFI consults
    NOP-ing that CBZ Wt leaves the flag set whenever the arg is present (n0ir
    passes cs_enforcement_disable=1 in the ramdisk boot-args). The earlier
    CBZ w0 'arg present' guard is left intact — without the arg the parsed local
    is uninitialised, so forcing past it would read garbage.
    """
    name = "cs_enforcement_disable"
    desc = "force code-signing enforcement relaxation (flag always set)"
    sva = arm64.find_cstring(kc, b"cs_enforcement_disable")
    if sva is None:
        return PatchResult(name, "not_found", desc)
    refs = arm64.xrefs_to_va(kc, sva, limit=1)
    if not refs:
        return PatchResult(name, "not_found", desc, anchor_va=sva,
                           note="string present but unreferenced")
    ref = refs[0]
    # Skip the 'arg present' guard (CBZ w0) and target the value guard (CBZ w8).
    for delta in range(0x14, 0x2C, 4):
        va = ref + delta
        word = kc.u32(va)
        if _is_cbz_w(word, rt=8):
            return PatchResult(name, "applied", desc, anchor_va=ref,
                               edits=[Edit(va, word, NOP,
                                           "CBZ w8 -> NOP (keep flag set)")])
    return PatchResult(name, "located", desc, anchor_va=ref,
                       note="value-guard CBZ w8 not found in the expected window; needs review")


def root_mount_rw(kc: KernelCache) -> PatchResult:
    """Allow remounting the root filesystem read-write in mount_common().

    mount_common() runs an authorisation gauntlet on an MNT_UPDATE mount before
    it reaches the block that applies the new flags (and clears MNT_RDONLY). The
    block is reached by a CBZ right after the MNT_UPDATE test:

        and  w24, w28, #0x10000      ; w24 = flags & MNT_UPDATE
        cbz  w24, not_update
        ldr  x8, [sp, #0x50]
        cbz  x8, apply_update        ; <-- shortcut into the apply block
        ... (global check, vnode auth, sandbox) ...
      apply_update:
        ...
        and  w9, w9, #0xfffffffe     ; clear MNT_RDONLY
        strb ...

    Forcing that CBZ unconditional sends every MNT_UPDATE mount straight to the
    apply block, so `mount -u -w /` succeeds. The apply block is identified by
    its MNT_RDONLY-clearing AND, so the finder cannot latch onto the wrong CBZ.
    """
    name = "root_mount_rw"
    desc = "allow remounting / read-write (mount_common MNT_UPDATE gate)"
    AND_UPDATE = 0x12100000   # `and Wd, Wn, #0x10000`  (register bits masked)
    AND_RDONLY = 0x121F7800   # `and Wd, Wn, #0xfffffffe`
    sva = arm64.find_cstring_prefix(kc, b'"mount_common(): mount of')
    if sva is None:
        return PatchResult(name, "not_found", desc)
    refs = arm64.xrefs_to_va(kc, sva, limit=1)
    if not refs:
        return PatchResult(name, "not_found", desc, anchor_va=sva,
                           note="panic string present but unreferenced")
    start, end = _func_bounds(kc, refs[0])
    va = start
    while va < end:
        if (kc.u32(va) & 0xFFFFFC00) == AND_UPDATE:
            for d in (4, 8, 12):
                word = kc.u32(va + d)
                if _is_cbz_x(word):
                    tgt = _cbz_target(va + d, word)
                    if any((kc.u32(tgt + k) & 0xFFFFFC00) == AND_RDONLY
                           for k in range(0, 0x40, 4)):
                        return PatchResult(name, "applied", desc, anchor_va=va + d,
                                           edits=[Edit(va + d, word, _cb_to_branch(word),
                                                       "CBZ -> B into the apply-update block")])
        va += 4
    return PatchResult(name, "located", desc, anchor_va=start,
                       note="mount_common found but the MNT_UPDATE->apply shortcut "
                            "did not match; needs review")


def commpage_base_32bit(kc: KernelCache) -> PatchResult:
    """Stage 3: map the 32-bit ARM commpage where iOS 6 reads it (0xFFFF1000).

    iOS 8.4 maps the 32-bit commpage at user base 0xFFFF4000, but iOS 6 armv7
    dyld/libSystem read it at 0xFFFF1000 (both measured — docs/stage3-abi.md).
    The commpage init (the function that panics `"commpage cpus==0"`) builds the
    32-bit base into x1 twice and hands it to the commpage mappers:

        movz x1, #0xffff, lsl #16   ; 0xD2BFFFE1  (shown as mov x1, #0xffff0000)
        movk x1, #0x4000            ; 0xF2880001  -> x1 = 0xFFFF4000

    Rewriting each `movk x1, #0x4000` to `movk x1, #0x1000` relocates the 32-bit
    commpage to 0xFFFF1000, where iOS 6 reads it. Our only 32-bit userland *is*
    iOS 6 (the 8.4 ramdisk and its processes are arm64), so nothing else depends
    on 0xFFFF4000.

    The field offsets are the shared ABI, so a base rebase is enough: iOS 6
    reads CPU_CAPABILITIES at base+0x20 and the 8.4 kernel writes VERSION at
    base+0x1e (both the standard cpu_capabilities.h layout) — only the base
    differs. See docs/stage3-abi.md.

    stage=3 — not applied to the stage-2 ramdisk boot (apply(max_stage=2)). The
    byte edit is asserted here; whether moving the base alone is *semantically*
    sufficient (and iOS 6 userland then runs) is confirmed only on hardware,
    once iOS 6 can be exec'd.
    """
    name = "commpage_base_32bit"
    desc = "map the 32-bit commpage at 0xFFFF1000 (iOS 6 armv7 ABI)"
    MOVZ_X1_FFFF0000 = 0xD2BFFFE1   # movz x1, #0xffff, lsl #16
    MOVK_X1_4000 = 0xF2880001       # movk x1, #0x4000  (x1 = 0xFFFF4000)
    MOVK_X1_1000 = 0xF2820001       # movk x1, #0x1000  (x1 = 0xFFFF1000)
    sva = arm64.find_cstring_prefix(kc, b'"commpage cpus==0')
    if sva is None:
        return PatchResult(name, "not_found", desc, stage=3)
    refs = arm64.xrefs_to_va(kc, sva, limit=4)
    if not refs:
        return PatchResult(name, "not_found", desc, anchor_va=sva, stage=3,
                           note="panic string present but unreferenced")
    start, end = _func_bounds(kc, refs[0])
    edits: list[Edit] = []
    va = start
    while va < end:
        if kc.u32(va) == MOVZ_X1_FFFF0000 and kc.u32(va + 4) == MOVK_X1_4000:
            edits.append(Edit(va + 4, MOVK_X1_4000, MOVK_X1_1000,
                              "movk x1,#0x4000 -> #0x1000 (32-bit commpage base)"))
            va += 8
            continue
        va += 4
    if edits:
        return PatchResult(name, "applied", desc, anchor_va=start, edits=edits, stage=3,
                           note=f"{len(edits)} commpage-base site(s) rebased to 0xFFFF1000; "
                                "field-offset match and iOS 6 exec still to verify on hardware")
    return PatchResult(name, "located", desc, anchor_va=start, stage=3,
                       note="commpage init found but the 0xFFFF4000 base pattern "
                            "did not match; needs review")


def bsdthread_register_legacy(kc: KernelCache) -> PatchResult:
    """Stage 3: accept iOS 6's legacy 6-arg bsdthread_register (syscall 366).

    XNU 2784's bsdthread_register takes 7 args; the 7th, tsd_offset, tells the
    kernel where to place the thread's TSD. iOS 6 libSystem issues the pre-kext
    6-arg form (it sets up TSD itself via a mach trap: `mov r12,#0x80000000;
    svc #0x80`), so uap->tsd_offset (uap+0x30) is never written — it is stack
    garbage, and the kernel would lay TSD at a bogus offset. The BSD shim
    marshals the 7 uap fields into x1..w7 before calling through
    pthread_functions->bsdthread_register:

        ldr w5, [x1, #0x20]   ; 0xB9402025  targetconc / pthread_init_data
        ldr w6, [x1, #0x28]   ; 0xB9402826  dispatchqueue_offset
        ldr w7, [x1, #0x30]   ; 0xB9403027  tsd_offset  <-- the 7th arg
        ...
        blr  x10              ; pthread_functions->bsdthread_register(...)

    Rewriting `ldr w7,[x1,#0x30]` to `mov w7,#0` (0x52800007) forces
    tsd_offset = 0 — Skeuse's A9/iOS 10.2.1 fix (patch_kernelcache_p28.py #2),
    redone here for the A8 iOS 8.4 kernel. The three consecutive w5/w6/w7 uap
    loads are a unique signature in this kernel (a bare `ldr w7,[x1,#0x30]`
    occurs elsewhere), so the finder cannot latch onto the wrong site. This
    stage-3 kernel hosts only iOS 6, so forcing tsd_offset=0 for every caller is
    correct — iOS 6 is its only pthread client.
    """
    name = "bsdthread_register_legacy"
    desc = "accept iOS 6's legacy 6-arg bsdthread_register (tsd_offset=0)"
    LDR_W7_X1_30 = 0xB9403027
    MOV_W7_0 = 0x52800007
    triple = struct.pack("<III", 0xB9402025, 0xB9402826, LDR_W7_X1_30)
    for seg in arm64.exec_segments(kc):
        blob = bytes(kc.data[seg.fileoff:seg.fileoff + seg.filesize])
        idx = blob.find(triple)
        if idx != -1 and idx % 4 == 0:
            w7_va = seg.vmaddr + idx + 8   # the `ldr w7,[x1,#0x30]`
            return PatchResult(name, "applied", desc, anchor_va=seg.vmaddr + idx,
                               stage=3,
                               edits=[Edit(w7_va, LDR_W7_X1_30, MOV_W7_0,
                                           "ldr w7,[x1,#0x30] -> mov w7,#0 (tsd_offset=0)")])
    return PatchResult(name, "not_found", desc, stage=3)


# Order matters only for display. Stage 3 entries are gated out of the default
# apply() by KernelPatcher.apply(max_stage=...); scan() always reports them.
ALL_PATCHES = (amfi_get_out_of_my_way, cs_enforcement_disable, root_mount_rw,
               commpage_base_32bit, bsdthread_register_legacy)


def scan(kc: KernelCache) -> list[PatchResult]:
    return [p(kc) for p in ALL_PATCHES]
