# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Guiding the user into DFU mode, watching USB the whole time."""
from __future__ import annotations

import time

from . import console
from .device import Device, Mode, detect, only
from .devices import Profile
from .errors import DeviceError

_DFU = (Mode.DFU, Mode.PWNED_DFU)


def guide(timeout: float = 600, *, model: Profile | None = None) -> Device:
    """Explain the buttons and wait for DFU, however many tries it takes. With `model`, stop if another one enters it."""
    console.step("Put the device in DFU mode")
    b, r = console.BOLD, console.RESET
    console.info("Plug it into this computer with a USB-A cable. A USB-C hub or adapter is fine.")
    console.info(f"  1. Hold {b}Home and Power{r} together. Keep holding when the screen goes black.")
    console.info(f"  2. About 8 seconds after that, let go of {b}Power{r} only.")
    console.info(f"  3. Keep holding {b}Home{r} for 10 more seconds. The screen has to stay black.")
    console.info("Waiting for it (Ctrl-C stops)")
    end, told = time.time() + timeout, detect().mode is Mode.RECOVERY      # already there: not a mistake with the buttons
    while time.time() < end:
        dev = detect()
        if dev.mode in _DFU:
            if model:
                only(model)
            console.ok("DFU mode")
            return dev
        if dev.mode is Mode.RECOVERY and not told:
            console.warn("That is recovery mode. Start again from step 1 and let go of Power a little sooner.")
            told = True
        elif dev.mode is not Mode.RECOVERY:
            told = False
        time.sleep(0.5)
    raise DeviceError("the device did not enter DFU mode; unplug and replug the cable and try again")


def require_dfu(model: Profile | None = None) -> Device:
    if model:
        only(model)
    dev = detect()
    return dev if dev.mode in _DFU else guide(model=model)
