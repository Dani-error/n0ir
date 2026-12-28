# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The command line. `n0ir` alone lets you choose a device and what to do with it; every entry is also a command."""
from __future__ import annotations

import argparse
import os
import sys

from . import boot, checkm8, console, device, devices, devicetools, dfu, install, pongo, sources, toolchain, usb
from .console import Choice, Screen
from .device import Device, Mode, Watch
from .devices import Profile
from .errors import N0irError


# --------------------------------------------------------------------- which device
# What people read for a profile's status.
STATUS = {"study": "In development", "ram": "Experimental", "install": "Beta", "daily": "Stable"}
LAST = "device.json"            # in work/: the device chosen last


def _connected() -> list[Device]:
    try:
        return device.detect_all()
    except (N0irError, OSError):            # no libusb yet, for example: `n0ir doctor` says so
        return []


def _last() -> Profile | None:
    return devices.by_product_type(sources.Memory(install.path(LAST)).get("last") or "")


def _use(chosen: Profile) -> Profile:
    """Work with this device now, and suggest it next time."""
    install.use(chosen)
    if chosen is not _last():
        sources.Memory(install.path(LAST)).set("last", chosen.product_type)
    if install.separate():
        console.info(f"iPod7,1's files are now in {os.path.join(sources.home(), 'iPod7,1')}. Nothing has to be built again.")
    return chosen


def _name(dev: Device) -> str:
    return dev.product_type or (dev.target.product_type if dev.target else f"chip {dev.cpid:#06x}" if dev.cpid else "unknown device")


def _strangers(found: list[Device]) -> list[str]:
    """Connected devices that n0ir has no profile for."""
    return [_name(d) for d in found if not d.target and (d.product_type or d.cpid)]


def pick_device(watch: Watch, back: Profile | None = None) -> Profile | None:
    """Ask for one of the devices n0ir knows, and show which are connected right now. None: quit."""
    last = _last()
    wide = max(len(d.name) for d in devices.ALL)

    def draw() -> Screen:
        found = watch.devices
        here = {d.product_type: next((x for x in found if x.target is d), None) for d in devices.ALL}
        lines = [console.title("Choose your device")]
        lines += [f"  {console.YELLOW}!{console.RESET} {name} is connected, but not supported" for name in _strangers(found)]
        choices = []
        for i, d in enumerate(devices.ALL, 1):
            dev = here[d.product_type]
            seen = f"connected{_mode(dev)}" if dev else "used last" if d is last else ""
            choices.append(Choice(str(i), f"{d.product_type:<10}  {d.name.ljust(wide)}", f"{STATUS[d.status]:<14}  {seen}".rstrip(), d))
        if back:
            choices.append(Choice("b", "Back", value=back))
        wanted = next((x.target for x in found if x.target), last)
        return Screen(lines, [*choices, Choice("q", "Quit")], next((i for i, d in enumerate(devices.ALL) if d is wanted), 0))

    chosen = console.select(draw, watch.changed)
    return chosen.value if chosen else back


def choose_device(args) -> Profile:
    """--device, else the connected one, else ask or take the last one. There is no default: a guess could erase the wrong one."""
    if args.device:
        return devices.by_product_type(args.device)
    found = _connected()
    known = [d for d in devices.ALL if any(x.target is d for x in found)]
    if len(known) == 1:
        console.info(f"Device: {known[0].product_type} (connected)")
        return known[0]
    last = _last()
    if last and not known and not args.asks:
        console.info(f"Device: {last.product_type} (used last; --device chooses another)")
        return last
    if not sys.stdin.isatty():
        raise N0irError(("which device? More than one is connected. Add" if known else "which device? Connect it, or add")
                        + " --device before the command: " + ", ".join(d.product_type for d in known or devices.ALL))
    with Watch() as watch:
        chosen = pick_device(watch)
    if not chosen:
        raise N0irError("no device chosen; nothing was done")
    return chosen


