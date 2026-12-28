# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The iOS 6 userland recipe: everything that differs from a stock 6.1.4 tree.

`build_tree` turns a mounted stock iPhone5,1 6.1.4 (10B350) root filesystem into an
"adapted" tree holding only the files that change. n0ir/flash.py lays that
tree over the stock one for a fresh install, and `Live` compares it with (and installs
it on) a device that is already running iOS 6, over SSH.

The big binaries are described by n0ir/data/ios6_10B350.json: offset, new bytes and a
hash of each accepted original. Nothing is written unless the original matches.
"""
from __future__ import annotations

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
from .devices import Profile
from .errors import N0irError
from .parts import Build
from .parts.base import digest
from .parts.base import helper as _helper
from .parts.base import read as _read
from .parts.base import write as _write
from .parts.motion import MOTION_JOB

_HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
DATA = os.path.join(_HERE, "ios6_10B350.json")
REALIGN = os.path.join(_HERE, "ios6_realign16k.txt")
CACHE = "System/Library/Caches/com.apple.dyld/dyld_shared_cache_armv7s"
BACKBOARDD_PLIST = "System/Library/LaunchDaemons/com.apple.backboardd.plist"
UI_LAUNCHER = "usr/libexec/n0ir_ui"
FTP_PROXY_JOB = "System/Library/LaunchDaemons/com.apple.ftp-proxy-embedded.plist"
FAIRPLAY_JOB = "System/Library/LaunchDaemons/com.apple.fairplayd.N41.plist"
SPRINGBOARD_PLIST = "System/Library/LaunchDaemons/com.apple.SpringBoard.plist"
FSTAB = "private/etc/fstab"

FSTAB_DATA = (b"/dev/disk0s2 / hfs rw 0 1\n"
              b"/dev/disk0s1 /private/var hfs rw,nosuid,nodev 0 2\n")
LOGS = "/var/mobile/Library/Logs"
# Written only while they exist: `n0ir ios6 debug` makes them.
DEBUG_LOGS = (*(f"{LOGS}/{n}" for n in ("bb.log", "sb.log", "sb.crash", "h6isp.log", "h264enc.log", "h264dec.log")),
              "/var/log/n0ir_wifiloader.log")
KEYWRAP_LIB = "usr/lib/n0ir_keywrap.dylib"
PASSCODE_LIB = "usr/lib/n0ir_passcode.dylib"
PASSCODE_TOOL = "usr/libexec/n0ir_passcoded"
PASSCODE_JOB = "System/Library/LaunchDaemons/com.n0ir.passcoded.plist"
PASSCODE_FILE = "db/n0ir_passcode"      # below /private/var; an empty file means no passcode
# Only with the jailbreak: converts what packages install (tools/device/tweaks/n0ir_tweakfix.c).
TWEAKFIX_TOOL = "usr/libexec/n0ir_tweakfix"
TWEAKFIX_JOB = "System/Library/LaunchDaemons/com.n0ir.tweakfix.plist"
SECURITYD_JOB = "System/Library/LaunchDaemons/com.apple.securityd.plist"
# Stock files that are left out, as in Skeuse:
REMOVED = (
    "usr/libexec/cc_fips_test",                                         # fails on this kernel and stops the boot
    "System/Library/LaunchDaemons/com.apple.ubd.plist",                 # iCloud documents: spins without a network
    "System/Library/LaunchDaemons/com.apple.itdbprep.server.plist",     # these three only fail and restart
    "System/Library/LaunchDaemons/com.apple.lskdrl.plist",
    "System/Library/LaunchDaemons/com.apple.nfsconf.plist",
    # "Erase All Content" and "Erase Data" after ten wrong codes: it reformats Data, where the GPU compiler lives.
    "System/Library/LaunchDaemons/com.apple.mobile.obliteration.plist",
    # iOS downloads the newest iOS for this device by itself (12.5.8) and offers to install it over iOS 6.
    "System/Library/LaunchDaemons/com.apple.softwareupdateservicesd.plist",
    "System/Library/LaunchDaemons/com.apple.mobile.softwareupdated.plist",
    # Asks the Mac for the rights to protected purchases. The Mac refuses (-42001) and cancels the whole sync, music too.
    # The whole folder: with one module that cannot be loaded, the sync service stops.
    "System/Library/SyncBundles/AirFair.syncBundle",
)
# Optional SSH. libz, libiconv, libgcc_s and libncurses.5.4 are in iOS 6's shared cache; these libraries are not.
SSH_FILES = (
    "usr/sbin/sshd", "usr/bin/ssh-keygen", "usr/lib/libcrypto.0.9.8.dylib", "usr/lib/libncurses.5.dylib",
    "usr/lib/libreadline.6.0.dylib", "usr/lib/libhistory.6.0.dylib", "bin/bash", "bin/sh", "bin/cat", "bin/chmod",
    "bin/cp", "bin/date", "bin/grep", "bin/kill", "bin/ln", "bin/ls", "bin/mkdir", "bin/mv", "bin/rm", "bin/sleep",
    "bin/tar", "sbin/dmesg", "usr/bin/env", "usr/bin/find", "usr/bin/head", "usr/bin/killall", "usr/bin/tail",
    "usr/bin/which")
SSHD_CONFIG = b"""\
Protocol 2
HostKey /etc/ssh/ssh_host_ed25519_key
PermitRootLogin without-password
PubkeyAuthentication yes
AuthorizedKeysFile .ssh/authorized_keys
PasswordAuthentication no
ChallengeResponseAuthentication no
UsePrivilegeSeparation no
StrictModes no
UseDNS no
"""
# Jobs whose output `n0ir ios6 debug` sends to a file.
LOGGED_JOBS = {MOTION_JOB: "/var/log/n0ir_oscar.log", TWEAKFIX_JOB: "/var/log/n0ir_tweakfix.log",
               "System/Library/LaunchDaemons/com.n0ir.agxcompilerd.plist": "/var/log/agx_compilerd.log"}
SSHD_JOB = {"Label": "com.openssh.sshd", "ProgramArguments": ["/usr/sbin/sshd", "-i"], "SessionCreate": True,
            "Sockets": {"Listeners": {"SockServiceName": "ssh"}}, "inetdCompatibility": {"Wait": False},
            "StandardErrorPath": "/dev/null"}
BIG = 64 << 20               # compared by size only: reading one back takes minutes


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


def load_edits(device: Profile, path: str = DATA) -> dict[str, tuple[int, list[ByteEdit]]]:
    """{relative path: (file size, edits)} from the recipe file. An edit with "only" is for that one model, or
    with "pages-16k" for every device that gives 32-bit programs 16 KB pages. A file without edits for this device is left out."""
    mine = {None, device.product_type, *(["pages-16k"] if device.page_size == 0x4000 else [])}
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    found = {rel: (ent["size"], [ByteEdit(int(e["off"], 16), bytes.fromhex(e["new"]), tuple(e["old"]), e.get("note", ""))
                                 for e in ent["edits"] if e.get("only") in mine])
             for rel, ent in raw["files"].items()}
    return {rel: (size, edits) for rel, (size, edits) in found.items() if edits}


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
def realign_list(path: str = REALIGN) -> list[str]:
    with open(path, encoding="utf-8") as f:
        return [ln.strip() for ln in f if ln.strip() and not ln.startswith("#")]


def build_tree(device: Profile, rootfs: str, out: str, *, helpers: str, programs: str | None = None,
               ios10: str | None = None, gpu: str | None = None,
               keychain: bool = False, ssh: tuple[str, str] | None = None) -> list[str]:
    """Write the adapted files under `out`; returns their relative paths.

    `rootfs` is the mounted stock 6.1.4 root and `helpers` the output of tools/scripts/build_device.sh,
    `programs` that of build_model.sh.
    `ios10` is the mounted root of the device's own 10.2.1: firmware for touch, Wi-Fi, Bluetooth, cameras and motion.
    `gpu` is a directory made by tools/python/gpu/build_overlay.py; without it the UI is drawn in software.
    `keychain` lets iOS 6 save passwords under a random key kept on the device, weaker than Apple's
    hardware keys. `ssh` is (root with armv7 OpenSSH and bash, folder for the login key).
    """
    console.step("Building the adapted iOS 6 files")
    recipe = load_edits(device)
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

    plugins = realign_list() if device.page_size == 0x4000 else []
    for rel in plugins:
        _write(out, rel, realign_linkedit_16k(_read(rootfs, rel)), 0o755)
    b = Build(rootfs, out, helpers, ios10, gpu, programs)
    pl = plistlib.loads(b.stock(BACKBOARDD_PLIST))
    pl["ProgramArguments"] = ["/" + UI_LAUNCHER]        # picks GPU or software drawing
    done += [b.plist(BACKBOARDD_PLIST, pl), b.program(UI_LAUNCHER), b.write(FTP_PROXY_JOB, ftp_proxy_job(b.stock(FTP_PROXY_JOB))),
             b.write(FAIRPLAY_JOB, fairplay_job(b.stock(FAIRPLAY_JOB))),
             b.write(SPRINGBOARD_PLIST, springboard_job(b.stock(SPRINGBOARD_PLIST))), b.write(FSTAB, FSTAB_DATA)]
    done += _add_passcode(out, helpers)
    if keychain:
        done += _add_keychain(rootfs, out, helpers)
    if ssh:
        done += _add_ssh(rootfs, out, *ssh)
    if not ios10:
        console.warn("no iOS 10.2.1 root: touch, Wi-Fi, Bluetooth, the cameras and rotation will not work")
    for part in device.parts:
        if ios10 or not part.from_ios10:
            done += part.add(b)
    done += plugins
    if twice := {rel for rel in done if done.count(rel) > 1}:
        raise N0irError(f"two parts write the same file: {', '.join(sorted(twice))}")
    console.ok(f"{len(done) - len(plugins)} files and {len(plugins)} realigned plug-ins in {out}")
    return done


def with_inserted(job: bytes, current: bytes) -> bytes:
    """`job` with the libraries `current` loads into its program: the jailbreak's are not ours to remove."""
    libs = plistlib.loads(current).get("EnvironmentVariables", {}).get("DYLD_INSERT_LIBRARIES")
    if not libs:
        return job
    pl = plistlib.loads(job)
    pl.setdefault("EnvironmentVariables", {})["DYLD_INSERT_LIBRARIES"] = libs
    return plistlib.dumps(pl, fmt=plistlib.FMT_BINARY)


