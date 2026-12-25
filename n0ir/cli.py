# n0ir - checkm8/PongoOS boot framework for the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Command-line interface.

Run with no arguments for a guided menu (the Apple-tool feel: banner, then a
numbered list of what you can do). Run with a subcommand to script it.

Subcommands:
  info      detect the device and print its identity and mode
  doctor    check the toolchain (gaster, irecovery, libusb) and report gaps
  dfu       walk the device into DFU mode
  pwn       run checkm8 (DFU -> pwned DFU)
  pongo     checkm8 and boot a PongoOS image; optionally run a command
  boot      send a prepared IMG4 chain and bootx (tethered boot)
  ios6      build, check or install the iOS 6 userland changes
"""
from __future__ import annotations

import argparse
import os
import sys

from . import boot as boot_mod
from . import bootlogo, checkm8, console, device, dfu, firmware, images, pongo, ramdisk, targets, toolchain
from . import usb
from .console import VERSION
from .device import Mode
from .errors import N0irError


# --------------------------------------------------------------------- commands
def cmd_info(_args) -> int:
    dev = device.detect()
    console.step("Device")
    if dev.mode is Mode.NONE:
        console.warn("No Apple device detected on USB.")
        console.info("Plug the iPod in; use `n0ir dfu` to enter DFU mode.")
        return 1

    name = dev.target.name if dev.target else dev.product_type or "unknown device"
    console.field("device", name)
    if dev.target:
        console.field("model", f"{dev.target.product_type} ({dev.target.board})")
        console.field("soc", dev.target.soc)
    elif dev.product_type:
        console.field("model", dev.product_type)
    console.field("mode", dev.mode.value)
    if dev.identity_warning:
        console.warn(dev.identity_warning)
    if dev.cpid is not None:
        console.field("cpid", f"{dev.cpid:#06x}")
    if dev.ecid:
        console.field("ecid", dev.ecid)
    if dev.srtg:
        console.field("boot", dev.srtg)

    if dev.target:
        fw = dev.target.lowest_signed()
        if fw:
            console.info("")
            console.field("signed", f"iOS {fw.version} ({fw.build}) is the lowest Apple still signs")
    return 0


def cmd_doctor(_args) -> int:
    console.step("Toolchain")
    ok = True
    for name in ("gaster", "irecovery", "img4", "ideviceinfo"):
        path = toolchain.find(name, required=False)
        if path:
            console.ok(f"{name:<10} {console.GREY}{path}{console.RESET}")
        else:
            ok = False
            tool = toolchain.TOOLS[name]
            console.warn(f"{name:<10} not found — {tool.install}")

    if toolchain.have_libusb():
        console.ok(f"{'libusb':<10} {console.GREY}{usb.libusb_path()}{console.RESET}")
    else:
        ok = False
        console.warn(f"{'libusb':<10} not found — brew install libusb / apt install libusb-1.0-0")

    console.info("")
    if ok:
        console.ok("All tools present.")
        return 0
    console.warn("Some tools are missing; the commands that need them will say so.")
    return 1


def cmd_dfu(_args) -> int:
    dfu.require_dfu()
    return 0


def cmd_pwn(_args) -> int:
    checkm8.pwn()
    return 0


def cmd_pongo(args) -> int:
    boot_mod.send_pongo(args.image)
    if args.command:
        with pongo.Pongo() as p:
            sys.stdout.write(p.command(args.command))
    return 0


def _resolve_target(fw: firmware.Firmware) -> targets.Target:
    """Pick the target for a firmware: the connected device if recognised,
    else the IPSW's product type, else the default iPod touch 6G."""
    dev = device.detect()
    if dev.target is not None:
        return dev.target
    for pt in fw.manifest.product_types:
        t = targets.by_product_type(pt)
        if t is not None:
            return t
    return targets.IPOD_TOUCH_6


def _ticket(args) -> str:
    """The APTicket path: a generic IM4M (--im4m) or an SHSH blob (--shsh)."""
    ticket = getattr(args, "im4m", None) or args.shsh
    if not args.dry_run and not ticket:
        raise N0irError(
            "an APTicket is required: --im4m <IM4M> (a generic A8 ticket, e.g. "
            "Legacy iOS Kit's resources/sshrd/IM4M8) or --shsh <blob>; or --dry-run to plan only"
        )
    return ticket or ""


