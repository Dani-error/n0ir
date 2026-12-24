# n0ir - checkm8/PongoOS boot framework for the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The iOS 6 userland recipe: everything that differs from a stock 6.1.4 tree.

`build_tree` turns a mounted stock iPhone5,1 6.1.4 (10B350) root filesystem into an
"adapted" tree holding only the files that change. tools/build_hfs_flash.py lays that
tree over the stock one for a fresh flash, and `Live` compares it with (and installs
it on) an iPod that is already running iOS 6, over SSH.

The big binaries are described by n0ir/data/ios6_10B350.json: offset, new bytes and a
hash of each accepted original. Nothing is written unless the original matches.
"""
from __future__ import annotations

import hashlib
import json
import os
import plistlib
import shlex
import shutil
import signal
import struct
import subprocess
import time
from dataclasses import dataclass

from . import console, toolchain
from .errors import N0irError

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "ios6_10B350.json")
CACHE = "System/Library/Caches/com.apple.dyld/dyld_shared_cache_armv7s"
BACKBOARDD_PLIST = "System/Library/LaunchDaemons/com.apple.backboardd.plist"
NULLHAL = "Library/Audio/Plug-Ins/HAL/NullHALPlugin.pdev/NullHALPlugin"
MTPROPS = "usr/share/firmware/multitouch/N102.mtprops"
SPRINGBOARD = "System/Library/CoreServices/SpringBoard.app"
FSTAB = "private/etc/fstab"
SETUP_PREFS = "private/var/mobile/Library/Preferences/com.apple.purplebuddy.plist"

# Software CoreAnimation: the GPU bridge (tools/a8gpu) is not usable yet.
SOFTWARE_RENDER_ENV = {"CA_NO_ACCEL": "1", "CA_ENABLE_OGL": "0"}
FSTAB_DATA = (b"/dev/disk0s2 / hfs rw 0 1\n"
              b"/dev/disk0s1 /private/var hfs rw,nosuid,nodev 0 2\n")
SETUP_DONE = {"AssistantPresented": True, "SetupDone": True,
              "SetupFinishedAllSteps": True, "SetupVersion": 3}
LOGS = "/var/mobile/Library/Logs"


# ---------------------------------------------------------------- byte edits
@dataclass(frozen=True)
class ByteEdit:
    off: int
    new: bytes
    old: tuple[str, ...]      # accepted originals, truncated SHA-256
    note: str = ""

    def state(self, cur: bytes) -> str:
        """'done', 'todo' or 'unknown' for the bytes currently at `off`."""
        if cur == self.new:
            return "done"
        return "todo" if digest(cur) in self.old else "unknown"


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:16]


def load_edits(path: str = DATA) -> dict[str, tuple[int, list[ByteEdit]]]:
    """{relative path: (file size, edits)} from the recipe file."""
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    return {rel: (ent["size"], [ByteEdit(int(e["off"], 16), bytes.fromhex(e["new"]),
                                         tuple(e["old"]), e.get("note", ""))
                                for e in ent["edits"]])
            for rel, ent in raw["files"].items()}


def patch_file(path: str, size: int, edits: list[ByteEdit]) -> int:
    """Apply `edits` in place; all are checked before the first write. Idempotent."""
    actual = os.path.getsize(path)
    if actual != size:
        raise N0irError(f"{path}: {actual} bytes, expected {size} (not iPhone5,1 6.1.4 10B350?)")
    with open(path, "r+b") as f:
        todo = []
        for e in edits:
            f.seek(e.off)
            cur = f.read(len(e.new))
            st = e.state(cur)
            if st == "unknown":
                raise N0irError(f"{path} @ {e.off:#x}: unexpected original bytes; nothing written")
            if st == "todo":
                todo.append(e)
        for e in todo:
            f.seek(e.off)
            f.write(e.new)
    return len(todo)


def realign_linkedit_16k(data: bytes) -> bytes:
    """Move a thin 32-bit Mach-O's __LINKEDIT vmaddr up to a 16 KB boundary.

    When __DATA ends inside a 16 KB page that __LINKEDIT also uses, the A8 kernel maps
    that page read-only and dyld's relocation writes fault. dyld derives the linkedit
    base from vmaddr - fileoff, so moving only the address is enough (method from
    Skeuse's patch_linkedit16k.py).
    """
    if data[:4] != b"\xce\xfa\xed\xfe":
        raise N0irError("not a thin 32-bit Mach-O")
    out = bytearray(data)
    off = 28
    for _ in range(struct.unpack_from("<I", data, 16)[0]):
        cmd, size = struct.unpack_from("<II", data, off)
        if cmd == 1 and data[off + 8:off + 24].rstrip(b"\0") == b"__LINKEDIT":
            va = struct.unpack_from("<I", data, off + 24)[0]
            struct.pack_into("<I", out, off + 24, (va + 0x3FFF) & ~0x3FFF)
            return bytes(out)
        off += size
    raise N0irError("no __LINKEDIT segment")


# ---------------------------------------------------------------- build
def _read(root: str, rel: str) -> bytes:
    path = os.path.join(root, rel)
    if not os.path.isfile(path):
        raise N0irError(f"stock root filesystem has no /{rel}")
    with open(path, "rb") as f:
        return f.read()


def _write(root: str, rel: str, data: bytes, mode: int = 0o644) -> None:
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    os.chmod(path, mode)


def build_tree(rootfs: str, out: str, mtprops: str | None = None) -> list[str]:
    """Write the adapted files under `out`; returns their relative paths."""
    console.step("Building the adapted iOS 6 files")
    recipe = load_edits()
    done = []
    for rel, (size, edits) in recipe.items():
        src, dst = os.path.join(rootfs, rel), os.path.join(out, rel)
        if not os.path.isfile(src):
            raise N0irError(f"stock root filesystem has no /{rel}")
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        # Patch a temporary copy: a refused file must not be left looking finished.
        shutil.copyfile(src, dst + ".tmp")
        try:
            patch_file(dst + ".tmp", size, edits)
        except N0irError:
            os.remove(dst + ".tmp")
            raise
        os.chmod(dst + ".tmp", os.stat(src).st_mode & 0o7777)
        os.replace(dst + ".tmp", dst)
        done.append(rel)

    _write(out, NULLHAL, realign_linkedit_16k(_read(rootfs, NULLHAL)), 0o775)
    # The iPod has the iPhone 5's 640x1136 panel, so its capability plist fits.
    _write(out, f"{SPRINGBOARD}/N102AP.plist", _read(rootfs, f"{SPRINGBOARD}/N41AP.plist"))
    pl = plistlib.loads(_read(rootfs, BACKBOARDD_PLIST))
    pl["EnvironmentVariables"] = {**pl.get("EnvironmentVariables", {}), **SOFTWARE_RENDER_ENV}
    _write(out, BACKBOARDD_PLIST, plistlib.dumps(pl, fmt=plistlib.FMT_BINARY))
    _write(out, FSTAB, FSTAB_DATA)
    _write(out, SETUP_PREFS, plistlib.dumps(SETUP_DONE, fmt=plistlib.FMT_BINARY))
    done += [NULLHAL, f"{SPRINGBOARD}/N102AP.plist", BACKBOARDD_PLIST, FSTAB, SETUP_PREFS]
    if mtprops:
        with open(mtprops, "rb") as f:
            _write(out, MTPROPS, f.read())
        done.append(MTPROPS)
    else:
        console.warn("no --mtprops: touch needs N102.mtprops from an iPod7,1 iOS root filesystem")
    for rel in done:
        console.info(f"  /{rel}")
    console.ok(f"{len(done)} files in {out}")
    return done


def same_content(rel: str, a: bytes, b: bytes) -> bool:
    if rel.endswith(".plist"):
        try:
            return plistlib.loads(a) == plistlib.loads(b)
        except Exception:  # noqa: BLE001 - not a plist after all: compare bytes
            pass
    return a == b


# ---------------------------------------------------------------- live device
class Live:
    """Compare or install the adapted tree on an iPod booted into iOS 6."""

    def __init__(self, tree: str, key: str, helpers: str | None = None,
                 port: int = 2223, runner=None):
        self.tree, self.helpers, self.port = tree, helpers, port
        if not os.path.isdir(tree):
            raise N0irError(f"no adapted tree at {tree}; run `n0ir ios6 build` first")
        self._runner = runner or self._ssh
        self.key = key
        self._tunnel = None

    def __enter__(self):
        if self._runner == self._ssh:
            if not os.path.isfile(self.key):
                raise N0irError(f"no SSH key at {self.key} (made by tools/build_ios6_overlay.py)")
            self._tunnel = subprocess.Popen(
                [toolchain.find("iproxy"), str(self.port), "22"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(1.0)
        return self

    def __exit__(self, *_exc):
        if self._tunnel:
            self._tunnel.send_signal(signal.SIGTERM)
            self._tunnel.wait()

    def _ssh(self, command: str, stdin: bytes = b"") -> tuple[int, bytes]:
        proc = subprocess.run(
            ["ssh", "-i", self.key, "-o", "BatchMode=yes", "-o", "ConnectTimeout=10",
             "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null",
             "-o", "LogLevel=ERROR", "-p", str(self.port), "root@127.0.0.1", command],
            input=stdin, capture_output=True, timeout=300)
        if proc.returncode == 255:
            raise N0irError("cannot reach iOS 6 over SSH; is the iPod booted and plugged in? "
                            + proc.stderr.decode("utf-8", "replace").strip())
        return proc.returncode, proc.stdout

    def run(self, command: str, stdin: bytes = b"") -> bytes:
        rc, out = self._runner(command, stdin)
        if rc:
            raise N0irError(f"on the iPod: {command[:80]!r} failed (exit {rc})")
        return out

    def push(self, rel: str, data: bytes, mode: int) -> None:
        """Install one file: write beside it, check the size, then rename over it.

        The rename matters: iOS 6 keeps a code signature cached per inode, so writing
        into a binary that has already run gets it killed.
        """
        dst = shlex.quote("/" + rel)
        self.run(f"mkdir -p {shlex.quote(os.path.dirname('/' + rel))} && cat > {dst}.n0ir-new", data)
        size = self.run(f"ls -ln {dst}.n0ir-new").split()
        if len(size) < 5 or int(size[4]) != len(data):
            raise N0irError(f"/{rel}: incomplete copy; the original was left alone")
        owner = "" if "/mobile/" not in rel else f" && chown mobile:mobile {dst}.n0ir-new"
        # Keep the first version of anything replaced, except our own helpers.
        keep = "" if rel.startswith("private/var/") or "n0ir_" in rel else (
            f"[ ! -f {dst} ] || [ -e {dst}.stock ] || cp -p {dst} {dst}.stock; ")
        self.run(f"{keep}"
                 f"chmod {mode:o} {dst}.n0ir-new{owner} && mv {dst}.n0ir-new {dst}")

    # The shared cache is 244 MB and in use, so it is edited in place.
    def cache_state(self) -> dict[str, list[tuple[ByteEdit, bytes]]]:
        _, edits = load_edits()[CACHE]
        spans = " ".join(f"{e.off:x}:{len(e.new):x}" for e in edits)
        lines = self.run(f"/var/root/n0ir_poke -r /{CACHE} {spans}").split()
        if len(lines) != len(edits):
            raise N0irError("could not read the shared cache; push the helpers first "
                            "(tools/build_ios6_helpers.sh, then `n0ir ios6 apply`)")
        out: dict[str, list[tuple[ByteEdit, bytes]]] = {"done": [], "todo": [], "unknown": []}
        for e, hexed in zip(edits, lines):
            cur = bytes.fromhex(hexed.decode())
            out[e.state(cur)].append((e, cur))
        return out

    def tree_files(self) -> list[str]:
        out = []
        for base, _dirs, names in os.walk(self.tree):
            out += [os.path.relpath(os.path.join(base, n), self.tree) for n in names]
        return sorted(r for r in out if r != CACHE and not r.endswith(".tmp"))

    def push_helpers(self) -> None:
        for name in ("n0ir_poke", "n0ir_stackshot", "n0ir_prof", "n0ir_gltest", "n0ir_catest", "n0ir_ioreg", "n0ir_chroot"):
            path = os.path.join(self.helpers or "", name)
            if not os.path.isfile(path):
                raise N0irError(f"no {path}; run tools/build_ios6_helpers.sh")
            with open(path, "rb") as f:
                self.push(f"private/var/root/{name}", f.read(), 0o755)

    def sync(self, *, write: bool) -> int:
        """Report (and with `write`, fix) every difference. Returns how many are left."""
        console.step("Applying the iOS 6 recipe" if write else "Checking iOS 6 against the recipe")
        if write:
            self.push_helpers()
        left = changed = 0
        for rel in self.tree_files():
            local = os.path.join(self.tree, rel)
            want = _read(self.tree, rel)
            rc, cur = self._runner(f"cat {shlex.quote('/' + rel)} 2>/dev/null", b"")
            if rc == 0 and same_content(rel, cur, want):
                console.ok(f"/{rel}")
            elif write:
                self.push(rel, want, os.stat(local).st_mode & 0o7777)
                console.ok(f"/{rel} (installed)")
                changed += 1
            else:
                console.warn(f"/{rel} {'differs' if rc == 0 else 'is missing'}")
                left += 1
        st = self.cache_state()
        if st["unknown"]:
            where = ", ".join(hex(e.off) for e, _ in st["unknown"][:5])
            raise N0irError(f"shared cache: unexpected bytes at {where}; not a known 10B350 cache")
        if st["todo"] and write:
            self.run("set -e; " + "; ".join(
                f"/var/root/n0ir_poke /{CACHE} {e.off + i:#x} {e.new[i:i + 64].hex()} "
                f"{cur[i:i + 64].hex()}"
                for e, cur in st["todo"] for i in range(0, len(cur), 64)))
            changed += len(st["todo"])
            st = self.cache_state()
        left += len(st["todo"])
        report = console.ok if not st["todo"] else console.warn
        report(f"shared cache: {len(st['done'])} edits in place, {len(st['todo'])} missing")
        if changed:
            console.info("Reboot the iPod (DFU, then `n0ir boot`) for the changes to take effect.")
        return left

    def set_debug(self, on: bool) -> None:
        """Wrap (or unwrap) backboardd and SpringBoard with the logging dylibs."""
        for rel, lib, log in (("usr/libexec/backboardd", "n0ir_frametrace", "bb.log"),
                              (f"{SPRINGBOARD}/SpringBoard", "n0ir_crashlog", "sb.log")):
            dst = "/" + rel
            wrapped = self._runner(f"[ -f {dst}.real ]", b"")[0] == 0
            if not on:
                if wrapped:
                    self.run(f"cp -p {dst}.real {dst}.n0ir-new && mv {dst}.n0ir-new {dst} "
                             f"&& mv {dst}.real {dst}.stock")
                console.ok(f"{dst}: stock binary")
                continue
            with open(os.path.join(self.helpers or "", lib + ".dylib"), "rb") as f:
                self.push(f"usr/lib/{lib}.dylib", f.read(), 0o755)
            if not wrapped:
                self.run(f"cp -p {dst} {dst}.real")
            script = (f"#!/bin/sh\nexec /usr/bin/env DYLD_INSERT_LIBRARIES=/usr/lib/{lib}.dylib "
                      f"{dst}.real \"$@\" >{LOGS}/{log} 2>&1\n")
            self.run(f"cat > {dst}.n0ir-new && chmod 755 {dst}.n0ir-new && mv {dst}.n0ir-new {dst}",
                     script.encode())
            console.ok(f"{dst}: logging to {LOGS}/{log}")
        if on:
            self.run(f": >> {LOGS}/sb.crash; chmod 666 {LOGS}/sb.crash; "
                     f"echo 0 > {LOGS}/ft_mode; chmod 644 {LOGS}/ft_mode")
