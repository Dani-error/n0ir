# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Pure-Python arm64 kernelcache patcher.

The patcher does the mechanical work rigorously — parse the Mach-O, locate
patch sites by string cross-reference, and apply edits that assert their
original bytes — so a wrong kernel or a moved site fails loudly rather than
corrupting the image. Patch semantics (does the patched kernel boot as
intended?) are proven on hardware, not here.

Typical use:
    kp = KernelPatcher(raw_decrypted_kernelcache)
    for r in kp.scan():        # report what resolves
        ...
    patched = kp.apply()       # apply the 'applied'-status patches
"""
from __future__ import annotations

from . import known
from .macho import KernelCache
from ..errors import N0irError
from .patches import PatchResult, scan as _scan, ALL_PATCHES

__all__ = ["KernelPatcher", "KernelCache", "PatchResult"]


class KernelPatcher:
    def __init__(self, raw: bytes):
        self.kc = KernelCache(raw)

    @property
    def page_size(self) -> int:
        return self.kc.page_size

    def scan(self) -> list[PatchResult]:
        """Locate every known patch site, without writing anything."""
        return _scan(self.kc)

    def check(self) -> None:
        """Raise unless this is a known kernel with every patch it needs in its place. Call it before `apply`."""
        wrong = known.problems(bytes(self.kc.data), self.scan())
        if wrong:
            raise N0irError("this kernel cannot be patched safely, so nothing was built:\n    " + "\n    ".join(wrong))

    def apply(self, *, names: set[str] | None = None, max_stage: int = 2) -> bytes:
        """Apply the patches whose edits are resolved. Returns patched bytes.

        Only patches with status 'applied' are written; each edit asserts its
        original word first. `names` restricts to a subset. `max_stage` gates by
        stage (default 2): stage-3 iOS 6 ABI patches are opt-in so the known-good
        stage-2 ramdisk boot is never altered by unproven stage-3 edits.
        """
        applied: list[str] = []
        here = known.KERNELS.get(known.version(bytes(self.kc.data)))
        for result in self.scan():
            if here and result.name in here.unused:
                continue
            if result.status != "applied":
                continue
            if result.stage > max_stage:
                continue
            if names is not None and result.name not in names:
                continue
            for e in result.edits:
                self.kc.write_u32(e.va, e.old, e.new, label=result.name)
            applied.append(result.name)
        self.last_applied = applied
        return self.kc.output()