def cmd_prepare(args) -> int:
    fw = firmware.Firmware(args.ipsw)
    target = _resolve_target(fw)
    prep = images.Preparer(fw, target, workdir=args.out, dry_run=args.dry_run)
    # --ios6 builds a stage-3 iOS 6 host kernel and implies kernel patching.
    patch_kernel = args.patch_kernel or args.ios6
    kernel_max_stage = 3 if args.ios6 else 2
    # For an iOS 6 boot, default the boot-args to the root-redirect set (rd=<root>
    # + amfi/cs relaxations) unless the user supplied their own --boot-args.
    boot_args = args.boot_args
    if args.ios6 and boot_args == images.STOCK_BOOT_ARGS:
        boot_args = images.ios6_boot_args(args.root, verbose=not args.quiet)
        console.info(f"iOS 6 boot: root at {args.root}, boot-args = {boot_args!r}")
    patch_names = None
    if args.kernel_patches:
        patch_names = {n.strip() for n in args.kernel_patches.split(",") if n.strip()}
        console.info(f"kernel patch subset: {', '.join(sorted(patch_names))}")
    built = prep.build(
        _ticket(args),
        boot_args=boot_args,
        patch_kernel=patch_kernel,
        kernel_max_stage=kernel_max_stage,
        patch_names=patch_names,
        allow_chip_mismatch=args.allow_chip_mismatch,
    )
    if args.dry_run:
        return 0

    console.info("")
    console.info("Boot it with:")
    console.info(f"  {console.BOLD}n0ir boot --from {args.out}{console.RESET}")
    if args.boot:
        boot_mod.boot_images(built)
    return 0


def cmd_boot(args) -> int:
    if args.from_dir:
        d = args.from_dir
        imgs = boot_mod.BootImages(
            ibss=os.path.join(d, "iBSS.img4"),
            ibec=os.path.join(d, "iBEC.img4"),
            devicetree=os.path.join(d, "devicetree.img4"),
            kernelcache=os.path.join(d, "kernelcache.img4"),
            trustcache=_opt(os.path.join(d, "trustcache.img4")),
            ramdisk=_opt(os.path.join(d, "ramdisk.img4")),
            logo=_opt(os.path.join(d, bootlogo.LOGO_IMG4)),
        )
    else:
        if not (args.ibss and args.ibec and args.devicetree and args.kernelcache):
            raise N0irError("give --from <dir>, or all of --ibss/--ibec/--devicetree/--kernelcache")
        imgs = boot_mod.BootImages(
            ibss=args.ibss, ibec=args.ibec, devicetree=args.devicetree,
            kernelcache=args.kernelcache, trustcache=args.trustcache,
            ramdisk=args.ramdisk,
        )
    boot_mod.boot_images(imgs)
    return 0


def cmd_logo(args) -> int:
    bootlogo.build(args.rootfs, args.to)
    return 0


def _opt(path: str) -> str | None:
    return path if os.path.isfile(path) else None


def cmd_ramdisk(args) -> int:
    fw = firmware.Firmware(args.ipsw)
    target = _resolve_target(fw)
    if not args.dry_run and not args.payload:
        raise N0irError("--payload <ssh.tar.gz> is required (the SSH payload); or use --dry-run")

    builder = ramdisk.RamdiskBuilder(fw, target, workdir=args.out, dry_run=args.dry_run)
    boot_args = ramdisk.STAGING_BOOT_ARGS if args.staging else ramdisk.RAMDISK_BOOT_ARGS
    if args.staging:
        console.info("Staging ramdisk: boot-args include -restore (writable on-disk APFS container)")
    built = builder.build(_ticket(args), args.payload or "", size_mb=args.size,
                          patch_kernel=not args.stock_kernel, boot_args=boot_args)
    if args.dry_run:
        return 0

    console.info("")
    console.info("Boot the ramdisk with:")
    console.info(f"  {console.BOLD}n0ir boot --from {args.out}{console.RESET}   (then: n0ir ssh)")
    if args.boot:
        ramdisk.boot(built)
    return 0


def cmd_ssh(args) -> int:
    return ramdisk.ssh(args.command, port=args.port)


