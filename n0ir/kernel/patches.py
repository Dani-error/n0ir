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


def _find_word(kc: KernelCache, word: int) -> list[int]:
    """Every 4-aligned VA in an executable segment whose word equals `word`."""
    out: list[int] = []
    needle = struct.pack("<I", word)
    for seg in arm64.exec_segments(kc):
        blob = bytes(kc.data[seg.fileoff:seg.fileoff + seg.filesize])
        off = 0
        while True:
            i = blob.find(needle, off)
            if i < 0:
                break
            off = i + 4
            if i % 4 == 0:
                out.append(seg.vmaddr + i)
    return out


def _find_pair(kc: KernelCache, w0: int, w1: int) -> list[int]:
    """VAs where `w0` is immediately followed by `w1` (one unique signature)."""
    return [va for va in _find_word(kc, w0) if kc.u32(va + 4) == w1]


def _find_sig(kc: KernelCache, words: list[int]) -> list[int]:
    """VAs (of words[0]) where the consecutive word sequence `words` occurs."""
    needle = struct.pack("<%dI" % len(words), *words)
    out: list[int] = []
    for seg in arm64.exec_segments(kc):
        blob = bytes(kc.data[seg.fileoff:seg.fileoff + seg.filesize])
        off = 0
        while True:
            i = blob.find(needle, off)
            if i < 0:
                break
            off = i + 4
            if i % 4 == 0:
                out.append(seg.vmaddr + i)
    return out


def _b(src_va: int, dst_va: int) -> int:
    """Encode an unconditional `B` from `src_va` to `dst_va` (±128 MB)."""
    return 0x14000000 | (((dst_va - src_va) >> 2) & 0x03FFFFFF)


def _bl(src_va: int, dst_va: int) -> int:
    """Encode a `BL` from `src_va` to `dst_va` (±128 MB)."""
    return 0x94000000 | (((dst_va - src_va) >> 2) & 0x03FFFFFF)


def _bl_target(word: int, va: int) -> int:
    """Decode the target of a `B`/`BL` word located at `va`."""
    imm = word & 0x03FFFFFF
    if imm & 0x02000000:
        imm -= 0x04000000
    return va + imm * 4


_CAVE_RESERVE = 0x600   # scratch reserved at the __TEXT_EXEC tail (<< the padding)


def _cave_region(kc: KernelCache) -> tuple[int, int]:
    """The reserved executable scratch at the tail of __TEXT_EXEC: (start, nbytes).

    iOS 10 kernelcaches pad __TEXT_EXEC with zeros up to the page boundary; that
    tail is RX-mapped and unused, so hook-and-cave patches carve trampoline code
    from it (the same region Skeuse uses on the SE). The start is derived from the
    *segment geometry* (end − _CAVE_RESERVE, 16-aligned), never from the current
    byte contents, so it is stable whether or not caves are already written — and
    each cave word is still asserted zero on first write (see ``_cave_fill``), so
    a reserve that would overlap real code fails loudly instead of corrupting it.
    """
    seg = next(s for s in kc.segments if s.name == "__TEXT_EXEC")
    end = seg.vmaddr + seg.filesize
    start = (end - _CAVE_RESERVE) & ~0xF
    return start, end - start


# Fixed byte slots within the __TEXT_EXEC tail cave, so independent cave patches
# never collide (there is ~0x3a00 of scratch; the largest, mmap, needs < 0x200).
_CAVE_SLOTS = {
    "commpage_mirror": 0x000,
    "mprotect_compat": 0x040,
    "ustk_align":      0x0A0,
    "mmap_fourk":      0x0E0,
}


def _cave_base(kc: KernelCache, name: str) -> int:
    start, _ = _cave_region(kc)
    return start + _CAVE_SLOTS[name]


def _cave_fill(base_va: int, words: list[int], note: str) -> list[Edit]:
    """Edits that write `words` into a cave, asserting each slot is currently 0."""
    return [Edit(base_va + 4 * i, 0x00000000, wrd, f"{note}[{i}]")
            for i, wrd in enumerate(words)]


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


def shared_region_base_arm(kc: KernelCache) -> PatchResult:
    """Stage 3: map the shared cache where iOS 6 armv7 dyld expects it.

    _vm_shared_region_slide / the shared-region constructor builds the 32-bit
    SHARED_REGION_BASE and SIZE as a consecutive movz pair:

        mov w27, #0x1a000000   ; 0x52A3401B  SHARED_REGION_BASE_ARM (iOS 10)
        mov w26, #0x26000000   ; 0x52A4C01A  SHARED_REGION_SIZE_ARM

    iOS 6's armv7 dyld maps dyld_shared_cache_armv7 at 0x30000000 (size
    0x10000000) — the classic armv7 layout — so the cache must live there or the
    cache's own slid pointers fault. Rewriting the pair to #0x30000000 /
    #0x10000000 is Skeuse's A9 se.py #3; our 14D27 kernel has the identical
    original constants (same xnu-3789.42.2 build), so the port is exact. The
    consecutive movz pair is a unique signature in this kernel.
    """
    name = "shared_region_base_arm"
    desc = "set SHARED_REGION_BASE/SIZE_ARM to 0x30000000/0x10000000 (iOS 6 armv7)"
    MOV_W27_1A, MOV_W26_26 = 0x52A3401B, 0x52A4C01A
    MOV_W27_30, MOV_W26_10 = 0x52A6001B, 0x52A2001A
    hits = _find_pair(kc, MOV_W27_1A, MOV_W26_26)
    if not hits:
        return PatchResult(name, "not_found", desc, stage=3)
    if len(hits) > 1:
        return PatchResult(name, "located", desc, anchor_va=hits[0], stage=3,
                           note=f"{len(hits)} candidate pairs; ambiguous, needs review")
    va = hits[0]
    return PatchResult(name, "applied", desc, anchor_va=va, stage=3,
                       edits=[Edit(va, MOV_W27_1A, MOV_W27_30,
                                   "mov w27,#0x1a000000 -> #0x30000000 (SHARED_REGION_BASE_ARM)"),
                              Edit(va + 4, MOV_W26_26, MOV_W26_10,
                                   "mov w26,#0x26000000 -> #0x10000000 (SHARED_REGION_SIZE_ARM)")],
                       note="originals byte-identical to Skeuse A9 se.py #3; iOS 6 "
                            "shared-cache map verified on hardware once iOS 6 can exec")


