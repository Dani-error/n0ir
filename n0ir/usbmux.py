# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""A TCP connection to a port on the device, through the usbmux service (built into macOS, usbmuxd on Linux)."""
from __future__ import annotations

import plistlib
import socket
import struct

from .errors import DeviceError

SOCKET = "/var/run/usbmuxd"


def _ask(s: socket.socket, message: dict) -> dict:
    body = plistlib.dumps({"ClientVersionString": "n0ir", "ProgName": "n0ir", **message})
    s.sendall(struct.pack("<IIII", 16 + len(body), 1, 8, 1) + body)
    size = struct.unpack("<IIII", _exactly(s, 16))[0]
    return plistlib.loads(_exactly(s, size - 16))


def _exactly(s: socket.socket, n: int) -> bytes:
    out = b""
    while len(out) < n:
        part = s.recv(n - len(out))
        if not part:
            raise DeviceError("the usbmux service closed the connection")
        out += part
    return out


def _open(timeout: float) -> socket.socket:
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(SOCKET)
    except OSError as exc:
        s.close()
        raise DeviceError(f"cannot reach the usbmux service: {exc}") from exc
    return s


def devices(timeout: float = 5) -> list[tuple[int, str]]:
    """(id, serial) of everything connected by cable."""
    with _open(timeout) as s:
        found = _ask(s, {"MessageType": "ListDevices"}).get("DeviceList", [])
    return [(d["DeviceID"], str(d["Properties"].get("SerialNumber", ""))) for d in found
            if d["Properties"].get("ConnectionType") == "USB"]


def connect(device: int, port: int, timeout: float = 5) -> socket.socket:
    s = _open(timeout)
    try:
        if _ask(s, {"MessageType": "Connect", "DeviceID": device, "PortNumber": socket.htons(port)}).get("Number"):
            raise DeviceError("the device is not listening yet")
    except (OSError, DeviceError):
        s.close()
        raise
    return s
