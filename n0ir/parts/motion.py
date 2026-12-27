# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
from __future__ import annotations

import os
from dataclasses import dataclass

from .base import Build, Part

MOTION_TOOL = "usr/libexec/n0ir_oscar"
MOTION_JOB = "System/Library/LaunchDaemons/com.n0ir.oscar.plist"


@dataclass(frozen=True)
class Motion(Part):
    """Firmware for the motion chip and the job that loads it (see tools/device/system/n0ir_oscar.c)."""
    firmware: str

    @property
    def from_ios10(self) -> tuple[str, ...]:
        return (os.path.dirname(self.firmware),)

    def add(self, b: Build) -> list[str]:
        return [b.program(MOTION_TOOL), b.write(self.firmware, b.firmware(self.firmware)),
                b.plist(MOTION_JOB, {"Label": "com.n0ir.oscar", "RunAtLoad": True, "KeepAlive": True, "ThrottleInterval": 30,
                                     "ProgramArguments": ["/" + MOTION_TOOL]})]
