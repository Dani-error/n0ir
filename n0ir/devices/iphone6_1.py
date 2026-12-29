# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""iPhone6,1: N51AP, A7. The first install reached the home screen on 2026-12-27; docs/multi-device.md says what works."""
from __future__ import annotations

import plistlib

from .. import parts
from ..sources import Source
from .profile import KeyPair, Profile

IOS10 = Source(
    "iPhone_4.0_64bit_10.2.1_14D27_Restore.ipsw", "iOS 10.2.1 for iPhone6,1: kernel, drivers and firmware",
    "http://appldnld.apple.com/ios10.2.1/031-96807-20170112-6155686C-D81D-11E6-BDB8-FB01D55B5B9D/"
    "iPhone_4.0_64bit_10.2.1_14D27_Restore.ipsw",
    2343173563, "2411c0dccb0d18476d5fd65e2b2777d0afeaed12f60cc58aa4627f3281d775ec")
TICKET = Source(
    "IM4M7", "a generic ticket for A7 devices, from Legacy iOS Kit",
    "https://github.com/LukeZGD/Legacy-iOS-Kit/raw/20b96068dcc08731016e2494522b78bd87a059ed/resources/sshrd/IM4M7",
    5099, "ccc6974b5e61e5c54159feed8f1fee2119958232bad457c5e74694de46e58e0a")

# Published keys of that IPSW, from Legacy iOS Kit.
KEYS = {
    "iBSS": KeyPair("a0b3ade4371e959ac17548f79c7cfdb8",
                    "f971df001d878c46eb2e33b8b1cc9d9ca9e847ac461e6f08a179483d4313be92"),
    "iBEC": KeyPair("df92023ba7fa380ee3e9a842d2b77df7",
                    "49325a6b90b40006dd5f820538414ae3bfe7a7d8b43d97ffe5799e22987b91c8"),
    "iBoot": KeyPair("320f2b936ad0442fd269ff8eaa28b4f2",
                     "243c3b02305afec28667150ef862b12866fe0ed5ea8a65f89524c52c9796ec23"),
    "LLB": KeyPair("fa62f96819ff8d238cc8d4c780c90248",
                   "d7a663cdc62c48d4ed213d418824aa959e6a723224e9ec84105ee62947a9a94b"),
    "SEP": KeyPair("66dc4d63d35ecde187572dd484535be2",
                   "c7e5e7326f75e92106fdd25877023c7916cbffc4ec6b371142c7abed313649ec"),
}

# Camera calibration files inside iOS 10's H6ISP plug-in: name, offset, size, SHA-256 (truncated). Which one is used
# depends on the sensor and the maker of the module (tools/models/iPhone6,1/camera.h).
CAMERA_SETFILES = (
    ("IMX164_setfile_8121_01XX.bin", 0x6e000, 0x3438, "2c6b68c31f325065"),
    ("IMX164_setfile_8122_01XX.bin", 0x72000, 0x3438, "bf588024ee8df4af"),
    ("IMX149_setfile_8721_01XX.bin", 0xdf000, 0x33d8, "56c60c632d77046b"),
    ("IMX149_setfile_8723_01XX.bin", 0xe3000, 0x33d8, "93317047568626b2"),
    ("OV9760_setfile_4413_02XX.bin", 0x110000, 0x38d0, "c5b0869baff010ed"),
    ("OV9760_setfile_4441_02XX.bin", 0x114000, 0x38d0, "6929547bd5ca27a2"),
    ("OV9762_setfile_7151_01XX.bin", 0xef000, 0xa7f4, "50b41f31f462f2a4"),
    ("OV9762_setfile_7152_01XX.bin", 0xfa000, 0xa7f4, "969fdd8a4ba2299d"),
    ("OV9762_setfile_7153_01XX.bin", 0x105000, 0xa7f4, "6780aef57872b735"),
)


def capabilities(iphone5: bytes) -> bytes:
    """iPhone5,1's list (N41AP) under this phone's name: same screen, same phone features."""
    pl = plistlib.loads(iphone5)
    pl["capabilities"]["marketing-name"] = "iPhone 5s"
    return plistlib.dumps(pl, fmt=plistlib.FMT_BINARY)


IPHONE6_1 = Profile(
    name="iPhone 5s", product_type="iPhone6,1", board="n51ap", cpid=0x8960, bdid=0x00, soc="S5L8960 (Apple A7)",
    status="ram", tested="the maintainer on an A1533, December 2026",
    kernel="xnu-3789.42.2~1/RELEASE_ARM64_S5L8960X", page_size=0x1000,
    extra_args="radar_20804515=0 -use_hwpagesize", replug=True,
    # For another compass chip. It unloads itself, but the sensors' drivers keep pointing into it, and backboardd crashes.
    # Found by the iPhone6,1 port (docs/multi-device.md).
    without=("System/Library/HIDPlugins/CompassPlugIn.plugin",),
    # For deep sleep (docs/multi-device.md). The Touch ID sensor: its driver needs the Secure Enclave, which does not run,
    # and the kernel hangs on the way to sleep. The modem and its USB controller: without firmware it ends every sleep.
    hidden=("arm-io/spi2/mesa", "baseband", "arm-io/usb-complex/usb-ehci0"),
    ios10=IOS10, ios10_root="058-67191-028.dmg", ticket=TICKET, keys=KEYS,
    # Its names for sound, location and motion are in data/ios6_10B350.json.
    parts=(
        parts.Capabilities("N51AP", capabilities),
        parts.Usb("stdMuxPTPEthValIDA"),
        parts.Touch("usr/share/firmware/multitouch/N51.mtprops"),
        parts.Wifi("usr/share/firmware/wifi/43342a0"),
        # The maker of the module is V=m (Murata) in AppleBCMWLANCore's ModuleInfo; TDK and USI modules exist, too.
        parts.Bluetooth("dcd1fcb1ee141995ffe4c593b7fdce9a30b5ab01", b"Chardonnay Murata", "BCM43342A1_Chardonnay_Murata.hcd",
                        calibrated=True),
        parts.BluetoothAudio(),
        parts.Camera("N51", "System/Library/PrivateFrameworks/H6ISPServices.framework/adc-athena.bin.gz", CAMERA_SETFILES),
        # The driver names no file, so the loader sends the default one.
        parts.Motion("usr/standalone/firmware/oscar/CoreMotionOscarFirmware.image"),
        parts.Video(),
        parts.Thermal(),
        parts.BatteryGauge(),
        parts.Gpu(),
        parts.CpuSpeed(),
    ))
