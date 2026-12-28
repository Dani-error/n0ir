# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Boot pipelines on top of checkm8.

Two routes, both starting from pwned DFU:

  send_pongo()   upload a PongoOS image and start it. Needs no APTicket: checkm8
                 loads the image directly. iOS 6 does not need it.

  boot_images()  the classic tethered chain: send a patched iBSS, iBEC,
                 DeviceTree and kernelcache through irecovery and `bootx`. This
                 is how iOS 6 and the installer start. n0ir/images.py makes the
                 images.
"""
from __future__ import annotations

import os
import re
import select
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from enum import Enum

from . import checkm8, console, toolchain
from .device import Mode, detect, only
from .devices import Profile
from .errors import DeviceError, N0irError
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
    ramdisk: str | None = None
    logo: str | None = None

    @classmethod
    def from_dir(cls, folder: str) -> "BootImages":
        """The images `n0ir prepare` left in a folder; ramdisk and logo only if they are there."""
        def at(name: str) -> str:
            return os.path.join(folder, name + ".img4")
        extra = {n: at(f) for n, f in (("ramdisk", "ramdisk"), ("logo", "applelogo")) if os.path.isfile(at(f))}
        return cls(at("iBSS"), at("iBEC"), at("devicetree"), at("kernelcache"), **extra)

    def validate(self) -> None:
        for name in ("ibss", "ibec", "devicetree", "kernelcache"):
            path = getattr(self, name)
            if not path or not os.path.isfile(path):
                raise N0irError(f"boot image missing: {name} ({path!r})")


def boot_images(images: BootImages, device: Profile | None = None) -> None:
    """Send a patched IMG4 chain through irecovery and execute `bootx`.

    Mirrors the standard checkm8 tethered boot: pwn, send iBSS, send iBEC,
    hand over the DeviceTree, optional logo and ramdisk, then the kernel.
    The images are the same for every device; one with `replug` in its profile goes through _boot_replug().
    With `device`, stop when another model is connected: before checkm8, and again before anything is sent.
    """
    images.validate()
    if device:
        only(device)
    dev = detect()
    if dev.mode is not Mode.PWNED_DFU:
        dev = checkm8.pwn(device)
    if device and (dev.cpid, dev.bdid) != (device.cpid, device.bdid):
        hint = f"; for this one, add --device {dev.target.product_type}" if dev.target else ""
        raise DeviceError(f"the connected device is {dev.target.product_type if dev.target else 'another model'}, "
                          f"not {device.product_type}{hint}")
    if device and device.replug:
        console.step("Tethered boot")
        return _boot_replug(images)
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

    if images.ramdisk:
        send(images.ramdisk)
        cmd("ramdisk")

    send(images.kernelcache)
    cmd("bootx")
    console.ok("bootx sent — watch the device screen.")


PACE = 3.0      # seconds before each image/command: the device needs a beat to be ready, or the next upload goes silent


class Sent(Enum):
    """What came of one `irecovery -f`, told by what it printed."""
    DONE = "reached 100%"
    STUCK = "stopped before 100%"
    SILENT = "printed nothing"
    NO_DEVICE = "could not connect to the device"
    FAILED = "failed"


def _upload(path: str, *, stall: float = 3.0, finish: float = 10.0, silence: float = 30.0) -> Sent:
    """Send one file and show the progress. Stops irecovery after `stall` seconds without progress, `finish`
    seconds after 100%, or `silence` seconds without any output."""
    console.info(f"→ {os.path.basename(path)}")
    proc = subprocess.Popen([toolchain.find("irecovery"), "-f", path], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    text, stopped = "", False
    try:
        while True:
            limit = finish if "100.0%" in text else stall if "%" in text else silence
            if not select.select([proc.stdout], [], [], limit)[0]:
                stopped = True
                break
            data = os.read(proc.stdout.fileno(), 4096)
            if not data:
                break
            text += data.decode(errors="replace")
            if done := re.findall(r"([\d.]+)%", text):
                console.progress(os.path.basename(path), float(done[-1]) / 100)
    finally:
        if stopped or proc.poll() is None:
            _stop(proc, wait=0 if stopped else 5)
        proc.stdout.close()
        console.progress_end()
    if "Unable to connect" in text:
        return Sent.NO_DEVICE
    if "100.0%" in text and "ERROR" not in text:
        return Sent.DONE
    if "ERROR" in text:
        return Sent.FAILED
    return Sent.STUCK if "%" in text else Sent.SILENT


def _stop(proc: subprocess.Popen, wait: float) -> None:
    """Let irecovery end by itself for `wait` seconds, then press Ctrl-C, then kill it."""
    for end in (lambda: None, lambda: proc.send_signal(signal.SIGINT), proc.kill):
        end()
        try:
            proc.wait(wait)
            return
        except subprocess.TimeoutExpired:
            wait = 5


def _expect(path: str, *fine: Sent) -> Sent:
    """Send a file; anything but one of the outcomes in `fine` ends the boot."""
    time.sleep(PACE)
    got = _upload(path)
    console.info(f"  irecovery {got.value}")
    if got not in fine:
        raise DeviceError(f"{os.path.basename(path)}: irecovery {got.value}. Hold Home and Power until the logo shows, "
                          "then put the device in DFU mode and start again; nothing on it was changed")
    if got is not Sent.DONE:
        console.info("  That can happen here, going on.")
    return got


def _boot_replug(images: BootImages) -> None:
    """The boot of a device with `replug` in its profile, in the order that worked by hand on iPhone6,1.

    iBSS should go through at once, and then iBEC. When it does not:
      iBEC (gets stuck, is stopped), iBEC (prints nothing), iBSS (goes through), iBEC (cannot connect),
      replug the cable, iBEC (goes through).
    """
    _start_iboot(images)
    deadline = time.monotonic() + 30
    while detect().mode is not Mode.RECOVERY:
        if time.monotonic() > deadline:
            raise DeviceError("iBEC was sent but did not start; put the device in DFU mode and start again")
        time.sleep(0.5)
    console.ok("iBEC is running.")

    if images.logo:
        _expect(images.logo, Sent.DONE)
        _command("setpicture 0x1")
    _expect(images.devicetree, Sent.DONE)
    _command("devicetree")
    if images.ramdisk:
        _expect(images.ramdisk, Sent.DONE)
        _command("ramdisk")
    _expect(images.kernelcache, Sent.DONE)
    time.sleep(PACE)
    console.info("→ bootx")
    try:
        toolchain.run("irecovery", ["-c", "bootx"], timeout=30, check=False)
    except subprocess.TimeoutExpired:
        pass            # the device leaves USB when the kernel starts, maybe before it answers
    console.ok("bootx sent. Watch the device's screen.")


def _start_iboot(images: BootImages) -> None:
    """Returns once iBEC went through."""
    done, stuck, silent, no_device = Sent.DONE, Sent.STUCK, Sent.SILENT, Sent.NO_DEVICE
    _expect(images.ibss, done, silent)
    got = _expect(images.ibec, done, stuck, silent, no_device)
    if got is done:
        return
    if got is not no_device:
        if _expect(images.ibec, done, stuck, silent) is done:
            return
        _expect(images.ibss, done)
        if _expect(images.ibec, done, no_device) is done:
            return
    _ask_replug()
    _expect(images.ibec, done)


def _ask_replug(timeout: float = 60.0) -> None:
    console.warn("Unplug the device and plug it back in. If it is on a USB hub, unplug the hub instead.")
    if sys.stdin.isatty():
        input("  Press Return when it is plugged in again. ")
    deadline = time.monotonic() + timeout
    while detect().mode not in (Mode.DFU, Mode.PWNED_DFU, Mode.RECOVERY):
        if time.monotonic() > deadline:
            raise DeviceError("the device did not come back on USB; put it in DFU mode and start again")
        time.sleep(0.5)


def _command(command: str) -> None:
    time.sleep(PACE)
    console.info(f"→ {command}")
    try:
        proc = toolchain.run("irecovery", ["-c", command], timeout=30, check=False)
        failed = proc.returncode != 0 or "ERROR" in proc.stdout + proc.stderr
    except subprocess.TimeoutExpired:
        failed = True
    if failed:
        raise DeviceError(f"the device did not take the command {command!r}; put it in DFU mode and start again")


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