def springboard_job(stock: bytes) -> bytes:
    """SpringBoard's job, allowed to start again after 1 second instead of 5.

    n0ir_ui tests the GPU before it becomes backboardd. Meanwhile some service asks for SpringBoard, so launchd starts it
    too early. backboardd stops it to start it itself, and launchd then sat out the 5 seconds with a black screen.
    """
    pl = plistlib.loads(stock)
    pl["ThrottleInterval"] = 1
    return plistlib.dumps(pl, fmt=plistlib.FMT_BINARY)


def ftp_proxy_job(stock: bytes) -> bytes:
    """The FTP proxy's job, listening on 127.0.0.1 instead of "localhost".

    The hotspot service (misd) loads this job as it starts and looks the name up through mDNSResponder. That one waits
    for wifid, and wifid for misd: when the three start at the same moment none goes on, and SpringBoard,
    which asks misd before its first frame, leaves the screen black. An address needs no lookup.
    """
    pl = plistlib.loads(stock)
    pl["Sockets"]["Listeners"]["SockNodeName"] = "127.0.0.1"
    return plistlib.dumps(pl, fmt=plistlib.FMT_BINARY)


def fairplay_job(stock: bytes) -> bytes:
    """fairplayd's job without its limit to iPhone5,1.

    Finder and iTunes shake hands with this service before they add music. Without it every sync stops with "SyncFailed".
    """
    pl = plistlib.loads(stock)
    pl.pop("LimitLoadToHardware", None)
    return plistlib.dumps(pl, fmt=plistlib.FMT_BINARY)


