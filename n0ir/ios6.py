# n0ir - iOS 6 on the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The iOS 6 userland recipe: everything that differs from a stock 6.1.4 tree.

`build_tree` turns a mounted stock iPhone5,1 6.1.4 (10B350) root filesystem into an
"adapted" tree holding only the files that change. n0ir/flash.py lays that
tree over the stock one for a fresh install, and `Live` compares it with (and installs
it on) an iPod that is already running iOS 6, over SSH.

The big binaries are described by n0ir/data/ios6_10B350.json: offset, new bytes and a
hash of each accepted original. Nothing is written unless the original matches.
"""
from __future__ import annotations

import gzip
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

_HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
DATA = os.path.join(_HERE, "ios6_10B350.json")
REALIGN = os.path.join(_HERE, "ios6_realign16k.txt")
CACHE = "System/Library/Caches/com.apple.dyld/dyld_shared_cache_armv7s"
BACKBOARDD_PLIST = "System/Library/LaunchDaemons/com.apple.backboardd.plist"
UI_LAUNCHER = "usr/libexec/n0ir_ui"
GL_TEST = "usr/libexec/n0ir_gltest"
USB_PLIST = "System/Library/AppleUSBDevice/USBDeviceConfiguration.plist"
USB_CONFIG = "stdMuxPTPEthValIDA"        # what the N102AP device tree asks for
CPU_SPEED_TOOL = "usr/libexec/n0ir_clpc"
MOTION_TOOL = "usr/libexec/n0ir_oscar"
MOTION_JOB = "System/Library/LaunchDaemons/com.n0ir.oscar.plist"
# The file the iPod7,1 driver asks for, despite its name.
MOTION_FIRMWARE = "usr/standalone/firmware/oscar/coremotion-oscar2-iphone7.image"
CPU_SPEED_JOB = "System/Library/LaunchDaemons/com.n0ir.clpc.plist"
FTP_PROXY_JOB = "System/Library/LaunchDaemons/com.apple.ftp-proxy-embedded.plist"
THERMAL_TOOL = "usr/libexec/n0ir_thermal"
THERMAL_JOB = "System/Library/LaunchDaemons/com.n0ir.thermal.plist"
SPRINGBOARD_PLIST = "System/Library/LaunchDaemons/com.apple.SpringBoard.plist"
MTPROPS = "usr/share/firmware/multitouch/N102.mtprops"
SPRINGBOARD = "System/Library/CoreServices/SpringBoard.app"
FSTAB = "private/etc/fstab"

FSTAB_DATA = (b"/dev/disk0s2 / hfs rw 0 1\n"
              b"/dev/disk0s1 /private/var hfs rw,nosuid,nodev 0 2\n")
LOGS = "/var/mobile/Library/Logs"
# Written only while they exist: `n0ir ios6 debug` makes them.
DEBUG_LOGS = (*(f"{LOGS}/{n}" for n in ("bb.log", "sb.log", "sb.crash", "h6isp.log", "h264enc.log", "h264dec.log")),
              "/var/log/n0ir_wifiloader.log")
WIFI_LOADER = "usr/libexec/n0ir_wifiloader"
WIFI_JOB = "System/Library/LaunchDaemons/com.apple.wifiFirmwareLoader.plist"
WIFI_FIRMWARE = "usr/share/firmware/wifi/C-4345__s-B1"
CAPTIVE_PLIST = "System/Library/SystemConfiguration/CaptiveNetworkSupport.bundle/Info.plist"
BT_DIR = "private/etc/bluetool"
# iOS 6's BlueTool names its scripts after /product/product-id in the device tree (N102AP).
BT_PRODUCT_ID = "610d7a6bff211f3c5d3abc39ffb51c930cd0d874"
# Same module maker as the Wi-Fi firmware (C-4345__s-B1, vendor u = USI).
BT_MODULE = b"Bacchus USI"
BT_HCD = "BCM4345B1_Bacchus_USI.hcd"
# Script sequence from Skeuse: iOS 10's own, with the firmware loaded from a file.
_BT_SLEEP = "bcm -s 0x01,0x00,0x00,0x01,0x01,0x00,0x01,0x00,0x00,0x00,0x00,0x01"
BT_SCRIPTS = {
    "boot": ["device -D", "wake on", "power off", "msleep 100", "power on", "msleep 100", "hci reset",
             "bcm -B", "msleep 200", f"bcm -w /etc/bluetool/{BT_HCD}", "msleep 200", "device -s 115200",
             "msleep 200", "bcm -B", "msleep 200", "hci reset", "bcm -A", "bcm -N", _BT_SLEEP,
             "msleep 200", "quit"],
    "init": ["quit"],
    "deepsleep": ["device -D -S", "wake on", "hci reset", _BT_SLEEP, "wake off", "quit"],
}
CAMERA_PLUGIN = "System/Library/MediaCapture/H6ISP.mediacapture"
VIDEO_PLUGINS = (("System/Library/VideoEncoders/H264H2.videoencoder", "record", "tools/scripts/build_video_encoder.sh"),
                 ("System/Library/VideoDecoders/H264H2.videodecoder", "play", "tools/scripts/build_video_decoder.sh"))
CAMERA_DIR = "System/Library/MediaCapture/H6ISP"
CAMERA_FIRMWARE = "System/Library/PrivateFrameworks/H6ISPServices.framework/adc-athena.bin.gz"
# Sensor calibration inside iOS 10.2.1's own plug-in: name, offset, size, truncated SHA-256.
# IMX229 is the rear sensor, IMX190 the front one; two module makers each.
CAMERA_SETFILES = (
    ("IMX229_setfile_8521_01XX.bin", 0x8c000, 0xa2a0, "5000ad1a63ec267b"),
    ("IMX229_setfile_8522_01XX.bin", 0x97000, 0xa2a0, "a06f928a5b7286f4"),
    ("IMX190_setfile_1421_01XX.bin", 0x76000, 0xa710, "393aeccfc7d4f273"),
    ("IMX190_setfile_1422_01XX.bin", 0x81000, 0xa710, "84504ac2f0ebbdfc"),
)
# What build_tree takes from iOS 10.
FROM_IOS10 = (MTPROPS, WIFI_FIRMWARE, "usr/sbin/BlueTool", "usr/standalone/firmware/oscar", CAMERA_PLUGIN, CAMERA_FIRMWARE)
MEDIATOOLBOX = "System/Library/Frameworks/MediaToolbox.framework"
CAMERA_PLISTS = ("AVCaptureSession.plist", "CameraRollValidator.plist", "CameraSetup.plist",
                 "MediaValidator.plist", "PassthroughTrimValidator.plist")
KEYWRAP_LIB = "usr/lib/n0ir_keywrap.dylib"
PASSCODE_LIB = "usr/lib/n0ir_passcode.dylib"
PASSCODE_TOOL = "usr/libexec/n0ir_passcoded"
PASSCODE_JOB = "System/Library/LaunchDaemons/com.n0ir.passcoded.plist"
PASSCODE_FILE = "db/n0ir_passcode"      # below /private/var; an empty file means no passcode
# Only with the jailbreak: converts what packages install (tools/ipod/tweaks/n0ir_tweakfix.c).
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
    # iOS downloads the newest iOS for this iPod by itself (12.5.8) and offers to install it over iOS 6.
    "System/Library/LaunchDaemons/com.apple.softwareupdateservicesd.plist",
    "System/Library/LaunchDaemons/com.apple.mobile.softwareupdated.plist",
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
GPU_NEEDS = (
    "usr/lib/n0irgl/OpenGLES.framework/OpenGLES",
    "usr/lib/libn0irGPUCompat.dylib",
    "System/Library/Frameworks/OpenGLE1.framework/Info.plist",          # without it: no GL context, no message
    "System/Library/Frameworks/OpenGLE1.framework/GLEngin1.bundle/GLEngin1",
    "System/Library/Extensions/AGXGLDriver.bundle/AGXGLDriver",
    "System/Library/LaunchDaemons/com.n0ir.agxcompilerd.plist",
    "private/var/n0ir64/usr/lib/dyld",
    "private/var/n0ir64/usr/libexec/agx_compilerd",
)
BIG = 64 << 20               # compared by size only: reading one back takes minutes


# Capabilities the iPhone 5 has and an iPod touch does not (N41AP.plist against N78AP.plist).
IPHONE_ONLY = (
    "3Gvenice", "delay-sleep-for-headset-click", "gps", "hearingaid-audio-equalization",
    "hearingaid-low-energy-audio", "hearingaid-power-reduction", "hiccough-interval",
    "location-reminders", "magnetometer", "mms", "personal-hotspot", "proximity-sensor",
    "ringer-switch", "siri-gesture", "sms", "telephony", "telephony-maximum-generation",
    "unified-ipod", "video-stills")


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
def realign_list(path: str = REALIGN) -> list[str]:
    with open(path, encoding="utf-8") as f:
        return [ln.strip() for ln in f if ln.strip() and not ln.startswith("#")]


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


def ipod_capabilities(iphone5: bytes) -> bytes:
    """Turn the iPhone 5's capability plist (N41AP) into one for the iPod touch 6G.

    iOS 6 shows or hides phone features by these keys. The result matches the iPod touch 5G's
    own N78AP.plist (6.1.3), except that gas-gauge-battery stays, for the battery percentage.
    The panel is the iPhone 5's (640x1136), so everything about the screen fits as it is.
    """
    pl = plistlib.loads(iphone5)
    caps = pl["capabilities"]
    for key in IPHONE_ONLY:
        caps.pop(key, None)
    caps.update({"device-name": "iPod", "marketing-name": "iPod touch", "piezo-clicker": False})
    # Default home screen: Messages in the dock, FaceTime (MobilePhone's name on an iPod) first
    # on the page, no Compass or Nike. Only used until the user has a layout of their own.
    phone, sms = "com.apple.mobilephone", "com.apple.MobileSMS"
    swap = {phone: sms, sms: phone}
    icons = pl["iconState"]

    def convert(items: list) -> list:
        res = []
        for it in items:
            if isinstance(it, dict):
                it = {**it, "iconLists": [convert(page) for page in it["iconLists"]]}
            elif it in ("com.apple.compass", "com.apple.nike"):
                continue
            res.append(it if isinstance(it, dict) else swap.get(it, it))
        return res

    icons["buttonBar"] = convert(icons["buttonBar"])
    icons["iconLists"] = [convert(page) for page in icons["iconLists"]]
    return plistlib.dumps(pl, fmt=plistlib.FMT_BINARY)


def _helper(helpers: str | None, name: str) -> bytes:
    path = os.path.join(helpers or "", name)
    if not os.path.isfile(path):
        raise N0irError(f"no {path}; run tools/scripts/build_ipod.sh first")
    with open(path, "rb") as f:
        return f.read()


def build_tree(rootfs: str, out: str, *, helpers: str, ios10: str | None = None, gpu: str | None = None,
               keychain: bool = False, ssh: tuple[str, str] | None = None) -> list[str]:
    """Write the adapted files under `out`; returns their relative paths.

    `rootfs` is the mounted stock 6.1.4 root and `helpers` the output of tools/scripts/build_ipod.sh.
    `ios10` is the mounted iPod7,1 10.2.1 root: firmware for touch, Wi-Fi, Bluetooth, cameras and motion.
    `gpu` is a directory made by tools/python/gpu/build_overlay.py; without it the UI is drawn in software.
    `keychain` lets iOS 6 save passwords under a random key kept on the iPod, weaker than Apple's
    hardware keys. `ssh` is (root with armv7 OpenSSH and bash, folder for the login key).
    """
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

    plugins = realign_list()
    for rel in plugins:
        _write(out, rel, realign_linkedit_16k(_read(rootfs, rel)), 0o755)
    _write(out, f"{SPRINGBOARD}/N102AP.plist",
           ipod_capabilities(_read(rootfs, f"{SPRINGBOARD}/N41AP.plist")))
    pl = plistlib.loads(_read(rootfs, BACKBOARDD_PLIST))
    pl["ProgramArguments"] = ["/" + UI_LAUNCHER]        # picks GPU or software drawing
    _write(out, BACKBOARDD_PLIST, plistlib.dumps(pl, fmt=plistlib.FMT_BINARY))
    _write(out, UI_LAUNCHER, _helper(helpers, os.path.basename(UI_LAUNCHER)), 0o755)
    _write(out, USB_PLIST, usb_settings(_read(rootfs, USB_PLIST)))
    _write(out, FTP_PROXY_JOB, ftp_proxy_job(_read(rootfs, FTP_PROXY_JOB)))
    _write(out, SPRINGBOARD_PLIST, springboard_job(_read(rootfs, SPRINGBOARD_PLIST)))
    _write(out, FSTAB, FSTAB_DATA)
    done += [f"{SPRINGBOARD}/N102AP.plist", BACKBOARDD_PLIST, UI_LAUNCHER, USB_PLIST, FTP_PROXY_JOB, SPRINGBOARD_PLIST, FSTAB]
    if ios10:
        _write(out, MTPROPS, touch_settings(_read(ios10, MTPROPS)))
        done.append(MTPROPS)
        done += _add_wifi(rootfs, out, os.path.join(ios10, WIFI_FIRMWARE), helpers)
        done += _add_bluetooth(out, os.path.join(ios10, "usr/sbin/BlueTool"))
        done += _add_camera(rootfs, out, ios10, helpers)
        done += _add_motion(out, os.path.join(ios10, "usr/standalone/firmware/oscar"), helpers)
    else:
        console.warn("no iOS 10.2.1 root: touch, Wi-Fi, Bluetooth, the cameras and rotation will not work")
    done += _add_video(out, helpers) + _add_cpu_speed(out, helpers) + _add_thermal(out, helpers) \
        + _add_passcode(out, helpers)
    if keychain:
        done += _add_keychain(rootfs, out, helpers)
    if gpu:
        done += _add_gpu(gpu, out)
        _write(out, GL_TEST, _helper(helpers, os.path.basename(GL_TEST)), 0o755)
        done.append(GL_TEST)
    if ssh:
        done += _add_ssh(rootfs, out, *ssh)
    console.ok(f"{len(done)} files and {len(plugins)} realigned plug-ins in {out}")
    return done + plugins


def usb_settings(stock: bytes) -> bytes:
    """USBDeviceConfiguration.plist with the entry this iPod's device tree asks for.

    Without it iOS 6 never starts USB. As in Skeuse, it is a copy of the plain usbmux entry: the
    photo-import interface the name promises needs a service that cannot run on the iOS 10 kernel.
    """
    pl = plistlib.loads(stock)
    pl["configurations"][USB_CONFIG] = pl["configurations"]["standardMuxOnly"]
    return plistlib.dumps(pl, fmt=plistlib.FMT_BINARY)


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


def touch_settings(stock: bytes) -> bytes:
    """N102.mtprops, with the screen lock not cutting the touch chip's power: iOS 6 does not start
    it again, so touch would be dead after the first sleep. As in Skeuse."""
    pl = plistlib.loads(stock)
    for chip in pl.values():
        if isinstance(chip, dict):
            chip["DisablePowerForUILock"] = True
    return plistlib.dumps(pl, fmt=plistlib.FMT_XML)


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


def bluetooth_firmware(bluetool: bytes, module: bytes = BT_MODULE) -> bytes:
    """The firmware (.hcd) for one module out of iOS 10's BlueTool.

    An .hcd is a run of HCI commands: WRITE_RAM (4c fc, length, data) and a final LAUNCH_RAM.
    """
    launch = b"\x4e\xfc\x04\xff\xff\xff\xff"
    label = bluetool.find(module)
    while label >= 0:
        # The label sits in the first commands, so the start is a little before it.
        for start in range(max(0, label - 0x400), label):
            end = start
            while bluetool[end:end + 2] == b"\x4c\xfc" and end + 2 < len(bluetool):
                end += 3 + bluetool[end + 2]
            if end > label and bluetool[end:end + len(launch)] == launch:
                return bluetool[start:end + len(launch)]
        label = bluetool.find(module, label + 1)
    raise N0irError(f"no {module.decode()} Bluetooth firmware in this BlueTool; it must come from iOS 10.2.1")


def _add_bluetooth(out: str, bluetool: str) -> list[str]:
    with open(bluetool, "rb") as f:
        files = {BT_HCD: bluetooth_firmware(f.read())}
    for name, lines in BT_SCRIPTS.items():
        files[f"{BT_PRODUCT_ID}.{name}.script"] = ("\n".join(lines) + "\n").encode()
    for name, data in files.items():
        _write(out, f"{BT_DIR}/{name}", data)
    return [f"{BT_DIR}/{name}" for name in files]


def capture_settings(iphone5: bytes) -> bytes:
    """AVCaptureSession.plist without HDR and stabilisation, which need the iPhone 5's own camera driver.

    Video recordings (the High preset) become 720p: the software encoder manages about 40 frames a second
    at 1080p with nothing else running, which leaves no room for the rest of the camera's work.
    """
    def strip(obj):
        if isinstance(obj, dict):
            return {k: False if k in ("HDR", "hdrSupported", "stabilizationSupported") else strip(v)
                    for k, v in obj.items() if k != "SupportedStabilizationMethod"}
        return [strip(v) for v in obj] if isinstance(obj, list) else obj
    settings = strip(plistlib.loads(iphone5))
    for device in settings.get("AVCaptureDevices", []):
        high, hd = (device.get(f"AVCaptureSessionPreset{n}") for n in ("High", "1280x720"))
        if high and hd:
            high["VideoCompressionProperties"] = hd["VideoCompressionProperties"]
            for part in ("Capture", "Sensor"):
                high["LiveSourceOptions"][part] = hd["LiveSourceOptions"][part]
    return plistlib.dumps(settings, fmt=plistlib.FMT_BINARY)


def _add_camera(rootfs: str, out: str, camera: str, helpers: str | None) -> list[str]:
    plugin = os.path.join(helpers or "", os.path.basename(CAMERA_PLUGIN))
    if not os.path.isfile(plugin):
        raise N0irError(f"no {plugin}; run tools/scripts/build_ipod.sh first")
    apple = _read(camera, CAMERA_PLUGIN)
    files = {f"{CAMERA_DIR}/adc-athena.bin": gzip.decompress(_read(camera, CAMERA_FIRMWARE))}
    for name, off, size, want in CAMERA_SETFILES:
        data = apple[off:off + size]
        if digest(data) != want:
            raise N0irError(f"{name} not found in {camera}; it must be an iPod7,1 iOS 10.2.1 root")
        files[f"{CAMERA_DIR}/{name}"] = data
    # Settings are looked up by model: keep the defaults in use today (volume limits are in the
    # same folder) and take only the camera's from the iPhone 5.
    base = os.path.join(rootfs, MEDIATOOLBOX, "Default")
    for name in sorted(n for n in os.listdir(base) if n.endswith(".plist")):
        data = _read(rootfs, f"{MEDIATOOLBOX}/{'N41' if name in CAMERA_PLISTS else 'Default'}/{name}")
        files[f"{MEDIATOOLBOX}/N102/{name}"] = capture_settings(data) if name == CAMERA_PLISTS[0] else data
    for rel, data in files.items():
        _write(out, rel, data)
    with open(plugin, "rb") as f:
        _write(out, CAMERA_PLUGIN, f.read(), 0o755)
    return [*files, CAMERA_PLUGIN]


def _add_video(out: str, helpers: str | None) -> list[str]:
    """Software H.264 plug-ins: iOS 6's own drive video blocks the A8 does not have."""
    added = []
    for rel, what, script in VIDEO_PLUGINS:
        path = os.path.join(helpers or "", os.path.basename(rel))
        if not os.path.isfile(path):
            console.warn(f"no {path}: videos will not {what} ({script} builds it)")
            continue
        with open(path, "rb") as f:
            _write(out, rel, f.read(), 0o755)
        added.append(rel)
    return added


