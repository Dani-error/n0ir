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


# ---------------------------------------------------------------- helpers
def _is_cbnz_w(word: int) -> bool:
    """CBNZ Wt (32-bit): opcode 0x34000000 with sf=0, op=1 (bit24)."""
    return (word & 0xFF000000) == 0x35000000


def _cb_to_branch(word: int) -> int:
    """Turn a CBZ/CBNZ Wt,#off into an unconditional B with the same offset."""
    imm19 = (word >> 5) & 0x7FFFF
    return 0x14000000 | (imm19 & 0x3FFFFFF)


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
    """Locate the 'cs_enforcement_disable' boot-arg site.

    The anchor is found reliably; the precise edit (make the kernel honour the
    arg, or force enforcement off) is designed from the surrounding code and
    confirmed on hardware, so it is reported as located rather than written.
    """
    name = "cs_enforcement_disable"
    desc = "code-signing enforcement boot-arg gate"
    sva = arm64.find_cstring(kc, b"cs_enforcement_disable")
    if sva is None:
        return PatchResult(name, "not_found", desc)
    refs = arm64.xrefs_to_va(kc, sva, limit=1)
    return PatchResult(name, "located", desc,
                       anchor_va=refs[0] if refs else sva,
                       note="anchor located; edit pending disassembly + on-device test")


# Order matters only for display.
ALL_PATCHES = (amfi_get_out_of_my_way, cs_enforcement_disable)


def scan(kc: KernelCache) -> list[PatchResult]:
    return [p(kc) for p in ALL_PATCHES]
