# n0ir - checkm8/PongoOS boot framework for the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The checkm8 bootrom exploit, via gaster.

checkm8 is a bootrom (read-only) vulnerability: it cannot be patched by Apple
on this hardware and is RAM-only, so a mistake here is recovered by a normal
DFU restore. We drive gaster rather than reimplement the exploit — it is the
reference implementation and already carries the A8/T7000 heap handling.

The flow is: DFU -> `gaster pwn` -> pwned DFU. From pwned DFU we can send a
PongoOS image (see boot.send_pongo) or boot patched images.
"""
from __future__ import annotations

from . import console, toolchain
from .device import Device, Mode, detect
from .dfu import require_dfu
from .errors import ExploitError


def pwn(*, retries: int = 3) -> Device:
    """Take the device from DFU to pwned DFU with checkm8.

    Idempotent: if the device is already pwned, returns at once. Retries the
    exploit a few times (the A8 bootrom heap groom is probabilistic) before
    giving up with guidance.
    """
    dev = require_dfu()
    if dev.mode is Mode.PWNED_DFU:
        console.ok("Device is already in pwned DFU.")
        return dev

    if dev.target is not None and dev.target.cpid != 0x7000:
        console.warn(
            f"Connected CPID is {dev.cpid:#06x}; n0ir is built and tested for "
            f"the iPod touch 6G (0x7000). Continuing, but behaviour is untested."
        )

    console.step("Running checkm8 (gaster)")
    last = ""
    for attempt in range(1, retries + 1):
        if attempt > 1:
            console.info(f"Attempt {attempt} of {retries}…")
        try:
            toolchain.run("gaster", ["pwn"], timeout=120)
        except Exception as exc:  # gaster non-zero / missing
            last = str(exc)
            continue
        dev = detect()
        if dev.mode is Mode.PWNED_DFU:
            console.ok("checkm8 succeeded — device is in pwned DFU.")
            return dev
        last = "gaster reported success but the device is not in pwned DFU"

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