def cmd_devices(_args) -> int:
    console.step("Devices n0ir knows")
    for d in devices.ALL:
        console.info(f"{console.BOLD}{d.product_type:<10}{console.RESET}  {d.name:<30}  {STATUS[d.status]:<14}  "
                     f"{console.GREY}{install.page(d)}{console.RESET}")
    return 0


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
    found = device.detect_all()
    if not found:
        console.step("Device")
        console.warn("No device on USB.")
        return 1
    for dev in found:
        console.step(_name(dev))
        if dev.target:
            console.field("device", dev.target.name)
            console.field("board", dev.target.board)
            console.field("chip", dev.target.soc)
            console.field("status", STATUS[dev.target.status])
        elif _strangers([dev]):
            console.warn("Not supported. `n0ir devices` lists the ones that are.")
        console.field("mode", dev.mode.value)
        if dev.version:
            console.field("iOS", dev.version)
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
    for d in devices.ALL:
        console.field(d.product_type, "ready to start" if _ready(d) else "not prepared yet (n0ir install)")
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
                     install.path(install.HELPERS), port, install.path(install.PROGRAMS),
                     udid=device.running(install.DEVICE).raw)


def cmd_ios6(args) -> int:
    with _live() as live:
        if args.action == "debug":
            live.set_debug(not args.off)
            return 0
        return 1 if live.sync(write=args.action == "update") else 0


def _over_ssh() -> bool:
    if not sources.Memory(install.path(install.CHOICES)).get("ssh"):
        return False
    return any(d.mode is Mode.NORMAL and d.target is install.DEVICE for d in _connected())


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
def _ready(d: Profile) -> bool:
    return any(os.path.isfile(os.path.join(sources.home(), *folder, install.BOOT, "kernelcache.img4"))
               for folder in ((d.product_type,), *([()] if d is devices.IPOD7_1 else [])))       # (): before separate()


def _mode(dev: Device) -> str:
    return "" if dev.mode is Mode.NORMAL else f", {dev.mode.value}{'' if dev.mode is Mode.PONGO else ' mode'}"


def _runs_ios6(dev: Device | None) -> bool:
    return bool(dev and dev.mode is Mode.NORMAL and (dev.version or "").split(".")[0] == "6")


def menu(d: Profile, dev: Device | None = None, other: str = "") -> list[tuple[str, str, list[str]]]:
    """What can be done with this device: label, remark, command. `dev`: it, if it is connected.

    `other`: what is connected in its place."""
    proven = d.reached("install")
    start = "already running" if _runs_ios6(dev) else f"stop: {other} is connected" if other else \
        "" if _ready(d) else "install or prepare first"
    ssh = "" if proven or _runs_ios6(dev) else "; needs iOS 6 running, with SSH"
    return [
        ("Start iOS 6", start, ["boot"]),
        ("Install iOS 6", "erases the device" if proven else "experimental, erases the device",
         ["install"] if proven else ["install", "--untested"]),
        ("Add the jailbreak", "Cydia and tweaks; erases nothing" + ssh, ["jailbreak"]),
        ("Clear a forgotten passcode", "erases nothing" + ssh, ["clear-passcode"]),
        ("Test the install screen", "changes nothing", ["install", "--test"]),
        ("Prepare the files only", "no device needed", ["prepare"]),
    ]


def _ios6(d: Profile, dev: Device | None) -> str:
    if _runs_ios6(dev):
        return f"{console.GREEN}running{console.RESET} ({dev.version})"
    files = "ready to start" if _ready(d) else "not prepared on this computer yet"
    return f"{files}; the device runs iOS {dev.version} now" if dev and dev.version else files


def device_screen(d: Profile, found: list[Device], at: str | None = None) -> Screen:
    """The menu of one device. `at`: the entry chosen before."""
    dev = next((x for x in found if x.target is d), None)
    others = [_name(x) + _mode(x) for x in found if x is not dev]
    instead = f"{console.YELLOW}not connected{console.RESET}, but {', '.join(others)} is"
    cable = f"connected{_mode(dev)}" if dev else instead if others else "not connected"
    entries = menu(d, dev, "" if dev or not others else _name(next(x for x in found if x is not dev)))
    choices = [Choice(str(i), label, note, argv) for i, (label, note, argv) in enumerate(entries, 1)]
    choices += [Choice("d", "Choose another device", f"connected: {', '.join(others)}" if others else ""), Choice("q", "Quit")]
    wanted = at or ("Choose another device" if others and not dev else "Quit" if _runs_ios6(dev) else "Start iOS 6" if _ready(d) else "Install iOS 6")
    return Screen([
        console.title(f"{d.product_type}  {d.name}"),
        console.row("status", STATUS[d.status]),
        console.row("USB", cable),
        console.row("iOS 6", _ios6(d, dev)),
        "",
    ], choices, next(i for i, c in enumerate(choices) if c.label == wanted))


