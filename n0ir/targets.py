# n0ir - iOS 6 on the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The devices n0ir knows. For now one: the iPod touch 6G, whatever iOS version it has."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Target:
    name: str
    product_type: str
    board: str
    cpid: int
    bdid: int
    soc: str


IPOD_TOUCH_6 = Target(name="iPod touch (6th generation)", product_type="iPod7,1", board="n102ap",
                      cpid=0x7000, bdid=0x10, soc="T7000 (Apple A8)")
ALL = (IPOD_TOUCH_6,)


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
