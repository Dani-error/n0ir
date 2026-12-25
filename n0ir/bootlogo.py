"""iOS 6's own Apple logo for iBEC (`n0ir logo`), which `n0ir boot` shows with `setpicture`.

A tethered boot skips the step that normally draws the logo. The picture comes from the stock root
filesystem, so none is stored here.
"""
from __future__ import annotations

import os
import struct
import zlib

from . import console, toolchain
from .errors import N0irError

LOGO_PNG = "System/Library/CoreServices/SpringBoard.app/AppleLogo@2x.png"
LOGO_IMG4 = "applelogo.img4"
# backboardd draws the same picture here (measured on a captured frame), so it does not jump.
OFFSET = (1, -70)


def png_grey(png: bytes) -> tuple[int, int, bytes]:
    """(width, height, one byte per pixel) of an 8-bit RGBA PNG as seen on black."""
    if png[:8] != b"\x89PNG\r\n\x1a\n":
        raise N0irError("the logo is not a PNG")
    pos, data, apple, head = 8, b"", False, None
    while pos + 8 <= len(png):
        n, kind = struct.unpack(">I4s", png[pos:pos + 8])
        body = png[pos + 8:pos + 8 + n]
        pos += 12 + n
        if kind == b"CgBI":         # Apple's variant: raw deflate, colour already multiplied by alpha
            apple = True
        elif kind == b"IHDR":
            head = struct.unpack(">IIBBBBB", body)
        elif kind == b"IDAT":
            data += body
    if head is None or head[2:4] != (8, 6) or head[6]:
        raise N0irError("the logo is not a plain 8-bit RGBA PNG")
    w, h = head[:2]
    raw, stride = zlib.decompress(data, -15 if apple else 15), w * 4
    prev, out = bytearray(stride), bytearray()
    for y in range(h):
        at = y * (stride + 1)
        mode, line = raw[at], bytearray(raw[at + 1:at + 1 + stride])
        for x in range(stride):
            a, b, c = (line[x - 4] if x > 3 else 0), prev[x], (prev[x - 4] if x > 3 else 0)
            if mode == 1:
                p = a
            elif mode == 2:
                p = b
            elif mode == 3:
                p = (a + b) // 2
            elif mode == 4:
                e = a + b - c
                p = min((abs(e - a), 0, a), (abs(e - b), 1, b), (abs(e - c), 2, c))[2]
            else:
                p = 0
            line[x] = (line[x] + p) & 255
        out += line[1::4] if apple else bytes(g * al // 255 for g, al in zip(line[1::4], line[3::4]))
        prev = line
    return w, h, bytes(out)


def iboot_image(w: int, h: int, grey: bytes, offset: tuple[int, int] = OFFSET) -> bytes:
    """An iBoot image: grey and inverted alpha per pixel, LZSS (all literals, so no real compression)."""
    pixels = bytearray(2 * w * h)
    pixels[0::2] = grey             # alpha stays 0, which is opaque
    packed = b"".join(b"\xff" + pixels[i:i + 8] for i in range(0, len(pixels), 8))
    body = b"sszl" + b"yerg" + struct.pack("<HHhhI", w, h, *offset, len(packed)) + bytes(32) + packed
    return b"iBootIm\0" + struct.pack("<I", zlib.adler32(body)) + body


def build(rootfs: str, bootdir: str) -> str:
    ticket, png = os.path.join(bootdir, "IM4M"), os.path.join(rootfs, LOGO_PNG)
    for path in (ticket, png):
        if not os.path.isfile(path):
            raise N0irError(f"no {path}")
    with open(png, "rb") as f:
        image = iboot_image(*png_grey(f.read()))
    raw, out = os.path.join(bootdir, "applelogo.raw"), os.path.join(bootdir, LOGO_IMG4)
    with open(raw, "wb") as f:
        f.write(image)
    toolchain.run("img4", ["-i", raw, "-o", out, "-M", ticket, "-A", "-T", "logo"], timeout=60)
    console.ok(f"{out}; `n0ir boot --from {bootdir}` shows it")
    return out
