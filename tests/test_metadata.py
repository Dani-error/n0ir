# n0ir - iOS 6 on the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Tests for keys, targets and BuildManifest/Firmware parsing (no firmware)."""
import os
import plistlib
import tempfile
import unittest

from n0ir import keys, targets, firmware
from n0ir.errors import N0irError


class TestKeys(unittest.TestCase):
    def test_known_key(self):
        kp = keys.key_for("14D27", "iBEC")
        self.assertIsNotNone(kp)
        self.assertEqual(len(bytes.fromhex(kp.iv)), 16)
        self.assertEqual(len(bytes.fromhex(kp.key)), 32)

    def test_unknown_key_is_none(self):
        self.assertIsNone(keys.key_for("99Z999", "KernelCache"))
        self.assertIsNone(keys.key_for("14D27", "NoSuchComponent"))


class TestTargets(unittest.TestCase):
    def test_ipod7_identity(self):
        t = targets.IPOD_TOUCH_6
        self.assertEqual(t.product_type, "iPod7,1")
        self.assertEqual((t.cpid, t.bdid), (0x7000, 0x10))

    def test_lookups(self):
        self.assertIs(targets.by_chip(0x7000, 0x10), targets.IPOD_TOUCH_6)
        self.assertIs(targets.by_product_type("iPod7,1"), targets.IPOD_TOUCH_6)
        self.assertIsNone(targets.by_chip(0x1234, 0x0))
        self.assertIsNone(targets.by_product_type("iPhone0,0"))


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