def _add_motion(out: str, motion: str, helpers: str | None) -> list[str]:
    """Firmware for the M8 motion chip and the job that loads it (see tools/ipod/system/n0ir_oscar.c)."""
    tool = os.path.join(helpers or "", os.path.basename(MOTION_TOOL))
    if not os.path.isfile(tool):
        raise N0irError(f"no {tool}; run tools/scripts/build_ipod.sh first")
    _write(out, MOTION_FIRMWARE, _read(motion, os.path.basename(MOTION_FIRMWARE)))
    with open(tool, "rb") as f:
        _write(out, MOTION_TOOL, f.read(), 0o755)
    job = {"Label": "com.n0ir.oscar", "RunAtLoad": True, "KeepAlive": True, "ThrottleInterval": 30,
           "ProgramArguments": ["/" + MOTION_TOOL]}
    _write(out, MOTION_JOB, plistlib.dumps(job, fmt=plistlib.FMT_BINARY))
    return [MOTION_FIRMWARE, MOTION_TOOL, MOTION_JOB]


def _add_cpu_speed(out: str, helpers: str | None) -> list[str]:
    """Let the CPU speed follow the load while the screen moves too (see tools/ipod/system/n0ir_clpc.c)."""
    tool = os.path.join(helpers or "", os.path.basename(CPU_SPEED_TOOL))
    if not os.path.isfile(tool):
        console.warn(f"no {tool}: the CPU stays slow while the screen moves (tools/scripts/build_ipod.sh builds it)")
        return []
    with open(tool, "rb") as f:
        _write(out, CPU_SPEED_TOOL, f.read(), 0o755)
    # A job of its own: it needs root, and the UI launcher runs as mobile.
    job = {"Label": "com.n0ir.clpc", "RunAtLoad": True,
           "ProgramArguments": ["/" + CPU_SPEED_TOOL, "UIRunningThresholdFPS", "65536000"]}
    _write(out, CPU_SPEED_JOB, plistlib.dumps(job, fmt=plistlib.FMT_BINARY))
    return [CPU_SPEED_TOOL, CPU_SPEED_JOB]


