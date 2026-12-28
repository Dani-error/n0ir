# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
from __future__ import annotations

import os
from dataclasses import dataclass

from .. import console
from .base import Build, Part

CPU_SPEED_TOOL = "usr/libexec/n0ir_clpc"
CPU_SPEED_JOB = "System/Library/LaunchDaemons/com.n0ir.clpc.plist"
GAUGE_TOOL = "usr/libexec/n0ir_gauge"
GAUGE_JOB = "System/Library/LaunchDaemons/com.n0ir.gauge.plist"
THERMAL_TOOL = "usr/libexec/n0ir_thermal"
THERMAL_JOB = "System/Library/LaunchDaemons/com.n0ir.thermal.plist"


@dataclass(frozen=True)
class CpuSpeed(Part):
    """Let the CPU speed follow the load while the screen moves too (see tools/device/system/n0ir_clpc.c)."""

    def add(self, b: Build) -> list[str]:
        if not b.has(CPU_SPEED_TOOL):
            console.warn(f"no {os.path.basename(CPU_SPEED_TOOL)}: the CPU stays slow while the screen moves (`n0ir tools` builds it)")
            return []
        # A job of its own: it needs root, and the UI launcher runs as mobile.
        return [b.program(CPU_SPEED_TOOL), b.plist(CPU_SPEED_JOB, {
            "Label": "com.n0ir.clpc", "RunAtLoad": True,
            "ProgramArguments": ["/" + CPU_SPEED_TOOL, "UIRunningThresholdFPS", "65536000"]})]


@dataclass(frozen=True)
class Thermal(Part):
    """Publish the temperature: without a level iOS 6 never lights the camera LED as a torch (tools/device/system/n0ir_thermal.c)."""

    def add(self, b: Build) -> list[str]:
        return [b.program(THERMAL_TOOL), b.plist(THERMAL_JOB, {
            "Label": "com.n0ir.thermal", "ProgramArguments": ["/" + THERMAL_TOOL], "RunAtLoad": True, "KeepAlive": True})]


@dataclass(frozen=True)
class BatteryGauge(Part):
    """Pass the battery's real level to the charger driver, which only guesses one at boot (see tools/device/system/n0ir_gauge.c)."""

    def add(self, b: Build) -> list[str]:
        return [b.program(GAUGE_TOOL), b.plist(GAUGE_JOB, {
            "Label": "com.n0ir.gauge", "ProgramArguments": ["/" + GAUGE_TOOL, "-s"], "RunAtLoad": True, "KeepAlive": True})]