def _add_ssh(rootfs: str, out: str, bootstrap: str, keys: str) -> list[str]:
    """OpenSSH and bash (armv7) with key-only login, for `n0ir ssh` and `n0ir ios6`."""
    missing = [r for r in SSH_FILES if not os.path.lexists(os.path.join(bootstrap, r))]
    if missing:
        raise N0irError(f"{bootstrap} has no " + ", ".join(missing))
    os.makedirs(keys, mode=0o700, exist_ok=True)
    made = {}
    for name in ("ssh_host_ed25519_key", "id_ed25519"):
        path = os.path.join(keys, name)
        if not os.path.exists(path):
            subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "n0ir", "-f", path], check=True)
        made[name], made[name + ".pub"] = _read(keys, name), _read(keys, name + ".pub")
    for rel in SSH_FILES:
        src, dst = os.path.join(bootstrap, rel), os.path.join(out, rel)
        if os.path.lexists(os.path.join(rootfs, rel)):
            raise N0irError(f"/{rel} is part of stock iOS 6; refusing to replace it")
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if os.path.lexists(dst):
            os.remove(dst)
        shutil.copy2(src, dst, follow_symlinks=False)
    files = {"private/etc/ssh/sshd_config": (SSHD_CONFIG, 0o644),
             "private/etc/ssh/ssh_host_ed25519_key": (made["ssh_host_ed25519_key"], 0o600),
             "private/etc/ssh/ssh_host_ed25519_key.pub": (made["ssh_host_ed25519_key.pub"], 0o644),
             "Library/LaunchDaemons/com.openssh.sshd.plist": (plistlib.dumps(SSHD_JOB), 0o644),
             "private/var/root/.ssh/authorized_keys": (made["id_ed25519.pub"], 0o600)}
    for rel, (data, mode) in files.items():
        _write(out, rel, data, mode)
    os.chmod(os.path.join(out, "private/var/root/.ssh"), 0o700)
    return [*SSH_FILES, *files]