def _add_thermal(out: str, helpers: str | None) -> list[str]:
    """Publish the iPod's temperature: without a level iOS 6 never lights the camera LED as a torch (tools/ipod/system/n0ir_thermal.c)."""
    _write(out, THERMAL_TOOL, _helper(helpers, os.path.basename(THERMAL_TOOL)), 0o755)
    job = {"Label": "com.n0ir.thermal", "ProgramArguments": ["/" + THERMAL_TOOL], "RunAtLoad": True, "KeepAlive": True}
    _write(out, THERMAL_JOB, plistlib.dumps(job, fmt=plistlib.FMT_BINARY))
    return [THERMAL_TOOL, THERMAL_JOB]


def _add_passcode(out: str, helpers: str | None) -> list[str]:
    """The service and library that the shared-cache edits for MobileKeyBag call (see tools/ipod/system/n0ir_passcoded.c)."""
    _write(out, PASSCODE_LIB, _helper(helpers, os.path.basename(PASSCODE_LIB)), 0o755)
    _write(out, PASSCODE_TOOL, _helper(helpers, os.path.basename(PASSCODE_TOOL)), 0o755)
    job = {"Label": "com.n0ir.passcoded", "ProgramArguments": ["/" + PASSCODE_TOOL], "RunAtLoad": True, "KeepAlive": True,
           "MachServices": {"com.n0ir.passcoded": True}}
    _write(out, PASSCODE_JOB, plistlib.dumps(job, fmt=plistlib.FMT_BINARY))
    return [PASSCODE_LIB, PASSCODE_TOOL, PASSCODE_JOB]


