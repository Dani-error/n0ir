# n0ir - checkm8/PongoOS boot framework for the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Tests for the stage-4 dyld_shared_cache 16K aligner (n0ir/dsc.py)."""
import os
import struct
import tempfile
import unittest

from n0ir import dsc
from n0ir.errors import N0irError

MAGIC = b"dyld_v1   armv7\x00"


def build_cache(mappings, *, file_size, cs_off=0x1000, slide_off=0x800, slide_sz=0x40):
    """Build a minimal dyld_shared_cache header + padding to file_size.

    mappings: list of (address, size, file_offset, max_prot, init_prot).
    """
    buf = bytearray(file_size)
    buf[0:16] = MAGIC
    mapping_offset = 0x58
    struct.pack_into("<II", buf, 0x10, mapping_offset, len(mappings))
    struct.pack_into("<QQQQ", buf, 0x28, cs_off, 0x100, slide_off, slide_sz)
    for i, (a, s, fo, mx, ip) in enumerate(mappings):
        struct.pack_into("<QQQII", buf, mapping_offset + i * 32, a, s, fo, mx, ip)
    return buf


class TestDscAligner(unittest.TestCase):
    def _write(self, buf):
        fd, path = tempfile.mkstemp(suffix=".cache")
        os.close(fd)
        with open(path, "wb") as f:
            f.write(buf)
        self.addCleanup(os.remove, path)
        return path

    def test_rounds_linkedit_up_to_16k(self):
        # map2 (__LINKEDIT) starts at a 4K (not 16K) boundary, contiguous with map1.
        buf = build_cache([
            (0x30000000, 0x8000, 0x0000, 5, 5),      # __TEXT  16K
            (0x30008000, 0x5000, 0x8000, 3, 3),      # __DATA (rw)  ends 0xd000 (4K)
            (0x3000d000, 0x7000, 0xd000, 1, 1),      # __LINKEDIT (r) misaligned, ends 0x14000
        ], file_size=0x14000)
        path = self._write(buf)
        dsc.align_shared_cache_16k(path, quiet=True)

        with open(path, "rb") as f:
            h = dsc.read_header(f.read(0x100))
        # all mappings now 16K-aligned in both address and file offset
        for m in h.mappings:
            self.assertEqual(m.address % dsc.PAGE16, 0)
            self.assertEqual(m.file_offset % dsc.PAGE16, 0)
        # boundary moved UP 0x3000: __DATA grew to absorb __LINKEDIT's head, so its
        # own live tail stays writable; __LINKEDIT shrank at the front.
        self.assertEqual(h.mappings[1].size, 0x8000)                       # __DATA 0x5000 -> 0x8000
        self.assertEqual(h.mappings[1].init_prot, 3)                       # still writable (union 3|1)
        self.assertEqual((h.mappings[2].address, h.mappings[2].file_offset, h.mappings[2].size),
                         (0x30010000, 0x10000, 0x4000))                    # __LINKEDIT 0x7000 -> 0x4000
        # addr - fileOffset invariant preserved for every mapping
        for m in h.mappings:
            self.assertEqual(m.address - m.file_offset, 0x30000000)
        # slideInfo zeroed; codeSignatureOffset rounded up to 16K at/after EOF
        self.assertEqual((h.slide_offset, h.slide_size), (0, 0))
        self.assertEqual(h.cs_offset % dsc.PAGE16, 0)
        self.assertGreaterEqual(h.cs_offset, 0x14000)

    def test_idempotent(self):
        buf = build_cache([
            (0x30000000, 0x8000, 0x0000, 5, 5),
            (0x30008000, 0x5000, 0x8000, 3, 3),
            (0x3000d000, 0x3000, 0xd000, 1, 1),
        ], file_size=0x10000)
        path = self._write(buf)
        dsc.align_shared_cache_16k(path, quiet=True)
        with open(path, "rb") as f:
            once = f.read(0x100)
        dsc.align_shared_cache_16k(path, quiet=True)
        with open(path, "rb") as f:
            twice = f.read(0x100)
        self.assertEqual(once, twice)

    def test_already_aligned_leaves_mappings(self):
        buf = build_cache([
            (0x30000000, 0x8000, 0x0000, 5, 5),
            (0x30008000, 0x4000, 0x8000, 3, 3),
            (0x3000c000, 0x4000, 0xc000, 1, 1),
        ], file_size=0x10000)
        path = self._write(buf)
        dsc.align_shared_cache_16k(path, quiet=True)
        with open(path, "rb") as f:
            h = dsc.read_header(f.read(0x100))
        self.assertEqual((h.mappings[2].address, h.mappings[2].file_offset), (0x3000c000, 0xc000))
        self.assertEqual((h.slide_offset, h.slide_size), (0, 0))  # still cleared

    def test_rejects_incongruent_mapping(self):
        # address and fileOffset differ mod 16K -> header-only realignment impossible
        buf = build_cache([
            (0x30000000, 0x8000, 0x0000, 5, 5),
            (0x30009000, 0x4000, 0x8000, 3, 3),      # addr%16K=0x1000, foff%16K=0x8000%0x4000=0
        ], file_size=0x10000)
        path = self._write(buf)
        with self.assertRaises(N0irError):
            dsc.align_shared_cache_16k(path, quiet=True)

    def test_rejects_non_cache(self):
        path = self._write(bytearray(b"NOTACACHE" + b"\x00" * 0x100))
        with self.assertRaises(N0irError):
            dsc.align_shared_cache_16k(path, quiet=True)


if __name__ == "__main__":
    unittest.main()
