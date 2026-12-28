# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""iPod7,1: N102AP, A8."""
from __future__ import annotations

import plistlib

from .. import parts
from ..sources import Source
from .profile import KeyPair, Profile

IOS10 = Source(
    "iPodtouch_10.2.1_14D27_Restore.ipsw", "iOS 10.2.1 for iPod7,1: kernel, drivers and firmware",
    "http://appldnld.apple.com/ios10.2.1/031-96702-20170112-61539B5E-D81D-11E6-A2F4-EA01D55B5B9D/"
    "iPodtouch_10.2.1_14D27_Restore.ipsw",
    2206939384, "dd72f555d6524d2b7aad04b47834e4d6027fb27100830baa1cf13241e5da4324")
TICKET = Source(
    "IM4M8", "a generic ticket for A8 devices, from Legacy iOS Kit",
    "https://github.com/LukeZGD/Legacy-iOS-Kit/raw/20b96068dcc08731016e2494522b78bd87a059ed/resources/sshrd/IM4M8",
    5792, "bc798a6f127d645f7b8d9ac1ddd725e901a9342b1663c11b6ceb60f1ff36f1c5")

# Published keys of that IPSW, documented by the community (The Apple Wiki, Legacy iOS Kit). With them n0ir decrypts the
# bootloaders on the computer. From iOS 10 on Apple only encrypts those: the kernel and device tree need no key.
KEYS = {
    "iBSS": KeyPair("c2c0c416130c01a45507ef6de7de357c",
                    "ac242a344ed64ac3a1cb93255c0c3d7f600ea7a3e918fde6432dfa9aaa9f2012"),
    "iBEC": KeyPair("4c582de73e1b0419d17c92720b391680",
                    "08fea0e7e6cd875915fb000adf66403d2b9ee5c5c8eea6f08b45641ade54fcfe"),
    "iBoot": KeyPair("7d4c65bb8a5007490a5a339d73e408db",
                     "a98612bd924e557223703df772ae51943c21607b22fc7fb27241a62869eb92a7"),
    "LLB": KeyPair("06d42cc33f4760fc8ece8bfb02001539",
                   "8d5a260353405c955954b8b17d9e77746d7f418c08a59cce9e48a87160cf8a00"),
    "SEP": KeyPair("8379cc32a9476799e4166850b02aece4",
                   "94aded296e09cde953d0d5ac432a7983228b26e8d1cc1009d862a22db35cb750"),
}

# Sensor calibration inside iOS 10.2.1's own plug-in: name, offset, size, truncated SHA-256.
# IMX229 is the rear sensor, IMX190 the front one; two module makers each.
CAMERA_SETFILES = (
    ("IMX229_setfile_8521_01XX.bin", 0x8c000, 0xa2a0, "5000ad1a63ec267b"),
    ("IMX229_setfile_8522_01XX.bin", 0x97000, 0xa2a0, "a06f928a5b7286f4"),
    ("IMX190_setfile_1421_01XX.bin", 0x76000, 0xa710, "393aeccfc7d4f273"),
    ("IMX190_setfile_1422_01XX.bin", 0x81000, 0xa710, "84504ac2f0ebbdfc"),
)

# Capabilities iPhone5,1 has and an iPod touch does not (N41AP.plist against N78AP.plist).
IPHONE_ONLY = (
    "3Gvenice", "delay-sleep-for-headset-click", "gps", "hearingaid-audio-equalization",
    "hearingaid-low-energy-audio", "hearingaid-power-reduction", "hiccough-interval",
    "location-reminders", "magnetometer", "mms", "personal-hotspot", "proximity-sensor",
    "ringer-switch", "siri-gesture", "sms", "telephony", "telephony-maximum-generation",
    "unified-ipod", "video-stills")


def capabilities(iphone5: bytes) -> bytes:
    """Turn iPhone5,1's capability plist (N41AP) into one for iPod7,1.

    iOS 6 shows or hides phone features by these keys. The result matches iPod5,1's
    own N78AP.plist (6.1.3), except that gas-gauge-battery stays, for the battery percentage.
    The panel is iPhone5,1's (640x1136), so everything about the screen fits as it is.
    """
    pl = plistlib.loads(iphone5)
    caps = pl["capabilities"]
    for key in IPHONE_ONLY:
        caps.pop(key, None)
    caps.update({"device-name": "iPod", "marketing-name": "iPod touch", "piezo-clicker": False})
    # Default home screen: Messages in the dock, FaceTime (MobilePhone's name on an iPod touch) first
    # on the page, no Compass or Nike. Only used until the user has a layout of their own.
    phone, sms = "com.apple.mobilephone", "com.apple.MobileSMS"
    swap = {phone: sms, sms: phone}
    icons = pl["iconState"]

    def convert(items: list) -> list:
        res = []
        for it in items:
            if isinstance(it, dict):
                it = {**it, "iconLists": [convert(page) for page in it["iconLists"]]}
            elif it in ("com.apple.compass", "com.apple.nike"):
                continue
            res.append(it if isinstance(it, dict) else swap.get(it, it))
        return res

    icons["buttonBar"] = convert(icons["buttonBar"])
    icons["iconLists"] = [convert(page) for page in icons["iconLists"]]
    return plistlib.dumps(pl, fmt=plistlib.FMT_BINARY)


IPOD7_1 = Profile(
    name="iPod touch (6th generation)", product_type="iPod7,1", board="n102ap", cpid=0x7000, bdid=0x10, soc="T7000 (Apple A8)",
    status="daily", tested="the maintainer, December 2026",
    kernel="xnu-3789.42.2~1/RELEASE_ARM64_T7000", page_size=0x4000, extra_args="",
    ios10=IOS10, ios10_root="058-66382-028.dmg", ticket=TICKET, keys=KEYS,
    parts=(
        parts.Capabilities("N102AP", capabilities),
        parts.Usb("stdMuxPTPEthValIDA"),
        parts.Touch("usr/share/firmware/multitouch/N102.mtprops"),
        parts.Wifi("usr/share/firmware/wifi/C-4345__s-B1"),
        # Same module maker as the Wi-Fi firmware (vendor u = USI).
        parts.Bluetooth("610d7a6bff211f3c5d3abc39ffb51c930cd0d874", b"Bacchus USI", "BCM4345B1_Bacchus_USI.hcd",
                        calibrated=True),
        parts.BluetoothAudio(),
        parts.Camera("N102", "System/Library/PrivateFrameworks/H6ISPServices.framework/adc-athena.bin.gz", CAMERA_SETFILES),
        # The file this device's driver asks for, despite its name.
        parts.Motion("usr/standalone/firmware/oscar/coremotion-oscar2-iphone7.image"),
        parts.Video(),
        parts.CpuSpeed(),
        parts.Thermal(),
        parts.Gpu(),
    ))