def posix_spawn_compat(kc: KernelCache) -> PatchResult:
    """Stage 3: accept iOS 6's 32-bit posix_spawn descriptor in posix_spawn().

    iOS 6's 32-bit _posix_spawn_args_desc and _posix_spawnattr_t are smaller than
    XNU 3789's 64-bit forms and omit the jetsam / MAC-policy / coalition / persona
    tails. The handler copies those tails in from the (short) user descriptor and
    would read past it; Skeuse's A9 se.py #6 zeroes the six tail fields, shrinks
    the descriptor/attr sizes, and fixes the bzero base+size so the 32-bit
    descriptor is accepted. Anchored on the six consecutive `str x8,[sp,#...]`
    tail-zeroing stores (a unique signature); every original word is asserted,
    and all are byte-identical to the SE kernel (same xnu-3789.42.2 build).
    """
    name = "posix_spawn_compat"
    desc = "accept iOS 6's 32-bit posix_spawn descriptor (zero 64-bit attr tails)"
    STRS = (0xF900A7E8, 0xF900ABE8, 0xF900AFE8, 0xF900B3E8, 0xF900B7E8, 0xF900BBE8)
    anchor = None
    for va in _find_word(kc, STRS[0]):
        if all(kc.u32(va + 8 * i) == STRS[i] for i in range(len(STRS))):
            anchor = va
            break
    if anchor is None:
        return PatchResult(name, "not_found", desc, stage=3)
    # (delta from anchor, old, new, note); anchor == se.py 0xfffffff00738a508.
    rel = [(-0x40, 0x321C07E2, 0x321D07E2, "args_desc field count (32-bit desc size)"),
           (0x00, 0xF900A7E8, 0xF900A7FF, "str x8->xzr (zero mac_policy sz)"),
           (0x08, 0xF900ABE8, 0xF900ABFF, "str x8->xzr (zero mac_policy ptr)"),
           (0x10, 0xF900AFE8, 0xF900AFFF, "str x8->xzr (zero coalition sz)"),
           (0x18, 0xF900B3E8, 0xF900B3FF, "str x8->xzr (zero coalition ptr)"),
           (0x20, 0xF900B7E8, 0xF900B7FF, "str x8->xzr (zero persona sz)"),
           (0x28, 0xF900BBE8, 0xF900BBFF, "str x8->xzr (zero persona ptr)"),
           (0x44, 0x321B07E2, 0x52800782, "spawnattr size -> 0x3c (32-bit _posix_spawnattr_t)"),
           (0xD0, 0x91018260, 0x9100F260, "bzero base offset -> 0x3c"),
           (0xD4, 0x321B03E1, 0x52800881, "bzero size -> 0x44")]
    edits: list[Edit] = []
    for d, old, new, note in rel:
        va = anchor + d
        cur = kc.u32(va)
        if cur != old:
            return PatchResult(name, "located", desc, anchor_va=anchor, stage=3,
                               note=f"{va:#x} was {cur:#010x}, expected {old:#010x}; needs review")
        edits.append(Edit(va, old, new, note))
    return PatchResult(name, "applied", desc, anchor_va=anchor, stage=3, edits=edits,
                       note="10 edits (Skeuse A9 se.py #6); originals byte-identical on 14D27")


def csops_bypass(kc: KernelCache) -> PatchResult:
    """Stage 3: let csops() succeed for unsigned iOS 6 binaries.

    csops() fails an unsigned process two ways: a MAC-hook check (branch taken
    when w22 != 0) and a CS_VALID check (branch taken when w8 == 0). Skeuse's A9
    se.py NOPs both so iOS 6's unsigned binaries pass csops (dyld calls it early).
    The MAC-check `cbnz w22,#...` (0x35003876) is unique in this kernel, so it
    anchors the function; the CS_VALID `cbz w8,#0x108` sits at the same +0x394
    offset as on the SE kernel and its original word is asserted.
    """
    name = "csops_bypass"
    desc = "bypass csops() MAC + CS_VALID checks (unsigned iOS 6 binaries)"
    CBNZ_W22, CBZ_W8 = 0x35003876, 0x34000848
    hits = _find_word(kc, CBNZ_W22)
    if not hits:
        return PatchResult(name, "not_found", desc, stage=3)
    if len(hits) > 1:
        return PatchResult(name, "located", desc, anchor_va=hits[0], stage=3,
                           note=f"{len(hits)} cbnz w22 candidates; ambiguous")
    mac = hits[0]
    csvalid = mac + 0x394   # se.py: 0x...aa18 - 0x...a684
    if kc.u32(csvalid) != CBZ_W8:
        return PatchResult(name, "located", desc, anchor_va=mac, stage=3,
                           note=f"csvalid site {csvalid:#x} was {kc.u32(csvalid):#010x}, "
                                f"expected {CBZ_W8:#010x}; needs review")
    return PatchResult(name, "applied", desc, anchor_va=mac, stage=3,
                       edits=[Edit(mac, CBNZ_W22, NOP, "cbnz w22 -> NOP (skip MAC csops failure)"),
                              Edit(csvalid, CBZ_W8, NOP, "cbz w8 -> NOP (skip CS_VALID failure)")],
                       note="Skeuse A9 se.py csops bypass; anchored on the unique MAC-check cbnz w22")


