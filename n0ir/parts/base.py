# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""What every part builds with."""
from __future__ import annotations

import hashlib
import os
import plistlib
from dataclasses import dataclass

from ..errors import N0irError


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:16]


def read(root: str, rel: str) -> bytes:
    path = os.path.join(root, rel)
    if not os.path.isfile(path):
        raise N0irError(f"stock root filesystem has no /{rel}")
    with open(path, "rb") as f:
        return f.read()


def write(root: str, rel: str, data: bytes, mode: int = 0o644) -> None:
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    os.chmod(path, mode)


def helper(helpers: str | None, name: str) -> bytes:
    path = os.path.join(helpers or "", name)
    if not os.path.isfile(path):
        raise N0irError(f"no {path}; run `n0ir tools` first")
    with open(path, "rb") as f:
        return f.read()


@dataclass(frozen=True)
class Build:
    """Where a part reads from and writes to."""
    rootfs: str                     # the mounted stock iOS 6.1.4
    out: str
    helpers: str | None = None      # our programs for iOS 6, from tools/scripts/build_device.sh
    ios10: str | None = None        # this device's own iOS 10.2.1, for firmware
    gpu: str | None = None          # made by tools/python/gpu/build_overlay.py
    programs: str | None = None     # our programs for this model, from tools/scripts/build_model.sh

    def stock(self, rel: str) -> bytes:
        return read(self.rootfs, rel)

    def firmware(self, rel: str) -> bytes:
        return read(self.ios10 or "", rel)

    def write(self, rel: str, data: bytes, mode: int = 0o644) -> str:
        write(self.out, rel, data, mode)
        return rel

    def plist(self, rel: str, content: dict) -> str:
        return self.write(rel, plistlib.dumps(content, fmt=plistlib.FMT_BINARY))

    def program(self, rel: str) -> str:
        """One of our programs, by its name: this model's own, or else the one for every device."""
        name = os.path.basename(rel)
        own = self.programs and os.path.isfile(os.path.join(self.programs, name))
        return self.write(rel, helper(self.programs if own else self.helpers, name), 0o755)

    def has(self, rel: str) -> bool:
        return any(os.path.isfile(os.path.join(d, os.path.basename(rel))) for d in (self.programs, self.helpers) if d)


@dataclass(frozen=True)
class Part:
    @property
    def from_ios10(self) -> tuple[str, ...]:
        """What `add` reads from the device's iOS 10. Without that system the part is left out."""
        return ()

    @property
    def for_tools(self) -> tuple[str, ...]:
        """What a script in tools/ reads from the device's iOS 10 before `add` runs."""
        return ()

    def add(self, b: Build) -> list[str]:
        """Write the part's files; returns their relative paths."""
        raise NotImplementedError
