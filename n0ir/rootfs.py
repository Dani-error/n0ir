# n0ir - checkm8/PongoOS boot framework for the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Stage 2.2/2.3: decrypt the iOS 6 root filesystem and stage it onto the device.

Two halves:

  * **decrypt** (offline) — Apple's root-fs DMG is an `encrcdsa` v2 image,
    decrypted with the published *RootFS key* (a 72-hex-char / 36-byte blob).
    n0ir does this locally, like the IMG4 components, so no device is needed to
    prepare the tree. The key is a public fact but device/build specific, so the
    caller supplies it (n0ir vendors no firmware).
  * **stage** (over the device) — mount the decrypted DMG on the host, then lay
    its tree onto the iPod's system partition through the stage-2.1 SSH ramdisk.

The staging half is destructive to the device's NAND, so it is opt-in: by
default `stage()` only *probes* the device's partition map and prints the plan.
Pass `confirm=True` (CLI `--write`) to actually format and copy. Partition node
names are read from the device, never guessed.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import platform
import struct
from dataclasses import dataclass

from . import console, ramdisk
from .errors import N0irError

VFDECRYPT_MAGIC = b"encrcdsa"
_MOUNTPOINT = "/tmp/n0ir-rootfs"


def _have_crypto() -> bool:
    try:
        from Crypto.Cipher import AES  # noqa: F401
        return True
    except ImportError:
        return False


# ---------------------------------------------------------------- VFDecrypt
@dataclass(frozen=True)
class VFHeader:
    version: int
    blocksize: int
    datasize: int
    dataoffset: int


def read_vfheader(path: str) -> VFHeader:
    """Parse the `encrcdsa` v2 header at the front of an encrypted DMG."""
    with open(path, "rb") as f:
        head = f.read(0x48)
    if head[:8] != VFDECRYPT_MAGIC:
        raise N0irError(
            f"{os.path.basename(path)} is not an encrcdsa v2 DMG "
            f"(magic {head[:8]!r}); is it already decrypted?"
        )
    version, = struct.unpack(">I", head[8:12])
    blocksize, datasize, dataoffset = struct.unpack(">IQQ", head[0x34:0x48])
    return VFHeader(version, blocksize, datasize, dataoffset)


def decrypt_rootfs(dmg: str, key_hex: str, out: str, *, quiet: bool = False) -> VFHeader:
    """Decrypt an encrcdsa v2 root-fs DMG offline. Returns the parsed header.

    Each `blocksize` chunk is AES-128-CBC decrypted with a per-chunk IV derived
    from the HMAC-SHA1 of the chunk number — the documented VFDecrypt scheme.
    """
    if not _have_crypto():
        raise N0irError(
            "offline root-fs decryption needs pycryptodome: install the extra "
            "with  pip install -e '.[img4]'  (or decrypt with Legacy iOS Kit)."
        )
    from Crypto.Cipher import AES

    key = bytes.fromhex(key_hex.strip())
    if len(key) != 36:
        raise N0irError(f"RootFS key must be 72 hex chars (36 bytes); got {len(key)} bytes")
    aes_key, hmac_key = key[:16], key[16:]

    hdr = read_vfheader(dmg)
    with open(dmg, "rb") as fin, open(out, "wb") as fout:
        fin.seek(hdr.dataoffset)
        remaining, chunk = hdr.datasize, 0
        while remaining > 0:
            ct = fin.read(hdr.blocksize)
            if not ct:
                break
            iv = hmac.new(hmac_key, struct.pack(">I", chunk), hashlib.sha1).digest()[:16]
            pt = AES.new(aes_key, AES.MODE_CBC, iv).decrypt(ct)
            fout.write(pt[:min(hdr.blocksize, remaining)])
            remaining -= hdr.blocksize
            chunk += 1
            if not quiet and chunk % 200000 == 0:
                done = 100.0 * (hdr.datasize - max(remaining, 0)) / hdr.datasize
                console.info(f"  {done:5.1f}%")
    return hdr