def commpage_mirror(kc: KernelCache) -> PatchResult:
    """Stage 3: put the 32-bit ARM commpage content at 0xFFFF1000 (iOS 6 armv7).

    Skeuse's A9 se.py #1, applied identically on A8/n102 — the commpage-populate
    code is byte-for-byte structurally the same on both kernels (verified by
    disassembling our 14D27 iPod7,1 kernel against Skeuse's n69 A9 reference:
    identical `ldr/sub/ldr/add` pointer derivation, the same two `mov w1` map
    calls, the same store-to-two-globals and `strh [x8,#0x1e]` write). The init
    calls the mapper twice with the user base in w1, then derives the kernel
    write pointer:

        mov w1, #-0xc000        ; 0x1297FFE1  user base 0xFFFF4000  (map call 1)
        ...
        mov w1, #-0xc000        ; 0x1297FFE1  user base 0xFFFF4000  (map call 2)
        ...
        add x8, x8, x9          ; 0x8B090108  commPagePtr (kernel write pointer)   <- hook

    iOS 8.4/10 map the 32-bit commpage at user base 0xFFFF4000; iOS 6 armv7 reads
    it at 0xFFFF1000. Two edits together land it there:

      * both `mov w1` -> #-0xf000 (0x129FFFE1 = MOVN w1,#0xFFFF = user base
        0xFFFF0000). 0xFFFF0000 is 16K-aligned; the mapper asserts alignment
        (`and x9,x9,addr; cbnz x9,<panic>` with x9 = page mask 0x3FFF), so a
        4K-granular base like 0xFFFF1000 is rejected — we must map the page at
        0xFFFF0000 and offset the *content* instead.
      * the `add x8,x8,x9` is hooked through a cave that also adds +0x1000 to
        commPagePtr, so the kernel writes the commpage fields 0x1000 into the
        0xFFFF0000 page; they appear at user 0xFFFF1000, where iOS 6 reads.

    (An earlier build ran map-only — base moved, no content offset — on a theory
    that the +0x1000 hook corrupted kernel memory on A8; that was a misattributed
    early panic from a pre-cache-fix build. The A9 reference applies the identical
    hook, so it is restored here; map-only leaves the content at 0xFFFF0000 and
    launchd SIGSEGVs reading an empty commpage at 0xFFFF1000.)
    """
    name = "commpage_mirror"
    desc = "map 32-bit commpage content at 0xFFFF1000 (iOS 6 armv7)"
    MAP_OLD, MAP_NEW = 0x1297FFE1, 0x129FFFE1     # user base 0xFFFF4000 -> 0xFFFF0000
    HOOK_OLD = 0x8B090108                         # add x8, x8, x9 (commPagePtr)
    ADD_X8_4K = 0x91400508                        # add x8, x8, #0x1000  (#1, lsl #12)
    anchors = [va for va in _find_word(kc, MAP_OLD)
               if kc.u32(va + 0x14) == MAP_OLD and kc.u32(va + 0x28) == HOOK_OLD]
    if not anchors:
        return PatchResult(name, "not_found", desc, stage=3)
    if len(anchors) > 1:
        return PatchResult(name, "located", desc, anchor_va=anchors[0], stage=3,
                           note=f"{len(anchors)} commpage candidates; ambiguous")
    map1 = anchors[0]
    map2 = map1 + 0x14
    hook = map1 + 0x28
    base = _cave_base(kc, name)
    region_start, region_len = _cave_region(kc)
    if base + 0x10 > region_start + region_len:
        return PatchResult(name, "located", desc, anchor_va=map1, stage=3,
                           note="cave scratch too small for commpage trampoline")
    cave = [
        HOOK_OLD,                   # +0x00 add x8,x8,x9     (displaced original)
        ADD_X8_4K,                  # +0x04 add x8,x8,#0x1000 (content -> 0xFFFF1000)
        _b(base + 8, hook + 4),     # +0x08 b hook+4
    ]
    edits = [
        Edit(map1, MAP_OLD, MAP_NEW, "map call 1: user base 0xFFFF4000 -> 0xFFFF0000"),
        Edit(map2, MAP_OLD, MAP_NEW, "map call 2: user base 0xFFFF4000 -> 0xFFFF0000"),
        Edit(hook, HOOK_OLD, _b(hook, base), "add x8,x8,x9 -> B cave (+0x1000 on commPagePtr)"),
    ]
    edits += _cave_fill(base, cave, "commpage cave")
    return PatchResult(name, "applied", desc, anchor_va=map1, stage=3, edits=edits,
                       note=f"user base 0xFFFF0000 + commPagePtr +0x1000 -> content at 0xFFFF1000 "
                            f"(Skeuse-exact); cave @ {base:#x}")


