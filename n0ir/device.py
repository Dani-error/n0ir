# n0ir - checkm8/PongoOS boot framework for the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Detecting the connected device and reading its identity.

The product id gives the mode (DFU / Recovery / PongoOS), and boot-mode serials
carry the Apple identity fields (CPID, BDID, MODEL, ECID, SRTG). A device in
normal iOS mode instead needs Lockdown/usbmux to provide its ProductType,
queried through ideviceinfo.
"""
from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from enum import Enum

from . import usb
from . import toolchain
from .targets import Target, by_chip, by_product_type


class Mode(Enum):
    NONE = "not connected"
    NORMAL = "normal (booted iOS)"
    RECOVERY = "recovery"
    DFU = "DFU"
    PWNED_DFU = "pwned DFU (checkm8)"
    PONGO = "PongoOS"


_FIELD = re.compile(r"(CPID|CPRV|CPFM|SCEP|BDID|ECID|IBFL|SRTG|SRNM|MODE|PWND):\s*([^\s]+)")


@dataclass
class Device:
    mode: Mode
    target: Target | None = None
    cpid: int | None = None
    bdid: int | None = None
    ecid: str | None = None
    srtg: str | None = None       # boot stage banner, e.g. iBoot-2261.30.37
    model: str | None = None      # board, e.g. N102AP
    product_type: str | None = None
    identity_warning: str | None = None
    raw: str = ""

    @property
    def pwned(self) -> bool:
        return self.mode is Mode.PWNED_DFU

    def describe(self) -> str:
        if self.mode is Mode.NONE:
            return "no device connected"
        t = self.target.product_type if self.target else self.product_type or "unknown device"
        return f"{t} in {self.mode.value}"


def _parse_serial(serial: str) -> dict:
    out: dict = {}
    for key, value in _FIELD.findall(serial or ""):
        out[key] = value
    return out


def _identify(mode: Mode, serial: str) -> Device:
    """Build a Device from a mode and an Apple boot-mode serial string.

    DFU, Recovery and PongoOS all advertise a `CPID:.. BDID:.. ECID:..` serial.
    """
    fields = _parse_serial(serial)
    cpid = int(fields["CPID"], 16) if "CPID" in fields else None
    bdid = int(fields["BDID"], 16) if "BDID" in fields else None
    target = by_chip(cpid, bdid) if cpid is not None and bdid is not None else None
    return Device(
        mode=mode, target=target, cpid=cpid, bdid=bdid,
        ecid=fields.get("ECID"), srtg=fields.get("SRTG"),
        model=fields.get("MODEL"), raw=serial,
    )


def _identify_normal(serial: str) -> Device:
    """Read the product type from a booted iOS device over Lockdown/usbmux."""
    ideviceinfo = toolchain.find("ideviceinfo", required=False)
    if ideviceinfo is None:
        return Device(
            Mode.NORMAL, raw=serial,
            identity_warning="install libimobiledevice to read the model in normal iOS mode "
                             "(brew install libimobiledevice / "
                             "apt install libimobiledevice-utils)",
        )

    try:
        result = subprocess.run(
            [ideviceinfo, "-k", "ProductType"],
            capture_output=True, text=True, timeout=5, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return Device(Mode.NORMAL, raw=serial,
                      identity_warning=f"could not query the iOS device model: {exc}")

    product_type = result.stdout.strip() if result.returncode == 0 else ""
    if not product_type:
        detail = result.stderr.strip() or "ideviceinfo returned no ProductType"
        return Device(Mode.NORMAL, raw=serial,
                      identity_warning=f"could not read the iOS device model: {detail}")

    return Device(
        Mode.NORMAL, target=by_product_type(product_type),
        product_type=product_type, raw=serial,
    )


def detect() -> Device:
    """Inspect USB and return the current Device. Mode.NONE if nothing is attached.

    PongoOS and DFU/Recovery are distinguished by product id. A "pwned DFU"
    state (checkm8 applied) is reported by the serial string's PWND tag, which
    gaster sets; we also treat it as pwned when the PongoOS interface is up.
    """
    devices = usb.enumerate_apple()
    if not devices:
        return Device(Mode.NONE)

    by_pid = dict(devices)

    if usb.PID_PONGO in by_pid:
        # PongoOS exposes the same CPID/BDID/ECID serial as DFU — parse it too,
        # so the device is identified (not "unknown") while in PongoOS.
        return _identify(Mode.PONGO, by_pid[usb.PID_PONGO])

    for pid, serial in devices:
        # A PWND:[...] tag means checkm8 has been applied (gaster, checkm8, ...).
        pwned = "PWND" in _parse_serial(serial)
        if pid == usb.PID_DFU:
            mode = Mode.PWNED_DFU if pwned else Mode.DFU
        elif pid == usb.PID_RECOVERY:
            mode = Mode.RECOVERY
        else:
            # Some Apple USB device, but not one of the boot modes we drive.
            continue
        return _identify(mode, serial)

    # Apple device present but booted into iOS (no recognisable boot-mode PID).
    return _identify_normal(devices[0][1])


def wait_for(mode: Mode, *, timeout: float = 30.0, poll: float = 0.5) -> Device:
    """Poll until the device reaches `mode` (DFU and PWNED_DFU both satisfy DFU)."""
    import time
    deadline = time.time() + timeout
    while True:
        dev = detect()
        if dev.mode is mode or (mode is Mode.DFU and dev.mode is Mode.PWNED_DFU):
            return dev
        if time.time() >= deadline:
            return dev
        time.sleep(poll)
