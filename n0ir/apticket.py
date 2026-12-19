# n0ir - checkm8/PongoOS boot framework for the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""APTicket (IM4M) handling for the tethered boot.

A checkm8 tethered boot stitches each IMG4 image to an IM4M (the "APTicket", an
Apple-signed manifest). On a pwned device the signature and personalisation are
not enforced — gaster's patched SecureROM and iBoot64Patcher's patched iBoot/iBEC
skip those checks — so a **generic per-chip IM4M** boots any device of that chip.
This is the standard approach of Legacy iOS Kit / SSHRD_Script / Skeuse, and it
is why n0ir needs neither saved SHSH blobs for the (long-unsigned) target version
nor a forged ticket: a signed ticket cannot be generated locally, and it does not
need to be.

This module reads an IM4M from either form the user has:

  * a raw IM4M file (already just the manifest bytes, e.g. Legacy iOS Kit's
    ``resources/sshrd/IM4M8`` for A8), or
  * an ``.shsh``/``.shsh2`` blob, whose ``ApImg4Ticket`` value *is* the IM4M.

Both are handled in pure Python (no img4tool), and the IM4M's CHIP field is
checked against the target so a wrong-chip ticket is caught before boot.
"""
from __future__ import annotations

import plistlib

from .errors import N0irError

# IA5String(len=4) "CHIP" / "BORD" — the manifest property tags we read.
_CHIP = b"\x16\x04CHIP"
_BORD = b"\x16\x04BORD"


def load_im4m(path: str) -> bytes:
    """Return the raw IM4M bytes from a raw-IM4M file or an SHSH/SHSH2 blob."""
    with open(path, "rb") as f:
        data = f.read()
    if not data:
        raise N0irError(f"empty ticket file: {path}")

    # An SHSH blob is a plist; its ApImg4Ticket value is the IM4M.
    if data.lstrip()[:1] in (b"<", b"b"):  # XML "<?xml"/"<plist", or binary "bplist"
        try:
            plist = plistlib.loads(data)
        except Exception:
            plist = None
        if isinstance(plist, dict):
            ticket = plist.get("ApImg4Ticket")
            if not ticket:
                raise N0irError(f"SHSH blob has no ApImg4Ticket: {path}")
            return bytes(ticket)

    # Otherwise it should already be a bare IM4M: DER SEQUENCE carrying "IM4M".
    if data[:1] == b"\x30" and b"IM4M" in data[:64]:
        return data
    raise N0irError(f"not an IM4M or SHSH blob: {path}")


def _read_tagged_int(data: bytes, tag: bytes) -> int | None:
    """Read the INTEGER that follows a manifest IA5String property tag."""
    i = data.find(tag)
    if i < 0:
        return None
    p = i + len(tag)
    if p >= len(data) or data[p] != 0x02:  # expect an ASN.1 INTEGER next
        return None
    length = data[p + 1]
    if length == 0 or p + 2 + length > len(data):
        return None
    return int.from_bytes(data[p + 2 : p + 2 + length], "big")


def chip_id(im4m: bytes) -> int | None:
    """The CHIP (CPID) the manifest is for, e.g. 0x7000 for A8, or None."""
    return _read_tagged_int(im4m, _CHIP)


def board_id(im4m: bytes) -> int | None:
    """The BORD (board id) the manifest is for, or None."""
    return _read_tagged_int(im4m, _BORD)


def ensure_for_chip(im4m: bytes, cpid: int, *, allow_mismatch: bool = False) -> None:
    """Fail if the IM4M is for a different chip than the target (unless overridden)."""
    chip = chip_id(im4m)
    if chip is None:
        if allow_mismatch:
            return
        raise N0irError(
            "could not read the CHIP field from the IM4M; pass allow_mismatch to use it anyway"
        )
    if chip != cpid and not allow_mismatch:
        raise N0irError(
            f"IM4M is for chip {chip:#06x}, but the target is {cpid:#06x}. "
            f"Use a {cpid:#06x} (A8) IM4M, or override if you are sure."
        )
