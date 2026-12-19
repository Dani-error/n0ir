# n0ir - checkm8/PongoOS boot framework for the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Tests for the kernel patch finders, on a synthetic kernel carrying the exact
instruction patterns the real finders key on — no Apple firmware required."""
import struct
import unittest

from n0ir.kernel import KernelPatcher
from n0ir.kernel.macho import KernelCache
from tests import _fixtures as fx

TEXT = 0x4000
DATA = 0x40000
AMFI = b"amfi_get_out_of_my_way\0"
CS = b"cs_enforcement_disable\0"
PANIC = b'"mount_common(): mount of %s filesystem failed\0'


def _data_layout():
    amfi_va = DATA
    cs_va = amfi_va + len(AMFI)
    panic_va = cs_va + len(CS)
    blob = AMFI + CS + PANIC
    return blob, amfi_va, cs_va, panic_va


def _build():
    """A three-function __TEXT with the AMFI, cs_enforcement and mount_common
    patterns, plus a __DATA holding their anchor strings."""
    blob, amfi_va, cs_va, panic_va = _data_layout()
    w = fx.words

    # Function A — AMFI gate: adr x0,amfi ; 6x nop ; cbnz w8,+0xc ; ret
    a = TEXT
    funcA = w(fx.adr(a, 0, amfi_va),
              fx.NOP, fx.NOP, fx.NOP, fx.NOP, fx.NOP, fx.NOP,
              fx.cbnz_w(8, 0xC),              # a+0x1c  <- patched
              fx.RET)
    amfi_gate = a + 0x1C

    # Function B — cs_enforcement: adr x0,cs ; nops ; cbz w0 (arg) ; nop ; cbz w8 (value) ; ret
    b = a + len(funcA)
    funcB = w(fx.adr(b, 0, cs_va),
              fx.NOP, fx.NOP, fx.NOP, fx.NOP,  # b+0x04..0x10
              fx.cbz_w(0, 0x8),                # b+0x14  arg-present guard (Rt=0)
              fx.NOP,                          # b+0x18
              fx.cbz_w(8, 0x8),                # b+0x1c  value guard (Rt=8) <- NOP'd
              fx.RET)
    cs_gate = b + 0x1C

    # Function C — mount_common: adr x8,panic ; and_update ; cbz x8,apply ; nops ; and_rdonly ; ret
    c = b + len(funcB)
    #   c+0x00 adr x8,panic
    #   c+0x04 and w24,w28,#0x10000
    #   c+0x08 cbz x8, (apply = c+0x10)   <- patched to B
    #   c+0x0c nop
    #   c+0x10 nop            (apply block)
    #   c+0x14 and w9,w9,#0xfffffffe   (clears MNT_RDONLY -> pins the block)
    #   c+0x18 ret
    funcC = w(fx.adr(c, 8, panic_va),
              fx.and_update(24, 28),
              fx.cbz_x(8, 0x8),                # target = c+0x10
              fx.NOP,
              fx.NOP,
              fx.and_rdonly(9, 9),
              fx.RET)
    mount_gate = c + 0x08

    text = funcA + funcB + funcC
    img = fx.build_macho([("__TEXT", TEXT, text), ("__DATA", DATA, blob)])
    return img, {"amfi": amfi_gate, "cs": cs_gate, "mount": mount_gate}


class TestPatchFinders(unittest.TestCase):
    def setUp(self):
        self.img, self.sites = _build()
        self.kc = KernelCache(self.img)

    def _by_name(self, results):
        return {r.name: r for r in results}

    def test_all_three_resolve_applied(self):
        res = self._by_name(KernelPatcher(self.img).scan())
        for name in ("amfi_get_out_of_my_way", "cs_enforcement_disable", "root_mount_rw"):
            self.assertEqual(res[name].status, "applied", name)

    def test_amfi_edit(self):
        res = self._by_name(KernelPatcher(self.img).scan())
        e = res["amfi_get_out_of_my_way"].edits[0]
        self.assertEqual(e.va, self.sites["amfi"])
        self.assertEqual(e.old, fx.cbnz_w(8, 0xC))
        self.assertEqual(e.new, 0x14000003)        # B +0xc

    def test_cs_edit_nops_value_guard(self):
        res = self._by_name(KernelPatcher(self.img).scan())
        e = res["cs_enforcement_disable"].edits[0]
        self.assertEqual(e.va, self.sites["cs"])
        self.assertEqual(e.new, fx.NOP)

    def test_mount_edit_targets_cbz(self):
        res = self._by_name(KernelPatcher(self.img).scan())
        e = res["root_mount_rw"].edits[0]
        self.assertEqual(e.va, self.sites["mount"])
        self.assertEqual(e.old, fx.cbz_x(8, 0x8))
        self.assertEqual(e.new & 0xFC000000, 0x14000000)   # unconditional B

    def test_apply_changes_three_words_idempotent(self):
        kp = KernelPatcher(self.img)
        out = kp.apply()
        self.assertEqual(sorted(kp.last_applied),
                         ["amfi_get_out_of_my_way", "cs_enforcement_disable", "root_mount_rw"])
        changed = [i for i in range(0, len(self.img), 4)
                   if self.img[i:i + 4] != out[i:i + 4]]
        self.assertEqual(len(changed), 3)
        self.assertEqual(KernelPatcher(out).apply(), out)   # idempotent

    def test_missing_strings_not_found(self):
        # a kernel with code but none of the anchor strings
        img = fx.build_macho([("__TEXT", TEXT, fx.words(fx.NOP, fx.RET)),
                              ("__DATA", DATA, b"nothing interesting\0")])
        res = self._by_name(KernelPatcher(img).scan())
        for r in res.values():
            self.assertEqual(r.status, "not_found", r.name)
            self.assertEqual(r.edits, [])

    def test_wrong_kernel_apply_is_safe(self):
        # corrupt the AMFI gate so the finder degrades; apply must not touch it
        buf = bytearray(self.img)
        off = KernelCache(self.img).va_to_off(self.sites["amfi"])
        struct.pack_into("<I", buf, off, 0xDEADBEEF)
        kp = KernelPatcher(bytes(buf))
        out = kp.apply()
        self.assertNotIn("amfi_get_out_of_my_way", kp.last_applied)
        # the corrupted word is left exactly as-is
        self.assertEqual(out[off:off + 4], struct.pack("<I", 0xDEADBEEF))


if __name__ == "__main__":
    unittest.main()
