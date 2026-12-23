# n0ir - checkm8/PongoOS boot framework for the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Stage 4 (phase B): per-binary patches to the iOS 6 armv7 userland.

These adapt individual Mach-O binaries from the extracted iOS 6 tree so they run
under the 16 KB-page iOS 10.2.1 kernel. Each patch is anchored by a unique byte
signature in the target file (and asserts the original bytes), so it validates
that it is editing the expected 6.1.3 binary rather than trusting a hardcoded
offset. Thumb-2, little-endian.
"""
from __future__ import annotations

from dataclasses import dataclass

from . import console
from .errors import N0irError

# Thumb-2 encodings used below.
_CMP_R0_0 = bytes.fromhex("0028")      # cmp r0, #0
_CMP_R5_5 = bytes.fromhex("052d")      # cmp r5, #5
_RET0_NOP = bytes.fromhex("002000bf")  # movs r0, #0 ; nop  (vm_protect -> KERN_SUCCESS)


@dataclass
class BinPatch:
    name: str
    signature: bytes   # unique byte window to locate
    patch_at: int      # offset within the signature to overwrite
    old: bytes         # expected bytes at that offset (asserted)
    new: bytes         # replacement (same length as old)
    desc: str


# /usr/lib/dyld (iOS 6.1.3, 10B329, armv7). Skeuse p_dyld_4k, re-derived for our
# build via REA: ImageLoaderMachO::mapSegments keeps PROT_WRITE on every segment
# that is not pure R|X (so 4 KB __DATA/__LINKEDIT sharing a 16 KB page with __TEXT
# are not left read-only), and segMakeWritable / segProtect do not vm_protect the
# shared pages back to read-only after rebasing.
_DYLD_PATCHES = [
    # mapSegments: fp = r5|PROT_WRITE unless segWriteable()==0; change the gate
    # `cmp r0,#0` (then `it eq; moveq fp,r5`) to `cmp r5,#5`, so write is dropped
    # only for a pure R|X segment (r5 == VM_PROT_READ|EXECUTE == 5).
    BinPatch("mapSegments_keep_rw",
             bytes.fromhex("45f0020b002808bfab46"), 4, _CMP_R0_0, _CMP_R5_5,
             "keep PROT_WRITE on non-(R|X) segments sharing a 16K page"),
    # segMakeWritable: bl _vm_protect -> return KERN_SUCCESS without re-protecting.
    # Trailing `mov r4,r0` (4604) keeps the signature unique from segProtect's,
    # which otherwise collapses to identical bytes once both are patched.
    BinPatch("segMakeWritable_vm_protect",
             bytes.fromhex("006800680ff035f90446"), 4, bytes.fromhex("0ff035f9"), _RET0_NOP,
             "skip vm_protect (segment already writable from mapSegments)"),
    # segProtect: bl _vm_protect -> return KERN_SUCCESS so write is not re-stripped.
    # Trailing `mov r6,r0` (4606) keeps the signature unique.
    BinPatch("segProtect_vm_protect",
             bytes.fromhex("006800680ff0acf80646"), 4, bytes.fromhex("0ff0acf8"), _RET0_NOP,
             "do not re-strip PROT_WRITE on shared 16K pages after rebasing"),
    # mapSharedCache: `movs r1,#0x3d` (F_ADDFILESIGS) ; mov r0,r5(fd) ; bl _fcntl ;
    # cmp r0,#-1 ; bne continue. We rewrite the shared cache (dsc.py 16K realign +
    # in-cache patches), which invalidates its embedded CS blob, so the kernel
    # rejects F_ADDFILESIGS (on-device: "code signature for shared cache failed
    # with errno=7") and dyld maps a cache it will not resolve dylibs from ->
    # libSystem.B.dylib "image not found" -> fatal. amfi is off, so replace the
    # `bl _fcntl` with `mov.w r0,#0`: dyld sees signature registration "succeed"
    # and uses the cache normally. (No signature is actually registered; the
    # kernel does not enforce it with amfi_get_out_of_my_way=1.)
    BinPatch("sharedcache_skip_sig",
             bytes.fromhex("3d2180680890284616f04bfbb0f1ff3f"), 8,
             bytes.fromhex("16f04bfb"), bytes.fromhex("4ff00000"),
             "force fcntl(F_ADDFILESIGS) success so dyld accepts the rewritten cache"),
]


def _apply_binpatches(path: str, patches: list[BinPatch], *, quiet: bool) -> int:
    with open(path, "rb") as f:
        data = bytearray(f.read())

    applied = 0
    for p in patches:
        if len(p.old) != len(p.new):
            raise N0irError(f"{p.name}: old/new length mismatch")
        hits = []
        start = 0
        while True:
            i = data.find(p.signature, start)
            if i < 0:
                break
            hits.append(i)
            start = i + 1
        site = None
        if len(hits) == 1:
            site = hits[0] + p.patch_at
        elif len(hits) == 0:
            # maybe already applied: look for the signature with new bytes spliced in
            patched_sig = p.signature[:p.patch_at] + p.new + p.signature[p.patch_at + len(p.new):]
            if data.count(patched_sig) == 1:
                if not quiet:
                    console.info(f"  {p.name}: already applied")
                continue
            raise N0irError(f"{p.name}: signature not found (not the expected 6.1.3 binary?)")
        else:
            raise N0irError(f"{p.name}: signature found {len(hits)} times, not unique")

        cur = bytes(data[site:site + len(p.old)])
        if cur == p.new:
            if not quiet:
                console.info(f"  {p.name}: already applied")
            continue
        if cur != p.old:
            raise N0irError(f"{p.name} @ {site:#x}: unexpected bytes {cur.hex()} "
                            f"(expected {p.old.hex()})")
        data[site:site + len(p.new)] = p.new
        applied += 1
        if not quiet:
            console.info(f"  {p.name} @ {site:#x}: {p.old.hex()} -> {p.new.hex()}  ({p.desc})")

    with open(path, "wb") as f:
        f.write(data)
    return applied


def patch_dyld_4k(path: str, *, quiet: bool = False) -> int:
    """Patch an iOS 6.1.3 /usr/lib/dyld for 16 KB-page XNU. Idempotent.

    Returns the number of sites changed (0 if already fully applied).
    """
    if not quiet:
        console.step("Patching iOS 6 /usr/lib/dyld for 16K pages")
    n = _apply_binpatches(path, _DYLD_PATCHES, quiet=quiet)
    if not quiet:
        console.ok(f"dyld 4K patch complete ({n} site(s) changed)")
    return n