def mprotect_compat(kc: KernelCache) -> PatchResult:
    """Stage 3: let iOS 6's sub-16 KB mprotect calls succeed (Skeuse se.py #5).

    user_mprotect rejects (EINVAL) any address that is not page-aligned; on a
    16 KB kernel that kills iOS 6's 4 KB-granular mprotect calls. The function
    computes `x8 = addr & (page_size-1)` and gates on it:

        ... and x8, x8, x19          ; x8 = addr & 0x3fff
        cbz  x8, normal              ; aligned -> normal body          <- hook
        mov  w0, #0x16               ; EINVAL                          (hook+0x4)
        b    epilogue
      normal: ldr x21,[x1,#8] ...                                      (hook+0xc)
      epilogue: ldp x29,x30 ...                                        (hook+0x90)

    The hook sends the gate through a cave that keeps the original behaviour but
    adds a bypass: if the region is NOT requesting PROT_WRITE|EXEC and is only
    sub-16 KB-misaligned, return success (a no-op) instead of EINVAL. Return
    targets are taken from *our* layout (normal = hook+0xc, not the SE kernel's
    +0x10). Anchored on the unique alignment-mask compute; the EINVAL / normal /
    epilogue words are all asserted.
    """
    name = "mprotect_compat"
    desc = "sub-16KB mprotect no-op for iOS 6 (non-W|X) instead of EINVAL"
    sig = [0x320003E9, 0x1AC82128, 0x51000508, 0x93407D08, 0x8A130108, 0xB4000068]
    needle = struct.pack("<%dI" % len(sig), *sig)
    anchors: list[int] = []
    for seg in arm64.exec_segments(kc):
        blob = bytes(kc.data[seg.fileoff:seg.fileoff + seg.filesize])
        off = 0
        while True:
            i = blob.find(needle, off)
            if i < 0:
                break
            off = i + 4
            if i % 4 == 0:
                anchors.append(seg.vmaddr + i)
    if not anchors:
        return PatchResult(name, "not_found", desc, stage=3)
    if len(anchors) > 1:
        return PatchResult(name, "located", desc, anchor_va=anchors[0], stage=3,
                           note=f"{len(anchors)} candidates; ambiguous")
    hook = anchors[0] + 0x14               # the `cbz x8` gate
    einval, normal, epilogue = hook + 0x4, hook + 0xC, hook + 0x90
    HOOK_OLD = 0xB4000068
    for va, want, lbl in ((einval, 0x528002C0, "EINVAL mov w0,#0x16"),
                          (normal, 0xF9400435, "normal ldr x21,[x1,#8]"),
                          (epilogue, 0xA9427BFD, "epilogue ldp x29,x30")):
        if kc.u32(va) != want:
            return PatchResult(name, "located", desc, anchor_va=hook, stage=3,
                               note=f"{lbl} @ {va:#x} was {kc.u32(va):#010x}; needs review")
    base = _cave_base(kc, name)
    region_start, region_len = _cave_region(kc)
    if base + 0x30 > region_start + region_len:
        return PatchResult(name, "located", desc, anchor_va=hook, stage=3,
                           note="cave scratch too small for mprotect trampoline")
    cave = [
        0xF9400435,                 # +0x00 ldr x21,[x1,#8]      (len)
        0xB9401029,                 # +0x04 ldr w9,[x1,#0x10]    (prot)
        0x721F053F,                 # +0x08 tst w9,#0x6          (W|X?)
        0x540000C1,                 # +0x0c b.ne +0x18 -> do_align
        0xAA15026A,                 # +0x10 orr x10,x19,x21
        0xF240355F,                 # +0x14 tst x10,#0x3fff      (16K-aligned?)
        0x54000060,                 # +0x18 b.eq +0xc -> do_align
        0x52800000,                 # +0x1c mov w0,#0            (sub-16K & !W|X: success)
        _b(base + 0x20, epilogue),  # +0x20 b epilogue
        0xB4000048,                 # +0x24 cbz x8,+0x8 -> normal   [do_align]
        _b(base + 0x28, einval),    # +0x28 b EINVAL
        _b(base + 0x2C, normal),    # +0x2c b normal
    ]
    edits = [Edit(hook, HOOK_OLD, _b(hook, base), "cbz x8 -> B mprotect cave")]
    edits += _cave_fill(base, cave, "mprotect cave")
    return PatchResult(name, "applied", desc, anchor_va=hook, stage=3, edits=edits,
                       note=f"cave @ {base:#x}; Skeuse se.py #5 adapted to our layout "
                            "(normal=hook+0xc); EINVAL/normal/epilogue asserted")


def ustk_align(kc: KernelCache) -> PatchResult:
    """Stage 3: 16 KB-align the user stack in exec_mach_imgact (Skeuse se.py #7).

    iOS 6's 32-bit crt lays the main thread's stack out 4 KB-aligned, but the
    16 KB kernel needs the user_stack pointer 16 KB-aligned or the first stack
    page maps short. exec_mach_imgact loads the stack pointer:

        ldr x21, [x8, #0x20]         ; 0xF9401115  (anchor: preceding load)
        ldr x22, [sp, #0x100]        ; 0xF94083F6  user_stack                <- hook

    The hook routes through a cave that rounds x22 down to a 16 KB boundary and
    writes it back before returning to hook+4. Anchored on the unique
    (ldr x21,[x8,#0x20]; ldr x22,[sp,#0x100]) pair.
    """
    name = "ustk_align"
    desc = "16KB-align the user stack for iOS 6 (exec_mach_imgact)"
    PREV, HOOK_OLD = 0xF9401115, 0xF94083F6
    hits = _find_pair(kc, PREV, HOOK_OLD)
    if not hits:
        return PatchResult(name, "not_found", desc, stage=3)
    if len(hits) > 1:
        return PatchResult(name, "located", desc, anchor_va=hits[0], stage=3,
                           note=f"{len(hits)} candidates; ambiguous")
    hook = hits[0] + 4
    base = _cave_base(kc, name)
    region_start, region_len = _cave_region(kc)
    if base + 0x10 > region_start + region_len:
        return PatchResult(name, "located", desc, anchor_va=hook, stage=3,
                           note="cave scratch too small for ustk trampoline")
    cave = [
        0xF94083F6,                 # ldr x22,[sp,#0x100]   (displaced)
        0x9272C6D6,                 # and x22,x22,#~0x3fff  (round down to 16K)
        0xF90083F6,                 # str x22,[sp,#0x100]
        _b(base + 0xC, hook + 4),   # b hook+4
    ]
    edits = [Edit(hook, HOOK_OLD, _b(hook, base), "ldr x22 -> B ustk cave")]
    edits += _cave_fill(base, cave, "ustk cave")
    return PatchResult(name, "applied", desc, anchor_va=hook, stage=3, edits=edits,
                       note=f"cave @ {base:#x}; Skeuse se.py #7")


def shared_region_map_bypass(kc: KernelCache) -> PatchResult:
    """Stage 3: skip the uid and CS-blob checks in shared_region_map_and_slide_np.

    iOS 6's dyld maps its shared cache without the per-uid ownership and
    code-signature-blob checks XNU 3789 enforces, so both are bypassed (Skeuse A9
    se.py #2):

        cbz  w8, +0x44        ; 0x34000228  uid check  -> unconditional B (skip)
        ...
        mov  x20, #0          ; 0xD2800014  -> B +0xc0 (skip the CS-blob check)

    The uid `cbz w8` becomes an unconditional branch at the same +0x44 offset
    (layout-independent). The CS-blob `mov x20,#0` is replaced by `B +0xc0`;
    that offset is the SE-proven value and this function is byte-identical on our
    14D27 build. Each site is a unique 3-word signature and its original word is
    asserted.
    """
    name = "shared_region_map_bypass"
    desc = "skip uid + CS-blob checks in shared_region_map_and_slide_np (iOS 6)"
    uid = _find_sig(kc, [0xB9420FE8, 0x34000228, 0xB944B388])
    cs = _find_sig(kc, [0xB40008C8, 0xD2800014, 0x910323E8])
    if not uid or not cs:
        return PatchResult(name, "not_found", desc, stage=3)
    if len(uid) > 1 or len(cs) > 1:
        return PatchResult(name, "located", desc, stage=3, note="ambiguous signature")
    uid_va, cs_va = uid[0] + 4, cs[0] + 4
    return PatchResult(name, "applied", desc, anchor_va=uid_va, stage=3,
                       edits=[Edit(uid_va, 0x34000228, _cb_to_branch(0x34000228),
                                   "cbz w8 -> B (skip uid check)"),
                              Edit(cs_va, 0xD2800014, 0x14000030,
                                   "mov x20,#0 -> B +0xc0 (skip CS-blob check)")],
                       note="Skeuse se.py #2; sr_cs offset is the SE-proven +0xc0 (same build)")


