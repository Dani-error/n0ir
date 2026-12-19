# n0ir - checkm8/PongoOS boot framework for the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Tests for offline VFDecrypt (encrcdsa v2)."""
import hashlib
import hmac
import os
import struct
import tempfile
import unittest

from n0ir.errors import N0irError
from n0ir import rootfs

try:
    from Crypto.Cipher import AES
    HAVE_CRYPTO = True
except ImportError:
    HAVE_CRYPTO = False


def _make_encrcdsa(payload: bytes, key: bytes, blocksize: int = 512) -> bytes:
    """Build a minimal encrcdsa v2 image around `payload` using the VFDecrypt scheme."""
    aes_key, hmac_key = key[:16], key[16:]
    dataoffset = 0x1000
    hdr = bytearray(dataoffset)
    hdr[0:8] = b"encrcdsa"
    struct.pack_into(">I", hdr, 8, 2)
    struct.pack_into(">IQQ", hdr, 0x34, blocksize, len(payload), dataoffset)
    enc = bytearray()
    off = n = 0
    while off < len(payload):
        chunk = payload[off:off + blocksize]
        if len(chunk) < blocksize:
            chunk = chunk + b"\0" * (blocksize - len(chunk))
        iv = hmac.new(hmac_key, struct.pack(">I", n), hashlib.sha1).digest()[:16]
        enc += AES.new(aes_key, AES.MODE_CBC, iv).encrypt(chunk)
        off += blocksize
        n += 1
    return bytes(hdr) + bytes(enc)


class TestVFHeader(unittest.TestCase):
    def test_rejects_non_encrcdsa(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "x.dmg")
            with open(p, "wb") as f:
                f.write(b"not-encrcdsa" + b"\0" * 64)
            with self.assertRaises(N0irError):
                rootfs.read_vfheader(p)

    @unittest.skipUnless(HAVE_CRYPTO, "pycryptodome not installed")
    def test_header_fields(self):
        key = os.urandom(36)
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "x.dmg")
            with open(p, "wb") as f:
                f.write(_make_encrcdsa(b"A" * 2000, key))
            h = rootfs.read_vfheader(p)
            self.assertEqual((h.version, h.blocksize, h.datasize), (2, 512, 2000))


@unittest.skipUnless(HAVE_CRYPTO, "pycryptodome not installed")
class TestVFDecrypt(unittest.TestCase):
    def _roundtrip(self, payload, blocksize=512):
        key = os.urandom(36)
        with tempfile.TemporaryDirectory() as d:
            enc = os.path.join(d, "enc.dmg")
            out = os.path.join(d, "dec.bin")
            with open(enc, "wb") as f:
                f.write(_make_encrcdsa(payload, key, blocksize))
            rootfs.decrypt_rootfs(enc, key.hex(), out, quiet=True)
            with open(out, "rb") as f:
                return f.read()

    def test_roundtrip_block_multiple(self):
        p = os.urandom(512 * 4)
        self.assertEqual(self._roundtrip(p), p)

    def test_roundtrip_with_tail(self):
        p = os.urandom(512 * 3 + 101)      # non-block-multiple tail
        self.assertEqual(self._roundtrip(p), p)

    def test_roundtrip_larger_blocksize(self):
        p = os.urandom(4096 * 2 + 7)
        self.assertEqual(self._roundtrip(p, blocksize=4096), p)

    def test_bad_key_length(self):
        with tempfile.TemporaryDirectory() as d:
            enc = os.path.join(d, "enc.dmg")
            with open(enc, "wb") as f:
                f.write(_make_encrcdsa(b"x" * 600, os.urandom(36)))
            with self.assertRaises(N0irError):
                rootfs.decrypt_rootfs(enc, "aabbcc", os.path.join(d, "o"), quiet=True)


if __name__ == "__main__":
    unittest.main()
