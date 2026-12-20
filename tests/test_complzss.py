# n0ir - checkm8/PongoOS boot framework for the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The kernelcache complzss layout must match Apple's exactly: a clean
decomp_len (the Mach-O alone) with the trailer re-appended *after* the lzss
stream. Folding the trailer into the stream (a larger decomp_len) produced a
kernel that died before console init — the early-hang bug this guards against."""
import struct
import unittest

try:
    import lzss  # noqa: F401
    _HAVE_LZSS = True
except ImportError:
    _HAVE_LZSS = False

from n0ir.images import _build_complzss, _split_complzss


@unittest.skipUnless(_HAVE_LZSS, "needs the lzss module (ships with the [img4] extra)")
class ComplzssLayoutTest(unittest.TestCase):
    # Compressible, Mach-O-ish payload plus a distinct trailer.
    KERNEL = (b"\xcf\xfa\xed\xfe" + b"n0ir kernelcache body " * 4096)
    TRAILER = b"TRAILER" + bytes(range(256)) * 48  # ~12 KiB, like Apple's 12292

    def test_round_trip(self):
        payload = _build_complzss(self.KERNEL, self.TRAILER)
        kernel, trailer = _split_complzss(payload)
        self.assertEqual(kernel, self.KERNEL)
        self.assertEqual(trailer, self.TRAILER)

    def test_header_is_apple_layout(self):
        payload = _build_complzss(self.KERNEL, self.TRAILER)
        self.assertEqual(payload[:8], b"complzss")
        _adler, dlen, clen, ver = struct.unpack(">IIII", payload[8:24])
        # decomp_len is the Mach-O size, NOT kernel+trailer (the bloat bug).
        self.assertEqual(dlen, len(self.KERNEL))
        self.assertNotEqual(dlen, len(self.KERNEL) + len(self.TRAILER))
        self.assertEqual(ver, 1)
        # Stream starts at 0x180; the trailer sits after comp_len bytes, verbatim.
        self.assertEqual(payload[0x180 + clen:], self.TRAILER)
        self.assertEqual(len(payload), 0x180 + clen + len(self.TRAILER))

    def test_adler_is_over_the_macho_only(self):
        from zlib import adler32
        payload = _build_complzss(self.KERNEL, self.TRAILER)
        adler = struct.unpack(">I", payload[8:12])[0]
        self.assertEqual(adler, adler32(self.KERNEL))

    def test_rejects_non_complzss(self):
        with self.assertRaises(Exception):
            _split_complzss(b"not-a-complzss-payload" + bytes(0x180))


if __name__ == "__main__":
    unittest.main()
