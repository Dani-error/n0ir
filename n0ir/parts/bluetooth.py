# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
from __future__ import annotations

import plistlib
from dataclasses import dataclass

from ..errors import N0irError
from .base import Build, Part

BT_DIR = "private/etc/bluetool"
BLUETOOL = "usr/sbin/BlueTool"
BLUETOOL_JOB = "System/Library/LaunchDaemons/com.apple.BlueTool.plist"
CALIBRATION_LIB = "usr/lib/n0ir_btcal.dylib"
BTSERVER_JOB = "System/Library/LaunchDaemons/com.apple.BTServer.plist"
AUDIO_LIB = "usr/lib/n0ir_btaudio.dylib"
_BT_SLEEP = "bcm -s 0x01,0x00,0x00,0x01,0x01,0x00,0x01,0x00,0x00,0x00,0x00,0x01"


def scripts(hcd: str) -> dict[str, list[str]]:
    """Script sequence from Skeuse: iOS 10's own, with the firmware loaded from a file."""
    return {
        "boot": ["device -D", "wake on", "power off", "msleep 100", "power on", "msleep 100", "hci reset",
                 "bcm -B", "msleep 200", f"bcm -w /etc/bluetool/{hcd}", "msleep 200", "device -s 115200",
                 "msleep 200", "bcm -B", "msleep 200", "hci reset", "bcm -A", "bcm -N", _BT_SLEEP,
                 "msleep 200", "quit"],
        "init": ["quit"],
        "deepsleep": ["device -D -S", "wake on", "hci reset", _BT_SLEEP, "wake off", "quit"],
    }


def bluetooth_firmware(bluetool: bytes, module: bytes) -> bytes:
    """The firmware (.hcd) for one module out of iOS 10's BlueTool.

    An .hcd is a run of HCI commands: WRITE_RAM (4c fc, length, data) and a final LAUNCH_RAM.
    """
    launch = b"\x4e\xfc\x04\xff\xff\xff\xff"
    label = bluetool.find(module)
    while label >= 0:
        # The label sits up to some 4 KB after the first command. The earliest start counts: without its first commands the chip
        # still accepts the rest, but does not run it.
        for start in range(max(0, label - 0x4000), label):
            end = start
            while bluetool[end:end + 2] == b"\x4c\xfc" and end + 2 < len(bluetool):
                end += 3 + bluetool[end + 2]
            if end > label and bluetool[end:end + len(launch)] == launch:
                return bluetool[start:end + len(launch)]
        label = bluetool.find(module, label + 1)
    raise N0irError(f"no {module.decode()} Bluetooth firmware in this BlueTool; it must come from iOS 10.2.1")


@dataclass(frozen=True)
class Bluetooth(Part):
    product_id: str     # /product/product-id in the device tree: iOS 6's BlueTool names its scripts after it
    module: bytes       # the module's label in iOS 10's BlueTool
    hcd: str            # name for the firmware file
    calibrated: bool = False    # iOS 10 runs `bcm -Q` for this chip (see tools/device/system/n0ir_btcal.c)

    @property
    def from_ios10(self) -> tuple[str, ...]:
        return (BLUETOOL,)

    def add(self, b: Build) -> list[str]:
        done = [b.write(f"{BT_DIR}/{self.hcd}", bluetooth_firmware(b.firmware(BLUETOOL), self.module))]
        for name, lines in scripts(self.hcd).items():
            done.append(b.write(f"{BT_DIR}/{self.product_id}.{name}.script", ("\n".join(lines) + "\n").encode()))
        if self.calibrated:
            job = plistlib.loads(b.stock(BLUETOOL_JOB))
            job.setdefault("EnvironmentVariables", {})["DYLD_INSERT_LIBRARIES"] = "/" + CALIBRATION_LIB
            done += [b.program(CALIBRATION_LIB), b.plist(BLUETOOL_JOB, job)]
        return done


@dataclass(frozen=True)
class BluetoothAudio(Part):
    """Sound after a gap, and a hands-free connection that stays (see tools/device/system/n0ir_btaudio.c)."""

    def add(self, b: Build) -> list[str]:
        job = plistlib.loads(b.stock(BTSERVER_JOB))
        job.setdefault("EnvironmentVariables", {})["DYLD_INSERT_LIBRARIES"] = "/" + AUDIO_LIB
        return [b.program(AUDIO_LIB), b.plist(BTSERVER_JOB, job)]
