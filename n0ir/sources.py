# n0ir - iOS 6 on the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The files n0ir starts from: found on this computer, or downloaded from where they were published.

Nothing from Apple is part of n0ir. Every file is checked against a known SHA-256 before it is used.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from dataclasses import dataclass

from . import console, hfs, vfdecrypt
from .errors import N0irError

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VENDOR = os.path.join(_ROOT, "vendor")
MODULES = ("gaster", "img4lib", "img4lib/lzfse", "iBoot64Patcher", "libgeneral", "libinsn", "libpatchfinder", "x264")


@dataclass(frozen=True)
class Source:
    name: str
    what: str
    url: str
    size: int
    sha256: str


IOS10 = Source(
    "iPodtouch_10.2.1_14D27_Restore.ipsw", "iOS 10.2.1 for this iPod: kernel, drivers and firmware",
    "http://appldnld.apple.com/ios10.2.1/031-96702-20170112-61539B5E-D81D-11E6-A2F4-EA01D55B5B9D/"
    "iPodtouch_10.2.1_14D27_Restore.ipsw",
    2206939384, "dd72f555d6524d2b7aad04b47834e4d6027fb27100830baa1cf13241e5da4324")
IOS6 = Source(
    "iPhone5,1_6.1.4_10B350_Restore.ipsw", "iOS 6.1.4 for the iPhone 5: the system that gets installed",
    "https://secure-appldnld.apple.com/iOS6.1/091-3403.20130502.Xerz1/iPhone5,1_6.1.4_10B350_Restore.ipsw",
    1037550400, "02f6073dbef688185f721455b795efd9501babd2976c8d2def70fdd9abadf20e")
TICKET = Source(
    "IM4M8", "a generic ticket for A8 devices, from Legacy iOS Kit",
    "https://github.com/LukeZGD/Legacy-iOS-Kit/raw/20b96068dcc08731016e2494522b78bd87a059ed/resources/sshrd/IM4M8",
    5792, "bc798a6f127d645f7b8d9ac1ddd725e901a9342b1663c11b6ceb60f1ff36f1c5")
FFMPEG = Source(
    "ffmpeg-6.1.6.tar.xz", "FFmpeg's H.264 decoder, to play video",
    "https://ffmpeg.org/releases/ffmpeg-6.1.6.tar.xz",
    0, "d4fcb164028dd3beee5d92c0ac72e46aac6973c75ea12dc14de07bf8f407370a")
ALL = (IOS10, IOS6, TICKET, FFMPEG)

IOS10_ROOT = "058-66382-028.dmg"
IOS6_ROOT = "048-2939-001.dmg"
# Published key of that image (iPhone5,1 10B350).
IOS6_ROOT_KEY = "1ab23a9c9e6c04f64cb817f3340e34bfba08f1d600c95cf568c8af0d97e9f8d25dabd066"


def portable() -> bool:
    """Without a Mac's own tools. N0IR_PORTABLE=1 does it the Linux way on a Mac, to test it."""
    return sys.platform != "darwin" or bool(os.environ.get("N0IR_PORTABLE"))


def home() -> str:
    """Where n0ir keeps what it downloads and builds."""
    return os.path.abspath(os.environ.get("N0IR_HOME") or os.path.join(_ROOT, "work"))


def human(size: int) -> str:
    return f"{size / 1e9:.1f} GB" if size >= 1e9 else f"{size / 1e6:.0f} MB" if size >= 1e6 else f"{size / 1e3:.0f} KB"


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


class Memory:
    """A small JSON file: what was already checked or built."""

    def __init__(self, path: str):
        self.path = path
        try:
            with open(path, encoding="utf-8") as f:
                self.data = json.load(f)
        except (OSError, ValueError):
            self.data = {}

    def get(self, key: str):
        return self.data.get(key)

    def set(self, key: str, value) -> None:
        self.data[key] = value
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path + ".new", "w", encoding="utf-8") as f:
            json.dump(self.data, f, indent=1, sort_keys=True)
        os.replace(self.path + ".new", self.path)


def verify(src: Source, path: str, memory: Memory) -> bool:
    """True when `path` is the right file. The slow check runs once per file."""
    st = os.stat(path)
    seen = [src.sha256, st.st_size, st.st_mtime_ns]
    if memory.get(os.path.abspath(path)) == seen:
        return True
    if src.size and st.st_size != src.size:
        return False
    if sha256(path) != src.sha256:
        return False
    memory.set(os.path.abspath(path), seen)
    return True


def locate(src: Source, memory: Memory, folders: list[str]) -> str | None:
    for folder in folders:
        path = folder if os.path.isfile(folder) else os.path.join(folder, src.name)
        if os.path.isfile(path) and verify(src, path, memory):
            return path
    return None


def download(src: Source, memory: Memory) -> str:
    path = os.path.join(home(), src.name)
    part = path + ".part"
    request = urllib.request.Request(src.url, headers={"User-Agent": "curl/8"})
    try:
        with urllib.request.urlopen(request, timeout=60) as r, open(part, "wb") as f:
            total, done = src.size or int(r.headers.get("Content-Length") or 0), 0
            while chunk := r.read(1 << 20):
                f.write(chunk)
                done += len(chunk)
                console.progress(src.name, done / total if total else 0)
    except OSError as exc:
        raise N0irError(f"could not download {src.url}: {exc}") from exc
    finally:
        console.progress_end()
    if sha256(part) != src.sha256:
        os.remove(part)
        raise N0irError(f"{src.name} is not the file n0ir knows (wrong SHA-256); it was deleted")
    os.replace(part, path)
    if not verify(src, path, memory):
        raise N0irError(f"{src.name} changed while it was being checked")
    return path


