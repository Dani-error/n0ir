# n0ir - iOS 6 on the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The devices n0ir knows, one file each. For now one: the iPod touch 6G."""
from .ipod7_1 import IPOD_TOUCH_6
from .profile import KeyPair, Profile

ALL = (IPOD_TOUCH_6,)

__all__ = ["ALL", "IPOD_TOUCH_6", "KeyPair", "Profile", "by_chip", "by_product_type"]


def by_chip(cpid: int, bdid: int) -> Profile | None:
    return next((d for d in ALL if (d.cpid, d.bdid) == (cpid, bdid)), None)


def by_product_type(product_type: str) -> Profile | None:
    return next((d for d in ALL if d.product_type == product_type), None)
