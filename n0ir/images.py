# n0ir - checkm8/PongoOS boot framework for the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Stage 1: turn a stock IPSW into a bootable, patched IMG4 chain.

Given a user-supplied IPSW and an APTicket (a generic per-chip IM4M, or an SHSH
blob), this produces the four images a checkm8 tethered boot sends: a patched
iBSS and iBEC, the DeviceTree, and the kernelcache — each stitched to the IM4M
as IMG4. On a pwned device the signature is not enforced, so a generic A8 IM4M
suffices (see n0ir.apticket). The result is a ``boot.BootImages`` the framework
already knows how to send.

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

from . import apticket, console, firmware, keys, toolchain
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

# The on-disk APFS volume (in the existing container) that holds the staged
# iOS 6 system tree -- see docs/stage-userland.md. disk0s1s1/s2 are stock iOS 12.
IOS6_ROOT_DEV = "disk0s1s3"


def ios6_boot_args(root: str = IOS6_ROOT_DEV, *, verbose: bool = True) -> str:
    """Boot-args for booting the iOS 6 userland (stage 4, "boot #2").

    `rd=<root>` points the kernel at the staged iOS 6 APFS volume instead of a
    ramdisk; amfi/cs relaxations let the old, differently-signed iOS 6 binaries
    run under the iOS 10 kernel. Verbose + watchdog-off as for every bring-up
    boot. No -restore here: this is a normal boot, not the staging ramdisk.
    `verbose=False` drops -v, so the console does not cover the iOS 6 UI.
    """
    return (f"{'-v ' if verbose else ''}debug=0x2014e wdt=-1 amfi_get_out_of_my_way=1 "
            f"cs_enforcement_disable=1 rd={root}")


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
    def apticket(self, ticket: str, *, allow_chip_mismatch: bool = False) -> str:
        """Place the IM4M (APTicket) in the work dir, from an IM4M or SHSH file.

        `ticket` is either a raw IM4M (e.g. a generic per-chip one) or an SHSH
        blob. The IM4M is read in pure Python and checked against the target's
        chip before use. No external tool is needed.
        """
        im4m_path = os.path.join(self.work, "IM4M")
        if self.plan.dry_run:
            console.info(f"{console.GREY}$ (load IM4M from {os.path.basename(ticket) or '<ticket>'}, "
                         f"verify CHIP={self.target.cpid:#06x}){console.RESET}")
            self.plan.commands.append("load + verify IM4M (in-process)")
            return im4m_path
        if not os.path.isfile(ticket):
            raise N0irError(f"APTicket not found: {ticket}")
        im4m = apticket.load_im4m(ticket)
        apticket.ensure_for_chip(im4m, self.target.cpid, allow_mismatch=allow_chip_mismatch)
        with open(im4m_path, "wb") as f:
            f.write(im4m)
        chip = apticket.chip_id(im4m)
        console.info(f"· APTicket loaded (IM4M, chip {chip:#06x})" if chip is not None
                     else "· APTicket loaded (IM4M)")
        return im4m_path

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
        # No published key. In dry-run the component may not be extracted yet,
        # so don't inspect the file — just note the step and move on.
        if self.plan.dry_run:
            console.info(f"{console.GREY}$ (decrypt/extract {os.path.basename(im4p_path)}: no "
                         f"published key — plaintext in iOS 10+, else on-device){console.RESET}")
            return
        # From iOS 10 on, Apple ships the DeviceTree, ramdisk and kernelcache
        # unencrypted (compressed only), so there is nothing to AES-decrypt —
        # extract the plaintext payload directly instead of running gaster
        # against a component that has no keybag.
        if _have_pyimg4() and _im4p_is_plaintext(im4p_path):
            _extract_plaintext_payload(im4p_path, out_path)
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
        # The stock DeviceTree (in all_flash) is encrypted. Stitching it raw
        # shipped ciphertext with no keybag, so iBEC handed the kernel a garbage
        # DeviceTree and it died in early init (a blank, pre-console hang).
        # Decrypt it first and stitch the plaintext, exactly as iBSS/iBEC and the
        # patched kernelcache are handled.
        dec = os.path.join(self.work, "devicetree.raw")
        self._decrypt(firmware.DEVICETREE, im4p, dec)
        self.plan.run("img4", ["-i", dec, "-o", out, "-M", im4m, "-A", "-T", "rdtr"],
                      desc="stitching DeviceTree")
        return out

    # -------------------------------------------------------------- kernel
    def _prep_kernel(self, patch: bool, max_stage: int = 2,
                     patch_names: set[str] | None = None) -> str:
        """Decrypt, optionally patch, and re-compress the kernelcache as a
        PLAINTEXT complzss IM4P (rkrn), reproducing Apple's exact complzss layout.

        `max_stage` selects how far the patcher goes when `patch` is set: 2 (the
        default) applies only the stage-2 boot/mount relaxations — the known-good
        SSH-ramdisk kernel — while 3 also applies the stage-3 iOS 6 ABI patches
        (e.g. the 32-bit commpage rebase). Only an iOS-6-targeted build should
        pass 3; the arm64 SSH ramdisk never needs it.

        The whole chain ships plaintext, so iBEC never GID-decrypts a component
        and we never rely on img4's stitch to carry a keybag (it drops them — see
        _prep_devicetree). The kernelcache MUST keep Apple's complzss format
        faithfully: a clean decomp_len (the Mach-O alone) followed by Apple's
        trailer, *after* the lzss stream. Folding the trailer into the stream (a
        larger decomp_len, which pyimg4's own compress does) yields a kernel that
        dies before console init — that was the whole early-hang bug; Apple's
        exact layout boots (verbose). patch=False boots the stock kernel.
        """
        im4p = self._src(firmware.KERNELCACHE)
        out = os.path.join(self.work, "kernelcache.img4")
        im4m = os.path.join(self.work, "IM4M")
        im4p_out = os.path.join(self.work, "kernelcache.im4p")
        if self.plan.dry_run:
            console.info(f"{console.GREY}$ (decrypt kernelcache, "
                         f"{'patch, ' if patch else ''}re-compress complzss "
                         f"with Apple trailer){console.RESET}")
            self.plan.commands.append("prepare kernelcache (complzss, in-process)")
            self.plan.run("img4", ["-i", im4p, "-o", out, "-M", im4m, "-T", "rkrn"],
                          desc=f"stitching {'patched' if patch else 'stock'} kernelcache")
            return out
        if not _have_pyimg4():
            raise N0irError(
                "preparing the kernelcache needs the [img4] extra (pyimg4); "
                "install it with: pip install -e '.[img4]'"
            )
        import pyimg4
        payload = self._decrypt_kernel_payload(im4p)
        kernel, trailer = _split_complzss(payload)
        if patch:
            from .kernel import KernelPatcher
            console.info("· patching kernelcache (n0ir kernel patcher)")
            kp = KernelPatcher(kernel)
            kernel = kp.apply(max_stage=max_stage, names=patch_names)
            console.info(f"  applied (stage<={max_stage}"
                         f"{', subset' if patch_names else ''}): "
                         f"{', '.join(kp.last_applied) or 'none'}")
        new_payload = _build_complzss(kernel, trailer)
        console.info("· re-compressed kernelcache "
                     "(complzss, Apple layout: clean decomp_len + trailer)")
        kobj = pyimg4.IM4P(fourcc="rkrn", payload=new_payload)
        with open(im4p_out, "wb") as f:
            f.write(kobj.output())
        self.plan.run("img4", ["-i", im4p_out, "-o", out, "-M", im4m, "-T", "rkrn"],
                      desc=f"stitching {'patched' if patch else 'stock'} kernelcache")
        return out

    def _decrypt_kernel_payload(self, im4p_path: str) -> bytes:
        """Return the decrypted kernelcache payload, still complzss-compressed.

        Uses the known build key in-process (pyimg4) when available; otherwise
        falls back to on-device decryption via gaster (needs pwned DFU).
        """
        if _have_pyimg4():
            import pyimg4
            im4p = pyimg4.IM4P(open(im4p_path, "rb").read())
            if not im4p.payload.encrypted:
                # iOS 10+: the kernelcache ships unencrypted (complzss only).
                # output().data is the still-compressed plaintext payload, which
                # is exactly what _split_complzss expects — no key, no gaster.
                return bytes(im4p.payload.output().data)
            kp = keys.key_for(self.build_version, firmware.KERNELCACHE)
            if kp is not None:
                im4p.payload.decrypt(
                    pyimg4.Keybag(iv=bytes.fromhex(kp.iv), key=bytes.fromhex(kp.key))
                )
                return bytes(im4p.payload.output().data)
        tmp = os.path.join(self.work, "kernelcache.complzss")
        self.plan.run("gaster", ["decrypt", im4p_path, tmp],
                      desc="decrypting kernelcache (on device)")
        return open(tmp, "rb").read()

    # -------------------------------------------------------------- build
    def core_chain(self, ticket: str, *, boot_args: str, patch_kernel: bool,
                   kernel_max_stage: int = 2, patch_names: set[str] | None = None,
                   allow_chip_mismatch: bool = False) -> BootImages:
        """Build the four core images (iBSS, iBEC, DeviceTree, kernelcache).

        Shared by the stock boot (`build`) and the SSH ramdisk, which only
        differ in boot-args and whether a ramdisk is attached. `kernel_max_stage`
        is forwarded to the patcher (2 = stage-2 boot patches; 3 = also the
        stage-3 iOS 6 ABI patches).
        """
        self.apticket(ticket, allow_chip_mismatch=allow_chip_mismatch)
        return BootImages(
            ibss=self._prep_iboot(firmware.IBSS, "ibss", "iBSS.img4", None),
            ibec=self._prep_iboot(firmware.IBEC, "ibec", "iBEC.img4", boot_args),
            devicetree=self._prep_devicetree(),
            kernelcache=self._prep_kernel(patch_kernel, max_stage=kernel_max_stage,
                                          patch_names=patch_names),
        )

    def build(self, ticket: str, *, boot_args: str = STOCK_BOOT_ARGS,
              patch_kernel: bool = False, kernel_max_stage: int = 2,
              patch_names: set[str] | None = None,
              allow_chip_mismatch: bool = False) -> BootImages:
        console.step(f"Preparing boot chain ({self.target.product_type}, build {self.build_version})")
        images = self.core_chain(ticket, boot_args=boot_args, patch_kernel=patch_kernel,
                                 kernel_max_stage=kernel_max_stage, patch_names=patch_names,
                                 allow_chip_mismatch=allow_chip_mismatch)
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


