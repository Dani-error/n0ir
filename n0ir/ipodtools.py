# n0ir - iOS 6 on the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Our own programs for the iPod, built from tools/ on this computer.

A Mac with Xcode uses that. Every other computer uses clang, our own headers, Apple's open-source linker and sign.py; see
tools/common/toolchain.sh.
"""
from __future__ import annotations

import hashlib
import os
import subprocess
import sys

from . import console, sources
from .errors import N0irError

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_TOOLS = os.path.join(_ROOT, "tools")
INSTALLER = "n0ir_installer"
LINKER = "ld64"


def tool(*names: str) -> list[str]:
    return [os.path.join(_TOOLS, n) for n in names]


def fingerprint(*parts: object) -> str:
    """A hash over texts and files (folders: every file in them), wherever they are."""
    h = hashlib.sha256()
    for part in parts:
        names = [str(part)]
        if os.path.isdir(names[0]):
            names = []
            for base, folders, files in os.walk(str(part)):
                folders[:] = [n for n in folders if n != "__pycache__" and not n.startswith(".")]
                names += [os.path.join(base, n) for n in files if not n.startswith(".")]
            names.sort()
        for name in names:
            known = os.path.exists(str(part))
            h.update((os.path.relpath(name, os.path.dirname(str(part))) if known else name).encode() + b"\0")
            if os.path.isfile(name):
                with open(name, "rb") as f:
                    h.update(hashlib.sha256(f.read()).digest())
    return h.hexdigest()


def script(what: str, *argv: str, env: dict[str, str] | None = None) -> None:
    console.info(f"· {what}")
    r = subprocess.run(argv, capture_output=True, text=True, stdin=subprocess.DEVNULL, env={**os.environ, **(env or {})})
    if r.returncode:
        tail = (r.stderr + r.stdout).strip().splitlines()[-8:]
        raise N0irError(f"{what} failed:\n    " + "\n    ".join(tail))


def xcode() -> bool:
    """True on a Mac with Xcode and the iOS SDK."""
    return not sources.portable() and not subprocess.run(
        ["xcrun", "--sdk", "iphoneos", "--show-sdk-path"], capture_output=True).returncode


def _parts() -> list[tuple[str, str, str, list[str], tuple]]:
    """(name, a file it makes, what to say, script and its folders, what it depends on)."""
    x264 = os.path.join(sources.VENDOR, "x264")
    video = [("encoder", "H264H2.videoencoder", "media/build_encoder.sh", [x264]),
             ("decoder", "H264H2.videodecoder", "media/build_decoder.sh", [sources.FFMPEG.name, x264])]
    return [("helpers", "n0ir_ui", "helper programs", tool("build.sh"),
             tuple(tool("build.sh", "common", "sdk", "system", "tweaks", "debug", "installer", "media/n0ir_h6isp.c",
                        "gpu/build_shim.sh", "gpu/build_redirector.sh", "gpu/agx_compilerd.c", "gpu/n0ir_chroot.c",
                        "gpu/n0ir_gltest.c", "gpu/n0ir_gpucompat.c", "gpu/n0ir_gl_rowbytes.c")))] + [
        (name, plugin, f"video {name} (a few minutes)", tool(file) + tars,
         (*tool(file, f"media/n0ir_h264{name[:3]}.c", f"media/{name}.tbd", "common", "sdk"), x264, sources.FFMPEG.sha256))
        for name, plugin, file, tars in video]


def _linker(yes: bool) -> str:
    """Apple's open-source linker, built the first time."""
    linker = os.environ.get("N0IR_LD") or os.path.join(sources.home(), LINKER, "ld")
    if not os.path.exists(linker):
        console.info("The iPod's programs need Apple's open-source linker, from github.com/tpoechtrager (cctools-port, apple-libdispatch)")
        if not yes and not console.ask("Download and build it now?", default=False):
            raise N0irError("the linker for iOS is missing")
        script("the linker (a few minutes)", *tool("host/build_ld.sh"), os.path.dirname(linker))
    return linker


def build(folder: str, ffmpeg: str, memory: sources.Memory, *, yes: bool = False) -> None:
    """Build what is missing or out of date in `folder`."""
    with_xcode = xcode()
    env = None
    for name, made, what, argv, needs in _parts():
        now = fingerprint(name, "xcode" if with_xcode else "clang", *needs)
        if memory.get(name) == now and os.path.exists(os.path.join(folder, made)):
            continue
        if not with_xcode and env is None:
            env = {"N0IR_PORTABLE": "1", "N0IR_LD": _linker(yes), "N0IR_PYTHON": sys.executable}
        script(what, *(ffmpeg if a == sources.FFMPEG.name else a for a in argv), folder, env=env)
        memory.set(name, now)
