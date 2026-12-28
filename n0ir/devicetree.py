# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The device tree: the list of hardware the bootloader hands to the kernel.

An entry is a number of properties and a number of children, then the properties (a name of 32 bytes, a length, the
value padded to 4 bytes), then the children. The kernel starts a driver when it knows one of the entry's names, so an
entry with other names stays without one.
"""
from __future__ import annotations

import struct
from collections.abc import Iterator

from .errors import N0irError

# Where a driver may look for the name it knows (IOKit's IONameMatch).
_NAMES = ("name", "device_type", "compatible")


def entries(tree: bytes) -> Iterator[tuple[str, dict[str, tuple[int, int]]]]:
    """Every entry's path below the root and where its properties' values are: {name: (offset, length)}."""
    def walk(at: int, parent: str | None) -> Iterator:
        count, children = struct.unpack_from("<II", tree, at)
        at += 8
        properties = {}
        for _ in range(count):
            length = struct.unpack_from("<I", tree, at + 32)[0] & 0xffffff
            properties[tree[at:at + 32].split(b"\0")[0].decode("latin1")] = (at + 36, length)
            at += 36 + (length + 3 & ~3)
        offset, length = properties.get("name", (0, 0))
        name = tree[offset:offset + length].split(b"\0")[0].decode("latin1")
        path = "" if parent is None else f"{parent}/{name}".lstrip("/")
        yield path, properties
        for _ in range(children):
            at = yield from walk(at, path)
        return at
    yield from walk(0, None)


def hide(tree: bytes, paths: tuple[str, ...]) -> bytes:
    """The same tree with no driver for the entries at `paths`. Nothing in it moves."""
    res, found = bytearray(tree), dict(entries(tree)) if paths else {}
    for path in paths:
        if "compatible" not in found.get(path, {}):
            raise N0irError(f"the device tree has no {path} with a driver")
        for offset, length in (found[path][key] for key in _NAMES if key in found[path]):
            names = tree[offset:offset + length].split(b"\0")
            res[offset:offset + length] = b"\0".join(b"#" + name[1:] if name else name for name in names)
    return bytes(res)
