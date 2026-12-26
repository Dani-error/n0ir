# n0ir - iOS 6 on the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
from __future__ import annotations

import os
import plistlib
from dataclasses import dataclass

from ..errors import N0irError
from .base import Build, Part

WIFI_LOADER = "usr/libexec/n0ir_wifiloader"
WIFI_JOB = "System/Library/LaunchDaemons/com.apple.wifiFirmwareLoader.plist"
CAPTIVE_PLIST = "System/Library/SystemConfiguration/CaptiveNetworkSupport.bundle/Info.plist"


@dataclass(frozen=True)
class Wifi(Part):
    firmware: str       # folder in iOS 10, by chip and revision

    @property
    def from_ios10(self) -> tuple[str, ...]:
        return (self.firmware,)

    def add(self, b: Build) -> list[str]:
        folder = os.path.join(b.ios10 or "", self.firmware)
        names = sorted(n for n in os.listdir(folder) if n.endswith((".trx", ".txt", ".clmb", ".txcb")))
        if not any(n.endswith(".trx") for n in names):
            raise N0irError(f"{folder} holds no Wi-Fi firmware (.trx)")
        done = [b.program(WIFI_LOADER)]
        done += [b.write(f"{self.firmware}/{n}", b.firmware(f"{self.firmware}/{n}")) for n in names]
        # iOS 6's own loader only speaks the iPhone 5's driver protocol.
        job = plistlib.loads(b.stock(WIFI_JOB))
        job["ProgramArguments"] = ["/" + WIFI_LOADER]
        # From Skeuse: this plug-in keeps en0 from becoming the primary network, so nothing
        # resolves. The cost: no automatic login page on public hotspots.
        info = plistlib.loads(b.stock(CAPTIVE_PLIST))
        info["Enabled"] = False
        return [*done, b.plist(WIFI_JOB, job), b.plist(CAPTIVE_PLIST, info)]
