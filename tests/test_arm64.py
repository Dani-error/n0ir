# n0ir - checkm8/PongoOS boot framework for the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Tests for the AArch64 decoders and the string cross-reference engine."""
import unittest

from n0ir.kernel import arm64
from n0ir.kernel.macho import KernelCache
from tests import _fixtures as fx


class TestDecoders(unittest.TestCase):
    def test_adrp(self):
        w = fx.adrp(0x100000, 3, 0x1C5000)
        self.assertEqual(arm64.decode_adrp(w, 0x100000), (3, 0x1C5000))

    def test_adr(self):
        w = fx.adr(0x4000, 0, 0x4321)
        self.assertEqual(arm64.decode_adr(w, 0x4000), (0, 0x4321))
        self.assertIsNone(arm64.decode_adr(fx.adrp(0, 0, 0), 0))

    def test_add_imm(self):
        w = fx.add_imm(8, 8, 0x889)
        self.assertEqual(arm64.decode_add_imm(w), (8, 8, 0x889))

    def test_cb_to_branch_preserves_offset(self):
        # (helper lives in patches, but the encoding property is tested here)
        from n0ir.kernel.patches import _cb_to_branch
        self.assertEqual(_cb_to_branch(fx.cbz_x(8, 0xD18)), 0x14000346)
        self.assertEqual(_cb_to_branch(fx.cbnz_w(8, 0xC)), 0x14000003)


class TestXref(unittest.TestCase):
    """A string in __DATA referenced by ADR and by ADRP+ADD from __TEXT."""

    def _kc(self, ref_insns, str_va=0x8040):
        text = fx.words(*ref_insns)
        data = b"\0" * (str_va - 0x8000) + b"amfi_get_out_of_my_way\0"
        return KernelCache(fx.build_macho([
            ("__TEXT", 0x4000, text),
            ("__DATA", 0x8000, data),
        ]))

    def test_find_cstring(self):
        kc = self._kc([fx.NOP])
        self.assertEqual(kc.read(arm64.find_cstring(kc, b"amfi_get_out_of_my_way"), 4), b"amfi")
        self.assertIsNone(arm64.find_cstring(kc, b"not-present"))

    def test_find_cstring_prefix(self):
        kc = KernelCache(fx.build_macho([
            ("__TEXT", 0x4000, fx.words(fx.RET)),
            ("__DATA", 0x8000, b'"mount_common(): mount of %s failed\0'),
        ]))
        self.assertEqual(arm64.find_cstring_prefix(kc, b'"mount_common(): mount of'), 0x8000)
        # whole-string find fails on a prefix; prefix find succeeds
        self.assertIsNone(arm64.find_cstring(kc, b'"mount_common(): mount of'))

    def test_xref_via_adr(self):
        # ADR x0, <str> at PC 0x4000
        kc = self._kc([fx.adr(0x4000, 0, 0x8040)])
        va = arm64.find_cstring(kc, b"amfi_get_out_of_my_way")
        self.assertEqual(arm64.xrefs_to_va(kc, va), [0x4000])

    def test_xref_via_adrp_add(self):
        # ADRP x8, page(str); ADD x8, x8, #off
        str_va = 0x8040
        kc = self._kc([fx.adrp(0x4000, 8, str_va), fx.add_imm(8, 8, str_va & 0xFFF)])
        va = arm64.find_cstring(kc, b"amfi_get_out_of_my_way")
        self.assertEqual(arm64.xrefs_to_va(kc, va), [0x4000])

    def test_no_xref_when_absent(self):
        kc = self._kc([fx.NOP, fx.RET])
        va = arm64.find_cstring(kc, b"amfi_get_out_of_my_way")
        self.assertEqual(arm64.xrefs_to_va(kc, va), [])


if __name__ == "__main__":
    unittest.main()
