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
"""
from __future__ import annotations

import argparse
import sys

from . import boot as boot_mod
from . import checkm8, console, device, dfu, pongo, toolchain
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

    name = dev.target.name if dev.target else "unknown device"
    console.field("device", name)
    if dev.target:
        console.field("model", f"{dev.target.product_type} ({dev.target.board})")
        console.field("soc", dev.target.soc)
    console.field("mode", dev.mode.value)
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
    for name in ("gaster", "irecovery", "img4"):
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


def cmd_boot(args) -> int:
    images = boot_mod.BootImages(
        ibss=args.ibss, ibec=args.ibec, devicetree=args.devicetree,
        kernelcache=args.kernelcache, trustcache=args.trustcache,
        ramdisk=args.ramdisk,
    )
    boot_mod.boot_images(images)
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

    bt = sub.add_parser("boot", help="send a prepared IMG4 chain and bootx")
    bt.add_argument("--ibss", required=True)
    bt.add_argument("--ibec", required=True)
    bt.add_argument("--devicetree", required=True)
    bt.add_argument("--kernelcache", required=True)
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