def _add_passcode(out: str, helpers: str | None) -> list[str]:
    """The service and library that the shared-cache edits for MobileKeyBag call (see tools/device/system/n0ir_passcoded.c)."""
    _write(out, PASSCODE_LIB, _helper(helpers, os.path.basename(PASSCODE_LIB)), 0o755)
    _write(out, PASSCODE_TOOL, _helper(helpers, os.path.basename(PASSCODE_TOOL)), 0o755)
    job = {"Label": "com.n0ir.passcoded", "ProgramArguments": ["/" + PASSCODE_TOOL], "RunAtLoad": True, "KeepAlive": True,
           "MachServices": {"com.n0ir.passcoded": True}}
    _write(out, PASSCODE_JOB, plistlib.dumps(job, fmt=plistlib.FMT_BINARY))
    return [PASSCODE_LIB, PASSCODE_TOOL, PASSCODE_JOB]


def _add_tweakfix(out: str, programs: str | None) -> list[str]:
    """Convert old tweaks at every start and whenever a package installs something."""
    _write(out, TWEAKFIX_TOOL, _helper(programs, os.path.basename(TWEAKFIX_TOOL)), 0o755)
    job = {"Label": "com.n0ir.tweakfix", "ProgramArguments": ["/" + TWEAKFIX_TOOL, "--watch"], "RunAtLoad": True,
           "KeepAlive": True}
    _write(out, TWEAKFIX_JOB, plistlib.dumps(job, fmt=plistlib.FMT_BINARY))
    return [TWEAKFIX_TOOL, TWEAKFIX_JOB]


