# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
from __future__ import annotations

from dataclasses import dataclass, field

from ..errors import N0irError
from ..parts import Part
from ..sources import Source

# What n0ir may do with a device, each including the ones before it. See CONTRIBUTING.md for the proof each one needs.
STATUSES = {"study": "build its files", "ram": "start it from memory", "install": "install iOS 6 on it",
            "daily": "install iOS 6 on it"}


@dataclass(frozen=True)
class KeyPair:
    iv: str
    key: str


@dataclass(frozen=True)
class Profile:
    """Everything n0ir has to know about one model."""
    name: str
    product_type: str
    board: str                  # as in the IPSW's manifest: n102ap
    cpid: int
    bdid: int
    soc: str
    status: str                 # one of STATUSES
    tested: str                 # by whom and when, for this exact model
    kernel: str                 # its entry in kernel/known.py
    page_size: int              # of 32-bit programs under that kernel
    ios10: Source               # the IPSW the kernel, drivers and firmware come from
    ios10_root: str             # its root filesystem
    ticket: Source
    keys: dict[str, KeyPair] = field(hash=False)        # of that IPSW, by component
    parts: tuple[Part, ...]
    extra_args: str = ""        # boot-args this device needs on top of the common ones
    without: tuple[str, ...] = ()       # stock iOS 6 files that do harm on this model, besides ios6.REMOVED
    replug: bool = False        # its DFU mode is unreliable: check every step, send again, ask for the cable (A7)

    @property
    def from_ios10(self) -> tuple[str, ...]:
        """The files and folders needed from its iOS 10 system."""
        return tuple(rel for p in self.parts for rel in p.from_ios10 + p.for_tools)

    @property
    def jailbreaks(self) -> bool:
        """n0ir_tweakfix rewrites tweaks for 16 KB pages, which would be wrong with 4 KB ones."""
        return self.page_size == 0x4000

    def reached(self, status: str) -> bool:
        order = list(STATUSES)
        return order.index(self.status) >= order.index(status)

    def need(self, status: str) -> None:
        """Raise unless the device was proven far enough for this."""
        if not self.reached(status):
            raise N0irError(f"n0ir cannot {STATUSES[status]} yet: {self.product_type} is at "
                            f"\"{self.status}\". CONTRIBUTING.md says what is missing.")