def cs_kill_bypass(kc: KernelCache) -> PatchResult:
    """Stage 3: don't SIGKILL unsigned iOS 6 processes in vm_fault_enter.

    vm_fault_enter, on a CS_KILLED page, raises SIGKILL and refuses the fault.
    Skeuse A9 se.py #4 NOPs the signal and forces the allow branch:

        tbnz w8, #9, +0x20    ; 0x37480108  CS_KILLED -> SIGKILL   -> NOP
        ...
        cbz  w22, +0xf4       ; 0x340007B6  -> unconditional B (allow)

    The `cbz w22` becomes an unconditional branch at the same +0xf4 offset. Both
    sites are unique 3-word signatures; originals asserted.
    """
    name = "cs_kill_bypass"
    desc = "don't SIGKILL unsigned iOS 6 processes (vm_fault_enter CS_KILLED)"
    sig = _find_sig(kc, [0xB902AB08, 0x37480108, 0x52800014])
    allow = _find_sig(kc, [0x52800015, 0x340007B6, 0xF90073F5])
    if not sig or not allow:
        return PatchResult(name, "not_found", desc, stage=3)
    if len(sig) > 1 or len(allow) > 1:
        return PatchResult(name, "located", desc, stage=3, note="ambiguous signature")
    tbnz, cbz = sig[0] + 4, allow[0] + 4
    return PatchResult(name, "applied", desc, anchor_va=tbnz, stage=3,
                       edits=[Edit(tbnz, 0x37480108, NOP, "tbnz w8,#9 -> NOP (skip SIGKILL)"),
                              Edit(cbz, 0x340007B6, _cb_to_branch(0x340007B6),
                                   "cbz w22 -> B (allow)")],
                       note="Skeuse se.py #4")


def load_machfile_resid(kc: KernelCache) -> PatchResult:
    """Stage 3: accept iOS 6's <16 KB Mach-O header residency in load_machfile.

    load_machfile rejects an executable whose mapped header region is smaller
    than a page; iOS 6 binaries are 4 KB-paged, so the `cbz w8` guard is made
    unconditional at the same +0x20 offset (Skeuse A9 se.py #8). Unique 3-word
    signature; original asserted.
    """
    name = "load_machfile_resid"
    desc = "accept <16KB Mach-O header residency in load_machfile (iOS 6)"
    s = _find_sig(kc, [0xF940DBE8, 0x34000108, 0xF940B7E1])
    if not s:
        return PatchResult(name, "not_found", desc, stage=3)
    if len(s) > 1:
        return PatchResult(name, "located", desc, stage=3, note="ambiguous signature")
    va = s[0] + 4
    return PatchResult(name, "applied", desc, anchor_va=va, stage=3,
                       edits=[Edit(va, 0x34000108, _cb_to_branch(0x34000108),
                                   "cbz w8 -> B (accept short header resid)")],
                       note="Skeuse se.py #8")


def machfile_cs_hdr(kc: KernelCache) -> PatchResult:
    """Stage 3: accept the CS check of <16 KB Mach-O header pages (parse_machfile).

    parse_machfile validates the header region (rounded up to 16 KB) against the
    code signature; for an iOS 6 binary whose whole file is smaller than that,
    the CS_VALID and CS_TAINTED gates are NOP'd (Skeuse A9 se.py #18):

        cbz  w0, +0x14        ; 0x340000A0  CS_VALID    -> NOP
        ldrb w8, [sp, #0x1b0]
        tbnz w8, #0, +0x0c    ; 0x37000068  CS_TAINTED  -> NOP

    The three-word run (both gates and the ldrb between them) is unique, which
    also disambiguates from the identical pair in a prelinked kext.
    """
    name = "machfile_cs_hdr"
    desc = "accept CS check of <16KB Mach-O header pages (iOS 6)"
    s = _find_sig(kc, [0x340000A0, 0x3946C3E8, 0x37000068])
    if not s:
        return PatchResult(name, "not_found", desc, stage=3)
    if len(s) > 1:
        return PatchResult(name, "located", desc, stage=3, note="ambiguous signature")
    valid, tainted = s[0], s[0] + 8
    return PatchResult(name, "applied", desc, anchor_va=valid, stage=3,
                       edits=[Edit(valid, 0x340000A0, NOP, "cbz w0 -> NOP (CS_VALID hdr page)"),
                              Edit(tainted, 0x37000068, NOP, "tbnz w8,#0 -> NOP (CS_TAINTED hdr page)")],
                       note="Skeuse se.py #18")


