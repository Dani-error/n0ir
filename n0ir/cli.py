# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The command line. `n0ir` alone opens a menu; every entry is also a command."""
from __future__ import annotations

import argparse
import os
import sys

from . import boot, checkm8, console, device, devices, devicetools, dfu, install, pongo, sources, toolchain, usb
from .device import Mode
from .errors import N0irError


# --------------------------------------------------------------------- choices kept between runs
def _options(args) -> install.Options:
    """Options from the command line, else from last time, else asked once."""
    kept = sources.Memory(install.path(install.CHOICES))
    keychain = args.keychain if args.keychain is not None else kept.get("keychain")
    if keychain is None:
        console.step("Saved passwords")
        console.info("iOS 6 cannot use this device's hardware keys. To remember Wi-Fi and other passwords, it can use")
        console.info("a random key stored on the device instead. That is weaker than Apple's own way: whoever can read")
        console.info("the whole storage can read the passwords. Without it, only open Wi-Fi networks work.")
        keychain = console.ask("Let iOS 6 save passwords this way?", default=False)
        if not sys.stdin.isatty():
            console.warn("nobody to ask: passwords will not be saved (--keychain changes that)")
    jailbreak = args.jailbreak if args.jailbreak is not None else kept.get("jailbreak")
    if args.jailbreak is None and not install.DEVICE.jailbreaks:
        jailbreak = False
    if jailbreak is None:
        console.step("Jailbreak")
        console.info("Optional: Cydia, to install tweaks and other software Apple did not approve, and current certificates")
        console.info("so that more websites open. Without it iOS 6 stays as Apple made it. It can be added later with")
        console.info("`n0ir jailbreak`, which erases nothing. The packages (6 MB) come from Cydia's own server.")
        jailbreak = console.ask("Add the jailbreak (Cydia and tweaks)?", default=False)
    ssh = bool(args.ssh if args.ssh is not None else kept.get("ssh"))
    kept.set("keychain", keychain)
    kept.set("jailbreak", jailbreak)
    kept.set("ssh", ssh)
    return install.Options(keychain=keychain, jailbreak=jailbreak, ssh=ssh, verbose=args.verbose,
                           folders=tuple(args.files or ()), yes=args.yes)


# --------------------------------------------------------------------- commands
def cmd_install(args) -> int:
    if args.full_kernel and not args.test:
        raise N0irError("--full-kernel only goes with --test")
    if args.untested and args.test:
        raise N0irError("--untested is for a real install, not for --test")
    opt = _options(args)
    opt.full_kernel, opt.untested = args.full_kernel, args.untested
    if args.test:
        install.try_installer(opt)
    else:
        install.install(opt, erase=args.erase)
    return 0


def cmd_prepare(args) -> int:
    install.prepare(_options(args))
    return 0


def cmd_tools(args) -> int:
    install.build_tools(install.Options(folders=tuple(args.files or ()), yes=args.yes))
    return 0


def cmd_boot(args) -> int:
    install.boot_ios6(tweaks=not args.no_tweaks)
    return 0


def cmd_info(_args) -> int:
    dev = device.detect()
    console.step("Device")
    if dev.mode is Mode.NONE:
        console.warn("No Apple device on USB.")
        return 1
    console.field("device", dev.target.name if dev.target else dev.product_type or "unknown")
    if dev.target:
        console.field("model", f"{dev.target.product_type} ({dev.target.board})")
        console.field("chip", dev.target.soc)
    console.field("mode", dev.mode.value)
    if dev.identity_warning:
        console.warn(dev.identity_warning)
    if dev.ecid:
        console.field("ecid", dev.ecid)
    if dev.srtg:
        console.field("boot", dev.srtg)
    return 0


def cmd_doctor(_args) -> int:
    console.step("This computer")
    ok = True
    for name, tool in toolchain.TOOLS.items():
        found = toolchain.find(name, required=False)
        if found:
            console.ok(f"{name:<15} {console.GREY}{found}{console.RESET}")
        elif tool.install is toolchain.OURS:
            console.info(f"  {name:<15} {console.GREY}not built yet: {tool.install}{console.RESET}")
        else:
            ok = False
            console.warn(f"{name:<15} missing: {tool.install}")
    if toolchain.have_libusb():
        console.ok(f"{'libusb':<15} {console.GREY}{usb.libusb_path()}{console.RESET}")
    else:
        ok = False
        console.warn(f"{'libusb':<15} missing: {toolchain.hint('brew install libusb')}")
    if ok:
        try:
            install.check_computer()
            console.ok("compiler and Python packages")
            console.info("  the device's programs: " + ("built with Xcode" if devicetools.xcode() else "built with clang"))
        except N0irError as exc:
            ok = False
            console.warn(str(exc))
    console.field("files", sources.home())
    console.field("iOS 6", "ready to boot" if install.ready() else "not prepared yet (n0ir install)")
    return 0 if ok else 1