def _add_tweakfix(out: str, helpers: str | None) -> list[str]:
    """Convert old tweaks at every start and whenever a package installs something."""
    _write(out, TWEAKFIX_TOOL, _helper(helpers, os.path.basename(TWEAKFIX_TOOL)), 0o755)
    job = {"Label": "com.n0ir.tweakfix", "ProgramArguments": ["/" + TWEAKFIX_TOOL, "--watch"], "RunAtLoad": True,
           "KeepAlive": True}
    _write(out, TWEAKFIX_JOB, plistlib.dumps(job, fmt=plistlib.FMT_BINARY))
    return [TWEAKFIX_TOOL, TWEAKFIX_JOB]


def _add_keychain(rootfs: str, out: str, helpers: str | None) -> list[str]:
    path = os.path.join(helpers or "", os.path.basename(KEYWRAP_LIB))
    if not os.path.isfile(path):
        raise N0irError(f"no {path}; run tools/scripts/build_ipod.sh first")
    with open(path, "rb") as f:
        _write(out, KEYWRAP_LIB, f.read(), 0o755)
    job = plistlib.loads(_read(rootfs, SECURITYD_JOB))
    job.setdefault("EnvironmentVariables", {})["DYLD_INSERT_LIBRARIES"] = "/" + KEYWRAP_LIB
    _write(out, SECURITYD_JOB, plistlib.dumps(job, fmt=plistlib.FMT_BINARY))
    return [KEYWRAP_LIB, SECURITYD_JOB]


