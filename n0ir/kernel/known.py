# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The kernels n0ir knows, and where every patch has to be found in them.

The finders in patches.py do not use these addresses. They are the second opinion: a patch that is missing or turns up
somewhere else means the wrong kernel or a broken finder, and such a kernel must not be started.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

BASE = 0xFFFFFFF000000000


@dataclass(frozen=True)
class Known:
    name: str
    sites: dict[str, int]           # patch: address, without BASE
    unused: tuple[str, ...] = ()    # patches this kernel must not get


# These make 4 KB programs run on 16 KB pages. A 4 KB kernel does not need them.
PAGES_16K = ("mmap_fourk", "mprotect_compat", "ustk_align", "load_machfile_resid", "machfile_cs_hdr", "madvise_inner")

# By the version string every kernel carries.
KERNELS = {
    "xnu-3789.42.2~1/RELEASE_ARM64_T7000": Known("iPod7,1, iOS 10.2.1", {
        "amfi_get_out_of_my_way": 0x6514c28, "cs_enforcement_disable": 0x6514c70, "root_mount_rw": 0x71ca6a0,
        "bsdthread_register_legacy": 0x7413cd4, "shared_region_base_arm": 0x73946ec, "posix_spawn_compat": 0x7397688, "csops_bypass":
        0x73a7804, "commpage_mirror": 0x70d78dc, "mprotect_compat": 0x73a2c70, "ustk_align": 0x73959d4, "shared_region_map_bypass":
        0x741dfe8, "cs_kill_bypass": 0x7127cc8, "load_machfile_resid": 0x7409344, "machfile_cs_hdr": 0x7409a68, "pthread_t_offset":
        0x6a911dc, "exec_fat_imgact": 0x739696c, "gettimeofday_compat": 0x73c1478, "mmap_fourk": 0x73a2144, "hid_user_access":
        0x6537918, "hid_event_format": 0x6535a6c, "amfi_inherit_ipc_ports": 0x6515c9c, "iokit_mig_props_xml": 0x716aff8,
        "apple0_exec_path": 0x70564d4, "iosurface_smethods": 0x6efa978, "iomfb_compat": 0x6f76708, "applekeystore_sepless": 0x6a69b00,
        "iomfb_scanout": 0x66cff78, "sandbox_seatbelt": 0x6bbb6c0, "chroot_shared_region": 0x741df54, "iosurface_sendright": 0x6efb440,
        "apple80211_ios6": 0x67d26a8, "iosurface_planes": 0x66cb64c, "iosurface_scaler": 0x6f173c8, "file_protection_accept": 0x6dcd540,
        "madvise_inner": 0x73a2dcc, "battery_boot_voltage": 0x64cf160}),
    # Its battery has a gauge, so the level does not depend on the voltage at boot.
    "xnu-3789.42.2~1/RELEASE_ARM64_S5L8960X": Known("iPhone6,1, iOS 10.2.1", {
        "amfi_get_out_of_my_way": 0x651cc28, "cs_enforcement_disable": 0x651cc70, "root_mount_rw": 0x71be410,
        "bsdthread_register_legacy": 0x7407a44, "shared_region_base_arm": 0x738845c, "posix_spawn_compat": 0x738b3f8, "csops_bypass":
        0x739b574, "commpage_mirror": 0x70cb73c, "shared_region_map_bypass": 0x7411d58, "cs_kill_bypass": 0x711bb28, "pthread_t_offset":
        0x6b601dc, "exec_fat_imgact": 0x738a6dc, "gettimeofday_compat": 0x73b51e8, "hid_user_access": 0x653f918, "hid_event_format":
        0x653da6c, "amfi_inherit_ipc_ports": 0x651dc9c, "iokit_mig_props_xml": 0x715ee58, "apple0_exec_path": 0x704a4e4,
        "iosurface_smethods": 0x6f2d078, "iomfb_compat": 0x6f6b388, "applekeystore_sepless": 0x6b36b00, "iomfb_scanout": 0x6888f78,
        "sandbox_seatbelt": 0x6cbe6c0, "chroot_shared_region": 0x7411cc4, "iosurface_sendright": 0x6f2db40, "apple80211_ios6":
        0x67106a8, "iosurface_planes": 0x688464c, "iosurface_scaler": 0x6f2ed88, "file_protection_accept": 0x6dde540},
        unused=(*PAGES_16K, "battery_boot_voltage")),
}


def version(data: bytes) -> str:
    """Such as xnu-3789.42.2~1/RELEASE_ARM64_T7000, or an empty string."""
    m = re.search(rb"root:(xnu-[\w.~]+/RELEASE_\w+)", data)
    return m[1].decode() if m else ""


def problems(data: bytes, found: list) -> list[str]:
    """What is wrong with the patches found in this kernel; empty when each one is where it belongs."""
    known = KERNELS.get(version(data))
    if known is None:
        return [f"unknown kernel {version(data) or '(no version found)'}"]
    out = []
    for r in found:
        if r.name in known.unused:
            continue
        want = known.sites.get(r.name)
        if r.status != "applied":
            out.append(f"{r.name}: {r.status}" + (f" ({r.note})" if r.note else ""))
        elif want is None:
            out.append(f"{r.name}: no address in known.py")
        elif r.anchor_va != BASE + want:
            out.append(f"{r.name}: at {r.anchor_va:#x}, expected {BASE + want:#x}")
    return out + [f"{n}: no such patch" for n in known.sites if n not in {r.name for r in found}]
