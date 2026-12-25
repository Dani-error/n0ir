# n0ir - iOS 6 on the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Published firmware decryption keys for the iPod touch 6G.

These IV/key pairs are public facts about Apple's firmware, documented by the
community (The Apple Wiki, Legacy iOS Kit) and recoverable from any device via
the AES engine. They are *not* Apple code. Having them lets n0ir decrypt the
iBSS/iBEC/DeviceTree/kernelcache of a user-supplied IPSW offline, without
putting the device in pwned DFU just to run the AES engine.

Keys are indexed by (build, component).
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class KeyPair:
    iv: str
    key: str


# iPod7,1 (N102AP, T7000). Components: iBSS, iBEC, DeviceTree, KernelCache.
KEYS: dict[str, dict[str, KeyPair]] = {
    # iOS 10.2.1 (14D27, codename Dubois) — host-kernel target for the iOS 6
    # route (Skeuse/retrora1n align on 14D27). In iOS 10 Apple no longer
    # encrypts the Kernelcache, DeviceTree or ramdisks (they are only
    # compressed), so only the bootloaders carry keys; the kernelcache is
    # extracted and decompressed straight from the IPSW with no key.
    "14D27": {
        "iBSS": KeyPair("c2c0c416130c01a45507ef6de7de357c",
                        "ac242a344ed64ac3a1cb93255c0c3d7f600ea7a3e918fde6432dfa9aaa9f2012"),
        "iBEC": KeyPair("4c582de73e1b0419d17c92720b391680",
                        "08fea0e7e6cd875915fb000adf66403d2b9ee5c5c8eea6f08b45641ade54fcfe"),
        "iBoot": KeyPair("7d4c65bb8a5007490a5a339d73e408db",
                         "a98612bd924e557223703df772ae51943c21607b22fc7fb27241a62869eb92a7"),
        "LLB": KeyPair("06d42cc33f4760fc8ece8bfb02001539",
                       "8d5a260353405c955954b8b17d9e77746d7f418c08a59cce9e48a87160cf8a00"),
        "SEP": KeyPair("8379cc32a9476799e4166850b02aece4",
                       "94aded296e09cde953d0d5ac432a7983228b26e8d1cc1009d862a22db35cb750"),
    },
}


def key_for(build: str, component: str) -> KeyPair | None:
    return KEYS.get(build, {}).get(component)