def _add_wifi(rootfs: str, out: str, wifi: str, helpers: str | None) -> list[str]:
    loader = os.path.join(helpers or "", os.path.basename(WIFI_LOADER))
    if not os.path.isfile(loader):
        raise N0irError(f"no {loader}; run tools/scripts/build_ipod.sh first")
    names = sorted(n for n in os.listdir(wifi) if n.endswith((".trx", ".txt", ".clmb", ".txcb")))
    if not any(n.endswith(".trx") for n in names):
        raise N0irError(f"{wifi} holds no Wi-Fi firmware (.trx)")
    for n in names:
        _write(out, f"{WIFI_FIRMWARE}/{n}", _read(wifi, n))
    with open(loader, "rb") as f:
        _write(out, WIFI_LOADER, f.read(), 0o755)
    # iOS 6's own loader only speaks the iPhone 5's driver protocol.
    job = plistlib.loads(_read(rootfs, WIFI_JOB))
    job["ProgramArguments"] = ["/" + WIFI_LOADER]
    _write(out, WIFI_JOB, plistlib.dumps(job, fmt=plistlib.FMT_BINARY))
    # From Skeuse: this plug-in keeps en0 from becoming the primary network, so nothing
    # resolves. The cost: no automatic login page on public hotspots.
    info = plistlib.loads(_read(rootfs, CAPTIVE_PLIST))
    info["Enabled"] = False
    _write(out, CAPTIVE_PLIST, plistlib.dumps(info, fmt=plistlib.FMT_BINARY))
    return [f"{WIFI_FIRMWARE}/{n}" for n in names] + [WIFI_LOADER, WIFI_JOB, CAPTIVE_PLIST]


