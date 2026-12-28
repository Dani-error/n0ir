# n0ir - iOS 6 on 64-bit iOS devices.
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
import threading
import time
from dataclasses import dataclass
from enum import Enum

from . import usb
from . import toolchain
from .devices import Profile, by_chip, by_product_type
from .errors import DeviceError, N0irError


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
    target: Profile | None = None
    cpid: int | None = None
    bdid: int | None = None
    ecid: str | None = None
    srtg: str | None = None       # boot stage banner, e.g. iBoot-2261.30.37
    model: str | None = None      # board, e.g. N102AP
    product_type: str | None = None
    version: str | None = None    # of the running iOS, e.g. 6.1.4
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


def _runs_ios(pid: int, serial: str) -> bool:
    """Not a keyboard or another Apple accessory."""
    return pid in usb.PIDS_IOS or bool(re.fullmatch(r"[0-9a-fA-F]{40}|[0-9a-fA-F]{24}", serial))


def _ask(ideviceinfo: str, serial: str, key: str) -> subprocess.CompletedProcess:
    udid = f"{serial[:8]}-{serial[8:]}" if len(serial) == 24 else serial
    return subprocess.run([ideviceinfo, *(["-u", udid] if udid else []), "-k", key],
                          capture_output=True, text=True, timeout=5, check=False)


def _identify_normal(serial: str) -> Device:
    """Read the model and iOS version from a booted device over Lockdown/usbmux. Its USB serial number is its UDID."""
    ideviceinfo = toolchain.find("ideviceinfo", required=False)
    if ideviceinfo is None:
        return Device(
            Mode.NORMAL, raw=serial,
            identity_warning="install libimobiledevice to read the model in normal iOS mode "
                             f"({toolchain.TOOLS['ideviceinfo'].install})",
        )
    version = None
    try:
        result = _ask(ideviceinfo, serial, "ProductType")
        product_type = result.stdout.strip() if result.returncode == 0 else ""
        if product_type:
            told = _ask(ideviceinfo, serial, "ProductVersion")
            version = told.stdout.strip() if told.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired) as exc:
        return Device(Mode.NORMAL, raw=serial,
                      identity_warning=f"could not query the iOS device model: {exc}")

    if not product_type:
        detail = result.stderr.strip() or "ideviceinfo returned no ProductType"
        return Device(Mode.NORMAL, raw=serial,
                      identity_warning=f"could not read the iOS device model: {detail}")

    return Device(
        Mode.NORMAL, target=by_product_type(product_type),
        product_type=product_type, version=version or None, raw=serial,
    )


def _look() -> tuple[list[Device], list[str]]:
    """The devices in a boot mode, and the serial numbers of those that run iOS."""
    booting, started = [], []
    for pid, serial in usb.enumerate_apple():
        if pid == usb.PID_PONGO:
            # PongoOS exposes the same CPID/BDID/ECID serial as DFU, so it is identified, too.
            booting.insert(0, _identify(Mode.PONGO, serial))
        elif pid == usb.PID_DFU:
            # A PWND:[...] tag means checkm8 has been applied (gaster, checkm8, ...).
            booting.append(_identify(Mode.PWNED_DFU if "PWND" in _parse_serial(serial) else Mode.DFU, serial))
        elif pid == usb.PID_RECOVERY:
            booting.append(_identify(Mode.RECOVERY, serial))
        elif _runs_ios(pid, serial):
            started.append(serial)
    return booting, started


def detect_all() -> list[Device]:
    """Every connected device: first the ones in a boot mode, which n0ir can start something on, then the ones that run iOS."""
    booting, started = _look()
    return booting + [_identify_normal(serial) for serial in started]


def detect() -> Device:
    """The device to work with when only one counts; Mode.NONE if nothing is attached. One in a boot mode goes first."""
    booting, started = _look()
    if booting:                     # without asking the others, which takes time while something waits for DFU
        return booting[0]
    return _identify_normal(started[0]) if started else Device(Mode.NONE)


def running(model: Profile) -> Device:
    """This model with iOS started, for SSH. Raises when it is not there: another connected device must never be taken for it."""
    normal = [d for d in detect_all() if d.mode is Mode.NORMAL]
    for dev in normal:
        if dev.target is model:
            return dev
    if len(normal) == 1 and not normal[0].product_type:         # iOS 6 is up but does not answer; SSH may
        return normal[0]
    others = ", ".join(d.product_type or "an unknown device" for d in normal)
    raise DeviceError(f"{model.product_type} is not connected with iOS running" + (f"; connected: {others}" if others else ""))


def only(model: Profile) -> None:
    """Stop unless `model` is the device that would be started. gaster and irecovery take whichever they find first.

    Nothing connected is fine: the user is asked to connect it next. So is one that does not say what it is.
    """
    found = detect_all()
    booting = [d for d in found if d.mode is not Mode.NORMAL]
    if len(booting) > 1:
        raise DeviceError("more than one device is in DFU or recovery mode. Leave only the "
                          f"{model.product_type} connected; nothing was started")
    known = [d for d in booting or found if d.cpid is not None or d.product_type]
    if known and not any(d.target is model for d in known):
        other = known[0]
        name = other.product_type or (other.target.product_type if other.target else f"an unknown model (chip {other.cpid:#06x})")
        hint = f", or choose {name} (--device {name})" if other.target else ""
        raise DeviceError(f"STOP: {name} is connected, not {model.product_type}. Nothing was started. "
                          f"Connect the {model.product_type}{hint}")


class Watch:
    """Keeps the list of connected devices current, for the menus. `changed` tells once about each change."""
    EVERY = 1.0             # seconds between two looks
    AGAIN = 4.0             # a device that just started iOS does not say its model at once

    def __init__(self) -> None:
        self.devices: list[Device] = []
        self._new = threading.Event()
        self._end = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def changed(self) -> bool:
        new = self._new.is_set()
        self._new.clear()
        return new

    def __enter__(self) -> "Watch":
        self._seen = self._look(None)
        self._new.clear()
        self._thread.start()
        return self

    def __exit__(self, *_exc) -> None:
        self._end.set()
        self._thread.join()

    def _look(self, seen):
        """Read the devices again if others are connected than `seen`; one that did not say its model is asked again."""
        try:
            now = usb.present()
            silent = any(d.mode is Mode.NORMAL and not d.product_type for d in self.devices)
            if now == seen and not (silent and time.monotonic() > self._retry):
                return seen
            found = detect_all()
        except (N0irError, OSError):
            return seen
        self._retry = time.monotonic() + self.AGAIN
        if found != self.devices:
            self.devices = found
            self._new.set()
        return now

    def _run(self) -> None:
        while not self._end.wait(self.EVERY):
            self._seen = self._look(self._seen)


def wait_for(mode: Mode, *, timeout: float = 30.0, poll: float = 0.5) -> Device:
    """Poll until the device reaches `mode` (DFU and PWNED_DFU both satisfy DFU)."""
    deadline = time.time() + timeout
    while True:
        dev = detect()
        if dev.mode is mode or (mode is Mode.DFU and dev.mode is Mode.PWNED_DFU):
            return dev
        if time.time() >= deadline:
            return dev
        time.sleep(poll)
