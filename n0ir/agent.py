# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Talking to the installer that runs on the device (tools/device/installer/installer.c)."""
from __future__ import annotations

import socket
import struct
import time
from dataclasses import dataclass

from . import gpt, usbmux
from .errors import DeviceError, N0irError

PORT = 1337
CHUNK = 1 << 20
SPOKEN = "1"


@dataclass(frozen=True)
class Hello:
    model: str
    board: str
    body: str           # colours of the device, RRGGBB
    glass: str
    display: str


class Installer:
    def __init__(self, sock: socket.socket):
        self.sock = sock
        self.sock.settimeout(120)
        self._buf = b""

    # ------------------------------------------------------------ plumbing
    def _recv(self) -> bytes:
        try:
            data = self.sock.recv(1 << 16)
        except OSError as exc:
            raise DeviceError(f"lost the connection to the device: {exc}") from exc
        if not data:
            raise DeviceError("the device closed the connection")
        return data

    def _send(self, data: bytes) -> None:
        try:
            self.sock.sendall(data)
        except OSError as exc:
            raise DeviceError(f"lost the connection to the device: {exc}") from exc

    def _answer(self) -> str:
        while b"\n" not in self._buf:
            self._buf += self._recv()
        line, self._buf = self._buf.split(b"\n", 1)
        word, _, rest = line.decode("utf-8", "replace").partition(" ")
        if word != "ok":
            raise N0irError(f"the device refused: {rest or line!r}")
        return rest

    def _bytes(self, n: int) -> bytes:
        out = bytearray(self._buf)
        while len(out) < n:
            out += self._recv()
        self._buf = bytes(out[n:])
        return bytes(out[:n])

    def ask(self, *fields: object, data: bytes = b"") -> str:
        words = [str(f) for f in fields]
        if any("\t" in w or "\n" in w for w in words):
            raise ValueError("tab or newline in a request")
        self._send("\t".join(words).encode() + b"\n" + data)
        return self._answer()

    def close(self) -> None:
        self.sock.close()

    # ------------------------------------------------------------ requests
    def hello(self) -> Hello:
        version, *rest = self.ask("hello").split("\t")
        if version != SPOKEN or len(rest) != 5:
            raise N0irError("the device runs another version of the installer; run `n0ir prepare` and try again")
        return Hello(*rest)

    def screen(self, percent: int, title: str, detail: str = "", hint: str = "Keep the cable plugged in") -> None:
        self.ask("screen", percent, title, detail, hint)

    def disk(self, dev: str = "disk0") -> gpt.Disk:
        return gpt.Disk(*(int(x) for x in self.ask("blocks", dev).split()))

    def read(self, dev: str, offset: int, length: int) -> bytes:
        out = b""
        while len(out) < length:
            n = min(CHUNK, length - len(out))
            out += self._bytes(int(self.ask("read", dev, offset + len(out), n)))
        return out

    def write(self, dev: str, offset: int, data: bytes) -> None:
        for i in range(0, len(data), CHUNK):
            part = data[i:i + CHUNK]
            self.ask("write", dev, offset + i, len(part), data=part)

    def run(self, *argv: str) -> str:
        """Run a program of the ramdisk; its output, or an error when it fails."""
        status, size = (int(x) for x in self.ask("run", *argv).split())
        out = self._bytes(size).decode("utf-8", "replace")
        if status:
            raise N0irError(f"{argv[0]} failed on the device (exit {status}):\n    " + "\n    ".join(out.strip().splitlines()[-6:]))
        return out

    def cat(self, path: str) -> bytes | None:
        """A file of a mounted volume, or None when there is none."""
        size = int(self.ask("cat", path))
        return None if size < 0 else self._bytes(size)

    def untar(self, folder: str, total: int, write) -> str:
        """Unpack a tar into `folder`; `write(file)` produces it. The device moves its own progress bar."""
        self._send(f"untar\t{folder}\t{total}\n".encode())
        stream = _Chunks(self._send)
        write(stream)
        self._send(struct.pack("<I", 0))
        return self._answer()


class _Chunks:
    """A write-only file whose data goes out with a length in front of each piece."""

    def __init__(self, send):
        self.send = send

    def write(self, data) -> int:
        for i in range(0, len(data), CHUNK // 2):
            part = bytes(data[i:i + CHUNK // 2])
            self.send(struct.pack("<I", len(part)) + part)
        return len(data)


def find(timeout: float = 90) -> tuple[Installer, Hello]:
    """Wait for a device that runs the installer. Other devices are left alone: they do not answer."""
    end, last = time.time() + timeout, "no device answered"
    while time.time() < end:
        try:
            for device, _serial in usbmux.devices():
                try:
                    link = Installer(usbmux.connect(device, PORT))
                except (DeviceError, OSError) as exc:
                    last = str(exc)
                    continue
                link.sock.settimeout(5)
                try:
                    hello = link.hello()
                except DeviceError as exc:
                    last = str(exc)
                    link.close()
                    continue
                link.sock.settimeout(120)
                return link, hello
        except DeviceError as exc:
            last = str(exc)
        time.sleep(1)
    raise DeviceError(f"the installer did not start on the device ({last})")
