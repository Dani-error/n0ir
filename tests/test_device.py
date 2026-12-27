# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Tests for device-serial identification across boot modes.

Regression: PongoOS advertises the same CPID/BDID/ECID serial as DFU, so a
device in PongoOS must be identified (not reported as 'unknown'). This serial
format is the one a real iPod7,1 returned in PongoOS.
"""
import subprocess
import unittest
from unittest import mock

from n0ir import checkm8, device, devices
from n0ir.device import Device, _identify, _parse_serial, Mode
from n0ir.errors import ExploitError

# From a real iPod7,1 in pwned DFU after `gaster pwn` (ECID redacted to zeros).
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
        self.assertIs(d.target, devices.IPOD7_1)
        self.assertEqual(d.target.product_type, "iPod7,1")

    def test_dfu_is_identified(self):
        d = _identify(Mode.DFU, DFU_SERIAL)
        self.assertEqual(d.cpid, 0x7000)
        self.assertIs(d.target, devices.IPOD7_1)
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
        self.assertIs(d.target, devices.IPOD7_1)


class TestNormalModeIdentification(unittest.TestCase):
    @mock.patch.object(device.usb, "enumerate_apple", return_value=[(0x1234, "usb-serial")])
    @mock.patch.object(device.toolchain, "find", return_value="/usr/bin/ideviceinfo")
    @mock.patch.object(device.subprocess, "run")
    def test_detect_reads_product_type(self, run, _find, _enumerate):
        run.return_value = subprocess.CompletedProcess(
            ["ideviceinfo"], 0, stdout="iPod7,1\n", stderr="",
        )

        d = device.detect()

        self.assertEqual(d.mode, Mode.NORMAL)
        self.assertEqual(d.product_type, "iPod7,1")
        self.assertIs(d.target, devices.IPOD7_1)
        self.assertEqual(d.describe(), "iPod7,1 in normal (booted iOS)")
        run.assert_called_once_with(
            ["/usr/bin/ideviceinfo", "-k", "ProductType"],
            capture_output=True, text=True, timeout=5, check=False,
        )

    @mock.patch.object(device.usb, "enumerate_apple", return_value=[(0x1234, "usb-serial")])
    @mock.patch.object(device.toolchain, "find", return_value=None)
    def test_missing_ideviceinfo_explains_how_to_enable_model_detection(self, _find, _enumerate):
        d = device.detect()

        self.assertEqual(d.mode, Mode.NORMAL)
        self.assertIsNone(d.target)
        self.assertIn("libimobiledevice", d.identity_warning)

    @mock.patch.object(device.usb, "enumerate_apple", return_value=[(0x1234, "usb-serial")])
    @mock.patch.object(device.toolchain, "find", return_value="/usr/bin/ideviceinfo")
    @mock.patch.object(device.subprocess, "run")
    def test_unlisted_product_type_is_still_reported(self, run, _find, _enumerate):
        run.return_value = subprocess.CompletedProcess(
            ["ideviceinfo"], 0, stdout="iPhone99,1\n", stderr="",
        )

        d = device.detect()

        self.assertEqual(d.product_type, "iPhone99,1")
        self.assertIsNone(d.target)
        self.assertEqual(d.describe(), "iPhone99,1 in normal (booted iOS)")



class TestCheckm8(unittest.TestCase):
    """gaster can hang; that must not look like a frozen n0ir, or end the install."""

    def pwn(self, tries, modes):
        stuck = subprocess.TimeoutExpired("gaster", checkm8.LIMIT)
        with mock.patch.object(checkm8.toolchain, "run", side_effect=[stuck if t else None for t in tries]) as run, \
                mock.patch.object(checkm8, "detect", side_effect=[Device(m) for m in modes]), \
                mock.patch.object(checkm8.dfu, "require_dfu", return_value=Device(Mode.DFU)), \
                mock.patch.object(checkm8.dfu, "guide") as guide, mock.patch("builtins.print"):
            try:
                return checkm8.pwn().mode, run.call_count, guide.call_count
            except ExploitError as exc:
                return str(exc), run.call_count, guide.call_count

    def test_iphone6_1_shows_gaster_and_gets_more_tries(self):
        a7 = device.by_chip(0x8960, 0)
        with mock.patch.object(checkm8.toolchain, "run") as run, \
                mock.patch.object(checkm8, "wait_for", side_effect=[Device(m) for m in (
                    Mode.DFU, Mode.NORMAL, Mode.DFU, Mode.DFU, Mode.PWNED_DFU)]), \
                mock.patch.object(checkm8.dfu, "require_dfu", return_value=Device(Mode.DFU, target=a7)), \
                mock.patch.object(checkm8.dfu, "guide") as guide, mock.patch("builtins.print"):
            self.assertIs(checkm8.pwn().mode, Mode.PWNED_DFU)
        self.assertEqual((run.call_count, guide.call_count), (5, 1))
        self.assertFalse(run.call_args.kwargs["capture"])

    def test_works_at_once(self):
        self.assertEqual(self.pwn([0], [Mode.PWNED_DFU]), (Mode.PWNED_DFU, 1, 0))

    def test_stuck_then_works(self):
        self.assertEqual(self.pwn([1, 0], [Mode.DFU, Mode.DFU, Mode.PWNED_DFU]), (Mode.PWNED_DFU, 2, 0))

    def test_stuck_and_left_dfu(self):
        self.assertEqual(self.pwn([1, 0], [Mode.RECOVERY, Mode.DFU, Mode.PWNED_DFU]), (Mode.PWNED_DFU, 2, 1))

    def test_always_stuck(self):
        text, runs, guides = self.pwn([1, 1, 1], [Mode.DFU] * 5)
        self.assertIn("still not done", text)
        self.assertEqual((runs, guides), (3, 0))

    def test_linux_without_root_says_why(self):
        with mock.patch.object(checkm8.sys, "platform", "linux"), mock.patch.object(checkm8.os, "geteuid", return_value=1000):
            self.assertIn("sudo", self.pwn([1, 1, 1], [Mode.DFU] * 5)[0])


if __name__ == "__main__":
    unittest.main()