def cmd_rootfs(args) -> int:
    from . import rootfs
    stager = rootfs.RootfsStager(args.out, dry_run=args.dry_run, port=args.port)

    # --probe only talks to the device; it needs no iOS 6 image.
    if args.probe:
        stager.probe()

    # Decrypting (offline prep) and staging both need the DMG.
    if args.stage or (args.dmg and not args.probe):
        if not args.dmg:
            raise N0irError("--stage needs --dmg (the iOS 6 root-fs image)")
        if not os.path.isfile(args.dmg):
            raise N0irError(f"no such root-fs DMG: {args.dmg}")
        decrypted = stager.decrypt(args.dmg, args.key or "")
        if args.stage:
            if not args.system_dev:
                raise N0irError("--stage needs --system-dev (a partition node from "
                                "--probe output)")
            stager.stage(decrypted, system_dev=args.system_dev, confirm=args.write)

    if not args.probe and not args.stage and not args.dmg:
        raise N0irError("nothing to do: pass --probe (read the device map), "
                        "--dmg (decrypt the iOS 6 image offline), or both plus --stage")
    return 0


def cmd_ios6(args) -> int:
    from . import ios6
    if args.action == "build":
        if not args.rootfs:
            raise N0irError("build needs --rootfs (a mounted stock iPhone5,1 6.1.4 root filesystem)")
        ios6.build_tree(args.rootfs, args.tree, args.mtprops, args.gpu, args.wifi, args.helpers, args.keychain,
                        args.bluetooth, args.camera, args.motion)
        return 0
    with ios6.Live(args.tree, args.key, args.helpers, args.port) as live:
        if args.action == "debug":
            live.set_debug(not args.off)
            return 0
        return 1 if live.sync(write=args.action == "apply") else 0


def cmd_kernel(args) -> int:
    from .kernel import KernelPatcher
    if not os.path.isfile(args.kernelcache):
        raise N0irError(f"no such kernelcache: {args.kernelcache}")
    data = open(args.kernelcache, "rb").read()
    kp = KernelPatcher(data)
    console.step(f"Kernel patch scan ({os.path.basename(args.kernelcache)})")
    console.field("page size", f"{kp.page_size:#x}")
    console.info("")
    for r in kp.scan():
        mark = {"applied": console.GREEN + "applied", "located": console.YELLOW + "located",
                "not_found": console.RED + "missing"}.get(r.status, r.status)
        at = f"  @ {r.anchor_va:#x}" if r.anchor_va else ""
        console.info(f"  [{mark}{console.RESET}] {console.BOLD}{r.name}{console.RESET} "
                     f"{console.GREY}(stage {r.stage}){console.RESET}{at}")
        console.info(f"        {console.GREY}{r.description}{console.RESET}")
        for e in r.edits:
            console.info(f"        {e.va:#x}: {e.old:#010x} -> {e.new:#010x}  {console.GREY}{e.note}{console.RESET}")
        if r.note:
            console.info(f"        {console.GREY}{r.note}{console.RESET}")
    console.info("")
    console.info(f"  {console.GREY}stage-3 iOS 6 ABI patches are pending hardware bring-up "
                 f"(see docs/stage3-abi.md){console.RESET}")
    return 0


# --------------------------------------------------------------------- menu
_MENU = [
    ("Show device info", cmd_info),
    ("Enter DFU mode", cmd_dfu),
    ("Run checkm8 (pwned DFU)", cmd_pwn),
    ("Check the toolchain", cmd_doctor),
]