def _add_keychain(rootfs: str, out: str, helpers: str | None) -> list[str]:
    path = os.path.join(helpers or "", os.path.basename(KEYWRAP_LIB))
    if not os.path.isfile(path):
        raise N0irError(f"no {path}; run tools/scripts/build_device.sh first")
    with open(path, "rb") as f:
        _write(out, KEYWRAP_LIB, f.read(), 0o755)
    job = plistlib.loads(_read(rootfs, SECURITYD_JOB))
    job.setdefault("EnvironmentVariables", {})["DYLD_INSERT_LIBRARIES"] = "/" + KEYWRAP_LIB
    _write(out, SECURITYD_JOB, plistlib.dumps(job, fmt=plistlib.FMT_BINARY))
    return [KEYWRAP_LIB, SECURITYD_JOB]


def same_content(rel: str, a: bytes, b: bytes) -> bool:
    if rel.endswith(".plist"):
        try:
            return plistlib.loads(a) == plistlib.loads(b)
        except Exception:  # noqa: BLE001 - not a plist after all: compare bytes
            pass
    return a == b


# ---------------------------------------------------------------- live device
class Live:
    """Compare or install the adapted tree on a device booted into iOS 6."""

    def __init__(self, device: Profile, tree: str, key: str, helpers: str | None = None,
                 port: int = 2223, programs: str | None = None, runner=None, udid: str = ""):
        self.device, self.tree, self.helpers, self.port = device, tree, helpers, port
        self.programs, self.udid = programs, udid
        if not os.path.isdir(tree):
            raise N0irError(f"no adapted tree at {tree}; run `n0ir prepare` first")
        self._runner = runner or self._ssh
        self.key = key
        self._tunnel = None

    def __enter__(self):
        if self._runner == self._ssh:
            if not os.path.isfile(self.key):
                raise N0irError(f"no SSH key at {self.key} (see docs/install.md, SSH)")
            self._tunnel = subprocess.Popen(
                [toolchain.find("iproxy"), *(["-u", self.udid] if self.udid else []), str(self.port), "22"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(1.0)
        return self

    def __exit__(self, *_exc):
        if self._tunnel:
            self._tunnel.send_signal(signal.SIGTERM)
            self._tunnel.wait()

    def _login(self) -> list[str]:
        # Cydia's OpenSSH only has the older kind of host key, which a current ssh refuses by itself.
        return ["-i", self.key, "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "-o", "StrictHostKeyChecking=no",
                "-o", "UserKnownHostsFile=/dev/null", "-o", "HostKeyAlgorithms=+ssh-rsa", "-o", "LogLevel=ERROR",
                "-p", str(self.port), "root@127.0.0.1"]

    def _ssh(self, command: str, stdin: bytes = b"") -> tuple[int, bytes]:
        proc = subprocess.run(
            ["ssh", *self._login(), command],
            input=stdin, capture_output=True, timeout=300)
        if proc.returncode == 255:
            raise N0irError("cannot reach iOS 6 over SSH; is the device booted and plugged in? "
                            + proc.stderr.decode("utf-8", "replace").strip())
        return proc.returncode, proc.stdout

    def shell(self, command: str | None = None) -> int:
        return subprocess.call(["ssh", *self._login(), *([command] if command else [])])

    def run(self, command: str, stdin: bytes = b"") -> bytes:
        rc, out = self._runner(command, stdin)
        if rc:
            raise N0irError(f"on the device: {command[:80]!r} failed (exit {rc})")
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
        # The debug shell has no chown by default; root-owned and readable works too.
        owner = "" if "/mobile/" not in rel else (
            f" && {{ ! command -v chown >/dev/null || chown mobile:mobile {dst}.n0ir-new; }}")
        # Keep the first version of anything replaced, except our own helpers.
        keep = "" if rel.startswith("private/var/") or "n0ir_" in rel else (
            f"[ ! -f {dst} ] || [ -e {dst}.stock ] || cp -p {dst} {dst}.stock; ")
        self.run(f"{keep}"
                 f"chmod {mode:o} {dst}.n0ir-new{owner} && mv {dst}.n0ir-new {dst}")

    def clear_passcode(self) -> None:
        self.run(f"rm -f /private/var/{PASSCODE_FILE} && killall {os.path.basename(PASSCODE_TOOL)}")

    # The shared cache is 244 MB and in use, so it is edited in place.
    def cache_state(self) -> dict[str, list[tuple[ByteEdit, bytes]]]:
        self.need_helpers()
        _, edits = load_edits(self.device)[CACHE]
        spans = " ".join(f"{e.off:x}:{len(e.new):x}" for e in edits)
        lines = self.run(f"/var/root/n0ir_poke -r /{CACHE} {spans}").split()
        if len(lines) != len(edits):
            raise N0irError("could not read the shared cache; push the helpers first "
                            "(tools/scripts/build_device.sh, then `n0ir ios6 update`)")
        out: dict[str, list[tuple[ByteEdit, bytes]]] = {"done": [], "todo": [], "unknown": []}
        for e, hexed in zip(edits, lines):
            cur = bytes.fromhex(hexed.decode())
            out[e.state(cur)].append((e, cur))
        return out

    def tree_files(self) -> list[str]:
        out = []
        for base, _dirs, names in os.walk(self.tree):
            out += [os.path.relpath(os.path.join(base, n), self.tree) for n in names]
        return sorted(r for r in out if r != CACHE and not r.endswith(".tmp")
                      and not os.path.islink(os.path.join(self.tree, r)))

    def push_helpers(self) -> None:
        paths = [os.path.join(self.helpers or "", n)
                 for n in ("n0ir_poke", "n0ir_stackshot", "n0ir_prof", "n0ir_catest", "n0ir_ioreg")]
        chroot = os.path.join(self.programs or "", "n0ir_chroot")       # only with GPU drawing
        for path in paths + ([chroot] if os.path.isfile(chroot) else []):
            name = os.path.basename(path)
            if not os.path.isfile(path):
                raise N0irError(f"no {path}; run `n0ir tools`")
            with open(path, "rb") as f:
                self.push(f"private/var/root/{name}", f.read(), 0o755)

    def need_helpers(self) -> None:
        """A fresh install does not have them: they are only for work over SSH."""
        if self._runner("[ -x /var/root/n0ir_poke ]", b"")[0]:
            self.push_helpers()

    def not_executable(self) -> set[str]:
        """Programs of the tree that the device has without their run permission (or not at all)."""
        progs = [r for r in self.tree_files() if os.stat(os.path.join(self.tree, r)).st_mode & 0o100]
        if not progs:
            return set()
        names = " ".join(shlex.quote("/" + r) for r in progs)
        out = self.run(f'for f in {names}; do [ -x "$f" ] || echo "$f"; done').decode()
        return {line[1:] for line in out.splitlines()}

    def flush(self) -> None:
        """Write everything to storage: the DFU reset that usually follows would lose the last changes."""
        self.need_helpers()
        self.run("/var/root/n0ir_poke -s")

    def sync(self, *, write: bool) -> int:
        """Report (and with `write`, fix) every difference. Returns how many are left."""
        console.step("Applying the iOS 6 recipe" if write else "Checking iOS 6 against the recipe")
        if write:
            self.push_helpers()
        left = changed = 0
        no_exec = self.not_executable()
        for rel in self.tree_files():
            local = os.path.join(self.tree, rel)
            want = _read(self.tree, rel)
            if len(want) >= BIG:
                rc, cur = self._runner(f"ls -ln {shlex.quote('/' + rel)} 2>/dev/null", b"")
                same = rc == 0 and len(cur.split()) > 4 and int(cur.split()[4]) == len(want)
            else:
                rc, cur = self._runner(f"cat {shlex.quote('/' + rel)} 2>/dev/null", b"")
                if rel == SPRINGBOARD_PLIST and rc == 0:
                    want = with_inserted(want, cur)
                same = rc == 0 and same_content(rel, cur, want)
            same = same and rel not in no_exec
            if same:
                console.ok(f"/{rel}")
            elif write:
                self.push(rel, want, os.stat(local).st_mode & 0o7777)
                console.ok(f"/{rel} (installed)")
                changed += 1
            else:
                console.warn(f"/{rel} {'differs' if rc == 0 else 'is missing'}")
                left += 1
        present = self.run("for f in " + " ".join("/" + r for r in REMOVED) + '; do [ ! -e "$f" ] || echo "$f"; done')
        for path in present.decode().split():
            if write:
                self.run(f"mv {path} {path}.stock")
                console.ok(f"{path} (parked)")
                changed += 1
            else:
                console.warn(f"{path} should not be there")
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
        if write:
            self.flush()
        if changed:
            console.info("Reboot the device (DFU, then `n0ir boot`) for the changes to take effect.")
        return left

    def set_debug(self, on: bool) -> None:
        """Turn all logs on or off. A normal install writes none.

        n0ir's programs log only to files that already exist; the jobs in LOGGED_JOBS get their output sent to one.
        The frame log (backboardd) and the crash log (SpringBoard) are loaded through the environment. The binaries keep
        their names: Apple's camera code aborts SpringBoard when the process is called anything else.
        """
        lib = "/usr/lib/n0ir_crashlog.dylib"
        if on:
            for name in ("n0ir_frametrace", "n0ir_crashlog"):
                with open(os.path.join(self.helpers or "", name + ".dylib"), "rb") as f:
                    self.push(f"usr/lib/{name}.dylib", f.read(), 0o755)
        job = plistlib.loads(self.run(f"cat /{SPRINGBOARD_PLIST}"))
        env = job.setdefault("EnvironmentVariables", {})
        inserted = [i for i in env.pop("DYLD_INSERT_LIBRARIES", "").split(":") if i and i != lib]   # the jailbreak has one, too
        if inserted or on:
            env["DYLD_INSERT_LIBRARIES"] = ":".join(inserted + [lib] * on)
        if on:
            job["StandardOutPath"] = job["StandardErrorPath"] = f"{LOGS}/sb.log"
        else:
            job.pop("StandardOutPath", None)
            job.pop("StandardErrorPath", None)
        if not env:
            del job["EnvironmentVariables"]
        self.push(SPRINGBOARD_PLIST, plistlib.dumps(job, fmt=plistlib.FMT_BINARY), 0o644)
        for rel, log in LOGGED_JOBS.items():
            if stock := self.run(f"cat /{rel} 2>/dev/null || true"):
                job = plistlib.loads(stock)
                for key in ("StandardOutPath", "StandardErrorPath"):
                    job.pop(key, None)
                    if on:
                        job[key] = log
                self.push(rel, plistlib.dumps(job, fmt=plistlib.FMT_BINARY), 0o644)
        files = " ".join(DEBUG_LOGS)
        if on:
            self.run(f"touch {files}; chmod 666 {files}; "
                     f"echo 0 > {LOGS}/ft_mode; chmod 644 {LOGS}/ft_mode; : > {LOGS}/ui_trace")
        else:
            self.run(f"rm -f {files} {' '.join(LOGGED_JOBS.values())} {LOGS}/ui_trace {LOGS}/ft_mode")
        self.flush()
        console.ok(f"Logs {'on' if on else 'off and deleted'}, from the next boot (they are in {LOGS} and /var/log)")
