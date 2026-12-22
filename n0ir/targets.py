# n0ir - checkm8/PongoOS boot framework for the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Known targets and their firmware facts.

n0ir is built for the iPod touch 6G, the cheapest checkm8-able A8 device and
the goal of the project. The table is structured so more A8/A8X boards (iPhone
6/6+, iPad mini 4, iPad Air 2) can be added later: they share the bootrom
exploit path and differ mainly in board id and firmware.

Firmware notes for iPod7,1:
  * checkm8 applies (bootrom, CPID 0x7000 / SoC T7000).
  * Lowest signable restore is iOS 8.4 (12H143): xnu-2784.30.7
    RELEASE_ARM64_T7000, iBoot-2261.30.37. This is the lowest arm64 kernel
    available for the host-kernel iOS 6 route (see docs/ios6-bringup.md).
  * The A8 never shipped a 32-bit-userland iOS, so genuine iOS 6 (armv7)
    requires a patched arm64 host kernel — the hard target, not a given boot.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Firmware:
    version: str
    build: str
    signed: bool          # still signed by Apple's TSS (restorable today)
    kernel: str           # XNU banner, for reference


@dataclass(frozen=True)
class Target:
    key: str
    name: str
    product_type: str     # iPod7,1
    board: str            # n102ap
    cpid: int             # 0x7000
    bdid: int             # 0x00
    soc: str              # T7000 (Apple A8)
    arch: str             # arm64 kernel; armv7/armv7s 32-bit userland capable
    firmwares: tuple[Firmware, ...] = field(default_factory=tuple)

    def lowest_signed(self) -> Firmware | None:
        signed = [f for f in self.firmwares if f.signed]
        return signed[-1] if signed else None


IPOD_TOUCH_6 = Target(
    key="ipod6",
    name="iPod touch (6th generation)",
    product_type="iPod7,1",
    board="n102ap",
    cpid=0x7000,
    bdid=0x10,
    soc="T7000 (Apple A8)",
    arch="arm64",
    firmwares=(
        Firmware("8.4", "12H143", signed=False, kernel="xnu-2784.30.7 RELEASE_ARM64_T7000"),
        Firmware("8.4.1", "12H321", signed=False, kernel="xnu-2784.31~1 RELEASE_ARM64_T7000"),
        # Host-kernel target for the iOS 6 route (Skeuse/retrora1n align on 14D27).
        Firmware("10.2.1", "14D27", signed=False, kernel="xnu-3789.42.2 RELEASE_ARM64_T7000"),
        Firmware("12.5.6", "16H71", signed=False, kernel="xnu-4903.278.70 RELEASE_ARM64_T7000"),
        # Apple's own signing window moves; `n0ir info` reports the live state.
        Firmware("12.5.8", "16H88", signed=True, kernel="xnu-4903.278.70 RELEASE_ARM64_T7000"),
    ),
)

ALL: tuple[Target, ...] = (IPOD_TOUCH_6,)


def by_chip(cpid: int, bdid: int) -> Target | None:
    for t in ALL:
        if t.cpid == cpid and t.bdid == bdid:
            return t
    return None


def by_product_type(pt: str) -> Target | None:
    for t in ALL:
        if t.product_type == pt:
            return t
    return None
