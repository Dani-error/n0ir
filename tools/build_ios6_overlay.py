#!/usr/bin/env python3
"""Build the iOS 6 "debug overlay" for the n0ir single-boot (disk0s2 root, disk0s1 /var).

The flashed rootfs is the stock iPhone5,1 6.1.4 (10B350) tree with only dyld, the
dyld_shared_cache and fstab replaced. Booted on the iPod it gets through launchd,
fsck and both HFS mounts, then the console goes quiet and the Mac never sees the
device on USB. Two things are missing from the stock tree:

1. USB. The n102 DeviceTree's usb-device node asks for configuration-string
   "stdMuxPTPEthValIDA". iOS 6's USBDeviceConfiguration.plist has no such entry,
   so configd never configures IOUSBDeviceController and D+ stays low. Skeuse
   hit the same on the SE (n69 asks for the same string) and fixed it by adding
   that key as a copy of "standardMuxOnly" (AppleUSBMux only; the PTP interface
   needs ptpd, which cannot register on the iOS 10 kernel).

2. A shell. Stock iOS has no /bin/sh and no sshd. We add a minimal armv7
   OpenSSH 6.7 + bash + a few tools (taken from a bootstrap root such as the
   SkeuSE image), with ed25519 host and user keys generated on the Mac:
   key-only auth, no password.

Outputs two tars (GNU format, numeric root:wheel owners):
    root_overlay.tar  -> extract at the Root volume (disk0s2)
    var_overlay.tar   -> extract at the Data volume (disk0s1, i.e. /private/var)
plus the client key `id_ed25519` (keep it; it is how you log in).

Usage:
    build_ios6_overlay.py --stock <mounted stock rootfs> \
        --bootstrap <root with armv7 sshd/bash/libs> --out <dir>
"""
import argparse
import io
import os
import plistlib
import subprocess
import sys
import tarfile

# Bootstrap files copied as-is (relative to the bootstrap root). Dependency
# closure checked with otool -L against the 6.1.4 armv7s shared cache: libz,
# libiconv, libgcc_s and libncurses.5.4 are in the cache; these four are not.
BOOTSTRAP = [
    "usr/sbin/sshd",
    "usr/bin/ssh-keygen",
    "usr/lib/libcrypto.0.9.8.dylib",
    "usr/lib/libncurses.5.dylib",
    "usr/lib/libreadline.6.0.dylib",
    "usr/lib/libhistory.6.0.dylib",
    "bin/bash",
    "bin/sh",            # symlink -> bash
    "bin/cat", "bin/chmod", "bin/cp", "bin/date", "bin/grep", "bin/kill",
    "bin/ln", "bin/ls", "bin/mkdir", "bin/mv", "bin/rm", "bin/tar",
    "sbin/dmesg",
    "usr/bin/env", "usr/bin/find", "usr/bin/head", "usr/bin/killall",
    "usr/bin/tail", "usr/bin/which",
]

USB_PLIST = "System/Library/AppleUSBDevice/USBDeviceConfiguration.plist"
USB_CONFIG = "stdMuxPTPEthValIDA"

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

SSHD_PLIST = {
    "Label": "com.openssh.sshd",
    "ProgramArguments": ["/usr/sbin/sshd", "-i"],
    "SessionCreate": True,
    "Sockets": {"Listeners": {"SockServiceName": "ssh"}},
    "inetdCompatibility": {"Wait": False},
    "StandardErrorPath": "/dev/null",
}


def tinfo(name, *, mode, kind=tarfile.REGTYPE, size=0, link=""):
    ti = tarfile.TarInfo("./" + name)
    ti.type, ti.mode, ti.size, ti.linkname = kind, mode, size, link
    ti.uid = ti.gid = 0
    ti.uname = ti.gname = ""
    ti.mtime = 1356998400  # 2013-01-01: plausible for a 6.1.4 tree
    return ti


# Stock tree the overlay lands on (root volume). n0ir_untar chmods every directory
# entry it sees, so only directories the stock tree lacks get an entry; existing
# ones (e.g. /Library, 0775) keep their mode.
EXISTING = None


