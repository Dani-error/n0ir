# n0ir - iOS 6 on the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Our own programs for the iPod, from tools/.

A Mac with Xcode builds them. For every other computer they come ready-built in data/ipod_tools.tar.xz, which holds a
fingerprint of the sources it was made from. After a change in tools/, `n0ir tools` makes that file again, on a Mac.
"""
from __future__ import annotations

import hashlib
import io
import os
import shutil
import subprocess
import tarfile
import tempfile

from . import console, sources
from .errors import N0irError

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_TOOLS = os.path.join(_ROOT, "tools")
ARCHIVE = os.path.join(_ROOT, "n0ir", "data", "ipod_tools.tar.xz")
STAMP = "SOURCES"
INSTALLER = "n0ir_installer"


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


def script(what: str, *argv: str) -> None:
    console.info(f"· {what}")
    r = subprocess.run(argv, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if r.returncode:
        tail = (r.stderr + r.stdout).strip().splitlines()[-8:]
        raise N0irError(f"{what} failed:\n    " + "\n    ".join(tail))


def can_build() -> bool:
    """True on a Mac with Xcode and the iOS SDK."""
    return not sources.portable() and not subprocess.run(
        ["xcrun", "--sdk", "iphoneos", "--show-sdk-path"], capture_output=True).returncode


def _parts() -> list[tuple[str, str, str, list[str], tuple]]:
    """(name, a file it makes, what to say, script and its folders, what it depends on)."""
    x264 = os.path.join(sources.VENDOR, "x264")
    video = [("encoder", "H264H2.videoencoder", "media/build_encoder.sh", [x264]),
             ("decoder", "H264H2.videodecoder", "media/build_decoder.sh", [sources.FFMPEG.name, x264])]
    return [("helpers", "n0ir_ui", "helper programs", tool("build.sh"),
             tuple(tool("build.sh", "common", "system", "tweaks", "debug", "installer", "media/n0ir_h6isp.c",
                        "gpu/build_shim.sh", "gpu/build_redirector.sh", "gpu/agx_compilerd.c", "gpu/n0ir_chroot.c",
                        "gpu/n0ir_gltest.c", "gpu/n0ir_gpucompat.c", "gpu/n0ir_gl_rowbytes.c")))] + [
        (name, plugin, f"video {name} (takes a minute or two)", tool(file) + tars,
         (*tool(file, f"media/n0ir_h264{name[:3]}.c", f"media/{name}.tbd", "common/cc.sh"), x264, sources.FFMPEG.sha256))
        for name, plugin, file, tars in video]


def stamp() -> str:
    """The fingerprint of everything the programs are built from."""
    return fingerprint(*(fingerprint(name, *needs) for name, _, _, _, needs in _parts()))


def build(folder: str, ffmpeg: str, memory: sources.Memory) -> None:
    """Build what is missing or out of date in `folder`."""
    for name, made, what, argv, needs in _parts():
        now = fingerprint(name, *needs)
        if memory.get(name) != now or not os.path.exists(os.path.join(folder, made)):
            script(what, *(ffmpeg if a == sources.FFMPEG.name else a for a in argv), folder)
            memory.set(name, now)
    memory.set("ready-built", None)


def unpack(folder: str, memory: sources.Memory) -> None:
    """Put the ready-built programs in `folder`, unless they are there."""
    wanted = sources.sha256(ARCHIVE) if os.path.isfile(ARCHIVE) else None
    now = [wanted, stamp()]
    if wanted and memory.get("ready-built") == now and os.path.isdir(folder):
        return
    console.info("· the iPod's programs, ready-built")
    if not wanted:
        raise N0irError(f"no {ARCHIVE}; get n0ir again, or make it with `n0ir tools` on a Mac")
    with tarfile.open(ARCHIVE) as tar:
        files = {m.name: tar.extractfile(m).read() for m in tar if m.isfile() and "/" not in m.name}
    if files.pop(STAMP, b"").decode() != now[1]:
        raise N0irError("tools/ or vendor/x264 changed since the iPod's programs were built, and only a Mac with Xcode can\n"
                        "    build them. Run `n0ir tools` there and copy n0ir/data/ipod_tools.tar.xz here")
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder)
    for name, data in files.items():
        with open(os.path.join(folder, name), "wb") as f:
            f.write(data)
        os.chmod(os.path.join(folder, name), 0o755)
    for name, *_ in _parts():
        memory.set(name, None)
    memory.set("ready-built", now)


def pack(ffmpeg: str) -> None:
    """Build everything from scratch and make the archive."""
    if not can_build():
        raise N0irError("building the iPod's programs needs a Mac with Xcode and the iOS SDK")
    with tempfile.TemporaryDirectory() as tmp:
        folder = os.path.join(tmp, "out")
        os.makedirs(folder)
        build(folder, ffmpeg, sources.Memory(os.path.join(tmp, "memory.json")))
        with tarfile.open(ARCHIVE + ".new", "w:xz", format=tarfile.USTAR_FORMAT, preset=9) as tar:
            for name in [STAMP, *sorted(os.listdir(folder))]:
                if name == STAMP:
                    data = stamp().encode()
                else:
                    with open(os.path.join(folder, name), "rb") as f:
                        data = f.read()
                info = tarfile.TarInfo(name)
                info.size, info.mode = len(data), 0o644 if name == STAMP else 0o755
                tar.addfile(info, io.BytesIO(data))
        os.replace(ARCHIVE + ".new", ARCHIVE)
    console.ok(f"{os.path.relpath(ARCHIVE, _ROOT)} ({sources.human(os.path.getsize(ARCHIVE))})")