def _split_complzss(payload: bytes):
    """Split an Apple complzss kernelcache payload into (kernel, trailer).

    Layout: a 0x180 header, the lzss stream (comp_len bytes), then a trailer.
    Decompress exactly decomp_len bytes (the Mach-O); the trailer is kept verbatim
    and re-appended on re-compression so decomp_len stays the Mach-O size.
    """
    import struct
    import lzss
    if payload[:8] != b"complzss":
        raise N0irError("kernelcache payload is not complzss-compressed")
    _adler, dlen, clen, _ver = struct.unpack(">IIII", payload[8:24])
    kernel = lzss.decompress(payload[0x180:0x180 + clen])[:dlen]
    if len(kernel) != dlen:
        raise N0irError(f"complzss decompressed {len(kernel)} bytes, expected {dlen}")
    trailer = payload[0x180 + clen:]
    return kernel, trailer


def _build_complzss(kernel: bytes, trailer: bytes) -> bytes:
    """Compress a kernel Mach-O into Apple's complzss layout, re-appending the
    trailer after the lzss stream. decomp_len is the Mach-O size (not the bloated
    size pyimg4 produces by folding the trailer into the stream)."""
    import struct
    import lzss
    from zlib import adler32
    stream = lzss.compress(kernel)
    header = bytearray(b"complzss")
    header += adler32(kernel).to_bytes(4, "big")   # over the Mach-O only
    header += len(kernel).to_bytes(4, "big")       # decomp_len
    header += len(stream).to_bytes(4, "big")       # comp_len (stream, not trailer)
    header += (1).to_bytes(4, "big")               # version
    header += bytes(0x180 - len(header))           # pad to the 0x180 stream offset
    return bytes(header) + stream + trailer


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


def _im4p_is_plaintext(im4p_path: str) -> bool:
    """True if the IM4P payload carries no keybag (unencrypted, as iOS 10+ ships
    the DeviceTree, ramdisk and kernelcache)."""
    import pyimg4

    im4p = pyimg4.IM4P(open(im4p_path, "rb").read())
    return not im4p.payload.encrypted


def _extract_plaintext_payload(im4p_path: str, out_path: str) -> None:
    """Write an unencrypted IM4P's raw payload, decompressing an lzss kernelcache."""
    import pyimg4

    im4p = pyimg4.IM4P(open(im4p_path, "rb").read())
    raw = bytes(im4p.payload.output().data)
    if raw[:8] == b"complzss":
        dec = pyimg4.IM4PData(raw)
        dec.decompress()
        raw = bytes(dec.output().data)
    with open(out_path, "wb") as f:
        f.write(raw)
