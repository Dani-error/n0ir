# n0ir - checkm8/PongoOS boot framework for the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Stage 2.1: build and boot an SSH ramdisk, and open a shell on the device.

An SSH ramdisk is the stock Restore ramdisk with a small SSH payload (dropbear
and a few tools) injected, booted through the checkm8 chain. It gives a root
shell on the iPod over USB — the prerequisite for partitioning the NAND and
staging an iOS 6 root filesystem (stage 2.2/2.3).

Flow (mirrors Legacy iOS Kit / SSHRD_Script):

    RestoreRamDisk.im4p ──decrypt──▶ ramdisk.dmg ──mount, inject SSH, repack──▶
        ──img4 -T rdsk──▶ ramdisk.img4
    + the stage-1 boot chain, iBEC booting with `rd=md0 -v`
    ──checkm8 boot──▶ device boots the ramdisk ──iproxy + ssh──▶ root shell

Ramdisk assembly uses the host's own disk-image tools (`hdiutil` on macOS); the
boot and SSH steps need the device. A dry run prints the full plan without
either. The SSH payload tar is user-supplied — n0ir does not vendor binaries.
"""
from __future__ import annotations

import os
import platform
import shutil
import subprocess

from . import boot as boot_mod
from . import console, firmware, images, toolchain
from .errors import N0irError
from .targets import Target


def _gnu_tar() -> str:
    """Path to GNU tar, which is needed for `--no-overwrite-dir` when injecting.

    macOS's default tar is bsdtar and rejects that flag; the payload must be
    extracted over the ramdisk tree without clobbering existing directories'
    attributes (as Legacy iOS Kit / SSHRD_Script do with GNU tar).
    """
    for cand in ("gtar", "tar"):
        path = shutil.which(cand)
        if not path:
            continue
        try:
            out = subprocess.run([path, "--version"], capture_output=True,
                                 text=True, timeout=5).stdout
        except Exception:
            continue
        if "GNU tar" in out:
            return path
    raise N0irError(
        "GNU tar is required to inject the SSH payload (it preserves the "
        "ramdisk's directory attributes). Install it with: brew install gnu-tar "
        "(provides `gtar`)."
    )

# A ramdisk boot loads root from the in-memory disk (`md0`).
RAMDISK_BOOT_ARGS = "rd=md0 -v debug=0x2014e wdt=-1 amfi_get_out_of_my_way=1 cs_enforcement_disable=1"

# Staging the iOS 6 userland (stage 4) needs to add APFS volumes to the on-disk
# container (disk0s1). A plain ramdisk boot leaves that container write-protected
# -- newfs_apfs returns EPERM ("unable to format volume inside /dev/disk0s1:
# Permission denied"). `-restore nand-enable-reformat=1` boots the kernel in the
# restore context that permits writing the NAND container, matching surrealra1n's
# / SSHRD_Script restore ramdisk. sshd still comes up, so staging works over SSH.
STAGING_BOOT_ARGS = (
    "rd=md0 -v debug=0x2014e wdt=-1 amfi_get_out_of_my_way=1 "
    "cs_enforcement_disable=1 -restore nand-enable-reformat=1"
)

_MOUNTPOINT = "/tmp/n0ir-ramdisk"
_DEFAULT_SIZE_MB = 210


class RamdiskBuilder:
    """Assembles an SSH ramdisk and the boot chain to start it."""

    def __init__(self, fw: firmware.Firmware, target: Target, *,
                 workdir: str, dry_run: bool = False):
        self.fw = fw
        self.target = target
        self.work = workdir
        self.prep = images.Preparer(fw, target, workdir=workdir, dry_run=dry_run)
        self.plan = self.prep.plan
        if not dry_run:
            os.makedirs(workdir, exist_ok=True)

    # -------------------------------------------------------------- ramdisk image
    def _assemble_ramdisk(self, payload_tar: str, size_mb: int) -> str:
        """Decrypt the stock Restore ramdisk, inject the SSH payload, repack as IMG4."""
        if platform.system() != "Darwin":
            raise N0irError(
                "ramdisk assembly currently uses macOS `hdiutil`; on Linux use "
                "Legacy iOS Kit to build the SSH ramdisk, then `n0ir boot --from`."
            )
        if not self.plan.dry_run and not os.path.isfile(payload_tar):
            raise N0irError(f"SSH payload tar not found: {payload_tar}")

        im4p = self.prep._src(firmware.RESTORE_RAMDISK)
        dmg = os.path.join(self.work, "ramdisk.dmg")
        im4m = os.path.join(self.work, "IM4M")
        out = os.path.join(self.work, "ramdisk.img4")

        # 1. decrypt the ramdisk payload. _decrypt uses the published key offline
        #    when available, extracts the plaintext payload directly when the
        #    IM4P is unencrypted (iOS 10+ ships the ramdisk in the clear), and
        #    otherwise falls back to on-device gaster (pwned DFU).
        self.prep._decrypt(firmware.RESTORE_RAMDISK, im4p, dmg)

        # 2. grow it, mount it, inject the SSH payload, unmount, shrink it.
        self.plan.shell(["hdiutil", "resize", "-size", f"{size_mb}MB", dmg],
                        desc="resizing ramdisk")
        self.plan.shell(["hdiutil", "attach", "-mountpoint", _MOUNTPOINT, dmg, "-owners", "off"],
                        desc="mounting ramdisk")
        gtar = "gtar" if self.plan.dry_run else _gnu_tar()
        self.plan.shell([gtar, "-x", "--no-overwrite-dir", "-f", payload_tar or "<payload>", "-C", _MOUNTPOINT],
                        desc="injecting SSH payload")
        self.plan.shell(["hdiutil", "detach", "-force", _MOUNTPOINT], desc="unmounting ramdisk")
        self.plan.shell(["hdiutil", "resize", "-sectors", "min", dmg], desc="shrinking ramdisk")

        # 3. stitch to the APTicket. iOS 8.4 (Darwin 14) needs no trustcache.
        self.plan.run("img4", ["-i", dmg, "-o", out, "-M", im4m, "-A", "-T", "rdsk"],
                      desc="stitching ramdisk")
        return out

    # -------------------------------------------------------------- build
    def build(self, shsh: str, payload_tar: str, *, size_mb: int = _DEFAULT_SIZE_MB,
              patch_kernel: bool = True, boot_args: str = RAMDISK_BOOT_ARGS) -> boot_mod.BootImages:
        console.step(f"Building SSH ramdisk ({self.target.product_type}, build {self.prep.build_version})")
        # The boot chain: iBEC boots the in-memory ramdisk; the kernel is patched
        # so it accepts the modified (injected) ramdisk's binaries. patch_kernel
        # can be turned off to boot the stock kernel as an isolation test.
        # Pass boot_args=STAGING_BOOT_ARGS to build a ramdisk that can add APFS
        # volumes to the on-disk container (stage-4 staging).
        chain = self.prep.core_chain(shsh, boot_args=boot_args, patch_kernel=patch_kernel)
        chain.ramdisk = self._assemble_ramdisk(payload_tar, size_mb)
        if self.plan.dry_run:
            console.ok(f"Dry run: {len(self.plan.commands)} commands planned")
        else:
            chain.validate()
            console.ok(f"SSH ramdisk ready in {self.work}")
        return chain


def boot(images_: boot_mod.BootImages) -> None:
    """Boot an assembled SSH ramdisk (checkm8 + the ramdisk chain)."""
    boot_mod.boot_images(images_)
    console.info("")
    console.info("Once the ramdisk is up, open a shell with:  n0ir ssh")


# ---------------------------------------------------------------- SSH access
def ssh(command: str | None = None, *, port: int = 2222, password: str = "alpine") -> int:
    """Forward the device's SSH port over usbmux and open a shell (or run a command).

    Uses `iproxy` (libusbmuxd) to tunnel localhost:<port> → device:22, then ssh.
    The Restore-ramdisk root password is 'alpine' by convention.
    """
    import shutil
    import signal
    import subprocess
    import time

    iproxy = toolchain.find("iproxy")
    console.step("Opening SSH to the device")
    console.info(f"Tunnelling localhost:{port} → device:22 (iproxy)")
    tunnel = subprocess.Popen([iproxy, str(port), "22"],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(1.0)
        # The ramdisk's dropbear only offers password auth, and a modern OpenSSH
        # client tries publickey first (and won't prompt non-interactively, e.g.
        # for `ssh -c`), so force password auth and feed 'alpine' via sshpass when
        # it is installed. HostKeyAlgorithms=+ssh-rsa accepts dropbear's RSA host
        # key on new OpenSSH builds.
        base = [
            "-o", "StrictHostKeyChecking=no",
            "-o", "UserKnownHostsFile=/dev/null",
            "-o", "HostKeyAlgorithms=+ssh-rsa",
            "-p", str(port), "root@localhost",
        ]
        sshpass = shutil.which("sshpass")  # optional host convenience, not vendored
        if sshpass:
            ssh_cmd = [sshpass, "-p", password, "ssh",
                       "-o", "PreferredAuthentications=password",
                       "-o", "PubkeyAuthentication=no"] + base
        else:
            console.info(f"Password is '{password}'.")
            ssh_cmd = ["ssh"] + base
        if command:
            ssh_cmd.append(command)
        return subprocess.call(ssh_cmd)
    finally:
        tunnel.send_signal(signal.SIGTERM)


def ssh_capture(command: str, *, port: int = 2222, password: str = "alpine",
                timeout: int = 90) -> tuple[int, str]:
    """Run a command on the device over SSH and return ``(exit_code, stdout)``.

    Unlike :func:`ssh` (which streams to the terminal), this runs
    non-interactively and captures stdout so n0ir can parse it *host-side*.
    That matters on A8: the ramdisk's ``grep``/``awk`` link against
    ``libiconv.2.dylib``, which fails to mmap on 16KB pages, so on-device text
    filtering is unreliable — we pull the raw output back and filter here.

    Uses ``sshpass`` for the 'alpine' password when it is installed; otherwise
    falls back to key-based auth in ``BatchMode`` (the SSH payload may install a
    ramdisk key). stderr is folded into the returned text so device-side errors
    are visible to the caller.
    """
    import signal
    import subprocess
    import time

    iproxy = toolchain.find("iproxy")
    tunnel = subprocess.Popen([iproxy, str(port), "22"],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(1.0)
        base = [
            "-o", "StrictHostKeyChecking=no",
            "-o", "UserKnownHostsFile=/dev/null",
            "-o", "HostKeyAlgorithms=+ssh-rsa",
            "-o", "ConnectTimeout=8",
            "-o", "LogLevel=ERROR",
            "-p", str(port), "root@localhost",
        ]
        import shutil
        sshpass = shutil.which("sshpass")  # optional host convenience, not vendored
        if sshpass:
            cmd = [sshpass, "-p", password, "ssh",
                   "-o", "PreferredAuthentications=password",
                   "-o", "PubkeyAuthentication=no",
                   "-o", "NumberOfPasswordPrompts=1"] + base + [command]
        else:
            cmd = ["ssh", "-o", "BatchMode=yes"] + base + [command]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return 124, "ssh timed out"
        return proc.returncode, (proc.stdout or "") + (proc.stderr or "")
    finally:
        tunnel.send_signal(signal.SIGTERM)
