# n0ir - checkm8/PongoOS boot framework for the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Stage 1: turn a stock IPSW into a bootable, patched IMG4 chain.

Given a user-supplied IPSW and an SHSH blob (for the APTicket), this produces
the four images a checkm8 tethered boot sends: a patched iBSS and iBEC, the
DeviceTree, and the kernelcache — each stitched to the APTicket as IMG4. The
result is a ``boot.BootImages`` the framework already knows how to send.

The pipeline mirrors the established checkm8 boot flow (Legacy iOS Kit /
SSHRD_Script):

    im4p ──decrypt──▶ raw ──iBoot64Patcher──▶ patched ──img4(stitch)──▶ .img4

Decryption is done locally from published keys when they are known (see keys.py),
so this whole stage runs offline; only sending the result to the device needs
hardware. A dry run prints every command without touching any tool, which is how
the pipeline is exercised without the device present.
"""
from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass, field

from . import console, firmware, keys, toolchain
from .boot import BootImages
from .errors import N0irError
from .targets import Target


@dataclass
class Plan:
    """Executes the prepared tool commands, or prints them in a dry run."""
    dry_run: bool = False
    commands: list[str] = field(default_factory=list)

    def run(self, tool: str, args: list[str], *, desc: str) -> None:
        exe = toolchain.find(tool, required=not self.dry_run) or tool
        line = f"{os.path.basename(exe)} {' '.join(args)}"
        self.commands.append(line)
        if self.dry_run:
            console.info(f"{console.GREY}$ {line}{console.RESET}")
            return
        console.info(f"· {desc}")
        toolchain.run(tool, args, timeout=300)

    def shell(self, argv: list[str], *, desc: str, timeout: float = 300) -> None:
        """Run a plain system command (e.g. hdiutil, gtar), or print it in a dry run."""
        line = " ".join(argv)
        self.commands.append(line)
        if self.dry_run:
            console.info(f"{console.GREY}$ {line}{console.RESET}")
            return
        console.info(f"· {desc}")
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        if proc.returncode != 0:
            tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-4:]
            raise N0irError(f"{argv[0]} failed (exit {proc.returncode}):\n    " + "\n    ".join(tail))


# Default boot-args for a verbose stage-1 boot of the stock kernel.
STOCK_BOOT_ARGS = "-v debug=0x2014e wdt=-1"


class Preparer:
    """Builds a BootImages from a firmware source for one target."""

    def __init__(self, fw: firmware.Firmware, target: Target, *,
                 workdir: str, dry_run: bool = False):
        self.fw = fw
        self.target = target
        self.work = workdir
        self.plan = Plan(dry_run=dry_run)
        if not dry_run:
            os.makedirs(workdir, exist_ok=True)

    def _src(self, key: str) -> str:
        """Local path of a firmware component, extracting it unless this is a dry run."""
        if self.plan.dry_run:
            return self.fw.local_path(key, self.target.board, self.work)
        return self.fw.extract(key, self.target.board, self.work)

    # -------------------------------------------------------------- build id
    @property
    def build_version(self) -> str:
        """The build string (e.g. 12H143), from the manifest."""
        return self.fw.manifest._plist.get("ProductBuildVersion") or "unknown"

    # -------------------------------------------------------------- APTicket
    def apticket(self, shsh: str) -> str:
        """Extract the IM4M (APTicket) from an SHSH blob."""
        if not self.plan.dry_run and not os.path.isfile(shsh):
            raise N0irError(f"SHSH blob not found: {shsh}")
        im4m = os.path.join(self.work, "IM4M")
        self.plan.run("img4tool", ["-e", "-s", shsh or "<shsh>", "-m", im4m],
                      desc="extracting APTicket from SHSH")
        return im4m

    # -------------------------------------------------------------- decrypt
    def _decrypt(self, key: str, im4p_path: str, out_path: str) -> None:
        """Decrypt one component's IM4P payload to a raw file.

        Uses published keys locally when available (offline), else gaster's
        on-device AES engine (requires pwned DFU).
        """
        kp = keys.key_for(self.build_version, key)
        if kp is not None and _have_pyimg4():
            if not self.plan.dry_run:
                _decrypt_local(im4p_path, out_path, kp.iv, kp.key)
            else:
                console.info(f"{console.GREY}$ (local AES decrypt {os.path.basename(im4p_path)} "
                             f"with published {self.build_version} key){console.RESET}")
            return
        # Fallback: on-device decryption via gaster (needs pwned DFU).
        self.plan.run("gaster", ["decrypt", im4p_path, out_path],
                      desc=f"decrypting {os.path.basename(im4p_path)} (on device)")

    # -------------------------------------------------------------- iBoot
    def _prep_iboot(self, key: str, img4_type: str, out_name: str,
                    boot_args: str | None) -> str:
        im4p = self._src(key)
        dec = os.path.join(self.work, f"{key}.dec")
        patched = os.path.join(self.work, f"{key}.patched")
        out = os.path.join(self.work, out_name)
        im4m = os.path.join(self.work, "IM4M")

        self._decrypt(key, im4p, dec)
        patch_args = [dec, patched]
        if boot_args:
            patch_args += ["-b", boot_args]
        self.plan.run("iBoot64Patcher", patch_args, desc=f"patching {key}")
        self.plan.run("img4", ["-i", patched, "-o", out, "-M", im4m, "-A",
                               "-T", img4_type], desc=f"stitching {out_name}")
        return out

    # -------------------------------------------------------------- devicetree
    def _prep_devicetree(self) -> str:
        im4p = self._src(firmware.DEVICETREE)
        out = os.path.join(self.work, "devicetree.img4")
        im4m = os.path.join(self.work, "IM4M")
        self.plan.run("img4", ["-i", im4p, "-o", out, "-M", im4m, "-T", "rdtr"],
                      desc="stitching DeviceTree")
        return out

    # -------------------------------------------------------------- kernel
    def _prep_kernel(self, patch: bool) -> str:
        im4p = self._src(firmware.KERNELCACHE)
        out = os.path.join(self.work, "kernelcache.img4")
        im4m = os.path.join(self.work, "IM4M")
        if not patch:
            # Stage 1: boot the stock kernel as-is to prove the chain.
            self.plan.run("img4", ["-i", im4p, "-o", out, "-M", im4m, "-T", "rkrn"],
                          desc="stitching stock kernelcache")
            return out
        # Patched kernel: decrypt, apply n0ir's pure-Python patches, stitch.
        raw = os.path.join(self.work, "kernelcache.raw")
        patched = os.path.join(self.work, "kernelcache.patched")
        self._decrypt(firmware.KERNELCACHE, im4p, raw)
        self._py_patch_kernel(raw, patched)
        self.plan.run("img4", ["-i", patched, "-o", out, "-M", im4m, "-T", "rkrn"],
                      desc="stitching patched kernelcache")
        return out

    def _py_patch_kernel(self, raw_path: str, out_path: str) -> None:
        """Apply n0ir's in-Python kernel patches (see n0ir.kernel)."""
        from .kernel import KernelPatcher
        if self.plan.dry_run:
            console.info(f"{console.GREY}$ (n0ir kernel patcher: scan + apply AMFI etc.){console.RESET}")
            self.plan.commands.append("n0ir kernel patch (in-process)")
            return
        console.info("· patching kernelcache (n0ir kernel patcher)")
        kp = KernelPatcher(open(raw_path, "rb").read())
        data = kp.apply()
        with open(out_path, "wb") as f:
            f.write(data)
        applied = ", ".join(kp.last_applied) or "none"
        console.info(f"  applied: {applied}")

    # -------------------------------------------------------------- build
    def core_chain(self, shsh: str, *, boot_args: str, patch_kernel: bool) -> BootImages:
        """Build the four core images (iBSS, iBEC, DeviceTree, kernelcache).

        Shared by the stock boot (`build`) and the SSH ramdisk, which only
        differ in boot-args and whether a ramdisk is attached.
        """
        self.apticket(shsh)
        return BootImages(
            ibss=self._prep_iboot(firmware.IBSS, "ibss", "iBSS.img4", None),
            ibec=self._prep_iboot(firmware.IBEC, "ibec", "iBEC.img4", boot_args),
            devicetree=self._prep_devicetree(),
            kernelcache=self._prep_kernel(patch_kernel),
        )

    def build(self, shsh: str, *, boot_args: str = STOCK_BOOT_ARGS,
              patch_kernel: bool = False) -> BootImages:
        console.step(f"Preparing boot chain ({self.target.product_type}, build {self.build_version})")
        images = self.core_chain(shsh, boot_args=boot_args, patch_kernel=patch_kernel)
        if not self.plan.dry_run:
            images.validate()
            console.ok(f"Boot chain ready in {self.work}")
        else:
            console.ok(f"Dry run: {len(self.plan.commands)} commands planned")
        return images


# ---------------------------------------------------------------- helpers
def _have_pyimg4() -> bool:
    try:
        import pyimg4  # noqa: F401
        from Crypto.Cipher import AES  # noqa: F401
        return True
    except ImportError:
        return False


def _decrypt_local(im4p_path: str, out_path: str, iv_hex: str, key_hex: str) -> None:
    """Decrypt an IM4P payload with a known IV/key, handling lzss kernelcaches."""
    import pyimg4
    from Crypto.Cipher import AES

    im4p = pyimg4.IM4P(open(im4p_path, "rb").read())
    payload = im4p.payload
    ct = bytes(payload._data)
    raw = AES.new(bytes.fromhex(key_hex), AES.MODE_CBC,
                  bytes.fromhex(iv_hex)).decrypt(ct[: len(ct) // 16 * 16])
    if raw[:8] == b"complzss":
        dec = pyimg4.IM4PData(raw)
        dec.decompress()
        raw = bytes(dec.output().data)
    with open(out_path, "wb") as f:
        f.write(raw)