def vendored(*, yes: bool = False) -> None:
    """Fetch the submodules in vendor/ if this copy of n0ir was cloned without them."""
    missing = [m for m in MODULES if not os.path.isdir(os.path.join(VENDOR, m)) or not os.listdir(os.path.join(VENDOR, m))]
    if not missing:
        return
    how = "git submodule update --init --recursive"
    if not os.path.exists(os.path.join(_ROOT, ".git")):
        raise N0irError(f"vendor/ has no {', '.join(missing)}. Get n0ir with: git clone --recurse-submodules")
    console.info(f"The sources of some tools are missing: {', '.join(missing)}")
    if not yes and not console.ask("Fetch them with git now?", default=False):
        raise N0irError(f"the tools' sources are missing; run: {how}")
    r = subprocess.run(how.split(), cwd=_ROOT, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if r.returncode:
        raise N0irError(f"{how} failed: {r.stderr.strip()[-400:]}")


def collect(memory: Memory, folders: list[str], *, yes: bool = False, video: bool = True,
            only: tuple[Source, ...] = ALL) -> dict[str, str]:
    """{source name: path} for all of them; asks before downloading what is missing. `video`: with FFmpeg's sources."""
    console.step("Looking for the files n0ir starts from")
    where = [*folders, home(), os.getcwd(), os.path.expanduser("~/Downloads")]
    found, missing = {}, []
    for src in (s for s in only if video or s is not FFMPEG):
        path = locate(src, memory, where)
        if path:
            found[src.name] = path
            console.ok(src.name)
        else:
            missing.append(src)
    if missing:
        console.info("")
        console.info("To download:")
        for src in missing:
            console.info(f"  {src.name}{' (' + human(src.size) + ')' if src.size else ''} - {src.what}")
            console.info(f"    {console.GREY}{src.url}{console.RESET}")
        if not yes and not console.ask("Download these now?", default=False):
            raise N0irError("some files are missing. Put them in "
                            f"{home()} or ~/Downloads, or run this again and answer yes")
        os.makedirs(home(), exist_ok=True)
        for src in missing:
            found[src.name] = download(src, memory)
    return found


# ---------------------------------------------------------------- disk images
def from_ipsw(ipsw: str, member: str, out: str) -> None:
    with zipfile.ZipFile(ipsw) as z, z.open(member) as src, open(out + ".part", "wb") as dst:
        shutil.copyfileobj(src, dst, 1 << 20)
    os.replace(out + ".part", out)


def ios6_image(ipsw: str) -> str:
    """The decrypted iOS 6 root filesystem (1 GB, kept)."""
    out = os.path.join(home(), "ios6_root.dmg")
    if not os.path.isfile(out):
        console.info("· decrypting the iOS 6 system")
        sealed = out + ".sealed"
        try:
            from_ipsw(ipsw, IOS6_ROOT, sealed)
            vfdecrypt.decrypt_rootfs(sealed, IOS6_ROOT_KEY, out + ".part")
            os.replace(out + ".part", out)
        finally:
            if os.path.exists(sealed):
                os.remove(sealed)
    return out


@contextlib.contextmanager
def ios10_image(ipsw: str):
    """The iOS 10.2.1 root filesystem (2.1 GB), deleted again after use."""
    out = os.path.join(home(), "ios10_root.dmg")
    console.info("· extracting the iOS 10.2.1 system")
    from_ipsw(ipsw, IOS10_ROOT, out)
    try:
        yield out
    finally:
        os.remove(out)


@contextlib.contextmanager
def mounted(image: str, *, only: tuple[str, ...] = ()):
    """The files of a disk image. A Mac mounts it, without owners. Elsewhere they are copied out: with `only` just those,
    for now; else all of them, and they stay in a folder next to the image (iOS 6: 1.7 GB)."""
    if portable():
        folder = tempfile.mkdtemp(prefix=".files-", dir=home()) if only else os.path.splitext(image)[0]
        try:
            if only or not os.path.isdir(folder):
                console.info(f"· reading {os.path.basename(image)}")
                new = folder if only else folder + ".new"
                if not only and os.path.isdir(new):
                    hfs.remove(new)
                with contextlib.closing(hfs.Image(image)) as opened:
                    hfs.Volume(opened).extract(new, only=only)
                if not only:
                    os.rename(new, folder)
            yield folder
        finally:
            if only:
                hfs.remove(folder)
        return
    point = tempfile.mkdtemp(prefix="n0ir-")
    try:
        r = subprocess.run(["hdiutil", "attach", "-nobrowse", "-owners", "off", "-noverify", "-readonly",
                            "-mountpoint", point, image], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        if r.returncode:
            raise N0irError(f"could not mount {os.path.basename(image)}: {(r.stderr or r.stdout).strip()}")
        try:
            yield point
        finally:
            for force in ([], ["-force"]):
                if not subprocess.run(["hdiutil", "detach", *force, point], capture_output=True).returncode:
                    break
    finally:
        with contextlib.suppress(OSError):
            os.rmdir(point)
