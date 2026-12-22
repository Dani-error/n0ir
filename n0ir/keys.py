# n0ir - checkm8/PongoOS boot framework for the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Published firmware decryption keys for the iPod touch 6G.

These IV/key pairs are public facts about Apple's firmware, documented by the
community (The Apple Wiki, Legacy iOS Kit) and recoverable from any device via
the AES engine. They are *not* Apple code. Having them lets n0ir decrypt the
iBSS/iBEC/DeviceTree/kernelcache of a user-supplied IPSW offline, without
putting the device in pwned DFU just to run the AES engine.

Keys are indexed by (build, component). A missing entry means n0ir falls back
to on-device decryption (gaster) for that component.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class KeyPair:
    iv: str
    key: str


# iPod7,1 (N102AP, T7000). Components: iBSS, iBEC, DeviceTree, KernelCache.
KEYS: dict[str, dict[str, KeyPair]] = {
    # iOS 8.4 (12H143)
    "12H143": {
        "iBSS": KeyPair("ae657a6fe05e35c399da90363525c808",
                        "509894136e811d1c6d3f50e342a38357783fbb344a18ac12bdc410e7a247fd3f"),
        "iBEC": KeyPair("ce9309e17db3797c3cf3bc5b914c710f",
                        "cbf7bc8b442526e2fc71f80830baae7709e4258a85fed8b78885fe463de7cf6f"),
        "DeviceTree": KeyPair("f707efe3f93f9af4ec47512cc1b65fca",
                              "e09938cc0b627476f428f401a147b1894deabfe1da545205bda80de66bea3fdf"),
        "KernelCache": KeyPair("62c8b27866d813de46ff9657c3520de7",
                               "f2037d85ab071ac44a0e081964b37d7504521b3e81bb4234a8a4632ffab8f1c1"),
        "RestoreRamDisk": KeyPair("f9bc7df69942f502ef4156bcfe6341f2",
                                  "c72b57001fba724b58619ae6aea6d13b666e321e87f361c9cb712b9f91bd3105"),
    },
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
    # iOS 8.4.1 (12H321)
    "12H321": {
        "iBEC": KeyPair("da3f74ed0ed87681e48a39469943b842",
                        "c5dda39f60ad3622025e2b7e24d13bcda90806429277c0441cc1510f4a5ebcb4"),
        "DeviceTree": KeyPair("24e089731d6544c0f088eb3071422bed",
                              "056b1050257b5185ee0a2794a3add41007a5fc51c9e6d9911e6c665771c2f6ef"),
        "KernelCache": KeyPair("98e517565260f82e396d5e1e1c937c17",
                               "19782f26e724633aed12a282eea67c2ce25ce9b76b8ed7dbc5798e5495b58995"),
        "iBSS": KeyPair("155c13a85d2a6551052215b607e3c139",
                        "e952961edd439c0f6228833bb938b8f91d3c031f44fc932618a0105a71791486"),
        "RestoreRamDisk": KeyPair("772bdfd5ee7ac2ca39814ee75cfc96bc",
                                  "f530d05d86808e2454384c181a397bfd6abaf8f8367491c9f5addfaf2488e1cc"),
    },
}


def key_for(build: str, component: str) -> KeyPair | None:
    return KEYS.get(build, {}).get(component)