def add_dirs(tf, rel, done):
    parts = rel.split("/")[:-1]
    for i in range(1, len(parts) + 1):
        d = "/".join(parts[:i])
        if d in done:
            continue
        done.add(d)
        if EXISTING and os.path.isdir(os.path.join(EXISTING, d)):
            continue
        tf.addfile(tinfo(d, mode=0o755, kind=tarfile.DIRTYPE))


def add_bytes(tf, rel, data, mode, done):
    add_dirs(tf, rel, done)
    tf.addfile(tinfo(rel, mode=mode, size=len(data)), io.BytesIO(data))


def add_file(tf, src_root, rel, done):
    p = os.path.join(src_root, rel)
    add_dirs(tf, rel, done)
    if os.path.islink(p):
        tf.addfile(tinfo(rel, mode=0o755, kind=tarfile.SYMTYPE, link=os.readlink(p)))
        return
    st = os.stat(p)
    with open(p, "rb") as f:
        data = f.read()
    tf.addfile(tinfo(rel, mode=st.st_mode & 0o7777, size=len(data)), io.BytesIO(data))


def usb_plist(stock):
    with open(os.path.join(stock, USB_PLIST), "rb") as f:
        pl = plistlib.load(f)
    cfgs = pl["configurations"]
    if "standardMuxOnly" not in cfgs:
        sys.exit("stock USBDeviceConfiguration.plist has no standardMuxOnly")
    cfgs[USB_CONFIG] = cfgs["standardMuxOnly"]
    return plistlib.dumps(pl, fmt=plistlib.FMT_BINARY)


def keygen(path, comment):
    if not os.path.exists(path):
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", comment,
                        "-f", path], check=True)
    with open(path, "rb") as f:
        priv = f.read()
    with open(path + ".pub", "rb") as f:
        pub = f.read()
    return priv, pub


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--stock", required=True, help="mounted stock iOS 6.1.4 rootfs")
    ap.add_argument("--bootstrap", required=True, help="root holding armv7 sshd/bash/libs")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)

    missing = [r for r in BOOTSTRAP if not os.path.lexists(os.path.join(a.bootstrap, r))]
    if missing:
        sys.exit("bootstrap root is missing: " + ", ".join(missing))
    clash = [r for r in BOOTSTRAP if os.path.lexists(os.path.join(a.stock, r))]
    if clash:
        sys.exit("would overwrite stock files: " + ", ".join(clash))

    host_priv, host_pub = keygen(os.path.join(a.out, "ssh_host_ed25519_key"), "n0ir-ipod-host")
    _, user_pub = keygen(os.path.join(a.out, "id_ed25519"), "n0ir")

    global EXISTING
    EXISTING = a.stock
    done = set()
    with tarfile.open(os.path.join(a.out, "root_overlay.tar"), "w",
                      format=tarfile.GNU_FORMAT) as tf:
        add_bytes(tf, USB_PLIST, usb_plist(a.stock), 0o644, done)
        for rel in BOOTSTRAP:
            add_file(tf, a.bootstrap, rel, done)
        add_bytes(tf, "private/etc/ssh/sshd_config", SSHD_CONFIG, 0o644, done)
        add_bytes(tf, "private/etc/ssh/ssh_host_ed25519_key", host_priv, 0o600, done)
        add_bytes(tf, "private/etc/ssh/ssh_host_ed25519_key.pub", host_pub, 0o644, done)
        add_bytes(tf, "Library/LaunchDaemons/com.openssh.sshd.plist",
                  plistlib.dumps(SSHD_PLIST, fmt=plistlib.FMT_XML), 0o644, done)

    EXISTING = os.path.join(a.stock, "private/var")
    done = {"root"}  # /private/var/root ships in data.tar
    with tarfile.open(os.path.join(a.out, "var_overlay.tar"), "w",
                      format=tarfile.GNU_FORMAT) as tf:
        tf.addfile(tinfo("root/.ssh", mode=0o700, kind=tarfile.DIRTYPE)); done.add("root/.ssh")
        add_bytes(tf, "root/.ssh/authorized_keys", user_pub, 0o600, done)

    print(f"wrote {a.out}/root_overlay.tar, var_overlay.tar; login key {a.out}/id_ed25519")


if __name__ == "__main__":
    main()
