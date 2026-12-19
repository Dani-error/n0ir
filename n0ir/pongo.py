# n0ir - checkm8/PongoOS boot framework for the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""A PongoOS client: upload modules, run commands, read output over USB.

Once checkm8 has loaded PongoOS, the device exposes a small USB protocol on
Apple product id 0x4141. This client speaks it directly through libusb (see
usb.USBHandle), so n0ir can script PongoOS — load a kernel-patch module, set
boot-args, hand off to the kernel — without any external pongo tool.

Protocol (vendor requests on the default interface):
  (0x21, 1)  upload size      host -> device, 4-byte LE length precedes a bulk write
  (0x21, 3)  run command      host -> device, command bytes
  (0x21, 4)  keep output      host -> device, 1 = buffer stdout for reads
  (0xA1, 1)  read output      device -> host
  (0xA1, 2)  device busy      device -> host, non-zero while a command runs
Bulk OUT endpoint is 2.
"""
from __future__ import annotations

import time

from . import usb
from .errors import USBError

_UPLOAD_SIZE = (0x21, 1)
_RUN = (0x21, 3)
_KEEP_OUTPUT = (0x21, 4)
_READ_OUTPUT = (0xA1, 1)
_BUSY = (0xA1, 2)
_BULK_OUT = 2


class Pongo:
    """A connection to PongoOS. Use as a context manager."""

    def __init__(self) -> None:
        self._h = usb.USBHandle(usb.PID_PONGO)

    def __enter__(self) -> "Pongo":
        self._h.open(timeout=15)
        return self

    def __exit__(self, *exc) -> None:
        self._h.close()

    # -------------------------------------------------------------- primitives
    def command(self, line: str, *, timeout: float = 30.0) -> str:
        """Run a PongoOS command and return everything it prints."""
        self._h.control(*_KEEP_OUTPUT, value=1)
        self._h.control(*_RUN, data=(line + "\n").encode())
        return self._drain(timeout)

    def upload(self, data: bytes) -> None:
        """Send a binary blob (a module or an image) to PongoOS's scratch buffer."""
        self._h.control(*_UPLOAD_SIZE, data=len(data).to_bytes(4, "little"))
        sent = self._h.bulk_out(_BULK_OUT, data)
        if sent != len(data):
            raise USBError(f"only {sent} of {len(data)} bytes were uploaded")

    def modload(self, data: bytes, *, timeout: float = 30.0) -> str:
        """Upload a .pongo module and load it (`modload`)."""
        self.upload(data)
        return self.command("modload", timeout=timeout)

    # -------------------------------------------------------------- helpers
    def _drain(self, timeout: float) -> str:
        """Read buffered output until the device is idle and output stops."""
        out: list[str] = []
        deadline = time.time() + timeout
        while True:
            busy = self._h.control(*_BUSY, length=1) != b"\x00"
            chunk = self._h.control(*_READ_OUTPUT, length=0x1000)
            if chunk:
                out.append(chunk.decode("utf-8", "replace").replace("\x00", ""))
            if not busy and not chunk:
                return "".join(out)
            if time.time() > deadline:
                out.append(f"\n[timed out after {timeout:.0f}s]")
                return "".join(out)
            if not chunk:
                time.sleep(0.05)


def wait() -> None:
    """Block until a device running PongoOS is on USB."""
    handle = usb.USBHandle(usb.PID_PONGO)
    handle.open(timeout=30)
    handle.close()
