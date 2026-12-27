# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The devices n0ir knows, one file each."""
from .iphone6_1 import IPHONE6_1
from .ipod7_1 import IPOD7_1
from .profile import KeyPair, Profile

ALL = (IPOD7_1, IPHONE6_1)

__all__ = ["ALL", "IPHONE6_1", "IPOD7_1", "KeyPair", "Profile", "by_chip", "by_product_type"]


def by_chip(cpid: int, bdid: int) -> Profile | None:
    return next((d for d in ALL if (d.cpid, d.bdid) == (cpid, bdid)), None)


def by_product_type(product_type: str) -> Profile | None:
    return next((d for d in ALL if d.product_type == product_type), None)