def interactive() -> int:
    console.banner()
    dev = device.detect()
    console.info(f"Detected: {console.BOLD}{dev.describe()}{console.RESET}\n")
    for i, (label, _) in enumerate(_MENU, 1):
        console.info(f"  {console.BOLD}{i}{console.RESET}. {label}")
    console.info(f"  {console.BOLD}q{console.RESET}. Quit\n")
    if not sys.stdin.isatty():
        console.info("Non-interactive; run `n0ir --help` for commands.")
        return 0
    try:
        choice = input("  Select: ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print()
        return 0
    if choice in ("q", ""):
        return 0
    if choice.isdigit() and 1 <= int(choice) <= len(_MENU):
        print()
        return _MENU[int(choice) - 1][1](None)
    console.error("Unknown choice.")
    return 1


# --------------------------------------------------------------------- parser
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="n0ir",
        description="checkm8/PongoOS boot framework for the iPod touch 6G (iPod7,1).",
    )
    p.add_argument("--version", action="version", version=f"n0ir {VERSION}")
    p.add_argument("--no-banner", action="store_true", help="suppress the ASCII header")
    sub = p.add_subparsers(dest="command")

    sub.add_parser("info", help="detect the device and print its identity").set_defaults(func=cmd_info)
    sub.add_parser("doctor", help="check gaster / irecovery / libusb").set_defaults(func=cmd_doctor)
    sub.add_parser("dfu", help="walk the device into DFU mode").set_defaults(func=cmd_dfu)
    sub.add_parser("pwn", help="run checkm8 (DFU -> pwned DFU)").set_defaults(func=cmd_pwn)

    pg = sub.add_parser("pongo", help="checkm8 and boot a PongoOS image")
    pg.add_argument("image", help="path to a PongoOS binary (Pongo.bin)")
    pg.add_argument("-c", "--command", help="PongoOS command to run after boot")
    pg.set_defaults(func=cmd_pongo)

    pr = sub.add_parser("prepare", help="build a patched IMG4 boot chain from an IPSW")
    pr.add_argument("--ipsw", required=True, help="path to the stock IPSW (or an extracted dir)")
    pr.add_argument("--im4m", help="generic per-chip IM4M APTicket (e.g. Legacy iOS Kit's IM4M8 for A8)")
    pr.add_argument("--shsh", help="SHSH blob for the APTicket (its IM4M is used); or use --im4m")
    pr.add_argument("--allow-chip-mismatch", action="store_true",
                    help="use the IM4M even if its CHIP differs from the target (advanced)")
    pr.add_argument("--out", default="work/boot", help="output directory (default: work/boot)")
    pr.add_argument("--boot-args", default=images.STOCK_BOOT_ARGS,
                    help=f"kernel boot-args (default: {images.STOCK_BOOT_ARGS!r})")
    pr.add_argument("--patch-kernel", action="store_true",
                    help="patch the kernelcache (AMFI); off for a stock stage-1 boot")
    pr.add_argument("--ios6", action="store_true",
                    help="build an iOS 6 host kernel: also apply the stage-3 iOS 6 "
                         "ABI patches (implies --patch-kernel); see docs/stage3-abi.md. "
                         "Defaults boot-args to rd=<root> + amfi/cs relaxations (no ramdisk).")
    pr.add_argument("--root", default=images.IOS6_ROOT_DEV,
                    help=f"with --ios6: the APFS volume to boot as root "
                         f"(default: {images.IOS6_ROOT_DEV})")
    pr.add_argument("--quiet", action="store_true",
                    help="with --ios6: leave out -v, so the UI shows instead of the console")
    pr.add_argument("--kernel-patches",
                    help="restrict kernel patching to this comma-separated subset of "
                         "patch names (for bisecting a bad patch); still gated by stage")
    pr.add_argument("--boot", action="store_true", help="send the chain to the device after building")
    pr.add_argument("--dry-run", action="store_true", help="print the commands without running them")
    pr.set_defaults(func=cmd_prepare)

    rd = sub.add_parser("ramdisk", help="build (and optionally boot) an SSH ramdisk")
    rd.add_argument("--ipsw", required=True, help="path to the stock IPSW (or an extracted dir)")
    rd.add_argument("--im4m", help="generic per-chip IM4M APTicket (e.g. Legacy iOS Kit's IM4M8 for A8)")
    rd.add_argument("--shsh", help="SHSH blob for the APTicket (its IM4M is used); or use --im4m")
    rd.add_argument("--allow-chip-mismatch", action="store_true",
                    help="use the IM4M even if its CHIP differs from the target (advanced)")
    rd.add_argument("--payload", help="SSH payload tar (dropbear etc.); e.g. SSHRD_Script's ssh.tar.gz")
    rd.add_argument("--out", default="work/ramdisk", help="output directory (default: work/ramdisk)")
    rd.add_argument("--size", type=int, default=210, help="ramdisk size in MB (default: 210)")
    rd.add_argument("--boot", action="store_true", help="boot the ramdisk after building")
    rd.add_argument("--stock-kernel", action="store_true",
                    help="use the unpatched stock kernelcache (bring-up isolation test)")
    rd.add_argument("--staging", action="store_true",
                    help="boot-args for stage-4 staging (-restore nand-enable-reformat=1): "
                         "lets newfs_apfs add volumes to the on-disk APFS container")
    rd.add_argument("--dry-run", action="store_true", help="print the commands without running them")
    rd.set_defaults(func=cmd_ramdisk)

    sh = sub.add_parser("ssh", help="open a root shell on a booted SSH ramdisk (over USB)")
    sh.add_argument("-c", "--command", help="run a command instead of an interactive shell")
    sh.add_argument("--port", type=int, default=2222, help="local forward port (default: 2222)")
    sh.set_defaults(func=cmd_ssh)

    kn = sub.add_parser("kernel", help="scan a decrypted kernelcache for patch sites")
    kn.add_argument("kernelcache", help="path to a decrypted, decompressed arm64 kernelcache")
    kn.set_defaults(func=cmd_kernel)

    rf = sub.add_parser("rootfs", help="decrypt the iOS 6 root fs and stage it on the device")
    rf.add_argument("--dmg", help="encrypted iOS 6 root-fs DMG (encrcdsa v2); "
                    "needed for --stage and for offline decrypt, not for --probe")
    rf.add_argument("--key", help="72-hex-char RootFS key (public, device/build specific)")
    rf.add_argument("--out", default="work/rootfs", help="work directory (default: work/rootfs)")
    rf.add_argument("--probe", action="store_true", help="read the device partition map over SSH")
    rf.add_argument("--stage", action="store_true", help="lay the tree onto the device (needs ramdisk)")
    rf.add_argument("--system-dev", help="target partition node, from --probe output")
    rf.add_argument("--write", action="store_true", help="actually format+copy (destructive)")
    rf.add_argument("--port", type=int, default=2222, help="SSH forward port (default: 2222)")
    rf.add_argument("--dry-run", action="store_true", help="print the plan, touch nothing")
    rf.set_defaults(func=cmd_rootfs)

    i6 = sub.add_parser("ios6", help="build, check or install the iOS 6 userland changes")
    i6.add_argument("action", choices=("build", "check", "apply", "debug"),
                    help="build: make the changed files from a stock root filesystem; "
                         "check: compare a booted iPod with them (read-only); "
                         "apply: install what differs; debug: turn the UI loggers on")
    i6.add_argument("--rootfs", help="build: mounted stock iPhone5,1 6.1.4 (10B350) root filesystem")
    i6.add_argument("--mtprops", help="build: N102.mtprops from an iPod7,1 iOS root (for touch)")
    i6.add_argument("--bluetooth", help="build: usr/sbin/BlueTool from an iPod7,1 10.2.1 root (holds the Bluetooth firmware)")
    i6.add_argument("--camera", help="build: mounted iPod7,1 10.2.1 root filesystem (camera firmware and calibration)")
    i6.add_argument("--motion", help="build: usr/standalone/firmware/oscar from an iPod7,1 10.2.1 root (motion chip firmware)")
    i6.add_argument("--keychain", action="store_true",
                    help="build: let iOS 6 save passwords under a random key stored on the iPod (weaker than stock)")
    i6.add_argument("--wifi", help="build: C-4345__s-B1 folder from an iPod7,1 iOS root (usr/share/firmware/wifi)")
    i6.add_argument("--gpu", help="build: output of tools/a8gpu/build_overlay.py, to draw the UI on the GPU")
    i6.add_argument("--tree", default="work/ios6_adapted",
                    help="the changed files (default: work/ios6_adapted)")
    i6.add_argument("--helpers", default="work/ios6_helpers",
                    help="output of tools/build_ios6_helpers.sh (default: work/ios6_helpers)")
    i6.add_argument("--key", default="work/ios6_overlay/id_ed25519", help="SSH login key")
    i6.add_argument("--port", type=int, default=2223, help="local forward port (default: 2223)")
    i6.add_argument("--off", action="store_true", help="debug: put the stock binaries back")
    i6.set_defaults(func=cmd_ios6)

    lg = sub.add_parser("logo", help="add iOS 6's Apple logo to a prepared boot directory")
    lg.add_argument("--rootfs", required=True, help="mounted stock iPhone5,1 6.1.4 (10B350) root filesystem")
    lg.add_argument("--to", required=True, help="a directory prepared by `n0ir prepare`")
    lg.set_defaults(func=cmd_logo)

    bt = sub.add_parser("boot", help="send a prepared IMG4 chain and bootx")
    bt.add_argument("--from", dest="from_dir", help="a directory prepared by `n0ir prepare`")
    bt.add_argument("--ibss")
    bt.add_argument("--ibec")
    bt.add_argument("--devicetree")
    bt.add_argument("--kernelcache")
    bt.add_argument("--trustcache")
    bt.add_argument("--ramdisk")
    bt.set_defaults(func=cmd_boot)
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if not getattr(args, "command", None):
        return interactive()

    if not args.no_banner and args.command in ("pwn", "pongo", "boot", "dfu"):
        console.banner()

    try:
        return args.func(args)
    except N0irError as exc:
        console.error(str(exc))
        return 1
    except KeyboardInterrupt:
        console.error("Interrupted.")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
