# n0ir - iOS 6 on the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The device's name in iOS 6's own lists, its USB entry and its touch settings."""
from __future__ import annotations

import plistlib
from collections.abc import Callable
from dataclasses import dataclass

from .base import Build, Part

USB_PLIST = "System/Library/AppleUSBDevice/USBDeviceConfiguration.plist"
SPRINGBOARD = "System/Library/CoreServices/SpringBoard.app"


@dataclass(frozen=True)
class Capabilities(Part):
    """What the device can do, for SpringBoard. Made from the iPhone 5's list (N41AP)."""
    board: str
    convert: Callable[[bytes], bytes]

    def add(self, b: Build) -> list[str]:
        return [b.write(f"{SPRINGBOARD}/{self.board}.plist", self.convert(b.stock(f"{SPRINGBOARD}/N41AP.plist")))]


@dataclass(frozen=True)
class Usb(Part):
    """USBDeviceConfiguration.plist with the entry this device's tree asks for.

    Without it iOS 6 never starts USB. As in Skeuse, it is a copy of the plain usbmux entry: the
    photo-import interface the name promises needs a service that cannot run on the iOS 10 kernel.
    """
    config: str

    def add(self, b: Build) -> list[str]:
        pl = plistlib.loads(b.stock(USB_PLIST))
        pl["configurations"][self.config] = pl["configurations"]["standardMuxOnly"]
        return [b.plist(USB_PLIST, pl)]


def touch_settings(stock: bytes) -> bytes:
    """The touch settings, with the screen lock not cutting the touch chip's power: iOS 6 does not start
    it again, so touch would be dead after the first sleep. As in Skeuse."""
    pl = plistlib.loads(stock)
    for chip in pl.values():
        if isinstance(chip, dict):
            chip["DisablePowerForUILock"] = True
    return plistlib.dumps(pl, fmt=plistlib.FMT_XML)


@dataclass(frozen=True)
class Touch(Part):
    settings: str       # .mtprops file in iOS 10

    @property
    def from_ios10(self) -> tuple[str, ...]:
        return (self.settings,)

    def add(self, b: Build) -> list[str]:
        return [b.write(self.settings, touch_settings(b.firmware(self.settings)))]