def _add_gpu(gpu: str, out: str) -> list[str]:
    for rel in GPU_NEEDS:
        if not os.path.isfile(os.path.join(gpu, rel)):
            raise N0irError(f"{gpu} has no /{rel}; make it with tools/python/gpu/build_overlay.py")
    added = []
    for base, _dirs, names in os.walk(gpu):
        for n in names:
            src = os.path.join(base, n)
            rel = os.path.relpath(src, gpu)
            dst = os.path.join(out, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            if os.path.exists(dst):
                os.remove(dst)
            try:
                os.link(src, dst)           # the arm64 shared cache alone is 811 MB
            except OSError:
                shutil.copy2(src, dst)
            added.append(rel)
    return sorted(added)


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
            raise N0irError(f"no adapted tree at {tree}; run `n0ir prepare` first")
        self._runner = runner or self._ssh
        self.key = key
        self._tunnel = None

    def __enter__(self):
        if self._runner == self._ssh:
            if not os.path.isfile(self.key):
                raise N0irError(f"no SSH key at {self.key} (see docs/install.md, SSH)")
            self._tunnel = subprocess.Popen(
                [toolchain.find("iproxy"), str(self.port), "22"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(1.0)
        return self

    def __exit__(self, *_exc):
        if self._tunnel:
            self._tunnel.send_signal(signal.SIGTERM)
            self._tunnel.wait()

    def _login(self) -> list[str]:
        return ["-i", self.key, "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "-o", "StrictHostKeyChecking=no",
                "-o", "UserKnownHostsFile=/dev/null", "-o", "LogLevel=ERROR", "-p", str(self.port), "root@127.0.0.1"]

    def _ssh(self, command: str, stdin: bytes = b"") -> tuple[int, bytes]:
        proc = subprocess.run(
            ["ssh", *self._login(), command],
            input=stdin, capture_output=True, timeout=300)
        if proc.returncode == 255:
            raise N0irError("cannot reach iOS 6 over SSH; is the iPod booted and plugged in? "
                            + proc.stderr.decode("utf-8", "replace").strip())
        return proc.returncode, proc.stdout

    def shell(self, command: str | None = None) -> int:
        return subprocess.call(["ssh", *self._login(), *([command] if command else [])])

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
        _, edits = load_edits()[CACHE]
        spans = " ".join(f"{e.off:x}:{len(e.new):x}" for e in edits)
        lines = self.run(f"/var/root/n0ir_poke -r /{CACHE} {spans}").split()
        if len(lines) != len(edits):
            raise N0irError("could not read the shared cache; push the helpers first "
                            "(tools/scripts/build_ipod.sh, then `n0ir ios6 update`)")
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
        for name in ("n0ir_poke", "n0ir_stackshot", "n0ir_prof", "n0ir_catest", "n0ir_ioreg", "n0ir_chroot"):
            path = os.path.join(self.helpers or "", name)
            if not os.path.isfile(path):
                raise N0irError(f"no {path}; run tools/scripts/build_ipod.sh")
            with open(path, "rb") as f:
                self.push(f"private/var/root/{name}", f.read(), 0o755)

    def need_helpers(self) -> None:
        """A fresh install does not have them: they are only for work over SSH."""
        if self._runner("[ -x /var/root/n0ir_poke ]", b"")[0]:
            self.push_helpers()

    def not_executable(self) -> set[str]:
        """Programs of the tree that the iPod has without their run permission (or not at all)."""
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
            console.info("Reboot the iPod (DFU, then `n0ir boot`) for the changes to take effect.")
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
