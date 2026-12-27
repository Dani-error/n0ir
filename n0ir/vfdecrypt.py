# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Decrypting an old Apple root filesystem image (`encrcdsa` v2) with its published key."""
from __future__ import annotations

import hashlib
import hmac
import os
import struct
from dataclasses import dataclass

from .errors import N0irError

VFDECRYPT_MAGIC = b"encrcdsa"


def _have_crypto() -> bool:
    try:
        from Crypto.Cipher import AES  # noqa: F401
        return True
    except ImportError:
        return False


# ---------------------------------------------------------------- VFDecrypt
@dataclass(frozen=True)
class VFHeader:
    version: int
    blocksize: int
    datasize: int
    dataoffset: int


def read_vfheader(path: str) -> VFHeader:
    """Parse the `encrcdsa` v2 header at the front of an encrypted DMG."""
    with open(path, "rb") as f:
        head = f.read(0x48)
    if head[:8] != VFDECRYPT_MAGIC:
        raise N0irError(
            f"{os.path.basename(path)} is not an encrcdsa v2 DMG "
            f"(magic {head[:8]!r}); is it already decrypted?"
        )
    version, = struct.unpack(">I", head[8:12])
    blocksize, datasize, dataoffset = struct.unpack(">IQQ", head[0x34:0x48])
    return VFHeader(version, blocksize, datasize, dataoffset)


def decrypt_rootfs(dmg: str, key_hex: str, out: str) -> VFHeader:
    """Decrypt an encrcdsa v2 root-fs DMG offline. Returns the parsed header.

    Each `blocksize` chunk is AES-128-CBC decrypted with a per-chunk IV derived
    from the HMAC-SHA1 of the chunk number — the documented VFDecrypt scheme.
    """
    if not _have_crypto():
        raise N0irError(
            "decrypting the iOS 6 image needs pycryptodome (pip install -e .)"
        )
    from Crypto.Cipher import AES

    key = bytes.fromhex(key_hex.strip())
    if len(key) != 36:
        raise N0irError(f"RootFS key must be 72 hex chars (36 bytes); got {len(key)} bytes")
    aes_key, hmac_key = key[:16], key[16:]

    hdr = read_vfheader(dmg)
    with open(dmg, "rb") as fin, open(out, "wb") as fout:
        fin.seek(hdr.dataoffset)
        remaining, chunk = hdr.datasize, 0
        while remaining > 0:
            ct = fin.read(hdr.blocksize)
            if not ct:
                break
            iv = hmac.new(hmac_key, struct.pack(">I", chunk), hashlib.sha1).digest()[:16]
            pt = AES.new(aes_key, AES.MODE_CBC, iv).decrypt(ct)
            fout.write(pt[:min(hdr.blocksize, remaining)])
            remaining -= hdr.blocksize
            chunk += 1
    return hdr
