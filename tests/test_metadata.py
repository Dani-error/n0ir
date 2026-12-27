# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Tests for device profiles and BuildManifest/Firmware parsing (no firmware)."""
import dataclasses
import os
import plistlib
import tempfile
import unittest

from n0ir import devices, firmware
from n0ir.devices import IPOD7_1
from n0ir.errors import N0irError
from n0ir.kernel import known


class TestKeys(unittest.TestCase):
    def test_known_key(self):
        kp = IPOD7_1.keys["iBEC"]
        self.assertIsNotNone(kp)
        self.assertEqual(len(bytes.fromhex(kp.iv)), 16)
        self.assertEqual(len(bytes.fromhex(kp.key)), 32)

    def test_unknown_key_is_none(self):
        self.assertIsNone(IPOD7_1.keys.get("NoSuchComponent"))


class TestTargets(unittest.TestCase):
    def test_ipod7_identity(self):
        t = IPOD7_1
        self.assertEqual(t.product_type, "iPod7,1")
        self.assertEqual((t.cpid, t.bdid), (0x7000, 0x10))

    def test_iphone6_1_reached_ram(self):
        a7 = devices.IPHONE6_1
        self.assertEqual(a7.status, "ram")          # installer runs from memory, step 4 done
        self.assertTrue(a7.reached("ram") and not a7.reached("install"))
        self.assertTrue(a7.replug)
        self.assertNotEqual(a7.tested, "nobody yet")

    def test_lookups(self):
        self.assertIs(devices.by_chip(0x7000, 0x10), IPOD7_1)
        self.assertIs(devices.by_product_type("iPod7,1"), IPOD7_1)
        self.assertIs(devices.by_chip(0x8960, 0x00), devices.IPHONE6_1)
        self.assertIsNone(devices.by_chip(0x8960, 0x02))        # iPhone6,2 is another model
        self.assertIsNone(devices.by_chip(0x1234, 0x0))
        self.assertIsNone(devices.by_product_type("iPhone0,0"))


def _manifest_plist() -> bytes:
    return plistlib.dumps({
        "SupportedProductTypes": ["iPod7,1"],
        "BuildIdentities": [
            {   # a non-Erase identity first, to check Erase is preferred
                "Info": {"DeviceClass": "n102ap", "RestoreBehavior": "Update"},
                "ApChipID": "0x7000", "ApBoardID": "0x10",
                "Manifest": {"KernelCache": {"Info": {"Path": "kernelcache.update"}}},
            },
            {
                "Info": {"DeviceClass": "n102ap", "RestoreBehavior": "Erase"},
                "ApChipID": "0x7000", "ApBoardID": "0x10",
                "Manifest": {
                    "iBSS": {"Info": {"Path": "Firmware/dfu/iBSS.n102ap.RELEASE.im4p"}},
                    "KernelCache": {"Info": {"Path": "kernelcache.release.n102"}},
                },
            },
        ],
    })


class TestManifest(unittest.TestCase):
    def test_product_types_and_identity(self):
        m = firmware.BuildManifest(_manifest_plist())
        self.assertEqual(m.product_types, ["iPod7,1"])
        ident = m.identity_for("n102ap")
        self.assertEqual((ident.chip_id, ident.board_id), (0x7000, 0x10))
        # Erase identity is preferred over Update
        self.assertEqual(ident.path("KernelCache"), "kernelcache.release.n102")

    def test_missing_board_raises(self):
        m = firmware.BuildManifest(_manifest_plist())
        with self.assertRaises(N0irError):
            m.identity_for("n000ap")

    def test_missing_component_path_raises(self):
        m = firmware.BuildManifest(_manifest_plist())
        with self.assertRaises(N0irError):
            m.identity_for("n102ap").path("DeviceTree")


class TestStatus(unittest.TestCase):
    def test_a_device_gets_no_more_than_its_status(self):
        IPOD7_1.need("daily")
        for status, allowed in (("study", ["study"]), ("ram", ["study", "ram"]), ("install", ["study", "ram", "install"])):
            device = dataclasses.replace(IPOD7_1, status=status)
            for wanted in devices.profile.STATUSES:
                if wanted in allowed:
                    device.need(wanted)
                else:
                    with self.assertRaises(N0irError):
                        device.need(wanted)

    def test_profiles_fit_their_kernel(self):
        for device in devices.ALL:
            kernel = known.KERNELS[device.kernel]
            self.assertIn(device.status, devices.profile.STATUSES)
            self.assertTrue(device.tested)
            self.assertEqual(bool(kernel.unused), device.page_size == 0x1000, device.name)


class TestFirmwareDir(unittest.TestCase):
    def test_extract_and_build_number(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "BuildManifest.plist"), "wb") as f:
                f.write(_manifest_plist())
            fw = firmware.Firmware(d)
            rel = fw.manifest.identity_for("n102ap").path("KernelCache")
            os.makedirs(os.path.dirname(os.path.join(d, rel)), exist_ok=True)
            with open(os.path.join(d, rel), "wb") as f:
                f.write(b"kernel")
            out = fw.extract("KernelCache", "n102ap", os.path.join(d, "out"))
            self.assertEqual(os.path.basename(out), "kernelcache.release.n102")
            with open(out, "rb") as f:
                self.assertEqual(f.read(), b"kernel")
            self.assertTrue(fw.build)

    def test_missing_source_raises(self):
        with self.assertRaises(N0irError):
            firmware.Firmware("/no/such/firmware")


if __name__ == "__main__":
    unittest.main()
