# n0ir - checkm8/PongoOS boot framework for the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Locating the external tools n0ir drives.

n0ir does not reimplement checkm8 or the IMG4 stack; it orchestrates the
proven community tools. This module finds them, in order:

  1. the N0IR_<TOOL> environment variable, if set and executable;
  2. a bundled copy under ``vendor/<platform>/`` next to the package;
  3. the tool on PATH.

Keeping discovery in one place means the rest of the code just asks for a tool
by name and gets an absolute path, or a clear ToolMissing explaining how to
install it.
"""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
from dataclasses import dataclass

from .errors import ToolMissing

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _platform_dir() -> str:
    return {"Darwin": "macos", "Linux": "linux"}.get(platform.system(), "unknown")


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
        "build from https://github.com/0x7ff/gaster (make), or set N0IR_GASTER",
    ),
    "irecovery": Tool(
        "irecovery", "N0IR_IRECOVERY",
        "sends images and commands to DFU/Recovery over USB",
        "brew install libirecovery (macOS) / apt install libirecovery-common (Linux)",
    ),
    "img4": Tool(
        "img4", "N0IR_IMG4",
        "stitches IMG4 files from a payload and an APTicket",
        "build from https://github.com/xerub/img4lib, or set N0IR_IMG4",
    ),
    "img4tool": Tool(
        "img4tool", "N0IR_IMG4TOOL",
        "extracts the APTicket (IM4M) from an SHSH blob",
        "build from https://github.com/tihmstar/img4tool, or set N0IR_IMG4TOOL",
    ),
    "iBoot64Patcher": Tool(
        "iBoot64Patcher", "N0IR_IBOOT64PATCHER",
        "patches iBSS/iBEC to accept custom boot-args and skip signature checks",
        "build from https://github.com/edghethian/iBoot64Patcher, or set N0IR_IBOOT64PATCHER",
    ),
    "Kernel64Patcher": Tool(
        "Kernel64Patcher", "N0IR_KERNEL64PATCHER",
        "patches the arm64 kernelcache (AMFI / signature) for a custom boot",
        "build from https://github.com/Ralph0045/Kernel64Patcher, or set N0IR_KERNEL64PATCHER",
    ),
    "iproxy": Tool(
        "iproxy", "N0IR_IPROXY",
        "tunnels the device's SSH port over USB (usbmux)",
        "brew install libusbmuxd (macOS) / apt install libusbmuxd-tools (Linux)",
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

    bundled = os.path.join(_ROOT, "vendor", _platform_dir(), name)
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


def run(name: str, args: list[str], *, timeout: float | None = None,
        check: bool = True, capture: bool = True) -> subprocess.CompletedProcess:
    """Invoke a located tool. Returns the CompletedProcess; raises on failure
    when check=True (with the tool's own stderr tail in the message)."""
    exe = find(name)
    proc = subprocess.run(
        [exe, *args],
        timeout=timeout,
        capture_output=capture,
        text=True,
    )
    if check and proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-4:]
        detail = ("\n    " + "\n    ".join(tail)) if tail else ""
        raise ToolMissing(f"{name} {' '.join(args)} failed (exit {proc.returncode}){detail}")
    return proc


def have_libusb() -> bool:
    """True if a libusb-1.0 shared library can be loaded for the PongoOS client."""
    from .usb import libusb_path
    return libusb_path() is not None