def cmd_dfu(_args) -> int:
    dfu.require_dfu()
    return 0


def cmd_pwn(_args) -> int:
    checkm8.pwn()
    return 0


def cmd_pongo(args) -> int:
    boot.send_pongo(args.image)
    if args.command_line:
        with pongo.Pongo() as p:
            sys.stdout.write(p.command(args.command_line))
    return 0


def _live(port: int = 2223):
    from . import ios6
    return ios6.Live(install.DEVICE, install.path(install.TREE), install.path(f"{install.KEYS}/id_ed25519"),
                     install.path(install.HELPERS), port, install.path(install.PROGRAMS))


def cmd_ios6(args) -> int:
    with _live() as live:
        if args.action == "debug":
            live.set_debug(not args.off)
            return 0
        return 1 if live.sync(write=args.action == "update") else 0


def _over_ssh() -> bool:
    return bool(sources.Memory(install.path(install.CHOICES)).get("ssh")) and device.detect().mode is Mode.NORMAL


def cmd_jailbreak(args) -> int:
    if _over_ssh():
        with _live() as live:
            install.jailbreak(live, add=not args.remove)
    else:
        install.jailbreak(None, add=not args.remove)
    sources.Memory(install.path(install.CHOICES)).set("jailbreak", not args.remove)
    return 0


def cmd_clear_passcode(_args) -> int:
    if _over_ssh():
        with _live() as live:
            live.clear_passcode()
        console.ok("The passcode is gone.")
    else:
        install.clear_passcode()
    return 0


def cmd_ssh(args) -> int:
    with _live() as live:
        return live.shell(args.command_line)


def cmd_kernel(args) -> int:
    from .kernel import KernelPatcher, known
    with open(args.kernelcache, "rb") as f:
        data = f.read()
    found = KernelPatcher(data).scan()
    for r in found:
        colour = {"applied": console.GREEN, "located": console.YELLOW}.get(r.status, console.RED)
        at = f" @ {r.anchor_va:#x}" if r.anchor_va else ""
        console.info(f"{colour}{r.status:<9}{console.RESET} {r.name} (stage {r.stage}, {len(r.edits)} edits){at}")
        if args.verbose or r.status != "applied":
            console.info(f"          {console.GREY}{r.description}{' - ' + r.note if r.note else ''}{console.RESET}")
            for e in r.edits:
                console.info(f"          {e.va:#x}: {e.old:#010x} -> {e.new:#010x}  {console.GREY}{e.note}{console.RESET}")
    here = known.KERNELS.get(known.version(data))
    console.step(here.name if here else "Unknown kernel")
    if here and here.unused:
        console.info(f"not used here: {', '.join(here.unused)}")
    wrong = known.problems(data, found)
    for line in wrong:
        console.warn(line)
    if not wrong:
        console.ok("every patch it needs is in its place")
    return 1 if wrong else 0


# --------------------------------------------------------------------- menu
_MENU = (
    ("Start iOS 6", ["boot"]),
    ("Install iOS 6 (erases the device)", ["install"]),
    ("Add the jailbreak: Cydia and tweaks (erases nothing)", ["jailbreak"]),
    ("Test the install screen (changes nothing)", ["install", "--test"]),
    ("Prepare the files only (no device needed)", ["prepare"]),
    ("Show the connected device", ["info"]),
    ("Check this computer", ["doctor"]),
)


