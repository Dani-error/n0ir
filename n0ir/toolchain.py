# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Locating the external tools n0ir drives.

n0ir does not reimplement checkm8 or the IMG4 stack; it orchestrates the
proven community tools. This module finds them, in order:

  1. the N0IR_<TOOL> environment variable, if set and executable;
  2. the one `n0ir prepare` built from vendor/, in ``work/tools/``;
  3. the tool on PATH.

Keeping discovery in one place means the rest of the code just asks for a tool
by name and gets an absolute path, or a clear ToolMissing explaining how to
install it.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass

from . import sources
from .errors import ToolMissing


DEBIAN = ("sudo apt install clang make cmake git perl xxd libusb-1.0-0-dev libssl-dev usbmuxd irecovery libusbmuxd-tools "
          "libimobiledevice-utils openssh-client")


def hint(mac: str, linux: str = DEBIAN) -> str:
    return mac if sys.platform == "darwin" else f"on Debian or Ubuntu: {linux}"


BUILT = "tools"
OURS = "`n0ir prepare` builds it"


@dataclass(frozen=True)
class Tool:
    name: str          # binary name, e.g. "gaster"
    env: str           # override variable, e.g. "N0IR_GASTER"
    purpose: str       # one line, shown when it is missing
    install: str       # how to get it, shown when it is missing


TOOLS = {
    "gaster": Tool(
        "gaster", "N0IR_GASTER",
        "runs the checkm8 bootrom exploit and decrypts IMG4 payloads",
        OURS,
    ),
    "irecovery": Tool(
        "irecovery", "N0IR_IRECOVERY",
        "sends images and commands to DFU/Recovery over USB",
        hint("brew install libirecovery"),
    ),
    "img4": Tool(
        "img4", "N0IR_IMG4",
        "stitches IMG4 files from a payload and an APTicket",
        OURS,
    ),
    "iBoot64Patcher": Tool(
        "iBoot64Patcher", "N0IR_IBOOT64PATCHER",
        "patches iBSS/iBEC to accept custom boot-args and skip signature checks",
        OURS,
    ),
    # Note: the APTicket IM4M is read in pure Python (n0ir.apticket) and the
    # kernelcache is patched in pure Python (n0ir.kernel), so neither img4tool
    # nor Kernel64Patcher is needed.
    "iproxy": Tool(
        "iproxy", "N0IR_IPROXY",
        "tunnels the device's SSH port over USB (usbmux)",
        hint("brew install libusbmuxd"),
    ),
    "ideviceinfo": Tool(
        "ideviceinfo", "N0IR_IDEVICEINFO",
        "reads device identity from booted iOS over Lockdown/usbmux",
        hint("brew install libimobiledevice"),
    ),
}


def find(name: str, *, required: bool = True) -> str | None:
    """Absolute path to a tool, or None (required=False) / ToolMissing (required)."""
    tool = TOOLS[name]

    override = os.environ.get(tool.env)
    if override:
        if os.path.isfile(override) and os.access(override, os.X_OK):
            return os.path.abspath(override)
        if required:
            raise ToolMissing(f"{tool.env}={override} is not an executable file")

    bundled = os.path.join(sources.home(), BUILT, name)
    if os.path.isfile(bundled) and os.access(bundled, os.X_OK):
        return bundled

    on_path = shutil.which(name)
    if on_path:
        return on_path

    if required:
        raise ToolMissing(
            f"'{name}' not found — it {tool.purpose}.\n"
            f"    Install: {tool.install}"
        )
    return None


class Stopped(Exception):
    """run() ended the tool because its `stop` said so."""


def _run_until(cmd: list[str], stop: Callable[[], bool], timeout: float | None, capture: bool) -> subprocess.CompletedProcess:
    """Like subprocess.run, but asks `stop` twice a second whether to end the program early."""
    pipe = subprocess.PIPE if capture else None
    end = time.monotonic() + timeout if timeout else None
    with subprocess.Popen(cmd, stdout=pipe, stderr=pipe, text=True) as proc:
        try:
            while True:
                try:
                    out, err = proc.communicate(timeout=0.5)
                    return subprocess.CompletedProcess(cmd, proc.returncode, out, err)
                except subprocess.TimeoutExpired:
                    if stop():
                        raise Stopped from None
                    if end and time.monotonic() >= end:
                        raise subprocess.TimeoutExpired(cmd, timeout) from None
        except BaseException:
            proc.kill()
            raise


def run(name: str, args: list[str], *, timeout: float | None = None, check: bool = True, capture: bool = True,
        stop: Callable[[], bool] | None = None) -> subprocess.CompletedProcess:
    """Invoke a located tool. Returns the CompletedProcess; raises on failure
    when check=True (with the tool's own stderr tail in the message).
    With `stop`, the tool is ended and Stopped raised once that returns true."""
    exe = find(name)
    if stop:
        proc = _run_until([exe, *args], stop, timeout, capture)
    else:
        proc = subprocess.run([exe, *args], timeout=timeout, capture_output=capture, text=True)
    if check and proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-4:]
        detail = ("\n    " + "\n    ".join(tail)) if tail else ""
        raise ToolMissing(f"{name} {' '.join(args)} failed (exit {proc.returncode}){detail}")
    return proc


def have_libusb() -> bool:
    """True if a libusb-1.0 shared library can be loaded for the PongoOS client."""
    from .usb import libusb_path
    return libusb_path() is not None