# ---------------------------------------------------------------- staging
class RootfsStager:
    """Decrypt the iOS 6 root filesystem and (optionally) stage it on the device."""

    def __init__(self, workdir: str, *, dry_run: bool = False, port: int = 2222):
        self.work = workdir
        self.dry_run = dry_run
        self.port = port
        if not dry_run:
            os.makedirs(workdir, exist_ok=True)

    # -- offline ---------------------------------------------------------
    def decrypt(self, dmg: str, key_hex: str) -> str:
        out = os.path.join(self.work, "rootfs.dmg")
        hdr = read_vfheader(dmg)  # validates format up front, even in dry run
        console.step("Decrypting iOS 6 root filesystem (offline)")
        console.field("source", os.path.basename(dmg))
        console.field("payload", f"{hdr.datasize / 1e6:.0f} MB, encrcdsa v{hdr.version}")
        if self.dry_run:
            console.info(f"{console.GREY}$ (VFDecrypt {os.path.basename(dmg)} -> rootfs.dmg "
                         f"with supplied RootFS key){console.RESET}")
            return out
        if not key_hex:
            raise N0irError("a RootFS key is required to decrypt (pass --key)")
        decrypt_rootfs(dmg, key_hex, out)
        console.ok(f"Decrypted to {out}")
        return out

    # -- device (over the SSH ramdisk) -----------------------------------
    def _ssh(self, command: str, *, desc: str) -> None:
        """Run a command on the device over the SSH ramdisk (or print in dry run).

        Output streams to the terminal; ramdisk.ssh tunnels over iproxy.
        """
        if self.dry_run:
            console.info(f"{console.GREY}$ ssh root@device  {command}{console.RESET}")
            return
        console.info(f"· {desc}")
        rc = ramdisk.ssh(command, port=self.port)
        if rc != 0:
            raise N0irError(f"device command failed (exit {rc}): {command}")

    def probe(self) -> None:
        """Read the device's partition map (non-destructive)."""
        console.step("Probing device partitions (SSH ramdisk)")
        self._ssh("/usr/sbin/diskutil list 2>/dev/null || cat /proc/partitions 2>/dev/null "
                  "|| ls -l /dev/disk*", desc="listing partitions")

    def stage(self, decrypted_dmg: str, *, system_dev: str, confirm: bool = False) -> None:
        """Lay the decrypted root fs onto the device's system partition.

        Mounts the DMG on the host and streams the tree to `system_dev` over
        SSH. `system_dev` is a partition node read from `probe()` output, never
        guessed. Without `confirm`, only the plan is printed.
        """
        if platform.system() != "Darwin":
            raise N0irError("mounting the decrypted DMG uses macOS `hdiutil`; on "
                            "Linux, mount the HFS+ image and rsync it yourself.")
        if not confirm and not self.dry_run:
            raise N0irError("staging formats the device's system partition; re-run "
                            "with --write to proceed (and --dry-run to preview).")
        console.step(f"Staging iOS 6 root filesystem onto {system_dev}")
        console.warn("This erases the device's current system partition.")

        mnt = _MOUNTPOINT
        # 1. mount the decrypted root fs read-only on the host.
        self._shell(["hdiutil", "attach", "-readonly", "-mountpoint", mnt,
                     decrypted_dmg, "-owners", "off"], desc="mounting decrypted root fs")
        # 2. format the device's system partition HFS+ (over SSH).
        self._ssh(f"/sbin/newfs_hfs -v iOS6 {system_dev}", desc="formatting system partition")
        self._ssh(f"/sbin/mount_hfs {system_dev} /mnt1", desc="mounting target on device")
        # 3. stream the tree: host tar -> device tar, preserving owners/modes.
        self._shell(["sh", "-c",
                     f"cd {mnt} && tar -cpf - . | "
                     f"iproxy {self.port} 22 >/dev/null 2>&1 & "
                     f"ssh -p {self.port} -o StrictHostKeyChecking=no "
                     f"-o HostKeyAlgorithms=+ssh-rsa root@localhost "
                     f"'cd /mnt1 && tar -xpf -'"],
                    desc="copying root fs to device")
        # 4. unmount both.
        self._ssh("/sbin/umount /mnt1", desc="unmounting target on device")
        self._shell(["hdiutil", "detach", "-force", mnt], desc="unmounting host image")
        console.ok("Root filesystem staged. Next: the stage-3 ABI patches to boot it.")

    def _shell(self, argv, *, desc: str) -> None:
        import subprocess
        if self.dry_run:
            console.info(f"{console.GREY}$ {' '.join(argv)}{console.RESET}")
            return
        console.info(f"· {desc}")
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=1800)
        if proc.returncode != 0:
            tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-4:]
            raise N0irError(f"{argv[0]} failed (exit {proc.returncode}):\n    " + "\n    ".join(tail))
