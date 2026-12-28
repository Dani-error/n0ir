# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The checkm8 bootrom exploit, via gaster.

checkm8 is a bootrom (read-only) vulnerability: it cannot be patched by Apple
on this hardware and is RAM-only, so a mistake here is recovered by a normal
DFU restore. We drive gaster rather than reimplement the exploit — it is the
reference implementation and already handles the chips n0ir supports.

The flow is: DFU -> `gaster pwn` -> pwned DFU. From pwned DFU we can send a
PongoOS image (see boot.send_pongo) or boot patched images.
"""
from __future__ import annotations

import os
import subprocess
import sys

from . import console, dfu, toolchain
from .device import Device, Mode, detect, wait_for
from .devices import Profile
from .errors import ExploitError

LIMIT = 60      # seconds; a try that works takes 10 to 30
REPLUG_TRIES = 6        # for a device that needs its cable replugged (`replug` in its profile)


def pwn(model: Profile | None = None, *, retries: int = 3) -> Device:
    """Take the device from DFU to pwned DFU with checkm8.

    Idempotent: if the device is already pwned, returns at once. Retries the
    exploit a few times (the bootrom heap groom is probabilistic) before
    giving up with guidance. With `model`, it is never run on another one.
    """
    dev = dfu.require_dfu(model)
    if dev.mode is Mode.PWNED_DFU:
        console.ok("Device is already in pwned DFU.")
        return dev

    if dev.target is None:
        chip = f"chip {dev.cpid:#06x}" if dev.cpid is not None else "unknown chip"
        console.warn(f"n0ir does not know this device ({chip}). Continuing, but this is untested.")

    replug = bool(dev.target and dev.target.replug)
    console.step("Running checkm8 (gaster)")
    if replug:
        retries = max(retries, REPLUG_TRIES)
        console.info(f"This often takes a few tries on {dev.target.product_type}. When gaster stops at {console.BOLD}Stage: PATCH"
                     f"{console.RESET}, unplug the cable and plug it back in quickly.")
    else:
        console.info("This takes up to half a minute. Leave the device plugged in, and don't press its buttons.")
    for attempt in range(1, retries + 1):
        last = ""
        if attempt > 1:
            console.info(f"Attempt {attempt} of {retries}…")
        try:
            # with replug, gaster's own output has to be on the screen while it runs
            toolchain.run("gaster", ["pwn"], timeout=LIMIT, capture=not replug)
        except subprocess.TimeoutExpired:
            last = f"gaster was still not done after {LIMIT} seconds"
            console.warn("checkm8 got stuck, which happens now and then.")
            if not replug and attempt < retries and detect().mode not in (Mode.DFU, Mode.PWNED_DFU):
                dfu.guide(model=model)
        except Exception as exc:  # gaster non-zero / missing
            last = str(exc)
        dev = wait_for(Mode.DFU, timeout=5) if replug else detect()
        if dev.mode is Mode.PWNED_DFU:
            console.ok("checkm8 succeeded — device is in pwned DFU.")
            return dev
        last = last or "gaster reported success but the device is not in pwned DFU"
        if replug and attempt < retries and dev.mode is not Mode.DFU:
            console.warn("The device left DFU mode, which happens when a try fails.")
            dfu.guide(model=model)

    if sys.platform.startswith("linux") and os.geteuid():
        last += ("\n    Over SSH, Linux may not let you use the device's USB. Log in at the PC itself, or run n0ir as root: "
                 "sudo .venv/bin/n0ir boot")
    raise ExploitError(
        "checkm8 did not take after "
        f"{retries} attempts. Unplug and replug the cable, re-enter DFU, and "
        f"retry.\n    Last error: {last}"
    )


def reset() -> None:
    """Ask gaster to reset USB state after the exploit (clears stale pipes)."""
    try:
        toolchain.run("gaster", ["reset"], timeout=30, check=False)
    except Exception:
        pass