def interactive() -> int:
    console.banner()
    if not sys.stdin.isatty():
        console.info("Run `n0ir --help` for the commands.")
        return 0
    while True:
        console.info(f"device   {device.detect().describe()}")
        console.info(f"iOS 6  {'ready to boot' if install.ready() else 'not prepared yet'}\n")
        for i, (label, _) in enumerate(_MENU, 1):
            console.info(f"  {console.BOLD}{i}{console.RESET}  {label}")
        console.info(f"  {console.BOLD}q{console.RESET}  Quit\n")
        try:
            choice = input("  > ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if choice in ("q", "quit", "exit"):
            return 0
        print()
        if choice.isdigit() and 1 <= int(choice) <= len(_MENU):
            run(["--device", install.DEVICE.product_type, *_MENU[int(choice) - 1][1]])
        elif choice:
            console.warn("Type one of the numbers, or q.")
        print()


# --------------------------------------------------------------------- parser
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="n0ir", description="iOS 6 on 64-bit iOS devices.",
                                epilog="Run `n0ir` alone for a menu.")
    p.add_argument("--version", action="version", version=f"n0ir {console.VERSION}")
    p.add_argument("--device", default=devices.IPOD7_1.product_type, metavar="MODEL",
                   choices=[d.product_type for d in devices.ALL],
                   help="the model to work with: " + ", ".join(f"{d.product_type} ({d.name}, {d.status})" for d in devices.ALL))
    sub = p.add_subparsers(dest="command", metavar="<command>")

    def add(name: str, func, text: str) -> argparse.ArgumentParser:
        c = sub.add_parser(name, help=text, description=text[0].upper() + text[1:] + ".")
        c.set_defaults(func=func)
        return c

    def building(c: argparse.ArgumentParser) -> None:
        c.add_argument("--files", action="append", metavar="PATH",
                       help="an IPSW, or a folder with the IPSWs (besides work/ and ~/Downloads)")
        c.add_argument("--keychain", action=argparse.BooleanOptionalAction, default=None,
                       help="let iOS 6 save passwords under a key stored on the device (asked the first time)")
        c.add_argument("--jailbreak", action=argparse.BooleanOptionalAction, default=None,
                       help="add Cydia and tweaks (asked the first time)")
        c.add_argument("--ssh", action=argparse.BooleanOptionalAction, default=None, help="add SSH, with a key only")
        c.add_argument("--verbose", action="store_true", help="show the boot console on the device instead of iOS 6")
        c.add_argument("--yes", action="store_true", help="download missing files without asking")

    c = add("install", cmd_install, "install iOS 6: prepare, erase the device, copy, start")
    building(c)
    c.add_argument("--erase", action="store_true", help="do not ask before erasing the device")
    c.add_argument("--test", action="store_true", help="only start the installer and show its screen; changes nothing")
    c.add_argument("--full-kernel", action="store_true",
                   help="with --test, for a device without iOS 6 yet: use the kernel with every patch iOS 6 needs")
    c.add_argument("--untested", action="store_true",
                   help="be the first to install on a model whose status is \"ram\"; always asks before erasing")
    c = add("boot", cmd_boot, "start the installed iOS 6 (from DFU)")
    c.add_argument("--no-tweaks", action="store_true",
                   help="with the jailbreak: load no tweaks this time, to remove one that breaks iOS 6")
    building(add("prepare", cmd_prepare, "download and build everything, without a device"))
    c = add("tools", cmd_tools, "only build the device's programs from tools/")
    c.add_argument("--files", action="append", metavar="PATH", help="FFmpeg's sources, or their folder")
    c.add_argument("--yes", action="store_true", help="download missing files without asking")
    c = add("jailbreak", cmd_jailbreak, "add Cydia and tweaks to an installed iOS 6; erases nothing")
    c.add_argument("--remove", action="store_true", help="take it out again, with everything installed through Cydia (needs SSH)")
    add("clear-passcode", cmd_clear_passcode, "remove a forgotten iOS 6 passcode; erases nothing")
    add("info", cmd_info, "show the connected device")
    add("doctor", cmd_doctor, "check this computer's tools")

    c = add("ios6", cmd_ios6, "check or update a running iOS 6 (needs SSH on it)")
    c.add_argument("action", choices=("check", "update", "debug"),
                   help="check: compare with the prepared files; update: install what differs; debug: turn the logs on")
    c.add_argument("--off", action="store_true", help="debug: turn the logs off again")
    c = add("ssh", cmd_ssh, "open a shell on a running iOS 6 (needs SSH on it)")
    c.add_argument("-c", dest="command_line", metavar="COMMAND", help="run one command instead")

    add("dfu", cmd_dfu, "guide the device into DFU mode")
    add("pwn", cmd_pwn, "run checkm8 only")
    c = add("pongo", cmd_pongo, "start a PongoOS image")
    c.add_argument("image", help="a PongoOS binary (Pongo.bin)")
    c.add_argument("-c", dest="command_line", metavar="COMMAND", help="a PongoOS command to run")
    c = add("kernel", cmd_kernel, "look for the patch sites in a decompressed kernel")
    c.add_argument("kernelcache")
    c.add_argument("--verbose", action="store_true", help="list every edit")
    return p


def run(argv: list[str]) -> int:
    os.umask(0o022)             # the modes of new files end up on the device
    args = build_parser().parse_args(argv)
    install.use(devices.by_product_type(args.device))
    if not args.command:
        return interactive()
    try:
        return args.func(args)
    except (N0irError, OSError) as exc:
        console.error(str(exc))
        return 1
    except KeyboardInterrupt:
        print()
        console.error("Stopped.")
        return 130


def main(argv: list[str] | None = None) -> int:
    return run(sys.argv[1:] if argv is None else argv)


if __name__ == "__main__":
    raise SystemExit(main())