def pthread_t_offset(kc: KernelCache) -> PatchResult:
    """Stage 3: PTHREAD_T_OFFSET 0x3000 -> 0 in pthread.kext _bsdthread_create.

    iOS 10 places the pthread_t at (kernel-allocated stack top + 0x3000); iOS 6
    libc assumes pthread_t == stack top and faults tearing a thread down. Skeuse
    A9 se.py #19 zeros both +0x3000 displacements:

        add w8,  w0,  #0x3, lsl #12   ; 0x11400C08  -> add w8,  w0,  #0
        add x26, x24, #0x3, lsl #12   ; 0x91400F1A  -> add x26, x24, #0

    The two sites sit 0x164 apart; rather than Skeuse's per-device address table
    (n69u/n69), the pair is located device-agnostically as the `add ...#0x3000`
    whose +0x164 word is the second `add ...#0x3000`. Both originals asserted.
    """
    name = "pthread_t_offset"
    desc = "PTHREAD_T_OFFSET 0x3000 -> 0 in pthread.kext _bsdthread_create (iOS 6 libc)"
    cand = [va for va in _find_sig(kc, [0x11400C08]) if kc.u32(va + 0x164) == 0x91400F1A]
    if not cand:
        return PatchResult(name, "not_found", desc, stage=3)
    if len(cand) > 1:
        return PatchResult(name, "located", desc, stage=3, note="ambiguous signature")
    alloc, place = cand[0], cand[0] + 0x164
    return PatchResult(name, "applied", desc, anchor_va=alloc, stage=3,
                       edits=[Edit(alloc, 0x11400C08, 0x11000008,
                                   "add w8,w0,#0x3000 -> add w8,w0,#0 (PTHREAD_T_OFFSET alloc)"),
                              Edit(place, 0x91400F1A, 0x9100031A,
                                   "add x26,x24,#0x3000 -> add x26,x24,#0 (place)")],
                       note="Skeuse se.py #19; device-agnostic (alloc, alloc+0x164) pair")


def exec_fat_imgact(kc: KernelCache) -> PatchResult:
    """Stage 3: force the CPU_TYPE_ARM slice in exec_fat_imgact (run armv7 binaries).

    exec_fat_imgact grades a fat Mach-O against the hardware cpu_type (on T7000,
    CPU_TYPE_ARM64 = 0x0100000c), so iOS 6's 32-bit fat binaries are graded arm64
    and SIGKILLed. Skeuse p28 forces affinity=CPU_TYPE_ARM (0xc) and req_mask=0 so
    every fat binary runs its armv7 slice (single-arch arm64 binaries bypass this
    path):

        ldr w2, [x8, #0x90]   ; 0xB9409102  cpu_type   -> mov w2, #0xc
        mov w3, #-0x1000000   ; 0x32081FE3  subtype msk -> mov w3, #0

    The two-word sequence is unique; both originals asserted.
    """
    name = "exec_fat_imgact"
    desc = "force CPU_TYPE_ARM slice in exec_fat_imgact (run iOS 6 armv7 binaries)"
    s = _find_sig(kc, [0xB9409102, 0x32081FE3])
    if not s:
        return PatchResult(name, "not_found", desc, stage=3)
    if len(s) > 1:
        return PatchResult(name, "located", desc, stage=3, note="ambiguous signature")
    va = s[0]
    return PatchResult(name, "applied", desc, anchor_va=va, stage=3,
                       edits=[Edit(va, 0xB9409102, 0x52800182,
                                   "ldr w2,[x8,#0x90] -> mov w2,#0xc (CPU_TYPE_ARM)"),
                              Edit(va + 4, 0x32081FE3, 0x52800003,
                                   "mov w3,#-0x1000000 -> mov w3,#0 (exact subtype match)")],
                       note="Skeuse p28 (also retrora1n); CPU_TYPE_ARM=12, exact mask")


def gettimeofday_compat(kc: KernelCache) -> PatchResult:
    """Stage 3: ignore iOS 10's 3rd gettimeofday arg for iOS 6's 2-arg form.

    The 14D27 SYS_gettimeofday handler takes a 3rd argument -- a user pointer at
    [x19,#0x10] into which it copies out mach_absolute_time. iOS 6's 2-arg stub
    never supplies it, so the kernel would deref/copyout to garbage. Skeuse p28 #1
    nulls the pointer at both use sites (the handler then takes the `cbz` skip):

        ldr x8, [x19, #0x10]   ; 0xF9400A68  early-out guard -> mov x8, #0
        ...  (+0x218)
        ldr x1, [x19, #0x10]   ; 0xF9400A61  copyout dest    -> mov x1, #0

    The two sites are 0x218 apart; located device-agnostically as the early-out
    load whose +0x218 word is the copyout load (retrora1n uses the same words at
    its own VAs). Both originals asserted.
    """
    name = "gettimeofday_compat"
    desc = "ignore iOS 10's 3rd gettimeofday arg (mach_absolute_time out-ptr) for iOS 6"
    cand = [va for va in _find_sig(kc, [0xF9400A68]) if kc.u32(va + 0x218) == 0xF9400A61]
    if not cand:
        return PatchResult(name, "not_found", desc, stage=3)
    if len(cand) > 1:
        return PatchResult(name, "located", desc, stage=3, note="ambiguous signature")
    eo, cp = cand[0], cand[0] + 0x218
    return PatchResult(name, "applied", desc, anchor_va=eo, stage=3,
                       edits=[Edit(eo, 0xF9400A68, 0xD2800008,
                                   "ldr x8,[x19,#0x10] -> mov x8,#0 (mach_time early-out)"),
                              Edit(cp, 0xF9400A61, 0xD2800001,
                                   "ldr x1,[x19,#0x10] -> mov x1,#0 (mach_time copyout)")],
                       note="Skeuse p28 #1 (also retrora1n); device-agnostic (early-out, +0x218) pair")


