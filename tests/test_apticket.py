# n0ir - checkm8/PongoOS boot framework for the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Tests for pure-Python IM4M (APTicket) reading and chip validation.

Firmware-free: a synthetic IM4M carries the same manifest tags a real one does
(`CHIP`/`BORD` IA5Strings followed by INTEGERs), so the parser is exercised
without any Apple ticket. The real A8 IM4M (CHIP 0x7000) was validated against
hardware separately via `n0ir prepare`.
"""
import os
import plistlib
import tempfile
import unittest

from n0ir import apticket
from n0ir.errors import N0irError

# Minimal IM4M-shaped blob: SEQUENCE, carries "IM4M", CHIP=0x7000, BORD=0x08.
SYNTH_IM4M = (
    b"\x30\x84\x00\x00\x02\x00"          # SEQUENCE + (bogus but ignored) length
    b"\x16\x04IM4M"                        # the IM4M marker, within the first 64 bytes
    b"\x16\x04CHIP\x02\x02\x70\x00"        # CHIP = 0x7000 (A8 / T7000)
    b"\x16\x04BORD\x02\x01\x08"            # BORD = 0x08
    b"\x16\x04CPRO\x01\x01\xff"            # a trailing property, to be past CHIP
)


def _write(data: bytes) -> str:
    fd, path = tempfile.mkstemp()
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    return path


class TestChipParsing(unittest.TestCase):
    def test_chip_and_board(self):
        self.assertEqual(apticket.chip_id(SYNTH_IM4M), 0x7000)
        self.assertEqual(apticket.board_id(SYNTH_IM4M), 0x08)

    def test_missing_fields_return_none(self):
        self.assertIsNone(apticket.chip_id(b"\x30\x10no tags here IM4M"))

    def test_ensure_for_chip_passes_on_match(self):
        apticket.ensure_for_chip(SYNTH_IM4M, 0x7000)  # no raise

    def test_ensure_for_chip_rejects_mismatch(self):
        with self.assertRaises(N0irError):
            apticket.ensure_for_chip(SYNTH_IM4M, 0x8000)

    def test_ensure_for_chip_override(self):
        apticket.ensure_for_chip(SYNTH_IM4M, 0x8000, allow_mismatch=True)  # no raise


class TestLoad(unittest.TestCase):
    def test_load_raw_im4m(self):
        path = _write(SYNTH_IM4M)
        try:
            self.assertEqual(apticket.load_im4m(path), SYNTH_IM4M)
        finally:
            os.unlink(path)

    def test_load_from_shsh_plist(self):
        blob = plistlib.dumps({"ApImg4Ticket": SYNTH_IM4M, "generator": "0x1111111111111111"})
        path = _write(blob)
        try:
            self.assertEqual(apticket.load_im4m(path), SYNTH_IM4M)
        finally:
            os.unlink(path)

    def test_shsh_without_ticket_errors(self):
        path = _write(plistlib.dumps({"nope": True}))
        try:
            with self.assertRaises(N0irError):
                apticket.load_im4m(path)
        finally:
            os.unlink(path)

    def test_garbage_errors(self):
        path = _write(b"\x00\x01\x02 not a ticket at all")
        try:
            with self.assertRaises(N0irError):
                apticket.load_im4m(path)
        finally:
            os.unlink(path)

    def test_empty_errors(self):
        path = _write(b"")
        try:
            with self.assertRaises(N0irError):
                apticket.load_im4m(path)
        finally:
            os.unlink(path)


if __name__ == "__main__":
    unittest.main()
