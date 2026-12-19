# n0ir - checkm8/PongoOS boot framework for the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Tests for device-serial identification across boot modes.

Regression: PongoOS advertises the same CPID/BDID/ECID serial as DFU, so a
device in PongoOS must be identified (not reported as 'unknown'). This serial
format is the one a real iPod touch 6G returned in PongoOS.
"""
import unittest

from n0ir.device import _identify, _parse_serial, Mode
from n0ir import targets

# Verbatim from the real iPod7,1 in pwned DFU after `gaster pwn`.
PWNED_DFU_SERIAL = ("CPID:7000 CPRV:11 CPFM:03 SCEP:01 BDID:10 "
                    "ECID:0000000000000000 IBFL:1C SRTG:[iBoot-1992.0.0.1.19] PWND:[gaster]")

# Verbatim from a real iPod7,1 in PongoOS (ECID redacted to zeros).
PONGO_SERIAL = "CPID:7000 CPRV:11 CPFM:03 SCEP:01 BDID:10 ECID:0000000000000000 IBFL:3c SRTG:[PongoOS-2.6.2]"
DFU_SERIAL = "CPID:7000 CPRV:11 CPFM:03 SCEP:01 BDID:10 ECID:0000000000000000 IBFL:3c SRTG:[iBoot-2261.30.37]"


class TestIdentify(unittest.TestCase):
    def test_pongo_is_identified(self):
        d = _identify(Mode.PONGO, PONGO_SERIAL)
        self.assertEqual(d.mode, Mode.PONGO)
        self.assertEqual(d.cpid, 0x7000)
        self.assertEqual(d.bdid, 0x10)
        self.assertIs(d.target, targets.IPOD_TOUCH_6)
        self.assertEqual(d.target.product_type, "iPod7,1")

    def test_dfu_is_identified(self):
        d = _identify(Mode.DFU, DFU_SERIAL)
        self.assertEqual(d.cpid, 0x7000)
        self.assertIs(d.target, targets.IPOD_TOUCH_6)
        self.assertEqual(d.srtg, "[iBoot-2261.30.37]")

    def test_unknown_chip_has_no_target(self):
        d = _identify(Mode.DFU, "CPID:8010 BDID:0a ECID:0000000000000000")
        self.assertEqual(d.cpid, 0x8010)
        self.assertIsNone(d.target)

    def test_malformed_serial_is_safe(self):
        d = _identify(Mode.PONGO, "garbage-without-fields")
        self.assertIsNone(d.cpid)
        self.assertIsNone(d.target)
        self.assertEqual(d.mode, Mode.PONGO)


class TestPwndParsing(unittest.TestCase):
    """The PWND tag (gaster/checkm8) must be parsed so pwned DFU is recognised."""

    def test_pwnd_field_captured(self):
        fields = _parse_serial(PWNED_DFU_SERIAL)
        self.assertIn("PWND", fields)              # regression: was dropped
        self.assertEqual(fields["PWND"], "[gaster]")

    def test_plain_dfu_has_no_pwnd(self):
        self.assertNotIn("PWND", _parse_serial(DFU_SERIAL))

    def test_pwned_serial_still_identifies_chip(self):
        d = _identify(Mode.PWNED_DFU, PWNED_DFU_SERIAL)
        self.assertIs(d.target, targets.IPOD_TOUCH_6)


if __name__ == "__main__":
    unittest.main()
