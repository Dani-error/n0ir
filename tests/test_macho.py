# n0ir - checkm8/PongoOS boot framework for the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Tests for the arm64 Mach-O parser and verified writer."""
import unittest

from n0ir.errors import N0irError
from n0ir.kernel.macho import KernelCache
from tests import _fixtures as fx


class TestMachO(unittest.TestCase):
    def _kc(self):
        # __DATA at 0x5000 is 4K- but not 16K-aligned, so page-size inference
        # yields 0x1000 (as on the real 4K-paged iOS 8.4 kernel).
        return KernelCache(fx.build_macho([
            ("__TEXT", 0x4000, fx.words(fx.NOP, fx.cbnz_w(8, 0xC), fx.RET)),
            ("__DATA", 0x5000, b"abc\0defgh\0"),
        ]))

    def test_rejects_non_macho(self):
        with self.assertRaises(N0irError):
            KernelCache(b"not a mach-o header at all........")

    def test_segments_and_page_size(self):
        kc = self._kc()
        self.assertEqual([s.name for s in kc.segments], ["__TEXT", "__DATA"])
        self.assertEqual(kc.page_size, 0x1000)

    def test_va_off_roundtrip(self):
        kc = self._kc()
        for va in (0x4000, 0x4008, 0x5000, 0x5009):
            self.assertEqual(kc.off_to_va(kc.va_to_off(va)), va)

    def test_va_out_of_range(self):
        kc = self._kc()
        with self.assertRaises(N0irError):
            kc.va_to_off(0xDEAD0000)

    def test_read_and_u32(self):
        kc = self._kc()
        self.assertEqual(kc.read(0x5000, 3), b"abc")
        self.assertEqual(kc.u32(0x4004), fx.cbnz_w(8, 0xC))

    def test_write_u32_asserts_and_applies(self):
        kc = self._kc()
        old = fx.cbnz_w(8, 0xC)
        kc.write_u32(0x4004, old, 0x14000003, label="t")
        self.assertEqual(kc.u32(0x4004), 0x14000003)

    def test_write_u32_idempotent(self):
        kc = self._kc()
        old = fx.cbnz_w(8, 0xC)
        kc.write_u32(0x4004, old, 0x14000003, label="t")
        kc.write_u32(0x4004, old, 0x14000003, label="t")  # no raise, stays applied
        self.assertEqual(kc.u32(0x4004), 0x14000003)

    def test_write_u32_wrong_original_raises(self):
        kc = self._kc()
        with self.assertRaises(N0irError):
            kc.write_u32(0x4004, 0x11111111, 0x14000003, label="t")

    def test_output_reflects_writes(self):
        kc = self._kc()
        kc.write_u32(0x4004, fx.cbnz_w(8, 0xC), 0x14000003, label="t")
        kc2 = KernelCache(kc.output())
        self.assertEqual(kc2.u32(0x4004), 0x14000003)


if __name__ == "__main__":
    unittest.main()
