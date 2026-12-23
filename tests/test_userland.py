# n0ir - checkm8/PongoOS boot framework for the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Tests for the stage-4 userland binary patches (n0ir/userland.py)."""
import os
import tempfile
import unittest

from n0ir import userland
from n0ir.errors import N0irError

# the four dyld signatures, embedded in filler so offsets are realistic
MAP_SIG = bytes.fromhex("45f0020b002808bfab46")      # ...cmp r0,#0; it eq; mov fp,r5
MKW_SIG = bytes.fromhex("006800680ff035f90446")      # ldr;ldr; bl _vm_protect; mov r4,r0
PROT_SIG = bytes.fromhex("006800680ff0acf80646")     # ldr;ldr; bl _vm_protect; mov r6,r0
SIG_SIG = bytes.fromhex("3d2180680890284616f04bfbb0f1ff3f")  # movs r1,#0x3d; ... bl _fcntl; cmp r0,#-1


def build_dyld(filler=b"\xaa"):
    parts = [filler * 0x40, MAP_SIG, filler * 0x80, MKW_SIG, filler * 0x40, PROT_SIG,
             filler * 0x20, SIG_SIG, filler * 0x20]
    blob = b"".join(parts)
    off = {
        "map": 0x40 + 4,                                   # the cmp within MAP_SIG
        "mkw": 0x40 + len(MAP_SIG) + 0x80 + 4,             # the bl within MKW_SIG
        "prot": 0x40 + len(MAP_SIG) + 0x80 + len(MKW_SIG) + 0x40 + 4,
        "sig": 0x40 + len(MAP_SIG) + 0x80 + len(MKW_SIG) + 0x40 + len(PROT_SIG) + 0x20 + 8,
    }
    return bytearray(blob), off


class TestDyld4kPatch(unittest.TestCase):
    def _write(self, buf):
        fd, path = tempfile.mkstemp(suffix=".dyld")
        os.close(fd)
        with open(path, "wb") as f:
            f.write(buf)
        self.addCleanup(os.remove, path)
        return path

    def test_patches_all_four_sites(self):
        buf, off = build_dyld()
        path = self._write(buf)
        n = userland.patch_dyld_4k(path, quiet=True)
        self.assertEqual(n, 4)
        d = open(path, "rb").read()
        self.assertEqual(d[off["map"]:off["map"] + 2], bytes.fromhex("052d"))      # cmp r5,#5
        self.assertEqual(d[off["mkw"]:off["mkw"] + 4], bytes.fromhex("002000bf"))  # movs r0,#0;nop
        self.assertEqual(d[off["prot"]:off["prot"] + 4], bytes.fromhex("002000bf"))
        self.assertEqual(d[off["sig"]:off["sig"] + 4], bytes.fromhex("4ff00000"))  # mov.w r0,#0

    def test_idempotent(self):
        buf, _ = build_dyld()
        path = self._write(buf)
        self.assertEqual(userland.patch_dyld_4k(path, quiet=True), 4)
        first = open(path, "rb").read()
        self.assertEqual(userland.patch_dyld_4k(path, quiet=True), 0)   # no re-change
        self.assertEqual(open(path, "rb").read(), first)

    def test_two_vm_protect_sites_stay_distinct(self):
        # after patching, both bl sites hold 002000bf; the trailing mov r4/r6 must
        # keep them individually locatable (idempotency relies on it)
        buf, off = build_dyld()
        path = self._write(buf)
        userland.patch_dyld_4k(path, quiet=True)
        d = open(path, "rb").read()
        self.assertNotEqual(off["mkw"], off["prot"])
        self.assertEqual(d[off["mkw"] + 4:off["mkw"] + 6], bytes.fromhex("0446"))
        self.assertEqual(d[off["prot"] + 4:off["prot"] + 6], bytes.fromhex("0646"))

    def test_missing_signature_raises(self):
        path = self._write(bytearray(b"\x00" * 0x200))
        with self.assertRaises(N0irError):
            userland.patch_dyld_4k(path, quiet=True)

    def test_ambiguous_signature_raises(self):
        buf, _ = build_dyld()
        buf += MAP_SIG  # duplicate the mapSegments signature -> not unique
        path = self._write(buf)
        with self.assertRaises(N0irError):
            userland.patch_dyld_4k(path, quiet=True)


if __name__ == "__main__":
    unittest.main()