def interactive(chosen: Profile | None = None) -> int:
    console.banner()
    if not sys.stdin.isatty():
        console.info("Run `n0ir --help` for the commands.")
        return 0
    at = None
    while True:
        with Watch() as watch:              # it ends before a command runs: only one of them may talk to the device
            known = [d for d in devices.ALL if any(x.target is d for x in watch.devices)]
            chosen = chosen or (known[0] if len(known) == 1 else pick_device(watch))
            while chosen:
                _use(chosen)
                picked = console.select(lambda: device_screen(chosen, watch.devices, at), watch.changed)
                if picked is None or picked.key == "q":
                    return 0
                if picked.key != "d":
                    break
                chosen, at = pick_device(watch, back=chosen), None
            if not chosen:
                return 0
        at = picked.label
        console.step(f"{chosen.product_type}: {picked.label}")
        console.info(f"{console.GREY}n0ir --device {chosen.product_type} {' '.join(picked.value)}{console.RESET}\n")
        run(["--device", chosen.product_type, *picked.value])
        print()


# --------------------------------------------------------------------- parser
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="n0ir", description="iOS 6 on 64-bit iOS devices.",
                                epilog="Run `n0ir` alone to choose a device and what to do with it.")
    p.add_argument("--version", action="version", version=f"n0ir {console.VERSION}")
    p.add_argument("--device", metavar="MODEL", choices=[d.product_type for d in devices.ALL],
                   help="the model to work with: " + ", ".join(d.product_type for d in devices.ALL)
                        + "; without it, the connected one or the one used last")
    sub = p.add_subparsers(dest="command", metavar="<command>")

    def add(name: str, func, text: str, *, model: bool = True) -> argparse.ArgumentParser:
        """`model`: the command works on one model, so one has to be chosen."""
        c = sub.add_parser(name, help=text, description=text[0].upper() + text[1:] + ".")
        c.set_defaults(func=func, model_needed=model, asks=name == "install")       # what erases never goes by the last choice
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

    add("devices", cmd_devices, "list the supported devices", model=False)

    c = add("install", cmd_install, "install iOS 6: prepare, erase the device, copy, start")
    building(c)
    c.add_argument("--erase", action="store_true", help="do not ask before erasing the device")
    c.add_argument("--test", action="store_true", help="only start the installer and show its screen; changes nothing")
    c.add_argument("--full-kernel", action="store_true",
                   help="with --test, for a device without iOS 6 yet: use the kernel with every patch iOS 6 needs")
    c.add_argument("--untested", action="store_true",
                   help="install on a model that is still experimental; always asks before erasing")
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
    add("info", cmd_info, "show the connected device", model=False)
    add("doctor", cmd_doctor, "check this computer's tools", model=False)

    c = add("ios6", cmd_ios6, "check or update a running iOS 6 (needs SSH on it)")
    c.add_argument("action", choices=("check", "update", "debug"),
                   help="check: compare with the prepared files; update: install what differs; debug: turn the logs on")
    c.add_argument("--off", action="store_true", help="debug: turn the logs off again")
    c = add("ssh", cmd_ssh, "open a shell on a running iOS 6 (needs SSH on it)")
    c.add_argument("-c", dest="command_line", metavar="COMMAND", help="run one command instead")

    add("dfu", cmd_dfu, "guide the device into DFU mode", model=False)
    add("pwn", cmd_pwn, "run checkm8 only", model=False)
    c = add("pongo", cmd_pongo, "start a PongoOS image", model=False)
    c.add_argument("image", help="a PongoOS binary (Pongo.bin)")
    c.add_argument("-c", dest="command_line", metavar="COMMAND", help="a PongoOS command to run")
    c = add("kernel", cmd_kernel, "look for the patch sites in a decompressed kernel", model=False)
    c.add_argument("kernelcache")
    c.add_argument("--verbose", action="store_true", help="list every edit")
    return p


def run(argv: list[str]) -> int:
    os.umask(0o022)             # the modes of new files end up on the device
    args = build_parser().parse_args(argv)
    if not args.command:
        return interactive(devices.by_product_type(args.device or ""))
    try:
        if args.model_needed:
            _use(choose_device(args))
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
