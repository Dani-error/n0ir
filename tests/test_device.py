# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Tests for device-serial identification across boot modes.

Regression: PongoOS advertises the same CPID/BDID/ECID serial as DFU, so a
device in PongoOS must be identified (not reported as 'unknown'). This serial
format is the one a real iPod7,1 returned in PongoOS.
"""
import os
import subprocess
import tempfile
import time
import unittest
from unittest import mock

from n0ir import checkm8, device, devices, dfu, toolchain, usb
from n0ir.device import Device, _identify, _parse_serial, Mode
from n0ir.errors import DeviceError, ExploitError, USBError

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
    @mock.patch.object(device.usb, "enumerate_apple", return_value=[(0x12A8, "a" * 40)])
    @mock.patch.object(device.toolchain, "find", return_value="/usr/bin/ideviceinfo")
    @mock.patch.object(device.subprocess, "run")
    def test_detect_reads_product_type(self, run, _find, _enumerate):
        run.side_effect = [subprocess.CompletedProcess([], 0, stdout=text, stderr="") for text in ("iPod7,1\n", "6.1.4\n")]

        d = device.detect()

        self.assertEqual(d.mode, Mode.NORMAL)
        self.assertEqual(d.product_type, "iPod7,1")
        self.assertIs(d.target, devices.IPOD7_1)
        self.assertEqual(d.describe(), "iPod7,1 in normal (booted iOS)")
        self.assertEqual(d.version, "6.1.4")
        self.assertEqual([c.args[0] for c in run.call_args_list],
                         [["/usr/bin/ideviceinfo", "-u", "a" * 40, "-k", key] for key in ("ProductType", "ProductVersion")])

    @mock.patch.object(device.usb, "enumerate_apple", return_value=[(0x12A8, "a" * 40)])
    @mock.patch.object(device.toolchain, "find", return_value=None)
    def test_missing_ideviceinfo_explains_how_to_enable_model_detection(self, _find, _enumerate):
        d = device.detect()

        self.assertEqual(d.mode, Mode.NORMAL)
        self.assertIsNone(d.target)
        self.assertIn("libimobiledevice", d.identity_warning)

    @mock.patch.object(device.usb, "enumerate_apple", return_value=[(0x12A8, "a" * 40)])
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


class TestSeveralDevices(unittest.TestCase):
    PHONE = Device(Mode.NORMAL, target=devices.IPHONE6_1, product_type="iPhone6,1", version="6.1.4", raw="a" * 40)

    def plug(self, *found):
        for patch in (mock.patch.object(device.usb, "enumerate_apple", return_value=list(found)),
                      mock.patch.object(device, "_identify_normal", return_value=self.PHONE)):
            patch.start()
            self.addCleanup(patch.stop)

    def test_a_boot_mode_goes_first_and_accessories_are_left_out(self):
        self.plug((0x12A8, "a" * 40), (0x024F, "keyboard"), (device.usb.PID_DFU, DFU_SERIAL))
        self.assertEqual([d.mode for d in device.detect_all()], [Mode.DFU, Mode.NORMAL])
        device._identify_normal.reset_mock()
        self.assertIs(device.detect().target, devices.IPOD7_1)
        device._identify_normal.assert_not_called()

    def test_ssh_never_takes_another_device(self):
        self.plug((0x12A8, "a" * 40), (device.usb.PID_DFU, DFU_SERIAL))
        self.assertEqual(device.running(devices.IPHONE6_1).raw, "a" * 40)
        with self.assertRaisesRegex(DeviceError, "iPod7,1 is not connected with iOS running; connected: iPhone6,1"):
            device.running(devices.IPOD7_1)


class TestOnlyTheChosenModel(unittest.TestCase):
    IPOD = Device(Mode.NORMAL, target=devices.IPOD7_1, product_type="iPod7,1")
    IPOD_DFU = Device(Mode.DFU, target=devices.IPOD7_1, cpid=0x7000, bdid=0x10)
    PHONE = Device(Mode.NORMAL, target=devices.IPHONE6_1, product_type="iPhone6,1")
    PHONE_DFU = Device(Mode.DFU, target=devices.IPHONE6_1, cpid=0x8960, bdid=0)

    def only(self, *found):
        with mock.patch.object(device, "detect_all", return_value=list(found)):
            device.only(devices.IPHONE6_1)

    def test_the_right_one_or_none_may_go_on(self):
        for found in ((), (self.PHONE,), (self.PHONE_DFU,), (self.PHONE, self.IPOD), (self.PHONE_DFU, self.IPOD), (Device(Mode.NORMAL),)):
            self.only(*found)

    def test_another_one_stops(self):
        for found in ((self.IPOD,), (self.IPOD_DFU,), (self.IPOD_DFU, self.PHONE)):
            with self.assertRaisesRegex(DeviceError, "STOP: iPod7,1 is connected, not iPhone6,1"):
                self.only(*found)
        with self.assertRaisesRegex(DeviceError, "chip 0x8010"):
            self.only(Device(Mode.DFU, cpid=0x8010, bdid=0))

    def test_two_in_dfu_stop(self):
        with self.assertRaisesRegex(DeviceError, "more than one"):
            self.only(self.PHONE_DFU, self.IPOD_DFU)

    def test_checkm8_never_runs_on_another_model(self):
        with mock.patch.object(device, "detect_all", return_value=[self.IPOD_DFU]), \
                mock.patch.object(checkm8.dfu, "detect", return_value=self.IPOD_DFU), \
                mock.patch.object(checkm8.toolchain, "run") as run, mock.patch("builtins.print"):
            self.assertRaises(DeviceError, checkm8.pwn, devices.IPHONE6_1)
            self.assertRaises(DeviceError, checkm8.dfu.guide, model=devices.IPHONE6_1)
        run.assert_not_called()


class TestWatch(unittest.TestCase):
    def setUp(self):
        self.usb, self.found = [], []
        for patch in (mock.patch.object(device.usb, "present", side_effect=lambda: list(self.usb)),
                      mock.patch.object(device, "detect_all", side_effect=lambda: list(self.found)),
                      mock.patch.object(device.Watch, "EVERY", 0.01)):
            self.addCleanup(patch.stop)
            patch.start()

    def wait(self, watch):
        end = time.monotonic() + 5
        while time.monotonic() < end:
            if watch.changed():
                return True
            time.sleep(0.005)
        return False

    def test_changes_are_told_once_and_devices_opened_only_then(self):
        with device.Watch() as watch:
            self.assertFalse(watch.changed())
            self.found, self.usb = [Device(Mode.DFU)], [(1, 1, 1)]
            self.assertTrue(self.wait(watch))
            self.assertEqual(watch.devices, [Device(Mode.DFU)])
            asked = device.detect_all.call_count
            time.sleep(0.1)
            self.assertFalse(watch.changed())
            self.assertEqual(device.detect_all.call_count, asked)
            self.found, self.usb = [], []
            self.assertTrue(self.wait(watch))
            self.assertEqual(watch.devices, [])

    def test_a_device_without_a_model_is_asked_again(self):
        self.found, self.usb = [Device(Mode.NORMAL)], [(1, 1, 1)]
        with mock.patch.object(device.Watch, "AGAIN", 0.02), device.Watch() as watch:
            self.found = [Device(Mode.NORMAL, product_type="iPhone6,1")]
            self.assertTrue(self.wait(watch))
            self.assertEqual(watch.devices[0].product_type, "iPhone6,1")

    def test_a_usb_error_changes_nothing(self):
        with device.Watch() as watch:
            device.usb.present.side_effect = USBError("gone")
            time.sleep(0.05)
            self.assertFalse(watch.changed())


class TestCheckm8(unittest.TestCase):
    """gaster can hang; that must not look like a frozen n0ir, or end the install."""

    def setUp(self):
        self.present = mock.patch.object(usb, "present", return_value=[]).start()
        self.addCleanup(mock.patch.stopall)

    def pwn(self, tries, modes):
        """`tries`: 0 = gaster ends, 1 = it hangs, 2 = it is stopped because of recovery mode."""
        ends = [None, subprocess.TimeoutExpired("gaster", checkm8.LIMIT), toolchain.Stopped()]
        with mock.patch.object(checkm8.toolchain, "run", side_effect=[ends[t] for t in tries]) as run, \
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
        self.assertEqual(self.pwn([1, 0], [Mode.DFU, Mode.PWNED_DFU]), (Mode.PWNED_DFU, 2, 0))

    def test_stuck_and_left_dfu(self):
        self.assertEqual(self.pwn([1, 0], [Mode.NONE, Mode.PWNED_DFU]), (Mode.PWNED_DFU, 2, 1))

    def test_recovery_starts_again_and_does_not_count(self):
        """The user puts the device back in DFU every time, so more than the usual three tries are fine."""
        self.assertEqual(self.pwn([2] * 5 + [0], [Mode.RECOVERY] * 5 + [Mode.PWNED_DFU]), (Mode.PWNED_DFU, 6, 5))
        self.assertEqual(self.pwn([0, 0], [Mode.RECOVERY, Mode.PWNED_DFU]), (Mode.PWNED_DFU, 2, 1))      # gaster ended first

    def test_recovery_on_iphone6_1_is_not_waited_for(self):
        a7 = device.by_chip(0x8960, 0)
        self.present.side_effect = [[(usb.PID_RECOVERY, 1, 2)], []]
        with mock.patch.object(checkm8.toolchain, "run", side_effect=[toolchain.Stopped(), None]), \
                mock.patch.object(checkm8, "detect", return_value=Device(Mode.RECOVERY)), \
                mock.patch.object(checkm8, "wait_for", return_value=Device(Mode.PWNED_DFU)) as waited, \
                mock.patch.object(checkm8.dfu, "require_dfu", return_value=Device(Mode.DFU, target=a7)), \
                mock.patch.object(checkm8.dfu, "guide") as guide, mock.patch("builtins.print") as said:
            self.assertIs(checkm8.pwn().mode, Mode.PWNED_DFU)
        self.assertEqual((guide.call_count, waited.call_count), (1, 1))
        self.assertIn("went to recovery mode", " ".join(str(c) for c in said.call_args_list))

    def test_gaster_is_stopped_when_recovery_shows_up(self):
        """With a stand-in that waits for DFU for good, as gaster does."""
        with tempfile.TemporaryDirectory() as folder:
            tool = os.path.join(folder, "gaster")
            with open(tool, "w", encoding="utf-8") as f:
                f.write("#!/bin/sh\n[ \"$1\" = pwn ] || { echo done; exit 0; }\nexec sleep 30\n")
            os.chmod(tool, 0o755)
            self.present.side_effect = [[(usb.PID_DFU, 1, 1)], [], [(usb.PID_RECOVERY, 1, 2)]]
            with mock.patch.dict(os.environ, {toolchain.TOOLS["gaster"].env: tool}):
                start = time.monotonic()
                self.assertRaises(toolchain.Stopped, toolchain.run, "gaster", ["pwn"], timeout=20, stop=checkm8._in_recovery)
                self.assertLess(time.monotonic() - start, 5)
                self.present.side_effect = None
                self.assertRaises(subprocess.TimeoutExpired, toolchain.run, "gaster", ["pwn"], timeout=0.6, stop=checkm8._in_recovery)
                self.assertEqual(toolchain.run("gaster", ["reset"], stop=checkm8._in_recovery).stdout, "done\n")

    def test_a_usb_error_does_not_stop_gaster(self):
        self.present.side_effect = USBError("gone")
        self.assertFalse(checkm8._in_recovery())

    def test_the_guide_does_not_blame_a_failed_try(self):
        """Only recovery mode entered while following the steps means that the buttons were wrong."""
        for modes, blamed in (([Mode.RECOVERY, Mode.RECOVERY, Mode.NONE, Mode.DFU], False),
                              ([Mode.RECOVERY, Mode.NONE, Mode.RECOVERY, Mode.DFU], True)):
            with mock.patch.object(dfu, "detect", side_effect=[Device(m) for m in modes]), \
                    mock.patch.object(dfu.time, "sleep"), mock.patch("builtins.print") as said:
                dfu.guide()
            self.assertEqual("That is recovery mode" in " ".join(str(c) for c in said.call_args_list), blamed)

    def test_always_stuck(self):
        text, runs, guides = self.pwn([1, 1, 1], [Mode.DFU] * 5)
        self.assertIn("still not done", text)
        self.assertEqual((runs, guides), (3, 0))

    def test_linux_without_root_says_why(self):
        with mock.patch.object(checkm8.sys, "platform", "linux"), mock.patch.object(checkm8.os, "geteuid", return_value=1000):
            self.assertIn("sudo", self.pwn([1, 1, 1], [Mode.DFU] * 5)[0])


if __name__ == "__main__":
    unittest.main()
