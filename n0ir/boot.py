# n0ir - checkm8/PongoOS boot framework for the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Boot pipelines on top of checkm8.

Two routes, both starting from pwned DFU:

  send_pongo()   upload a PongoOS image and start it. This is the foundation
                 everything else builds on, and needs no APTicket — checkm8
                 loads the image directly. Dropping to the PongoOS shell is how
                 the iOS 6 bring-up stage will install its kernel-patch module.

  boot_images()  the classic tethered chain: send a patched iBSS, iBEC,
                 DeviceTree and kernelcache through irecovery and `bootx`. This
                 is how a full OS is booted once its images are prepared (the
                 iOS 6 host kernel; see docs/ios6-bringup.md). The image
                 preparation itself (IMG4 stitching, iBoot/kernel patches) is
                 the bring-up work and lives behind a documented BootImages set.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass

from . import checkm8, console, toolchain
from .device import Mode, detect
from .errors import N0irError
from .pongo import Pongo


def send_pongo(image: str, *, start: bool = True) -> None:
    """checkm8 the device if needed, then load a PongoOS image onto it.

    `image` is a raw PongoOS binary (Pongo.bin). After this returns, the device
    is running PongoOS and answerable through the Pongo client.
    """
    if not os.path.isfile(image):
        raise N0irError(f"PongoOS image not found: {image}")

    dev = detect()
    if dev.mode is not Mode.PWNED_DFU:
        checkm8.pwn()

    console.step("Loading PongoOS")
    # gaster can upload and jump to a PongoOS payload in one step.
    toolchain.run("gaster", ["pongo", image], timeout=60)

    # Give the device a moment to re-enumerate as PongoOS.
    for _ in range(20):
        if detect().mode is Mode.PONGO:
            console.ok("PongoOS is up.")
            return
        time.sleep(0.5)
    console.warn("Sent the PongoOS image, but it did not re-enumerate on USB yet.")


@dataclass
class BootImages:
    """The IMG4 files for a tethered boot, in send order.

    Prepared by the bring-up stage (patched and stitched against the device's
    APTicket). Paths point at .img4 files ready for irecovery.
    """
    ibss: str
    ibec: str
    devicetree: str
    kernelcache: str
    trustcache: str | None = None
    ramdisk: str | None = None
    logo: str | None = None

    def validate(self) -> None:
        for name in ("ibss", "ibec", "devicetree", "kernelcache"):
            path = getattr(self, name)
            if not path or not os.path.isfile(path):
                raise N0irError(f"boot image missing: {name} ({path!r})")


def boot_images(images: BootImages) -> None:
    """Send a patched IMG4 chain through irecovery and execute `bootx`.

    Mirrors the standard checkm8 tethered boot: pwn, send iBSS, send iBEC,
    hand over the DeviceTree, optional ramdisk/trustcache, then the kernel.
    """
    images.validate()
    dev = detect()
    if dev.mode is not Mode.PWNED_DFU:
        checkm8.pwn()
    checkm8.reset()

    console.step("Tethered boot")

    def send(path: str) -> None:
        console.info(f"→ {os.path.basename(path)}")
        toolchain.run("irecovery", ["-f", path], timeout=60)

    def cmd(c: str) -> None:
        toolchain.run("irecovery", ["-c", c], timeout=30, check=False)

    send(images.ibss)
    time.sleep(2)
    send(images.ibec)
    # iBEC re-enumerates the device from DFU into Recovery; wait for that before
    # sending the next image (a fixed sleep is too short — the device is briefly
    # off the bus). Mirrors SSHRD_Script / Skeuse, which poll for Recovery here.
    _wait_for_recovery()

    if images.logo:
        send(images.logo)
        cmd("setpicture 0x1")       # 0x0*: from memory; 0x*1: show it now

    send(images.devicetree)
    cmd("devicetree")

    if images.trustcache:
        send(images.trustcache)
        cmd("firmware")
    if images.ramdisk:
        send(images.ramdisk)
        cmd("ramdisk")

    send(images.kernelcache)
    cmd("bootx")
    console.ok("bootx sent — watch the device screen.")


def _wait_for_recovery(timeout: float = 30.0, poll: float = 1.0) -> None:
    """Block until the device re-enumerates into Recovery after iBEC, or time out."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if detect().mode is Mode.RECOVERY:
                return
        except Exception:
            pass
        time.sleep(poll)
    console.warn("iBEC did not come up as Recovery in time; continuing anyway "
                 "(unplug/replug the cable if the next step fails).")
