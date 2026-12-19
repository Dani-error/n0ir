# n0ir - checkm8/PongoOS boot framework for the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The guided DFU-entry wizard.

DFU on the iPod touch 6G uses Home + Power (its only buttons). The timing is
unforgiving, so the wizard counts the user through it and watches USB the whole
time, returning the moment the device appears in DFU — or explaining what to
retry if it does not.
"""
from __future__ import annotations

import time

from . import console
from .device import Device, Mode, detect, wait_for
from .errors import DeviceError

# iPod touch 6G button timing (Home + Power).
_HOLD_BOTH = 8      # seconds holding both
_HOLD_HOME = 8      # seconds holding Home alone after releasing Power


def _countdown(label: str, seconds: int) -> None:
    for remaining in range(seconds, 0, -1):
        console.info(f"\r  {console.BOLD}{label}{console.RESET}  {remaining}s   ")
        # Overwrite in place; detect() between ticks keeps USB state fresh.
        time.sleep(1)
        if detect().mode in (Mode.DFU, Mode.PWNED_DFU):
            return


def guide() -> Device:
    """Walk the user into DFU, returning the Device once it is in DFU mode.

    Returns immediately if the device is already in DFU. Raises DeviceError if
    the device never shows up (so the caller can offer a retry).
    """
    dev = detect()
    if dev.mode in (Mode.DFU, Mode.PWNED_DFU):
        console.ok("Device is already in DFU mode.")
        return dev

    console.step("Entering DFU mode")
    console.info("iPod touch 6G — this uses the Home and Power (top) buttons.")
    console.info("")
    console.info(f"  {console.BOLD}1.{console.RESET} Plug the iPod into this computer.")
    console.info(f"  {console.BOLD}2.{console.RESET} Hold {console.BOLD}Power + Home{console.RESET} together for about 8 seconds.")
    console.info(f"  {console.BOLD}3.{console.RESET} Release {console.BOLD}Power{console.RESET} but keep holding {console.BOLD}Home{console.RESET} for about 8 more.")
    console.info("")
    console.info("The screen stays black in DFU — that is correct. If you see the")
    console.info("Apple logo or a 'connect to iTunes' screen, that is Recovery, not")
    console.info("DFU: let it boot and try again.")
    console.pause("When you are ready, press Enter and start the button sequence")

    console.info("Watching USB for the device…")
    deadline = time.time() + 25
    while time.time() < deadline:
        dev = detect()
        if dev.mode in (Mode.DFU, Mode.PWNED_DFU):
            console.ok("DFU mode detected.")
            return dev
        time.sleep(0.5)

    dev = detect()
    if dev.mode is Mode.RECOVERY:
        raise DeviceError(
            "The device is in Recovery, not DFU. Hold Power + Home again, and "
            "release Power a touch sooner."
        )
    raise DeviceError(
        "The device did not enter DFU mode. Unplug and replug the cable, then "
        "try again — the Home-button timing often takes a couple of attempts."
    )


def require_dfu(*, allow_pwned: bool = True) -> Device:
    """Return a Device in DFU, guiding the user there if needed."""
    dev = detect()
    if dev.mode is Mode.PWNED_DFU and allow_pwned:
        return dev
    if dev.mode is Mode.DFU:
        return dev
    return guide()
