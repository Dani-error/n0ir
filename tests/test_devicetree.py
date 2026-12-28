# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Leaving a driver out through the device tree."""
import struct
import unittest

from n0ir import devices, devicetree
from n0ir.errors import N0irError


def entry(name, *children, **properties):
    """One entry in Apple's layout. The top bits of a length are flags the bootloader reads, not part of it."""
    properties = {"name": name.encode() + b"\0", **properties}
    res = struct.pack("<II", len(properties), len(children))
    for key, value in properties.items():
        res += key.encode().ljust(32, b"\0") + struct.pack("<I", len(value) | 0x80000000) + value.ljust(len(value) + 3 & ~3, b"\0")
    return res + b"".join(children)


TREE = entry("device-tree",
             entry("arm-io", entry("spi2", entry("mesa", compatible=b"biosensor,mesa\0"), compatible=b"spi-1,samsung\0"),
                   entry("vxe", compatible=b"vxe,one\0vxe,two\0")),
             entry("buttons", compatible=b"buttons\0"))


class DeviceTreeTests(unittest.TestCase):
    def test_paths(self):
        self.assertEqual([path for path, _ in devicetree.entries(TREE)],
                         ["", "arm-io", "arm-io/spi2", "arm-io/spi2/mesa", "arm-io/vxe", "buttons"])

    def test_hides_only_the_named_entry(self):
        res = devicetree.hide(TREE, ("arm-io/spi2/mesa",))
        self.assertEqual(res, TREE.replace(b"biosensor,mesa", b"#iosensor,mesa").replace(b"mesa\0\0\0\0", b"#esa\0\0\0\0"))

    def test_every_name_of_an_entry(self):
        self.assertIn(b"#xe,one\0#xe,two\0", devicetree.hide(TREE, ("arm-io/vxe",)))

    def test_a_driver_that_knows_the_name_or_type(self):
        tree = entry("device-tree", entry("modem", device_type=b"modem\0", compatible=b"modem,one\0"))
        self.assertNotIn(b"modem", devicetree.hide(tree, ("modem",)))

    def test_nothing_to_hide(self):
        self.assertEqual(devicetree.hide(TREE, ()), TREE)

    def test_a_wrong_path_is_an_error(self):
        for path in ("arm-io/spi3/mesa", "arm-io"):     # missing, and without a driver
            with self.assertRaises(N0irError):
                devicetree.hide(TREE, (path,))

    def test_profiles(self):
        self.assertEqual(devices.IPHONE6_1.hidden, ("arm-io/spi2/mesa", "baseband", "arm-io/usb-complex/usb-ehci0"))
        self.assertEqual(devices.IPOD7_1.hidden, ())


if __name__ == "__main__":
    unittest.main()
