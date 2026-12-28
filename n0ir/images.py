# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Patched, bootable images from the iOS 10.2.1 IPSW.

A tethered checkm8 boot sends iBSS and iBEC (patched to accept unsigned images and our boot-args),
the device tree and the patched kernel, each stitched to a generic ticket for the chip: on a pwned device the
signature does not matter, but iBoot still wants to see a ticket. All of it is made offline.
"""
from __future__ import annotations

import os
import re

from . import apticket, console, devicetree, firmware, toolchain
from .boot import BootImages
from .devices import Profile
from .errors import N0irError

_COMMON = "debug=0x2014e wdt=-1 amfi_get_out_of_my_way=1 cs_enforcement_disable=1"
NO_TWEAKS = "n0ir_no_tweaks=1"          # read on the device by tools/device/tweaks/n0ir_tweaks.c


def ios6_boot_args(*, verbose: bool = False, extra: str = "") -> str:
    """Boot iOS 6 from its partition. `verbose` shows the console, which covers the iOS 6 screen."""
    return f"{'-v ' if verbose else ''}{_COMMON}{' ' + extra if extra else ''} rd=disk0s2"


def installer_boot_args(*, verbose: bool = False, writing: bool = True, extra: str = "") -> str:
    """Boot the install ramdisk. The kernel only lets a restore write the partition table and system.

    Not `writing`: for a device that is only being tried out, whose storage has to stay as it is.
    """
    return f"{'-v ' if verbose else ''}{_COMMON}{' ' + extra if extra else ''} rd=md0{' -restore nand-enable-reformat=1' if writing else ''}"


class Preparer:
    """Builds a BootImages from an IPSW into `workdir`."""

    def __init__(self, fw: firmware.Firmware, target: Profile, *, workdir: str):
        self.fw, self.target, self.work = fw, target, workdir
        os.makedirs(workdir, exist_ok=True)

    def _path(self, name: str) -> str:
        return os.path.join(self.work, name)

    def _stitch(self, src: str, out: str, kind: str, *, raw: bool = True) -> str:
        out = self._path(out)
        toolchain.run("img4", ["-i", src, "-o", out, "-M", self._path("IM4M"), *(["-A"] if raw else []), "-T", kind],
                      timeout=300)
        return out

    def payload(self, component: str, out: str) -> str:
        """One component's plain payload, as a file."""
        path = self.fw.extract(component, self.target.board, self.work)
        out = self._path(out)
        key = self.target.keys.get(component)
        if key is not None:
            _decrypt_local(path, out, key.iv, key.key)
        elif _im4p_is_plaintext(path):          # from iOS 10 on, only iBoot is encrypted
            _extract_plaintext_payload(path, out)
        else:
            raise N0irError(f"{component} of {self.fw.build} is encrypted and its key is not known")
        return out

    def _iboot(self, component: str, kind: str, boot_args: str | None) -> str:
        patched = self._path(f"{component}.patched")
        args = [self.payload(component, f"{component}.dec"), patched]
        toolchain.run("iBoot64Patcher", args + (["-b", boot_args] if boot_args else []), timeout=60)
        return self._stitch(patched, f"{component}.img4", kind)

    def _devicetree(self) -> str:
        """The device's own tree, without drivers for the entries its profile hides."""
        path = self.payload(firmware.DEVICETREE, "devicetree.raw")
        if self.target.hidden:
            with open(path, "rb") as f:
                tree = devicetree.hide(f.read(), self.target.hidden)
            path = self._path("devicetree.patched")
            with open(path, "wb") as f:
                f.write(tree)
        return self._stitch(path, "devicetree.img4", "rdtr")

    def _kernel(self, max_stage: int) -> str:
        """The patched kernel in Apple's exact complzss layout.

        That layout matters: the length in the header covers the Mach-O alone, and Apple's trailer
        follows the compressed stream. A kernel with the trailer inside the stream dies before the
        console starts.
        """
        import pyimg4

        from .kernel import KernelPatcher, known
        path = self.fw.extract(firmware.KERNELCACHE, self.target.board, self.work)
        with open(path, "rb") as f:
            kernel, trailer = _split_complzss(bytes(pyimg4.IM4P(f.read()).payload.output().data))
        patcher = KernelPatcher(kernel)
        patcher.check()
        if known.version(kernel) != self.target.kernel:
            raise N0irError(f"this is the kernel of another device ({known.version(kernel)}), not of {self.target.product_type}")
        kernel = patcher.apply(max_stage=max_stage)
        console.info(f"· {len(patcher.last_applied)} kernel patches")
        im4p = self._path("kernelcache.im4p")
        with open(im4p, "wb") as f:
            f.write(pyimg4.IM4P(fourcc="rkrn", payload=_build_complzss(kernel, trailer)).output())
        return self._stitch(im4p, "kernelcache.img4", "rkrn", raw=False)

    def build(self, ticket: str, *, boot_args: str, max_stage: int) -> BootImages:
        """`max_stage` 2: only what an unsigned ramdisk needs; 3: also everything iOS 6 needs."""
        im4m = apticket.load_im4m(ticket)
        apticket.ensure_for_chip(im4m, self.target.cpid)
        with open(self._path("IM4M"), "wb") as f:
            f.write(im4m)
        images = BootImages(
            ibss=self._iboot(firmware.IBSS, "ibss", None),
            ibec=self._iboot(firmware.IBEC, "ibec", boot_args),
            devicetree=self._devicetree(),
            kernelcache=self._kernel(max_stage))
        images.validate()
        return images


def ibec_without_tweaks(folder: str) -> str:
    """The prepared iBEC once more, with the same boot-args and the word that keeps tweaks off."""
    def at(name: str) -> str:
        return os.path.join(folder, name)
    stock, out = at("iBEC.img4"), at("iBEC.no-tweaks.img4")
    if os.path.isfile(out) and os.path.getmtime(out) >= os.path.getmtime(stock):
        return out
    with open(at("iBEC.patched"), "rb") as f:
        args = re.search(rb"(?:-v )?" + re.escape(_COMMON.encode()) + rb"[ -~]*", f.read())
    if not args:
        raise N0irError("the prepared iBEC has no boot-args; run `n0ir prepare` again")
    wanted, patched = f"{args[0].decode().strip()} {NO_TWEAKS}", at("iBEC.no-tweaks.patched")
    toolchain.run("iBoot64Patcher", [at("iBEC.dec"), patched, "-b", wanted], timeout=60)
    with open(patched, "rb") as f:
        if wanted.encode() + b"\0" not in f.read():
            raise N0irError("iBoot64Patcher did not take the boot-args")
    toolchain.run("img4", ["-i", patched, "-o", out + ".new", "-M", at("IM4M"), "-A", "-T", "ibec"], timeout=300)
    os.replace(out + ".new", out)
    return out


# ---------------------------------------------------------------- helpers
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
