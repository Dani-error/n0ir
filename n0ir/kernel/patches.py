# n0ir - iOS 6 on the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Kernel patch finders for the iPod7,1 iOS 10.2.1 (14D27) kernelcache.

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
only on hardware.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field

from . import _apple80211 as wlan
from . import _camera as cam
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


def _u32_or_none(kc: KernelCache, va: int) -> int | None:
    try:
        return kc.u32(va)
    except (ValueError, KeyError, IndexError, struct.error):
        return None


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
    "mmap_fourk":      0x0E0,   # fourk +0x000, misphase +0x300: ends at 0x454
    "iomfb_swap_end":  0x460,   # 45 words -> 0x514
    "iomfb_sel3":      0x520,   # 10 words -> 0x548
    "iomfb_sel9":      0x550,   #  5 words -> 0x564
    "aks_sepless":     0x570,   # 35 words -> 0x5fc (<= 0x600 reserve)
    "hid_event_format": -0x200, # 65 words -> -0xfc; the reserve is full, so this sits below it
    "apple80211_ios6": -0x500,  # 138 words -> -0x2d8
    "iosurface_planes": -0x560, # 16 words -> -0x520
    "iosurface_scaler": -0x6C0, # 73 words -> -0x59c
    "madvise_inner":  -0x700,   # 14 words -> -0x6c8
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

    iOS 6's launchctl runs `mount -vat nonfs`, which upgrades / to read-write.
    The iOS 10 kernel's mount_common() guards the rootfs against that update: it
    loads a protection byte from the covered mount and, if a bit is set, refuses
    the update with EPERM. iOS 6 treats the EPERM as fatal — it runs
    `nvram auto-boot=false` and reboot(0), so the device drops to recovery
    (observed on hardware: `mount_hfs: operation not permitted`, then both HFS
    volumes unmount and the boot aborts). The gate, ~0x898 past the function
    that references the "mount_common(): mount of" panic string:

        ldr  x8, [x23, #0xd8]        ; x8 = covered mount
        ldrb w8, [x8, #0x71]         ; protection byte
        tbz  w8, #6, allow           ; bit6 clear -> rw update allowed
        ...                          ; bit6 set  -> deny (EPERM)

    Neutralise the load (`ldrb w8,[x8,#0x71]` -> `mov x8, xzr`) so the byte
    always reads 0 and the rw update is allowed. This is the same single-
    instruction fix the Skeuse SE port applies ("rootfs_rw_remount"). The
    `ldr x8,[.,#0xd8]` / `ldrb w8,[x8,#0x71]` / `tbz w8,#6` triple is a unique
    signature in this kernelcache (verified: one match, inside mount_common).

    stage=3: needed only for the iOS 6 rootfs boot, so the known-good stage-2
    SSH-ramdisk boot (apply(max_stage=2)) is left byte-for-byte unchanged.
    """
    name = "root_mount_rw"
    desc = "allow remounting / read-write (mount_common rootfs rw gate)"
    LDRB_X8_71 = 0x3941C508   # ldrb w8, [x8, #0x71]
    MOV_X8_XZR = 0xAA1F03E8   # mov  x8, xzr
    def _is_ldr_x8_d8(w): return (w & 0xFFFFFC1F) == 0xF9406C08   # ldr x8,[xN,#0xd8]
    def _is_tbz_w8_6(w):  return (w >> 24) == 0x36 and ((w >> 19) & 0x1f) == 6 and (w & 0x1f) == 8
    sva = arm64.find_cstring_prefix(kc, b'"mount_common(): mount of')
    if sva is None:
        return PatchResult(name, "not_found", desc, stage=3)
    refs = arm64.xrefs_to_va(kc, sva, limit=1)
    anchor = refs[0] if refs else None
    for va in _find_word(kc, LDRB_X8_71):
        if _is_ldr_x8_d8(kc.u32(va - 4)) and _is_tbz_w8_6(kc.u32(va + 4)):
            # keep it near mount_common's panic xref to rule out a stray match
            if anchor is not None and abs(va - anchor) > 0x4000:
                continue
            return PatchResult(name, "applied", desc, anchor_va=va, stage=3,
                               edits=[Edit(va, LDRB_X8_71, MOV_X8_XZR,
                                           "ldrb w8,[x8,#0x71] -> mov x8, xzr (rootfs rw gate)")])
    return PatchResult(name, "located", desc, anchor_va=anchor, stage=3,
                       note="mount_common rootfs rw-gate signature not found; needs review")


def bsdthread_register_legacy(kc: KernelCache) -> PatchResult:
    """Stage 3: accept iOS 6's legacy 6-arg bsdthread_register (syscall 366).

    XNU's bsdthread_register takes 7 args; the 7th, tsd_offset, tells the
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
    redone here for the A8. The three consecutive w5/w6/w7 uap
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
    """Stage 3: map the 32-bit ARM commpage at user base 0xFFFF1000 (iOS 6 armv7).

    The commpage init maps the 32-bit commpage twice (user base in w1):

        mov w1, #-0xc000        ; 0x1297FFE1  user base 0xFFFF4000  (map call 1)
        ...
        mov w1, #-0xc000        ; 0x1297FFE1  user base 0xFFFF4000  (map call 2)
        ...
        add x8, x8, x9          ; 0x8B090108  commPagePtr (kernel write pointer)

    The mapper (pmap_enter, 0x71887d8 on 14D27) installs a SINGLE 4 KB page at
    the user VA in w1 (its page-table walk indexes L3 at bit 12 = a 4 KB granule;
    confirmed on-device: mapping at 0xFFFF0000 left user 0xFFFF1020 UNMAPPED, so
    the commpage is one 4 KB page, not 16 KB). iOS 10 maps it at 0xFFFF4000;
    iOS 6 armv7 reads the *data* commpage at 0xFFFF1000. So the data page must be
    mapped AT 0xFFFF1000 exactly — mapping at 0xFFFF0000 (+content offset) can't
    work, because the one 4 KB data page would sit at the wrong 4 KB slot.

    FIX (cause confirmed on the iPod with a small armv7 test program): rewrite both `mov w1` to
    #-0xefff (0x129DFFE1 = MOVN w1,#0xEFFF = user base 0xFFFF1000). 0xFFFF1000 is
    4 KB-aligned, which the mapper's alignment gate (`and x9,x9,va; cbnz x9,panic`
    with the 4 KB page mask 0xFFF) accepts. No content-offset hook: the data page
    lands exactly where iOS 6 reads it.

    Why NOT 0xFFFF0000 + the Skeuse +0x1000 hook on A8: (a) 0xFFFF0000 maps the
    4 KB data page at 0xFFFF0000-0xFFFF0FFF, so iOS 6's 0xFFFF1000 reads fault
    (observed: EXC_BAD_ACCESS faultaddr=0xFFFF1020 for a trivial armv7 binary);
    (b) the +0x1000 hook shifts the kernel commPagePtr, overflowing the 4 KB
    backing into the adjacent 64-bit commpage (bisection: CS+hook-only panicked
    the arm64 ramdisk launchd with SIGTRAP). Both are wrong on A8's 4 KB commpage.

    The hook word (0x8B090108) is required at +0x28 only to disambiguate the
    map/map/add signature; it is not edited.
    """
    name = "commpage_mirror"
    desc = "map 32-bit commpage at user base 0xFFFF1000 (iOS 6 armv7)"
    MAP_OLD, MAP_NEW = 0x1297FFE1, 0x129DFFE1     # user base 0xFFFF4000 -> 0xFFFF1000
    HOOK_OLD = 0x8B090108                         # add x8, x8, x9 (signature only)
    anchors = [va for va in _find_word(kc, MAP_OLD)
               if kc.u32(va + 0x14) == MAP_OLD and kc.u32(va + 0x28) == HOOK_OLD]
    if not anchors:
        return PatchResult(name, "not_found", desc, stage=3)
    if len(anchors) > 1:
        return PatchResult(name, "located", desc, anchor_va=anchors[0], stage=3,
                           note=f"{len(anchors)} commpage candidates; ambiguous")
    map1 = anchors[0]
    map2 = map1 + 0x14
    return PatchResult(name, "applied", desc, anchor_va=map1, stage=3,
                       edits=[Edit(map1, MAP_OLD, MAP_NEW, "map call 1: user base 0xFFFF4000 -> 0xFFFF1000"),
                              Edit(map2, MAP_OLD, MAP_NEW, "map call 2: user base 0xFFFF4000 -> 0xFFFF1000")],
                       note="user base 0xFFFF4000 -> 0xFFFF1000 (4K-aligned; data page where iOS 6 reads)")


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


# Skeuse p28 #4b: recursive serializer writing the iOS 6 layout (32-byte event
# base instead of 16). Position-independent: its only call is to itself.
_HID_SER6_CAVE = [
    0xa9bc7bfd, 0x910003fd, 0xa90153f3, 0xa9025bf5, 0xa90363f7, 0xaa0003f3,
    0xaa0103f4, 0xaa0203f5, 0xf9400a76, 0xb94002d7, 0x910042f8, 0xeb15031f,
    0x54000528, 0xb9000298, 0xb94006c8, 0xb9000688, 0xf9401a68, 0xf9000688,
    0x94000029, 0xf9000a88, 0xf9401e68, 0xf9000e88, 0xd2800209, 0xeb17013f,
    0x540000c2, 0x38696aca, 0x9100412b, 0x382b6a8a, 0x91000529, 0x17fffffa,
    0xf9400e60, 0xb4000280, 0xf9400008, 0xf9404508, 0xd63f0100, 0x2a0003f6,
    0x52800017, 0x6b1602ff, 0x540001a2, 0xf9400e60, 0xf9400008, 0xf9408908,
    0x2a1703e1, 0xd63f0100, 0xb40000a0, 0x8b180281, 0xcb1802a2, 0x97ffffd1,
    0x8b000318, 0x110006f7, 0x17fffff3, 0xaa1803e0, 0x14000002, 0xd2800000,
    0xa94363f7, 0xa9425bf5, 0xa94153f3, 0xa8c47bfd, 0xd65f03c0,
    # Called for the options. iOS 10 sets bit 0 on button events (type 3); iOS 6 takes that on the power button for a
    # lock without the lock sound. ldr x8,[x22,#8]; ldr w9,[x22,#4]; cmp w9,#3; b.ne ret; and x8,x8,#~1; ret
    0xf94006c8, 0xb94006c9, 0x71000d3f, 0x54000041, 0x927ff908, 0xd65f03c0,
]
# IOHIDEvent::getLength from `add x20,x8,#0x1c` to `sub x20,x8,#0x1c`, and the
# whole of IOHIDEvent::readBytes (its tail branch is rewritten, so not matched).
_HID_GETLEN_SIG = [0x91007114, 0xb4000280]
_HID_READBYTES_SIG = [0xf9401808, 0xf9000028, 0xf9402408, 0xb9001028, 0xd360fd08, 0xb9001828,
                      0xf9401c08, 0xf9000428, 0xb900143f, 0xd1007042, 0x91007021]


def hid_event_format(kc: KernelCache) -> PatchResult:
    """Stage 3 (Skeuse p28 #4): deliver HID events in the iOS 6 wire format.

    iOS 10 queues a 28-byte header and 16-byte event bases; iOS 6 IOKit expects
    16 and 32. Without this, button presses reach backboardd but cannot be parsed.
    getLength and readBytes must change together. Button events lose option bit 0,
    without which iOS 6 plays no lock sound (Skeuse has that bug).
    """
    name = "hid_event_format"
    desc = "IOHIDEvent getLength/readBytes: iOS 6 event layout (buttons)"
    gl = _find_sig(kc, _HID_GETLEN_SIG)
    rb = _find_sig(kc, _HID_READBYTES_SIG)
    if len(gl) != 1 or len(rb) != 1:
        return PatchResult(name, "located" if gl and rb else "not_found", desc, stage=3,
                           note=f"getLength={len(gl)} readBytes={len(rb)}")
    g, r = gl[0], rb[0]
    owner = _kext_text_exec_of_string(kc, b"IOHIDEventServiceUserClient\0")
    if owner is None or not (owner[0] <= g < owner[1] and owner[0] <= r < owner[1]):
        return PatchResult(name, "located", desc, anchor_va=r, stage=3,
                           note="signature match is outside IOHIDFamily")
    cave = _cave_base(kc, name)
    hook = [0xf9401808, 0xf9000028, 0xf9402408,      # timestamp; options | eventCount << 32
            0xf9000428, 0xd1004042, 0x91004021,      # str x8,[x1,#8]; 16-byte header
            _b(r + 0x18, cave)] + [NOP] * 5
    old = _HID_READBYTES_SIG + [_b(r + 0x2c, g - 0x24 + 0xa0)]
    edits = _cave_fill(cave, _HID_SER6_CAVE, "hid_event_format cave")
    edits += [Edit(g, 0x91007114, 0x91008114, "getLength total +0x20"),
              Edit(g + 0x44, 0xd1007114, 0xd1004114, "getLength child -0x10")]
    edits += [Edit(r + 4 * i, o, n, f"readBytes[{i}]")
              for i, (o, n) in enumerate(zip(old, hook)) if o != n]
    return PatchResult(name, "applied", desc, anchor_va=r, stage=3, edits=edits,
                       note=f"Skeuse p28 #4; serializer @ {cave:#x}")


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


# ------------------------------------------------- Skeuse se.py #9-#12, #14, #15
# Userland-facing ABI patches the first port skipped. Without them iOS 6 boots
# to a live but dark userland: every daemon runs, nothing is drawn and USB never
# configures (observed on the iPod, Dec 23). Each one is located structurally
# (MIG subsystem table, IOKit sMethods tables found by their argument-check
# signature, function-relative hooks) and every original word is asserted.

def _u64(kc: KernelCache, va: int) -> int:
    return kc.u32(va) | (kc.u32(va + 4) << 32)


def _seg_of(kc: KernelCache, va: int) -> str | None:
    for s in kc.segments:
        if s.vmaddr <= va < s.vmaddr + s.vmsize:
            return s.name
    return None


def _edit_u64(va: int, old: int, new: int, note: str) -> list[Edit]:
    return [Edit(va, old & 0xFFFFFFFF, new & 0xFFFFFFFF, note + " lo"),
            Edit(va + 4, old >> 32, new >> 32, note + " hi")]


def _find_smethods(kc: KernelCache, sig: list[tuple[int, int, int, int]]) -> list[int]:
    """IOExternalMethodDispatch tables (24-byte rows: fn, scalarIn, structIn,
    scalarOut, structOut) in __PLK_DATA_CONST whose leading rows' argument checks
    equal `sig` and whose function pointers all point into __PLK_TEXT_EXEC."""
    seg = next((s for s in kc.segments if s.name == "__PLK_DATA_CONST"), None)
    if seg is None:
        return []
    blob = bytes(kc.data[seg.fileoff:seg.fileoff + seg.filesize])
    first = struct.pack("<IIII", *sig[0])
    out = []
    off = 0
    while True:
        i = blob.find(first, off)
        if i < 0:
            break
        off = i + 4
        base = i - 8
        if base < 0 or base % 8:
            continue
        ok = True
        for r, want in enumerate(sig):
            o = base + 24 * r
            if o + 24 > len(blob):
                ok = False
                break
            fn, *chk = struct.unpack_from("<QIIII", blob, o)
            if tuple(chk) != want or _seg_of(kc, fn) != "__PLK_TEXT_EXEC":
                ok = False
                break
        if ok:
            out.append(seg.vmaddr + base)
    return out


def _relocate_cave(words: list[tuple[int, int | None]], cave_va: int) -> list[int]:
    """Cave words as (word, absolute B target or None). Internal branches are
    kept (the cave keeps its layout); each outbound `B` is re-encoded to its
    target in *our* kernel."""
    out = []
    for i, (w, tgt) in enumerate(words):
        out.append(_b(cave_va + 4 * i, tgt) if tgt is not None else w)
    return out


def iokit_mig_props_xml(kc: KernelCache) -> PatchResult:
    """Stage 3 (Skeuse se.py #10): make iOS 6 `IORegistryEntryCreateCFProperties` work.

    iOS 6 IOKit asks for a registry entry's properties with MIG 2811
    (io_registry_entry_get_properties), which iOS 10 stubs to
    kIOReturnUnsupported. Every iOS 6 caller (configd's USB device plug-in,
    backboardd, ...) then sees no properties. Route the 2811 handler to the
    2878 handler (io_registry_entry_get_properties_bin) and skip its
    `OSSerialize->binary = 1`, so 2878 answers with the XML iOS 6 can unserialize.

    Both handlers come from the iokit MIG subsystem table (msg ids 2800..), 40-byte
    routine entries starting 0x20 past the start/end id pair. The XML site is the
    unique `orr w8,wzr,#1; strb w8,[x23,#0x30]; strb w8,[x23,#0x31]; ldr x1,[x23,#0x10]`
    run; the B skips 0x28 to `ldr x8,[x22]`, the same as on the SE.
    """
    name = "iokit_mig_props_xml"
    desc = "route MIG 2811 get_properties -> 2878 with XML output (iOS 6 IOKit)"
    dc = next((s for s in kc.segments if s.name == "__DATA_CONST"), None)
    if dc is None:
        return PatchResult(name, "not_found", desc, stage=3)
    blob = bytes(kc.data[dc.fileoff:dc.fileoff + dc.filesize])
    subs = []
    off = 0
    while True:
        i = blob.find(struct.pack("<I", 2800), off)
        if i < 0:
            break
        off = i + 4
        if i % 4 or i + 0x20 + 40 * 90 > len(blob):
            continue
        end, = struct.unpack_from("<I", blob, i + 4)
        if not 2878 < end < 2950:
            continue
        ents = dc.vmaddr + i + 0x20
        h11, h78 = _u64(kc, ents + 40 * 11), _u64(kc, ents + 40 * 78)
        if _seg_of(kc, h11) == "__TEXT_EXEC" and _seg_of(kc, h78) == "__TEXT_EXEC":
            subs.append((h11, h78))
    if len(subs) != 1:
        return PatchResult(name, "not_found" if not subs else "located", desc, stage=3,
                           note=f"{len(subs)} iokit MIG subsystem candidates")
    h2811, h2878 = subs[0]
    STP_PROLOGUE = 0xA9BE4FF4            # stp x20,x19,[sp,#-0x20]!
    if kc.u32(h2811) != STP_PROLOGUE:
        return PatchResult(name, "located", desc, anchor_va=h2811, stage=3,
                           note=f"2811 handler starts {kc.u32(h2811):#010x}; needs review")
    xml = _find_sig(kc, [0x320003E8, 0x3900C2E8, 0x3900C6E8, 0xF9400AE1])
    if len(xml) != 1 or kc.u32(xml[0] + 0x28) != 0xF94002C8:
        return PatchResult(name, "located", desc, anchor_va=h2811, stage=3,
                           note=f"XML site: {len(xml)} candidates; needs review")
    return PatchResult(name, "applied", desc, anchor_va=h2811, stage=3, edits=[
        Edit(h2811, STP_PROLOGUE, _b(h2811, h2878), "2811 handler -> B 2878 handler"),
        Edit(xml[0], 0x320003E8, _b(xml[0], xml[0] + 0x28),
             "skip OSSerialize binary=1 (2878 emits XML)"),
    ], note=f"2811 {h2811:#x} -> 2878 {h2878:#x}")


def apple0_exec_path(kc: KernelCache) -> PatchResult:
    """Stage 3 (Skeuse se.py #14): pass iOS 6 the raw executable path in apple[0].

    iOS 10 exec puts "executable_path=/path" in apple[0]; iOS 6 dyld/CFBundle
    expect the bare path, so `[NSBundle mainBundle]` breaks in every daemon and
    app. NUL the format string's first byte so the prefix is empty.
    """
    name = "apple0_exec_path"
    desc = 'empty the "executable_path=" apple[0] prefix (iOS 6 mainBundle)'
    needle = b"executable_path=\x00"
    hits = []
    off = 0
    while True:
        i = kc.data.find(needle, off)
        if i < 0:
            break
        off = i + 1
        if i == 0 or kc.data[i - 1] == 0:      # a whole C string, not a suffix
            for s in kc.segments:
                if s.fileoff <= i < s.fileoff + s.filesize:
                    hits.append(s.vmaddr + i - s.fileoff)
    if len(hits) != 1:
        return PatchResult(name, "not_found" if not hits else "located", desc, stage=3,
                           note=f"{len(hits)} 'executable_path=' strings")
    va = hits[0]
    word_va = va & ~3
    old = kc.u32(word_va)
    shift = 8 * (va - word_va)
    new = old & ~(0xFF << shift)
    return PatchResult(name, "applied", desc, anchor_va=va, stage=3,
                       edits=[Edit(word_va, old, new, '"executable_path=" -> ""')])


IOSURFACE_SMETHODS_SIG = [
    (0, 0xFFFFFFFF, 0, 968), (1, 0, 0, 0), (0, 12, 0, 968), (0, 12, 0, 4),
    (1, 0, 0, 968), (2, 0, 0, 0), (0, 32, 0, 968), (2, 0, 0, 968),
    (1, 0, 1, 0), (0, 0xFFFFFFFF, 0, 4), (0, 0xFFFFFFFF, 0, 0xFFFFFFFF),
    (0, 0xFFFFFFFF, 0, 4), (3, 0, 0, 0), (0, 0, 0, 20), (1, 0, 0, 0), (1, 0, 0, 0),
]


def iosurface_smethods(kc: KernelCache) -> PatchResult:
    """Stage 3 (Skeuse se.py #9): accept iOS 6 IOSurface struct sizes.

    IOSurfaceRootUserClient::sMethods checks struct outputs of 0x3c8 bytes on
    selectors 0/2/4/6/7 (iOS 6's IOSurfaceLockResult is 1352 bytes) and 20 on
    sel 13 (s_get_limits). Make those checks variable-size (0xffffffff).
    """
    name = "iosurface_smethods"
    desc = "IOSurfaceRootUserClient sMethods: variable struct out (sel 0/2/4/6/7/13)"
    t = _find_smethods(kc, IOSURFACE_SMETHODS_SIG)
    if len(t) != 1:
        return PatchResult(name, "not_found" if not t else "located", desc, stage=3,
                           note=f"{len(t)} sMethods tables match")
    edits = [Edit(t[0] + 24 * s + 20, 0x3C8, 0xFFFFFFFF, f"sel{s} structOut 0x3c8 -> any")
             for s in (0, 2, 4, 6, 7)]
    edits.append(Edit(t[0] + 24 * 13 + 20, 20, 0xFFFFFFFF, "sel13 get_limits structOut 20 -> any"))
    return PatchResult(name, "applied", desc, anchor_va=t[0], stage=3, edits=edits)


IOMFB_SMETHODS_SIG = [
    (3, 0, 0, 0), (0, 0, 0, 0), (0, 0, 0, 0), (2, 0, 1, 0), (0, 0, 1, 0),
    (0, 0xFFFFFFFF, 0, 0), (3, 0, 0, 0), (0, 0, 1, 0), (0, 0, 2, 0),
    (2, 0, 0, 0), (1, 0, 0, 0), (2, 0, 0, 0),
]

# Skeuse's caves, verbatim; (word, None) or (B, function-relative target key).
_IOMFB_SWAP_CAVE = [
    0x7108811F, 0x54000041, ("swap", 0x0C), 0x7103611F, 0x54000040, ("swap", 0x20),
    0xA9BF7BFD, 0x910003FD, 0xD10883FF, 0x910003E9, 0x5280088A, 0xF800853F,
    0x7100054A, 0x54FFFFC1, 0xF9401841, 0xA9402829, 0xA901ABE9, 0xA9412829,
    0xA902ABE9, 0xA9422829, 0xA903ABE9, 0xA9432829, 0xA904ABE9, 0xA9472829,
    0xA905ABE9, 0xA9482829, 0xA906ABE9, 0xA9492829, 0xA907ABE9, 0xA94A2829,
    0xA908ABE9, 0xA94B2829, 0xA909ABE9, 0xA94C2829, 0xA90AABE9, 0xB940D029,
    0xB900BBE9, 0x910003E1, 0xF9406C00, 0xF9400008, 0xF942C102, 0xD63F0040,
    0x910883FF, 0xA8C17BFD, 0xD65F03C0,
]
_IOMFB_SEL3_CAVE = [
    0xB9402A69, 0x7100093F, 0x540000A3, 0xF9401268, 0xB9400101, 0xB9400902,
    ("sel3", 0x1C), 0x52800001, 0x52800002, ("sel3", 0x1C),
]
_IOMFB_SEL9_CAVE = [0xF9401048, 0xA9400901, 0x528000A3, 0x52800004, ("vsync72", 0)]

# Words each hooked function must start with (Skeuse's SE layout, asserted here).
_IOMFB_SWAP_FN = [0xB9403848, 0x7108811F, 0x540000C1, 0xF9401841, 0xF9406C00,
                  0xF9400008, 0xF942C102]
_IOMFB_SEL3_FN = [0xA9BE4FF4, 0xA9017BFD, 0x910043FD, 0xAA0203F3, 0xF9401268,
                  0xB9400101, 0xB9400902, 0xF9406C00]


def iomfb_compat(kc: KernelCache) -> PatchResult:
    """Stage 3 (Skeuse se.py #11, #12, #15): iOS 6 IOMobileFramebuffer ABI.

    * #11 s_swap_end (sel 5): iOS 6 sends a 216-byte IOMFBSwap and iOS 10 wants
      544. A cave translates 0xd8-byte swaps into the iOS 10 layout and calls
      swap_end (sizes 0x220 still take the stock path).
    * #12 s_get_layer_default_surface (sel 3): iOS 6 passes no scalars and iOS 10
      wants (surface, layer). The scalar-in check becomes variable and a cave
      defaults the args to (0, 0) when fewer than 2 are given.
    * #15 EnableVSyncNotifications (sel 9): iOS 10 stubs it out. Point sel 9 at a
      cave that calls iOS 10's vsync-notification method with type 5.

    The sMethods table is found by its argument-check signature. The hooks are at
    fixed offsets in the sel 3 / sel 5 functions, and those functions' opening
    words are asserted. The caves are Skeuse's words with only the outbound
    branches re-targeted.
    """
    name = "iomfb_compat"
    desc = "IOMobileFramebuffer iOS 6 ABI: swap_end 216B, sel3 default args, sel9 vsync"
    t = _find_smethods(kc, IOMFB_SMETHODS_SIG)
    if len(t) != 1:
        return PatchResult(name, "not_found" if not t else "located", desc, stage=3,
                           note=f"{len(t)} IOMFB sMethods tables match")
    tab = t[0]
    fn = {s: _u64(kc, tab + 24 * s) for s in (1, 3, 5, 9)}
    for key, words in (("swap", _IOMFB_SWAP_FN), ("sel3", _IOMFB_SEL3_FN)):
        f = fn[5 if key == "swap" else 3]
        for k, w in enumerate(words):
            if kc.u32(f + 4 * k) != w:
                return PatchResult(name, "located", desc, anchor_va=f, stage=3,
                                   note=f"{key} fn word {k} @ {f + 4 * k:#x} is "
                                        f"{kc.u32(f + 4 * k):#010x}, expected {w:#010x}")
    if fn[9] != fn[1]:
        return PatchResult(name, "located", desc, anchor_va=tab, stage=3,
                           note="sel 9 is not the shared unsupported stub; needs review")
    # iOS 10 vsync method: the SE's lies 0x10b0 past sel 5's fn (0x...5b80 vs
    # 0x...4b70 + 0x10); assert its opening words match the SE's.
    vsync = fn[5] + 0x1010
    VSYNC_HEAD = [0xA9BD57F6, 0xA9014FF4, 0xA9027BFD, 0x910083FD,
                  0xD10083FF, 0xAA0403F4]      # ... sub sp,#0x20; mov x20,x4
    got = [kc.u32(vsync + 4 * k) for k in range(len(VSYNC_HEAD))]
    if got != VSYNC_HEAD:
        return PatchResult(name, "located", desc, anchor_va=vsync, stage=3,
                           note="vsync method head " + " ".join(f"{w:08x}" for w in got))
    tgt = {"swap": fn[5], "sel3": fn[3], "vsync72": vsync}

    def cave(slot, spec):
        base = _cave_base(kc, slot)
        words = [(w, None) if isinstance(w, int) else (0, tgt[w[0]] + w[1]) for w in spec]
        return base, _cave_fill(base, _relocate_cave(words, base), slot)

    swap_va, swap_e = cave("iomfb_swap_end", _IOMFB_SWAP_CAVE)
    sel3_va, sel3_e = cave("iomfb_sel3", _IOMFB_SEL3_CAVE)
    sel9_va, sel9_e = cave("iomfb_sel9", _IOMFB_SEL9_CAVE)
    edits = swap_e + sel3_e + sel9_e
    edits.append(Edit(fn[5] + 0x4, 0x7108811F, _b(fn[5] + 0x4, swap_va),
                      "swap_end: cmp w8,#0x220 -> B cave"))
    edits.append(Edit(tab + 24 * 3 + 8, 2, 0xFFFFFFFF, "sel3 scalarIn 2 -> any"))
    edits.append(Edit(fn[3] + 0x10, 0xF9401268, _b(fn[3] + 0x10, sel3_va),
                      "sel3: ldr x8,[x19,#0x20] -> B cave"))
    edits += _edit_u64(tab + 24 * 9, fn[9], sel9_va, "sel9 fn -> vsync cave")
    return PatchResult(name, "applied", desc, anchor_va=tab, stage=3, edits=edits)


# ------------------------------------------------- Skeuse p27: SEP-less AppleKeyStore
# Skeuse's p27 "AppleKeyStore externalMethod shim": a self-contained cave that
# answers the keystore selectors iOS 6 needs without ever touching the Secure
# Enclave, so lockdownd/securityd/keybagd stop blocking on a SEP that has no
# firmware. Verbatim from Skeuse's patch_kernelcache_p28.py (Round 9, 35 words).
#
# The cave reads w1 = selector and x2 = IOExternalMethodArguments*, and:
#   sel 0 / 1 / 22 -> return 0 (success no-op)
#   sel 7          -> scalarOutput[0] = 4
#   sel 17         -> scalarOutput[0] = 3   (lock state: no passcode, unlocked)
#   sel 23         -> structureOutput = bag UUID, size 0x10
#   anything else  -> kIOReturnBadArgument (0xe00002c2)
# The arg-struct offsets (0x48 scalarOutput, 0x50 scalarOutputCount, 0x58
# structureOutput, 0x60 structureOutputCount) are IOKit-ABI-stable across iOS 10,
# and every branch in the cave is cave-relative, so the 35 words are fully
# position-independent -- identical on the SE (n69) and our iPod (n102).
_AKS_P27_CAVE = [
    0x34000421, 0x7100043f, 0x540003e0, 0x7100583f, 0x540003a0, 0x71001c3f,
    0x54000100, 0x7100443f, 0x54000100, 0x71005c3f, 0x540001a0, 0x52805840,
    0x72bc0000, 0xd65f03c0, 0xd2800089, 0x14000002, 0xd2800069, 0xb9405048,
    0x340001e8, 0xf9402448, 0xb40001a8, 0xf9000109, 0x1400000b, 0xb9406048,
    0x7100411f, 0x54fffe43, 0xf9402c48, 0xb4fffe08, 0xd28a68a9, 0xf2ac20c9,
    0xa9002509, 0x52800209, 0xb9006049, 0x52800000, 0xd65f03c0,
]

# AppleKeyStoreUserClient::externalMethod (vtable 0xfffffff006f89210, slot 0x538):
# it forwards (selector, args) through the driver's command gate. An earlier
# version of this patch hooked a look-alike prologue that belongs to AppleOscar,
# so every keystore call still blocked on the missing SEP; hence the owner check.
_AKS_EXTMETHOD_SIG = [
    0xa9be4ff4,   # stp x20, x19, [sp, #-0x20]!   <- hook site
    0xa9017bfd,   # stp x29, x30, [sp, #0x10]
    0x910043fd,   # add x29, sp, #0x10
    0xd10083ff,   # sub sp, sp, #0x20
    0xaa0203e8,   # mov x8, x2    (args)
    0xaa0103f3,   # mov x19, x1   (selector)
    0xf9408c00,   # ldr x0, [x0, #0x118]          (command gate)
    0xf9400009,   # ldr x9, [x0]
    0xf9407129,   # ldr x9, [x9, #0xe0]           (runAction)
    0x2a1303e2,   # mov w2, w19
    0xd2800004,   # mov x4, #0
    0xd2800005,   # mov x5, #0
]


def _kext_text_exec_of_string(kc: KernelCache, text: bytes) -> tuple[int, int] | None:
    """(start, end) VAs of __TEXT_EXEC of the one kext whose __TEXT holds `text`."""
    data = bytes(kc.data)
    at = data.find(text)
    if at < 0 or data.find(text, at + 1) >= 0:
        return None
    va = kc.off_to_va(at)
    hdr = data.rfind(b"\xcf\xfa\xed\xfe", 0, at)
    if hdr < 0:
        return None
    segs, p = {}, hdr + 32
    for _ in range(struct.unpack_from("<I", data, hdr + 16)[0]):
        cmd, size = struct.unpack_from("<II", data, p)
        if cmd == 0x19:                                  # LC_SEGMENT_64
            start, length = struct.unpack_from("<QQ", data, p + 24)
            segs[data[p + 8:p + 24].rstrip(b"\0")] = (start, start + length)
        p += size
    lo, hi = segs.get(b"__TEXT", (0, 0))
    return segs.get(b"__TEXT_EXEC") if lo <= va < hi else None


def applekeystore_sepless(kc: KernelCache) -> PatchResult:
    """Stage 3 (Skeuse p27): SEP-less AppleKeyStore externalMethod stand-in.

    Our A8 externalMethod has no inline kIOReturnBadArgument epilogue like the
    SE's, so the hook goes at the function entry rather than at a return site. The
    cave handles the six selectors iOS 6 needs and returns BadArgument for the
    rest -- the real dispatch (and thus every SEP round-trip) is never reached,
    which is exactly the SEP-less behaviour. The entry's register state (w1 =
    selector, x2 = args) is what the cave expects.
    """
    name = "applekeystore_sepless"
    desc = "SEP-less AppleKeyStore externalMethod stand-in (sel 0/1/7/17/22/23)"
    hits = _find_sig(kc, _AKS_EXTMETHOD_SIG)
    if len(hits) != 1:
        return PatchResult(name, "not_found" if not hits else "located", desc, stage=3,
                           note=f"{len(hits)} externalMethod prologue matches")
    entry = hits[0]
    owner = _kext_text_exec_of_string(kc, b"AppleKeyStoreUserClient\0")
    if owner is None or not owner[0] <= entry < owner[1]:
        return PatchResult(name, "located", desc, anchor_va=entry, stage=3,
                           note="signature match is outside the AppleKeyStoreUserClient kext")
    cave = _cave_base(kc, "aks_sepless")
    edits = _cave_fill(cave, _AKS_P27_CAVE, "aks_sepless cave")
    edits.append(Edit(entry, _AKS_EXTMETHOD_SIG[0], _b(entry, cave),
                      "externalMethod entry -> AKS SEP-less shim"))
    return PatchResult(name, "applied", desc, anchor_va=entry, stage=3, edits=edits,
                       note=f"entry {entry:#x} -> cave {cave:#x}")


# IOSurfaceClient lock_surface size check: cmp w8,#0x3c8 / b.ne / ldr w24,[x22].
# `cmp #0x3c8` is unique in the kernel. b.ne (reject != 0x3c8) -> b.lo (accept
# anything >= 0x3c8), so iOS 6's larger IOSurfaceLockResult passes.
_LOCK_SURFACE_SIG = [0x710F211F, 0x54000801, 0xB94002D8]


def iomfb_scanout(kc: KernelCache) -> PatchResult:
    """Stage 3 (Skeuse p26 A2): relax the lock_surface result-size check.

    IOSurfaceClient lock_surface: b.ne -> b.lo on the 0x3c8 check, so iOS 6's
    larger IOSurfaceLockResult is accepted and software CoreAnimation can draw.

    p26 A1 (force the "iomfb_pa" flag, this+0x9114) is deliberately NOT applied on
    the A8. It makes AppleH7DisplayPipe bypass the DART and scan out linearly from
    the physical address of the surface's first segment, so any surface that is not
    physically contiguous shows unrelated memory as full-width noise.
    """
    name = "iomfb_scanout"
    desc = "IOSurface lock_surface size check (p26 A2; A1 left native)"
    ls = _find_sig(kc, _LOCK_SURFACE_SIG)
    if not ls:
        return PatchResult(name, "not_found", desc, stage=3, note="lock_surface=0")
    if len(ls) > 1:
        return PatchResult(name, "located", desc, stage=3, note="ambiguous signature")
    return PatchResult(name, "applied", desc, anchor_va=ls[0], stage=3,
                       edits=[Edit(ls[0] + 4, 0x54000801, 0x54000803,
                                   "IOSurface lock_surface size check b.ne -> b.lo")],
                       note="Skeuse p26 A2")


# Sandbox: a lookup called with (x20, &sp[0xb8], &sp[0xc4]) whose negative result aborts.
_SANDBOX_SEATBELT_SIG = [0xB900C7FF, 0xF9005FFF, 0x9102E3E1, 0x910313E2, 0xAA1403E0]


def sandbox_seatbelt(kc: KernelCache) -> PatchResult:
    """Stage 3: make the sandbox's `bl; mov x19,x0; tbnz w19,#31,fail` lookup return 0.

    Found by hand while bringing up the iOS 6 daemons and carried by every kernel that
    has booted to SpringBoard, so it belongs in a from-stock build. Only the call is
    replaced (with `mov x0,#0`); the words around it are checked.
    """
    name = "sandbox_seatbelt"
    desc = "sandbox profile lookup returns success for iOS 6 processes"
    hits = [va for va in _find_sig(kc, _SANDBOX_SEATBELT_SIG)
            if kc.u32(va + 0x14) >> 26 == 0x25
            and kc.u32(va + 0x18) == 0xAA0003F3 and kc.u32(va + 0x1C) & 0xFFF8001F == 0x37F80013]
    if not hits:
        return PatchResult(name, "not_found", desc, stage=3)
    if len(hits) > 1:
        return PatchResult(name, "located", desc, stage=3, note="ambiguous signature")
    bl = hits[0] + 0x14
    return PatchResult(name, "applied", desc, anchor_va=bl, stage=3,
                       edits=[Edit(bl, kc.u32(bl), 0xD2800000, "bl -> mov x0,#0")])


def iosurface_sendright(kc: KernelCache) -> PatchResult:
    """Stage 3 (Skeuse p28 iosurf_sendright): accept iOS 6's IOSurface struct size here too.

    Opening a surface another process sent over a mach port goes through
    IOSurfaceSendRight, whose only method is a legacy IOExternalMethod row
    (object, fn, adj, flags, count0, count1) that wants exactly 0x3c8 bytes back.
    iOS 6 passes 0x548, so every IOSurfaceLookupFromMachPort returns NULL.
    """
    name = "iosurface_sendright"
    desc = "IOSurfaceSendRight sMethods[0]: variable struct out (surfaces sent between apps)"
    seg = next((s for s in kc.segments if s.name == "__PLK_DATA_CONST"), None)
    hits = []
    if seg is not None:
        blob = bytes(kc.data[seg.fileoff:seg.fileoff + seg.filesize])
        tail = struct.pack("<QQQQ", 0, 2, 0, 0x3C8)      # adj, kIOUCScalarIStructO, count0, count1
        i = blob.find(tail)
        while i >= 0:
            if i >= 16 and i % 8 == 0:
                obj, fn = struct.unpack_from("<QQ", blob, i - 16)
                if obj == 0 and _seg_of(kc, fn) == "__PLK_TEXT_EXEC":
                    hits.append(seg.vmaddr + i - 16)
            i = blob.find(tail, i + 4)
    if len(hits) != 1:
        return PatchResult(name, "not_found" if not hits else "located", desc, stage=3,
                           note=f"{len(hits)} method rows match")
    return PatchResult(name, "applied", desc, anchor_va=hits[0], stage=3,
                       edits=[Edit(hits[0] + 0x28, 0x3C8, 0xFFFFFFFF, "structOut 0x3c8 -> any")])


def chroot_shared_region(kc: KernelCache) -> PatchResult:
    """Stage 3: let a chrooted process map a shared cache from any volume.

    The A8 GL driver needs Apple's shader compiler, which only exists as arm64. It runs
    in a chroot on the data partition with iOS 10's own dyld and arm64 shared cache, but
    shared_region_map_and_slide_np refuses that three times:

        ldr  x8, [x8, #0x18]    ; p->p_fd->fd_rdir, first thing in the call
        cbz  x8, ok             ; chrooted -> EINVAL                    -> B ok
        ...
        ldr  x8, [x8, #0x18]    ; the same check again, per file
        cbnz x8, fail                                                  -> NOP
        ...
        cmp  x9, x8             ; vp->v_mount vs rootvnode->v_mount
        b.eq ok                 ; otherwise EPERM                       -> B ok

    Shared regions are already kept per root directory and per CPU type, so the iOS 6
    region is never shared with the chroot. Skeuse's `arm64ul` group patches the volume
    check only (it does not use a chroot).
    """
    name = "chroot_shared_region"
    desc = "allow a chrooted process to map a shared cache from any volume (arm64 helpers)"
    hits = [va for va in _find_sig(kc, [0xF9408668, 0xF9400D08])
            if kc.u32(va + 8) & 0xFF00001F == 0xB5000008
            and kc.u32(va + 0x20) == 0xEB08013F and kc.u32(va + 0x24) & 0xFF00001F == 0x54000000]
    entry = [va + 8 for va in _find_sig(kc, [0xF9408668, 0xF9400D08])
             if _is_cbz_x(kc.u32(va + 8)) and kc.u32(va + 8) & 0x1F == 8
             and kc.u32(va + 0xC) == 0x528002D7]                 # mov w23, #EINVAL
    if not hits or not entry:
        return PatchResult(name, "not_found", desc, stage=3)
    if len(hits) > 1 or len(entry) > 1:
        return PatchResult(name, "located", desc, stage=3, note="ambiguous signature")
    root, vol = hits[0] + 8, hits[0] + 0x24
    first = kc.u32(entry[0])
    beq = kc.u32(vol)
    off = (beq >> 5) & 0x7FFFF
    if off & 0x40000:
        return PatchResult(name, "located", desc, anchor_va=vol, stage=3, note="unexpected backward branch")
    return PatchResult(name, "applied", desc, anchor_va=root, stage=3,
                       edits=[Edit(entry[0], first, _b(entry[0], _cbz_target(entry[0], first)), "cbz fd_rdir -> B"),
                              Edit(root, kc.u32(root), 0xD503201F, "cbnz fd_rdir -> NOP"),
                              Edit(vol, beq, 0x14000000 | off, "b.eq -> B (any volume)")])


def apple80211_ios6(kc: KernelCache) -> PatchResult:
    """Stage 3 (Skeuse p28): accept the Wi-Fi requests iOS 6's 32-bit wifid makes.

    Converts the smaller iOS 6 structs (scan, scan result, join, key, current network)
    in both directions, and drops the entitlement iOS 6's wifid does not have. Without
    it wifid finds no Wi-Fi device.
    """
    name = "apple80211_ios6"
    desc = "Apple80211 ioctls: iOS 6 struct layouts, no entitlement check (Wi-Fi)"
    (off0, word0), *rest = wlan.ANCHOR
    hits = [va - off0 for va in _find_sig(kc, [word0])
            if all(_u32_or_none(kc, va - off0 + o) == w for o, w in rest)]
    if len(hits) != 1:
        return PatchResult(name, "not_found" if not hits else "located", desc, stage=3,
                           note=f"{len(hits)} SCAN_RESULT handlers match")
    h, cave = hits[0], _cave_base(kc, name)
    odd = [f"{h + o:#x}" for o, old, _new, _n in wlan.EDITS if _u32_or_none(kc, h + o) != old]
    if odd:
        return PatchResult(name, "located", desc, anchor_va=h, stage=3,
                           note="unexpected code at " + ", ".join(odd))
    words = [w if isinstance(w, int) else _b(cave + 4 * i, h + w[1])
             for i, w in enumerate(wlan.CAVE_WORDS)]
    edits = _cave_fill(cave, words, "apple80211 cave")
    edits += [Edit(h + o, old, new if isinstance(new, int) else _b(h + o, cave + 4 * new[1]), note)
              for o, old, new, note in wlan.EDITS]
    return PatchResult(name, "applied", desc, anchor_va=h, stage=3, edits=edits)


def iosurface_planes(kc: KernelCache) -> PatchResult:
    """Stage 3 (Skeuse p28 iosurf_planes): multi-plane (YUV) surfaces in iOS 6's layout.

    IOSurfaceClient::get_info lists each plane in 0x1c bytes; iOS 6 reads 0x28 (a pointer to the
    surface's shared page, the same 0x1c bytes, 4 bytes of padding). Unpatched, every
    IOSurfaceGet...OfPlane call returns nonsense: camera and video buffers are unusable.
    """
    name = "iosurface_planes"
    desc = "IOSurfaceClient::get_info: 0x28-byte plane entries (camera and video buffers)"
    hits = _find_sig(kc, [cam.PLANES[0], 0x91006D29, 0x91018C2A])      # ldr planes; +0x1b; out+0x63
    if len(hits) != 1:
        return PatchResult(name, "not_found" if not hits else "located", desc, stage=3,
                           note=f"{len(hits)} plane loops match")
    cave = _cave_base(kc, name)
    return PatchResult(name, "applied", desc, anchor_va=hits[0], stage=3,
                       edits=_cave_fill(cave, list(cam.PLANES), "planes cave")
                       + [Edit(hits[0], cam.PLANES[0], _b(hits[0], cave), "ldr planes -> cave")])


def iosurface_scaler(kc: KernelCache) -> PatchResult:
    """Stage 3 (Skeuse p28 iosurf_accel + p29): let iOS 6 use the hardware scaler.

    iOS 6 scales a surface with selector 4 and a 0x68-byte request (selector 0, 0x38 bytes, for
    VideoToolbox). iOS 10 moved that to selector 1 with 0xc8 bytes, put a filter setting on 4 and
    dropped 0, so the camera preview is never drawn. The cave converts the requests.
    """
    name = "iosurface_scaler"
    desc = "IOSurfaceAccelerator: iOS 6 scaling requests on selectors 0 and 4 (camera preview)"
    seg = next((s for s in kc.segments if s.name == "__PLK_DATA_CONST"), None)
    hits = []
    if seg is not None:
        blob = bytes(kc.data[seg.fileoff:seg.fileoff + seg.filesize])
        i = blob.find(struct.pack("<QQQ", 3, 0xC8, 0))          # selector 1: flags, size in, size out
        while i >= 0:
            row = i - 0x18                                      # rows: object, fn, adj, flags, in, out
            if i % 8 == 0 and row >= 0x30 and row + 0xC0 <= len(blob):
                r0, r1, r4 = (struct.unpack_from("<6Q", blob, row + d) for d in (-0x30, 0, 0x90))
                if (r0[0] == r1[0] == r4[0] == 0 and r0[3:5] == (3, 0xFFFFFFFF) and r4[3:5] == (3, 0x20)
                        and all(_seg_of(kc, r[1]) == "__PLK_TEXT_EXEC" for r in (r0, r1, r4))):
                    hits.append((seg.vmaddr + row, r0[1], r1[1], r4[1]))
            i = blob.find(struct.pack("<QQQ", 3, 0xC8, 0), i + 8)
    if len(hits) != 1:
        return PatchResult(name, "not_found" if not hits else "located", desc, stage=3,
                           note=f"{len(hits)} method tables match")
    table, transfer, user, set_filter = hits[0]
    want = ((transfer, 0x52BC0000), (transfer + 4, 0x728058E0),      # selector 0: unsupported
            (user + 0x40, cam.ACCEL[0]), (user + 0x44, 0x54000101),  # cmp x19, #0xc8; b.ne bad
            (user + 0x60, 0x140001E1),                               # tail call: the real transform
            (user + 0x8C, 0xD10083BF), (set_filter, cam.ACCEL[46]))  # epilogue; stp x22, x21
    odd = [f"{va:#x}" for va, w in want if _u32_or_none(kc, va) != w]
    if odd:
        return PatchResult(name, "located", desc, anchor_va=table, stage=3,
                           note="unexpected code at " + ", ".join(odd))
    to = {"native": user + 0x48, "bad_size": user + 0x64, "transform": user + 0x60 + 4 * 0x1E1,
          "epilogue": user + 0x8C, "user_transform": user, "set_filter+4": set_filter + 4}
    cave = _cave_base(kc, name)
    words = [w if isinstance(w, int) else {"b": _b, "bl": _bl}[w[0]](cave + 4 * i, to[w[1]])
             for i, w in enumerate(cam.ACCEL)]
    return PatchResult(name, "applied", desc, anchor_va=table, stage=3,
                       edits=_cave_fill(cave, words, "scaler cave") + [
                           Edit(user + 0x40, cam.ACCEL[0], _b(user + 0x40, cave), "size check -> cave"),
                           Edit(set_filter, cam.ACCEL[46], _b(set_filter, cave + 4 * cam.SEL4), "selector 4 -> cave"),
                           Edit(transfer, 0x52BC0000, _b(transfer, cave + 4 * cam.SEL0), "selector 0 -> cave"),
                           Edit(table + 0x90 + 0x20, 0x20, 0xFFFFFFFF, "selector 4: any input size")])


def file_protection_accept(kc: KernelCache) -> PatchResult:
    """Stage 3: accept a file protection class on our unencrypted data volume.

    iOS 6 apps ask for one (fcntl F_SETPROTECTIONCLASS, SQLITE_OPEN_FILEPROTECTION_*) and
    give up when it fails: twitterd aborts, protected Core Data stores do not open. HFS's
    cp_vnode_setclass refuses them all when the volume is not mounted with protection:

        bl   vfs_flags
        tbnz w0, #7, protected      ; MNT_CPROTECT
        mov  w23, #ENOTSUP          -> mov w23, #0

    The class is not stored and nothing gets encrypted, as before.
    """
    name = "file_protection_accept"
    desc = "accept (and ignore) file protection classes on an unencrypted volume"
    hits = [va for va in _find_word(kc, 0x528005B7)              # mov w23, #0x2d
            if (_u32_or_none(kc, va - 4) or 0) & 0xFFF8001F == 0x37380000    # tbnz w0, #7
            and (_u32_or_none(kc, va - 8) or 0) >> 26 == 0x25]               # bl
    if len(hits) != 1:
        return PatchResult(name, "located" if hits else "not_found", desc, stage=3,
                           note=f"{len(hits)} matches")
    return PatchResult(name, "applied", desc, anchor_va=hits[0], stage=3,
                       edits=[Edit(hits[0], 0x528005B7, 0x52800017, "ENOTSUP -> 0")])


def madvise_inner(kc: KernelCache) -> PatchResult:
    """Stage 3: `madvise` may only give back 16 KB pages that lie inside the request.

    iOS 6's malloc returns free memory in 4 KB steps (MADV_FREE, MADV_FREE_REUSABLE). The kernel rounds the range
    outward to 16 KB, so up to 12 KB of live data next to it are given back too and read as zeros once memory runs
    short: heap damage in unrelated services. After its argument checks madvise holds the address in x8, the size
    in x2 and the VM behaviour in w3 (6 free, 8 reusable). For those two the cave rounds inward; an empty range is
    a success that does nothing.
    """
    name = "madvise_inner"
    desc = "madvise: never give back memory next to a 4 KB request"
    sig = [0xA9400828, 0xF100011F, 0xFA400844, 0x321F0129, 0x7A471920, 0x540001C0, 0xA9BF7BFD]
    s = _find_sig(kc, sig)
    if len(s) != 1:
        return PatchResult(name, "located" if s else "not_found", desc, stage=3, note=f"{len(s)} matches")
    hook = s[0] + 0x18                      # stp x29,x30,[sp,#-0x10]!
    base = _cave_base(kc, name)
    cave = [
        0x7100187F, 0x7A481864,             # w3 == 6 || w3 == 8 ?
        0x54000141,                         # b.ne out
        0x8B020109,                         # add x9,x8,x2          end
        0x91400D08, 0x913FFD08, 0x9272C508, # x8 = (x8 + 0x3fff) & ~0x3fff
        0x9272C529,                         # x9 &= ~0x3fff
        0xEB080122, 0x54000068,             # subs x2,x9,x8 ; b.hi out
        0x52800000, 0xD65F03C0,             # return 0
        0xA9BF7BFD,                         # out: stp x29,x30,[sp,#-0x10]!
        _b(base + 0x34, hook + 4),
    ]
    return PatchResult(name, "applied", desc, anchor_va=hook, stage=3, note=f"cave @ {base:#x}",
                       edits=[Edit(hook, 0xA9BF7BFD, _b(hook, base), "stp -> B madvise cave")]
                       + _cave_fill(base, cave, "madvise cave"))


def battery_smooth(kc: KernelCache) -> PatchResult:
    """Stage 3: let the battery level move by at most 1% a minute.

    The iPod has no gas gauge ("pmu-measured"), so AppleARMPMUCharger guesses the level from the voltage. A busy
    moment lowers the voltage of a worn battery and the charger raises it, and near the middle of its table 3 mV are
    1%. Apple's own limiter is skipped in this mode: the level falls at once, keeps the lowest value while unplugged
    and jumps when plugged in. The edits:

      * the lowest value is no longer kept as the measured level;
      * the level goes through the limiter: 1% every 60 s, only down on battery and only up with the charger. In the
        first two minutes after a start it follows the measurement, so that a bad first one does not stay;
      * the limiter always gets its step of 1%, which depended on an option;
      * the first level comes from a measurement, not from iBoot's `boot-voltage`: that was 65535 after a DFU start
        and counted as 100%.
    """
    name = "battery_smooth"
    desc = "battery level: at most 1% a minute, not every change of the voltage"
    keep = _find_sig(kc, [0xB943CA68, 0x360801A8, 0x710002BF, 0x1A9F17E9])   # ldr w8,[x19,#0x3c8]; tbz w8,#1
    pmu = _find_sig(kc, [0x394DB668, 0x34000228, 0xF941E268, 0xBD401100])    # ldrb w8,[x19,#0x36d]; cbz w8
    step = _find_sig(kc, [0x36280094, 0x52A78468, 0x729AE148, 0xB9000EE8])   # tbz w20,#5 ; w8 = 0.01f ; str
    boot = _find_sig(kc, [0xB40000C0, 0xF9400008, 0xF9406908, 0xD63F0100,    # cbz x0,none ; x0->getBytesNoCopy()
                          0xB9400002, 0x14000002, 0x52800002, 0x320003E1])   # ldr w2,[x0] ; b ; none: mov w2,#0
    found = [len(x) for x in (keep, pmu, step, boot)]
    if found != [1] * 4:
        return PatchResult(name, "located" if any(found) else "not_found", desc, stage=3, note=f"{found} matches")
    start = pmu[0] + 8
    old = [_u32_or_none(kc, start + 4 * i) for i in range(16)]
    call, clock = pmu[0] - 0xF4, step[0] - 8                    # earlier `bl externalConnected`, `bl uptime`
    connected, uptime = _u32_or_none(kc, call) or 0, _u32_or_none(kc, clock) or 0
    if (connected >> 26 != 0x25 or _u32_or_none(kc, call - 4) != 0xAA1303E0     # mov x0,x19
            or _u32_or_none(kc, call + 4) != 0xF80042DF                         # stur xzr,[x22,#4]
            or uptime >> 26 != 0x25 or _u32_or_none(kc, clock + 4) != 0xF90012E0    # str x0,[x23,#0x20]
            or old[10] != 0x350007A9 or old[15] != 0x14000038):                 # cbnz w9,out ; b out
        return PatchResult(name, "located", desc, anchor_va=pmu[0], stage=3, note="unexpected code around it")
    out = start + 4 * 15 + 4 * 0x38
    new = [
        _bl(start, _bl_target(uptime, clock)),
        0xF101E01F, 0x4EAA1D4B, 0x54000163,  # x0 < 120 s ? s11 = level, done
        0xAA1303E0, _bl(start + 20, _bl_target(connected, call)),   # externalConnected()
        0x51000402,                         # sub w2,w0,#1          -1: only down, 0: only up
        0xF941E260, 0xF9400008, 0xF9400D08,  # x0 = the limiter, x8 = its method 3 (level s0, seconds w1, direction w2)
        0x52800781, 0x4EAA1D40, 0xD63F0100,  # w1 = 60 ; s0 = level ; blr x8
        0x4EA01C0B,                         # s11 = result
        0xF941E268, _b(start + 60, out),    # done: x8 = the limiter, which keeps s11 at `out`
    ]
    return PatchResult(name, "applied", desc, anchor_va=pmu[0], stage=3, edits=[
        Edit(keep[0] + 4, 0x360801A8, _b(keep[0] + 4, keep[0] + 0x38), "do not keep the lowest level"),
        Edit(step[0], 0x36280094, NOP, "always a step of 1%"),
        Edit(boot[0], 0xB40000C0, _b(boot[0], boot[0] + 0x18), "measure at boot"),
        *(Edit(start + 4 * i, o, n, "limiter") for i, (o, n) in enumerate(zip(old, new)))])


# Order matters only for display. Stage 3 entries are gated out of the default
# apply() by KernelPatcher.apply(max_stage=...); scan() always reports them.
ALL_PATCHES = (amfi_get_out_of_my_way, cs_enforcement_disable, root_mount_rw,
               bsdthread_register_legacy,
               shared_region_base_arm, posix_spawn_compat, csops_bypass,
               commpage_mirror, mprotect_compat, ustk_align,
               shared_region_map_bypass, cs_kill_bypass, load_machfile_resid,
               machfile_cs_hdr, pthread_t_offset, exec_fat_imgact,
               gettimeofday_compat, mmap_fourk,
               hid_user_access, hid_event_format, amfi_inherit_ipc_ports,
               iokit_mig_props_xml, apple0_exec_path, iosurface_smethods,
               iomfb_compat, applekeystore_sepless, iomfb_scanout,
               sandbox_seatbelt, chroot_shared_region, iosurface_sendright,
               apple80211_ios6, iosurface_planes, iosurface_scaler,
               file_protection_accept, madvise_inner, battery_smooth)


def scan(kc: KernelCache) -> list[PatchResult]:
    return [p(kc) for p in ALL_PATCHES]
