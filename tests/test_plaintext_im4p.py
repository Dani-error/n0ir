# n0ir - checkm8/PongoOS boot framework for the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""From iOS 10 on, Apple ships the kernelcache, DeviceTree and ramdisks
unencrypted (compressed only). n0ir must detect that and extract the plaintext
payload directly, instead of AES-decrypting or falling back to on-device gaster
against a component that has no keybag."""
import os
import tempfile
import unittest

try:
    import pyimg4
    _HAVE_PYIMG4 = True
except ImportError:
    _HAVE_PYIMG4 = False

from n0ir.images import _extract_plaintext_payload, _im4p_is_plaintext


@unittest.skipUnless(_HAVE_PYIMG4, "needs pyimg4 (ships with the [img4] extra)")
class PlaintextIM4PTest(unittest.TestCase):
    def _write_im4p(self, path, payload, fourcc="rdtr"):
        obj = pyimg4.IM4P(fourcc=fourcc, payload=payload)
        with open(path, "wb") as f:
            f.write(obj.output())

    def test_detects_unencrypted_payload(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "dt.im4p")
            self._write_im4p(p, b"a device tree blob " * 64)
            self.assertTrue(_im4p_is_plaintext(p))

    def test_extracts_raw_payload(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "dt.im4p")
            out = os.path.join(d, "dt.raw")
            blob = b"a device tree blob " * 64
            self._write_im4p(p, blob)
            _extract_plaintext_payload(p, out)
            with open(out, "rb") as f:
                self.assertEqual(f.read(), blob)


if __name__ == "__main__":
    unittest.main()