# Skeuse se.py mmap_fourk_cave: 136 words, verbatim. Internal branches are
# relative and survive relocation; the 5 external branches at indices 3/68/95/
# 118/129 and the two p28 "ext" sub-patches at indices 16/55 are rewritten in
# mmap_fourk() below.
_MMAP_FOURK_CAVE = [
    0xF9004BFC, 0xF94006E8, 0xF90043E8, 0x17FA66CF, 0x00000000, 0x00000000,
    0x00000000, 0x00000000, 0x36700AE3, 0xF9403BE9, 0xF94043EA, 0x913FFD4A,
    0x9274CD4A, 0xB4000A4A, 0x8B0A012B, 0xAA0B012C, 0xF240359F, 0x540009C0,
    0xF2402D3F, 0x54000981, 0xD10303FF, 0xA90853F3, 0xA9095BF5, 0xA90A63F7,
    0xA90B7BFD, 0x9102C3FD, 0xA90107E0, 0xA9020FE2, 0xA90317E4, 0xA9041FE6,
    0xF940002C, 0xF90033EC, 0x8B090193, 0x8B0A0274, 0xA90553F3, 0x8B0900AD,
    0xF90037ED, 0xD287FFF7, 0xF240367F, 0x54000140, 0x8B170275, 0x9272C6B5,
    0xEB1402BF, 0x9A9492B5, 0xAA1303E0, 0xCB1302A1, 0xF94037E2, 0x94000031,
    0x350004C0, 0xA94553F3, 0x8B170275, 0x9272C6B5, 0x9272C696, 0xEB1502DF,
    0x54000209, 0xF9003BF5, 0xB940C3EC, 0xB940C7ED, 0x290037EC, 0xF9400BE0,
    0x9101C3E1, 0xCB1502C2, 0xF94017E3, 0xF9401BE4, 0xF94037E5, 0x8B1500A5,
    0xCB1300A5, 0xA9441FE6, 0x97F0C5CD, 0x35000220, 0xA94553F3, 0xF240369F,
    0x540001A0, 0x9272C696, 0x8B170275, 0x9272C6B5, 0xEB1502DF, 0x54000103,
    0xAA1603E0, 0xCB160281, 0xF94037E2, 0x8B160042, 0xCB130042, 0x9400000D,
    0x35000040, 0x52800000, 0xF9400FE1, 0xF94033EC, 0xF900002C, 0xA94853F3,
    0xA9495BF5, 0xA94A63F7, 0xA94B7BFD, 0x910303FF, 0xD65F03C0, 0x17F0C5B2,
    0xD10103FF, 0xA90153F3, 0xA90263F5, 0xA9037BFD, 0xAA0003F3, 0xAA0103F4,
    0xAA0203F5, 0x52800018, 0xD102C3A9, 0xF9003933, 0xB940C12C, 0xB940C52D,
    0x290037EC, 0xF9400920, 0x9101C121, 0xAA1403E2, 0xF9401523, 0x9271F863,
    0xB27E0063, 0xF9401924, 0xAA1503E5, 0xA9441D26, 0x97F0C59B, 0x34000180,
    0x71000C1F, 0x54000141, 0x35000138, 0x52800038, 0xD102C3A9, 0xF9400920,
    0x9272C661, 0x91401022, 0x52800003, 0x97F0AE9E, 0x17FFFFE6, 0xA94153F3,
    0xA94263F5, 0xA9437BFD, 0x910103FF, 0xD65F03C0,
]
# Skeuse se.py mmap_misphase_cave: 29 words, verbatim. External branches at
# indices 27/28 are rewritten below; the rest (incl. cross-cave) are relative.
_MMAP_MIS_CAVE = [
    0xF940002D, 0xAA0D018C, 0xF240359F, 0x54FFF380, 0x17FFFF4E, 0xF94037ED,
    0xCB0D026D, 0xF24035BF, 0x54000061, 0xF9003BF5, 0x17FFFF6E, 0xAA1503E0,
    0xD2880001, 0xF94037E2, 0x8B150042, 0xCB130042, 0x97FFFF90, 0x35FFF0A0,
    0x914012B5, 0xEB1602BF, 0x54FFFEE3, 0x17FFFF71, 0x8A1C014B, 0xB400008B,
    0x37600099, 0xF2402F9F, 0x54000041, 0x17FA662D, 0x17FA662A,
]


def mmap_fourk(kc: KernelCache) -> PatchResult:
    """Stage 3: map 4 KB-granular MAP_FIXED file ranges via the fourk pager.

    iOS 6's dyld makes MAP_FIXED mmap() calls at 4 KB granularity (addresses and
    file offsets that are 4 KB- but not 16 KB-aligned, and segments misphased mod
    16 KB). On the 16 KB kernel these fail. Skeuse se.py #17/#20 insert the same
    fourk-pager path the kernel's own map_segment() uses for main executables,
    via two code caves hooked into mmap(): mmap_fourk_cave (the 4 KB mapping) and
    mmap_misphase_cave (misphased segments), plus in-place fixups.

    The two caves are copied verbatim and relocated into our cave scratch with
    the SE's relative layout preserved (fourk at +0x000, misphase at +0x300), so
    every internal branch -- including the cross-cave ones and Skeuse's two "ext"
    sub-patches (indices 16/55) -- stays correct untouched. Only the 7 branches
    that leave the caves are rewritten against our kernel:
      * 3 returns into mmap (len_hook+4, phase_check+0x8/+0x10), the mmap function
        being byte-identical at a +0xd180 delta;
      * 4 calls to two kernel helpers -- kfn1 is exactly the function our own
        mmap_fourk_hook already `bl`s (decoded live), kfn2 anchored by signature.
    Four mmap sites are hooked in place (len/fourk/phase_check -> caves, and
    fixed_addr's `and x12,x28,#~0xfff`). Each anchor is a unique signature and
    each hooked original word is asserted.
    """
    name = "mmap_fourk"
    desc = "route 4K-granular MAP_FIXED file mappings through the fourk pager (iOS 6)"

    def anchor(words: list[int], idx: int):
        h = _find_sig(kc, words)
        return (h[0] + 4 * idx) if len(h) == 1 else None

    len_hook = anchor([0xF9004BFC, 0xF94006E8, 0xB94012E9], 0)
    fourk_hook = anchor([0x97F65A24, 0xAA0003F9, 0x71000F3F], 0)
    phase_chk = anchor([0x8A1C014B, 0xB400006B, 0x528002DB], 0)
    fixed_addr = anchor([0x8A1C016C, 0xEB0C039F, 0x54000AC1], 0)
    kfn2 = anchor([0x97FE0E5A, 0xA9BD57F6, 0xA9014FF4], 1)
    if None in (len_hook, fourk_hook, phase_chk, fixed_addr, kfn2):
        miss = [n for n, v in (("len_hook", len_hook), ("fourk_hook", fourk_hook),
                               ("phase_check", phase_chk), ("fixed_addr", fixed_addr),
                               ("kfn2", kfn2)) if v is None]
        return PatchResult(name, "not_found", desc, stage=3, note="unresolved: " + ",".join(miss))

    kfn1 = _bl_target(kc.u32(fourk_hook), fourk_hook)   # the fn our fourk_hook already calls
    cb = _cave_base(kc, "mmap_fourk")
    misb = cb + 0x300

    fourk = list(_MMAP_FOURK_CAVE)
    mis = list(_MMAP_MIS_CAVE)
    fourk[16] = 0x140000B0           # p28 gate_ext: B to misphase cave (internal, +0x2c0)
    fourk[55] = 0x1400008E           # p28 mid_ext:  B into misphase cave (internal, +0x238)
    fourk[3] = _b(cb + 0x00C, len_hook + 4)          # return to mmap after the len stub
    fourk[68] = _bl(cb + 0x110, kfn1)
    fourk[95] = _b(cb + 0x17C, kfn1)                 # tail call
    fourk[118] = _bl(cb + 0x1D8, kfn1)
    fourk[129] = _bl(cb + 0x204, kfn2)
    mis[27] = _b(misb + 0x06C, phase_chk + 0x10)     # return into mmap (phase_check+0x10)
    mis[28] = _b(misb + 0x070, phase_chk + 0x08)     # return into mmap (phase_check+0x8)

    blob = fourk + [0x00000000] * 56 + mis           # fourk @ +0x000, misphase @ +0x300
    edits = _cave_fill(cb, blob, "mmap_fourk cave")
    edits += [
        Edit(len_hook, 0xF9004BFC, _b(len_hook, cb),
             "mmap_len_hook -> fourk cave"),
        Edit(fourk_hook, 0x97F65A24, _bl(fourk_hook, cb + 0x20),
             "mmap_fourk_hook -> fourk cave +0x20"),
        Edit(phase_chk, 0x8A1C014B, _b(phase_chk, misb + 0x58),
             "mmap_phase_check -> misphase cave +0x58"),
        Edit(fixed_addr, 0x8A1C016C, 0x9274CF8C,
             "mmap_fixed_addr: and x12,x28,#~0xfff (4K-align the fixed address)"),
    ]
    return PatchResult(name, "applied", desc, anchor_va=len_hook, stage=3, edits=edits,
                       note="Skeuse se.py #17/#20 (+p28 ext); two-cave 4K-on-16K mmap, "
                            "SE layout relocated to our cave scratch")


def hid_user_access(kc: KernelCache) -> PatchResult:
    """Stage 3: let iOS 6 backboardd open HID (buttons + sensors).

    Skeuse p28 #3. IOHIDEventServiceUserClient::initWithTask checks the
    com.apple.hid.system.user-access-service entitlement, which iOS 6 backboardd
    lacks, so buttons never open; and ::start skips the event queue for a
    QueueSize==0 sensor, which deadlocks iOS 6 IOHIDLib. Fixes:
      * entitlement: replace the `adrp` that loads the entitlement string with an
        unconditional branch over the whole fetch+check (+0xBC, structural);
      * QueueSize: NOP the `min(QueueSize, 0x4000)` clamp so every client gets a
        16 KB queue.
    IOHIDFamily is byte-identical to the SE kernel (verified at a constant kext
    delta); both originals are asserted.
    """
    name = "hid_user_access"
    desc = "iOS 6 HID: skip user-access entitlement + always allocate the event queue"
    ent = _find_sig(kc, [0xF0FFE2C1, 0x911FD421, 0xAA1403E0])
    qs = _find_sig(kc, [0x1A808294, 0xB40000B5, 0xF94002A8])
    if not ent or not qs:
        return PatchResult(name, "not_found", desc, stage=3)
    if len(ent) > 1 or len(qs) > 1:
        return PatchResult(name, "located", desc, stage=3, note="ambiguous signature")
    e, q = ent[0], qs[0]
    return PatchResult(name, "applied", desc, anchor_va=e, stage=3,
                       edits=[Edit(e, 0xF0FFE2C1, _b(e, e + 0xBC),
                                   "adrp -> B (skip HID user-access entitlement)"),
                              Edit(q, 0x1A808294, NOP,
                                   "drop min(QueueSize,0x4000) clamp -> always 16K queue")],
                       note="Skeuse p28 #3; IOHIDFamily byte-identical to SE kernel")


def amfi_inherit_ipc_ports(kc: KernelCache) -> PatchResult:
    """Stage 3: don't strip a cross-exec'd process's Mach ports (Cydia apps).

    Skeuse p30 #1. AMFI's _proc_check_inherit_ipc_ports returns EPERM when a
    non-platform interpreter (e.g. /bin/bash) execs an entitled app binary, so
    XNU runs ipc_task_reset and strips the Mach ports. iOS 6 had no such hook.
    `orr w21,wzr,#1` (EPERM) -> `mov w21,#0` (allow). Original asserted.
    """
    name = "amfi_inherit_ipc_ports"
    desc = "AMFI: allow Mach-port inheritance across exec (iOS 6 / Cydia apps)"
    s = _find_sig(kc, [0x320003F5, 0x17FFFF92, 0xD0004BA8])
    if not s:
        return PatchResult(name, "not_found", desc, stage=3)
    if len(s) > 1:
        return PatchResult(name, "located", desc, stage=3, note="ambiguous signature")
    return PatchResult(name, "applied", desc, anchor_va=s[0], stage=3,
                       edits=[Edit(s[0], 0x320003F5, 0x52800015,
                                   "orr w21,wzr,#1 (EPERM) -> mov w21,#0 (allow)")],
                       note="Skeuse p30 #1")


# Order matters only for display. Stage 3 entries are gated out of the default
# apply() by KernelPatcher.apply(max_stage=...); scan() always reports them.
ALL_PATCHES = (amfi_get_out_of_my_way, cs_enforcement_disable, root_mount_rw,
               commpage_base_32bit, bsdthread_register_legacy,
               shared_region_base_arm, posix_spawn_compat, csops_bypass,
               commpage_mirror, mprotect_compat, ustk_align,
               shared_region_map_bypass, cs_kill_bypass, load_machfile_resid,
               machfile_cs_hdr, pthread_t_offset, exec_fat_imgact,
               gettimeofday_compat, mmap_fourk,
               hid_user_access, amfi_inherit_ipc_ports)


def scan(kc: KernelCache) -> list[PatchResult]:
    return [p(kc) for p in ALL_PATCHES]
