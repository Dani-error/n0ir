# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""`n0ir install`: from a device on Apple's latest iOS to iOS 6.

prepare()  on the computer only: collect the inputs, build every file once, keep them in work/.
install()  boot the installer (a ramdisk that runs tools/device/installer/installer.c) and drive it:
           partition, format, copy both volumes, check. Everything it decides is decided here.
"""
from __future__ import annotations

import contextlib
import os
import shutil
import stat
import sys
import tarfile
import tempfile
import time
from dataclasses import dataclass

from . import agent, boot, bootlogo, console, devicetools, dfu, firmware, flash, gpt, hfs, images, ios6, sources, toolchain
from . import jailbreak as jb
from .device import only
from .devices import ALL, Profile
from .errors import DeviceError, N0irError
from .devicetools import fingerprint, script, tool
from .parts import Gpu

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEVICE: Profile = None       # type: ignore[assignment]    # set by use(); there is no default device
SPARE = 512 << 20           # free space iOS 6 keeps on its system partition


@dataclass
class Options:
    keychain: bool = False
    jailbreak: bool = False         # with Cydia
    ssh: bool = False
    verbose: bool = False
    folders: tuple[str, ...] = ()   # where to look for the IPSWs
    yes: bool = False               # download without asking
    full_kernel: bool = False       # `--test` only: the installer on the kernel iOS 6 gets
    untested: bool = False          # the first install on a model that has none yet


BOOT, INSTALLER, TREE = "boot", "installer", "ios6_adapted"
FULL_KERNEL = "installer_full_kernel"           # the installer again, with every kernel patch
HELPERS, PROGRAMS = "ios6_helpers", "ios6_programs"        # our programs: for every device, for this model
GPU, KEYS, DEBS = "ios6_gpu", "ssh", "jailbreak/debs"
CHOICES = "choices.json"
PER_DEVICE = (BOOT, INSTALLER, FULL_KERNEL, TREE, GPU, PROGRAMS, CHOICES)      # the rest of work/ is the same for every device


def use(device: Profile) -> None:
    """Work with this device from now on."""
    global DEVICE
    DEVICE = device


def path(name: str) -> str:
    """Where something is in work/. What belongs to one device is in a folder of its own."""
    own = name.split("/")[0].removesuffix(".new") in PER_DEVICE
    if own and DEVICE is None:
        raise N0irError("no device was chosen (--device)")
    return os.path.join(sources.home(), *([DEVICE.product_type] if own else []), name)


def separate() -> bool:
    """Move iPod7,1's files into a folder of their own. n0ir had them directly in work/ while it was the only device.

    Nothing is built again, and a folder that exists already is left alone.
    """
    old = sources.home()
    new = os.path.join(old, "iPod7,1")
    moved = [n for n in PER_DEVICE if os.path.exists(os.path.join(old, n)) and not os.path.exists(os.path.join(new, n))]
    if not moved:
        return False
    os.makedirs(new, exist_ok=True)
    memory = sources.Memory(os.path.join(old, "prepared.json"))
    for name in moved:
        os.rename(os.path.join(old, name), os.path.join(new, name))
        step = {TREE: "tree", GPU: "gpu"}.get(name, name)
        if memory.get(step) is not None:
            memory.data[f"iPod7,1 {step}"] = memory.data.pop(step)
            memory.save()
    return True


# ---------------------------------------------------------------- on the computer
def check_computer() -> None:
    if sys.platform not in ("darwin", "linux"):
        raise N0irError("n0ir runs on macOS and Linux")
    toolchain.find("irecovery")
    try:
        import lzss  # noqa: F401
        import pyimg4  # noqa: F401
        from Crypto.Cipher import AES  # noqa: F401
    except ImportError as exc:
        raise N0irError(f"a Python package is missing ({exc.name}); run: pip install -e .") from exc
    missing = [n for n in ("clang", "make", "xxd", "ssh-keygen", "git", "perl", *(() if sys.platform == "darwin" else ("cmake",))) if not shutil.which(n)]
    if missing:
        raise N0irError(f"missing: {', '.join(missing)}. " + toolchain.hint("xcode-select --install", toolchain.DEBIAN))
    check_drive()


def lost_by(folder: str, *, case: bool) -> list[str]:
    """What the file system of `folder` does not keep of iOS 6's files. `case`: also try names that differ only in case."""
    lost = []
    with tempfile.TemporaryDirectory(prefix=".check-", dir=folder) as tmp:
        file, link = os.path.join(tmp, "file"), os.path.join(tmp, "link")
        with open(file, "wb"):
            pass
        try:
            for mode in (0o4755, 0o644, 0o600):
                os.chmod(file, mode)
                if stat.S_IMODE(os.stat(file).st_mode) != mode:
                    raise OSError
        except OSError:
            lost.append("file permissions")
        try:
            os.symlink("file", link)
            if os.readlink(link) != "file":
                raise OSError
        except OSError:
            lost.append("symlinks")
        if case and os.path.exists(os.path.join(tmp, "FILE")):
            lost.append("names that differ only in case")
    return lost


def check_drive() -> None:
    """Stop before iOS 6's files are unpacked to a drive that damages them, which shows only when iOS 6 does not start."""
    folder = sources.home()
    while not os.path.isdir(folder):
        folder = os.path.dirname(folder)
    try:
        lost = lost_by(folder, case=sources.portable())     # a Mac reads them from the mounted image
    except OSError as exc:
        raise N0irError(f"cannot write to {folder}: {exc.strerror}") from exc
    if lost:
        drive = "a Mac drive (APFS)" if sys.platform == "darwin" else "a Linux drive, such as ext4"
        raise N0irError(f"the drive of {sources.home()} does not keep {', '.join(lost)}, so iOS 6 would not start. "
                        f"NTFS, exFAT and FAT drives are like this. Move n0ir to {drive}")


def _replace(new: str, old: str) -> None:
    if os.path.exists(old):
        shutil.rmtree(old)
    os.rename(new, old)


def _need_space(size: int) -> None:
    free = shutil.disk_usage(sources.home()).free
    if free < size:
        raise N0irError(f"{sources.human(size)} of free space needed in {sources.home()}, {sources.human(free)} left")


def build_tools(opt: Options) -> None:
    """`n0ir tools`: only build the device's programs, without Apple's firmware."""
    check_computer()
    memory = sources.Memory(path("prepared.json"))
    sources.vendored(yes=opt.yes)
    found = sources.collect(memory, list(opt.folders), (sources.FFMPEG,), yes=opt.yes)
    devicetools.build(path(HELPERS), found[sources.FFMPEG.name], memory, model=DEVICE.product_type,
                      programs=path(PROGRAMS), yes=opt.yes)
    console.ok(f"the device's programs are in {path(HELPERS)} and {path(PROGRAMS)}")


def prepare(opt: Options, *, system: bool = True) -> dict[str, str]:
    """Build what is missing or out of date. Nothing here touches the device.

    Returns where the inputs are, by name. `system` False: only the installer, not iOS 6's files.
    """
    # Until the first install, the installer's kernel must not be able to write.
    writing = (DEVICE.reached("install") or opt.untested) and not opt.full_kernel
    check_computer()
    os.makedirs(sources.home(), exist_ok=True)
    memory = sources.Memory(path("prepared.json"))
    sources.vendored(yes=opt.yes)
    wanted = (DEVICE.ios10, *((sources.IOS6,) if system else ()), DEVICE.ticket, sources.FFMPEG)
    found = sources.collect(memory, list(opt.folders), wanted, yes=opt.yes)

    def key(name: str) -> str:
        return name if name == "tools" else f"{DEVICE.product_type} {name}"

    def todo(name: str, output: str, *inputs: object) -> str | None:
        """The new fingerprint when `output` has to be made, else None."""
        now = fingerprint(name, *inputs)
        return None if os.path.exists(path(output)) and memory.get(key(name)) == now else now

    console.step("Building the device's files (only what changed)")
    ours = [os.path.join(sources.VENDOR, m) for m in sources.MODULES if "/" not in m and m != "x264"]
    pages = [f"{d.product_type} {d.page_size:#x}" for d in ALL]         # one tweak converter for each
    if new := todo("tools", toolchain.BUILT, *tool("scripts/build_host.sh", "device/tweaks/n0ir_tweakfix.c"), *pages, *ours):
        script("gaster, img4 and iBoot64Patcher", *tool("scripts/build_host.sh"), path(toolchain.BUILT))
        memory.set("tools", new)
    devicetools.build(path(HELPERS), found[sources.FFMPEG.name], memory, model=DEVICE.product_type,
                      programs=path(PROGRAMS), yes=opt.yes)

    chain = [os.path.join(_ROOT, "n0ir", n) for n in ("images.py", "bootlogo.py", "devices", "kernel")] + [memory.get("tools")]
    fw = firmware.Firmware(found[DEVICE.ios10.name])
    if system:
        _prepare_system(opt, found, memory, key, todo, chain, fw)
    name, stage = (FULL_KERNEL, 3) if opt.full_kernel else (INSTALLER, 2)
    if new := todo(name, name, *chain, path(f"{HELPERS}/{devicetools.INSTALLER}"), os.path.join(_ROOT, "n0ir", "hfs.py"),
                      opt.verbose, writing):
        console.info("· boot images for the installer")
        prep = images.Preparer(fw, DEVICE, workdir=path(name))
        prep.build(found[DEVICE.ticket.name], max_stage=stage,
                   boot_args=images.installer_boot_args(verbose=opt.verbose, writing=writing, extra=DEVICE.extra_args))
        _ramdisk(prep)
        memory.set(key(name), new)
    if opt.jailbreak:
        jb.fetch(path(DEBS))
    console.ok(f"Everything is ready in {sources.home()}")
    return found


def _prepare_system(opt: Options, found: dict[str, str], memory: sources.Memory, key, todo, chain: list, fw: firmware.Firmware) -> None:
    """iOS 6's changed files, and the images that start it."""
    ipsw10, ipsw6 = found[DEVICE.ios10.name], found[sources.IOS6.name]
    draws = any(isinstance(p, Gpu) for p in DEVICE.parts)
    gpu = draws and todo("gpu", GPU, *tool("python/gpu", "device/gpu"), os.path.join(_ROOT, "n0ir", "sign.py"),
               *(path(f"{PROGRAMS}/{n}") for n in ("n0ir_chroot", "OpenGLES", "libn0irGPUCompat.dylib", "agx_compilerd")))
    package = [os.path.join(_ROOT, "n0ir", n) for n in ("ios6.py", "parts", "devices", "data")]
    ssh = (jb.ssh_root(path(DEBS), path("ssh_root")), path(KEYS)) if opt.ssh else None
    with_ssh = [os.path.join(ssh[0], f) for f in ios6.SSH_FILES] + [ssh[1]] if ssh else []
    tree = todo("tree", TREE, *package, path(HELPERS), path(PROGRAMS), gpu or memory.get(key("gpu")), opt.keychain, *with_ssh)
    if gpu or tree:
        if not os.path.exists(path("ios6_root.dmg")):
            _need_space(2100 << 20)
        image6 = sources.ios6_image(ipsw6)
        _need_space(((3400 if gpu else 2600) + (3000 if sources.portable() else 0)) << 20)
        with contextlib.ExitStack() as stack:
            root10 = stack.enter_context(sources.mounted(stack.enter_context(sources.ios10_image(ipsw10, DEVICE.ios10_root)),
                                                         only=DEVICE.from_ios10))
            if gpu:
                shutil.rmtree(path(GPU + ".new"), ignore_errors=True)
                script("GPU drawing", sys.executable, *tool("python/gpu/build_overlay.py"), root10, path(PROGRAMS),
                       path(GPU + ".new"))
                _replace(path(GPU + ".new"), path(GPU))
                memory.set(key("gpu"), gpu)
            root6 = stack.enter_context(sources.mounted(image6))
            shutil.rmtree(path(TREE + ".new"), ignore_errors=True)
            ios6.build_tree(DEVICE, root6, path(TREE + ".new"), helpers=path(HELPERS), programs=path(PROGRAMS), ios10=root10,
                            gpu=path(GPU) if draws else None, keychain=opt.keychain, ssh=ssh)
            _replace(path(TREE + ".new"), path(TREE))
            memory.set(key("tree"), fingerprint("tree", *package, path(HELPERS), path(PROGRAMS), memory.get(key("gpu")), opt.keychain, *with_ssh))

    if new := todo("boot", BOOT, *chain, opt.verbose):
        console.info("· boot images for iOS 6")
        images.Preparer(fw, DEVICE, workdir=path(BOOT)).build(
            found[DEVICE.ticket.name], boot_args=images.ios6_boot_args(verbose=opt.verbose, extra=DEVICE.extra_args), max_stage=3)
        with sources.mounted(sources.ios6_image(ipsw6)) as root6:
            bootlogo.build(root6, path(BOOT))
        memory.set(key("boot"), new)


def _ramdisk(prep: images.Preparer) -> None:
    """Apple's restore ramdisk with our installer in place of its restore program."""
    dmg = prep.payload(firmware.RESTORE_RAMDISK, "ramdisk.dmg")
    with open(path(f"{HELPERS}/{devicetools.INSTALLER}"), "rb") as f:
        hfs.replace(dmg, "usr/local/bin/restored_external", f.read())
    prep._stitch(dmg, "ramdisk.img4", "rdsk")


def ready(name: str = BOOT) -> bool:
    return os.path.isfile(path(f"{name}/kernelcache.img4"))


# ---------------------------------------------------------------- on the device
def boot_ios6(*, tweaks: bool = True) -> None:
    """`tweaks` False: this start only, nothing installed through Cydia is loaded into iOS 6 or its apps."""
    DEVICE.need("ram")          # writes nothing by itself, and a first install has to be started
    if not ready():
        raise N0irError("nothing to boot yet; run `n0ir install`, or `n0ir prepare` if the device already has iOS 6")
    chain = boot.BootImages.from_dir(path(BOOT))
    if not tweaks:
        chain.ibec = images.ibec_without_tweaks(path(BOOT))
        console.info("Tweaks stay off until the next `n0ir boot`. Remove the one that causes trouble in Cydia.")
    boot.boot_images(chain, DEVICE)


def start_installer(*, trial: bool = False, name: str = INSTALLER, fresh: bool = False) -> tuple[agent.Installer, agent.Hello]:
    """`trial`: reads only, so it may also be the first thing ever started on a new device.

    `fresh`: do not go on with one that is already running. It cannot say which kernel and boot-args it has.
    """
    DEVICE.need("study" if trial else "ram")
    try:
        link, hello = agent.find(1)         # still running from `n0ir install --test`
        if fresh:
            link.close()
            raise N0irError("an installer is already running, maybe from another test. Enter DFU mode and try again")
    except DeviceError:
        boot.boot_images(boot.BootImages.from_dir(path(name)), DEVICE)
        console.info("Waiting for the installer to start on the device")
        link, hello = agent.find()
    if (hello.model, hello.board.upper()) != (DEVICE.product_type, DEVICE.board.upper()):
        link.close()
        raise N0irError(f"this is a {hello.model} ({hello.board}), not {DEVICE.product_type}; nothing was changed")
    console.ok(f"Connected (screen: {hello.display})")
    return link, hello


def read_table(link: agent.Installer) -> tuple[gpt.Disk, list[gpt.Partition] | None]:
    disk = link.disk()
    table = link.read("disk0", disk.block, (1 + disk.table) * disk.block)
    try:
        return disk, gpt.parse(disk, table)
    except N0irError:
        return disk, None


def show_storage(disk: gpt.Disk, parts: list[gpt.Partition] | None) -> None:
    console.field("storage", sources.human(disk.block * disk.count))
    if parts is None:
        console.field("partitions", "none readable")
    for i, p in enumerate(parts or [], 1):
        console.field(f"disk0s{i}", f"{sources.human(p.blocks * disk.block)}  {gpt.KINDS.get(p.kind, p.kind)}  {p.name}")


def visible(link: agent.Installer, disk: gpt.Disk) -> bool:
    """True when the kernel shows exactly the two new partitions."""
    for i, p in enumerate(gpt.layout(disk), 1):
        try:
            if link.disk(f"disk0s{i}") != gpt.Disk(disk.block, p.blocks):
                return False
        except DeviceError:
            raise
        except N0irError:
            return False
    return True


def write_table(link: agent.Installer, disk: gpt.Disk) -> None:
    link.screen(-1, "Preparing storage", "Partitioning")
    mbr, primary, backup = gpt.build(disk, gpt.layout(disk))
    if link.read("disk0", 0, disk.block)[510:512] != b"\x55\xaa":
        link.write("disk0", 0, mbr)
    for at, data in ((disk.backup, backup), (1, primary)):
        link.write("disk0", at * disk.block, data)
        if link.read("disk0", at * disk.block, len(data)) != data:
            raise N0irError("the device did not keep the new partition table")
    link.ask("sync")
    console.ok("Partition table written")


def partition(link: agent.Installer, *, wait: float = 10) -> bool:
    """Write the iOS 6 partition table. False: it is written, but only the next start will show it."""
    disk, parts = read_table(link)
    if parts is None or not gpt.is_ios6(disk, parts):
        write_table(link, disk)
    elif parts != gpt.layout(disk):                 # only the names differ, given by another tool
        try:
            write_table(link, disk)
        except DeviceError:
            raise
        except N0irError as e:
            _, parts = read_table(link)
            if parts is None or not gpt.is_ios6(disk, parts):
                raise
            console.warn(f"the partitions keep their old names: {e}")
    if visible(link, disk):
        return True
    with contextlib.suppress(N0irError):
        link.ask("probe")
    end = time.time() + wait
    while time.time() < end:
        if visible(link, disk):
            return True
        time.sleep(1)
    return False


VOLUMES = (("disk0s2", "/mnt1", ("-s", "-v", "n0ir_Root"), "Copying iOS 6"),
           ("disk0s1", "/mnt2", ("-s", "-J", "-v", "Data"), "Copying your data folders"))


def fill(link: agent.Installer, system: list[flash.Item], data: list[flash.Item]) -> None:
    """Format both partitions, unpack into them and check them."""
    disk = link.disk()
    if flash.content(system) + SPARE > gpt.layout(disk)[1].blocks * disk.block:
        raise N0irError("iOS 6 does not fit its partition; nothing was formatted")
    link.screen(-1, "Preparing storage", "Formatting")
    for dev, folder, flags, _ in VOLUMES:
        with contextlib.suppress(N0irError):
            link.ask("umount", folder)
        for i in range(8):                          # leave nothing an old file system could be found by
            link.write(dev, i * agent.CHUNK, bytes(agent.CHUNK))
        link.run("/sbin/newfs_hfs", *flags, f"/dev/r{dev}")
    console.ok("Formatted")
    for (dev, folder, _, title), what in zip(VOLUMES, (system, data)):
        link.ask("mount", dev, folder)
        total = flash.size(what)
        link.screen(0, "Installing iOS 6", title)
        with console.progress_bar(title, total) as counter:
            link.untar(folder, total, lambda out: flash.write(what, counter(out)))
        console.ok(f"{title}: {len(what)} files and folders")
    link.screen(-1, "Installing iOS 6", "Checking")
    link.ask("sync")
    for dev, folder, _, _ in VOLUMES:
        link.ask("umount", folder)
        link.run("/sbin/fsck_hfs", "-fy", f"/dev/r{dev}")
    link.ask("sync")
    console.ok("Both volumes check out")


def page(device: Profile) -> str:
    """The one place that says what works on a device."""
    return f"docs/devices/{device.product_type}.md"


def confirm(erase: bool) -> None:
    console.info("")
    console.warn(f"{console.BOLD}This erases the {DEVICE.product_type}: every photo, app, account and setting on it.{console.RESET}")
    console.info("Going back to iOS 12 later is possible: enter DFU and restore with Finder on a Mac or iTunes on Windows.")
    console.info("That restore asks for the Apple ID if Find My is on: turn it off first.")
    if untested := not DEVICE.reached("install"):
        console.warn(f"iOS 6 on the {DEVICE.product_type} is experimental and may not start.")
    console.info(f"What works on it, and what does not: {page(DEVICE)}")
    if erase and not untested:
        return
    if not sys.stdin.isatty():
        raise N0irError("not erasing without being asked" + ("" if untested else ": add --erase"))
    if input(f"  {console.YELLOW}?{console.RESET} Type erase to go on: ").strip().lower() != "erase":
        raise N0irError("stopped; the device was not changed")


def install(opt: Options, *, erase: bool = False) -> None:
    DEVICE.need("ram" if opt.untested else "install")
    only(DEVICE)                # before the long downloads, and long before anything is erased
    image = sources.ios6_image(prepare(opt)[sources.IOS6.name])
    extra = jailbreak_files(image) if opt.jailbreak else None
    confirm(erase)
    link, _ = start_installer(fresh=not DEVICE.reached("install"))
    try:
        disk, parts = read_table(link)
        show_storage(disk, parts)
        if not partition(link):
            link.screen(-1, "One more DFU", "Follow your computer", "Hold Home and Power")
            console.warn("The new partitions only show after another start. Nothing went wrong.")
            link.close()
            dfu.guide(model=DEVICE)
            link, _ = start_installer()
            if not partition(link):
                raise N0irError("the device does not show its new partitions; run `n0ir install` again")
        with sources.mounted(image) as stock, tempfile.TemporaryDirectory() as tmp:
            system, data = flash.items(stock, path(TREE), DEVICE.without)
            if extra:
                more = jb.offline(extra, system, data, tmp, lambda rel: _stock_file(stock, rel))
                system, data = (_over(a, b) for a, b in zip((system, data), more))
            fill(link, system, data)
        link.screen(100, "iOS 6 is installed", "Now enter DFU to start it", "Hold Home and Power")
    except (N0irError, OSError) as exc:
        with contextlib.suppress(N0irError, OSError):
            link.screen(-2, "Install failed", "Your computer has the details", "Run n0ir install again")
        if isinstance(exc, N0irError):
            raise
        raise N0irError(f"the install stopped: {exc}") from exc
    finally:
        link.close()
    console.step("iOS 6 is installed")
    console.info("Enter DFU once more to start it. From now on, starting the device is always: DFU, then `n0ir boot`.")
    console.info("The first start opens iOS 6's Setup. Choose to set the device up as new there, not to restore a backup.")
    dfu.guide(model=DEVICE)
    boot_ios6()


def _stock_file(root: str, rel: str) -> bytes | None:
    with contextlib.suppress(FileNotFoundError), open(os.path.join(root, rel), "rb") as f:
        return f.read()
    return None


def _over(what: list[flash.Item], more: list[flash.Item]) -> list[flash.Item]:
    """`more` in place of, and after, `what`."""
    names = {i.name for i in more}
    return [i for i in what if i.name not in names] + more


def converter() -> str:
    """The tweak converter for this computer; it depends on the page size, so every model has its own."""
    return path(f"{toolchain.BUILT}/tweakfix_{DEVICE.product_type}")


def jailbreak_files(image: str) -> jb.Tree:
    """Cydia and what comes with it, for the prepared iOS 6."""
    console.step("Preparing the jailbreak")
    debs = jb.fetch(path(DEBS))
    ours = [*ios6.Live(DEVICE, path(TREE), "").tree_files(), ios6.CACHE]
    with sources.mounted(image) as stock:
        return jb.build(debs, stock, path(HELPERS), path(PROGRAMS), converter(), ours)


def jailbreak(live: ios6.Live | None, *, add: bool = True) -> None:
    """Add Cydia to an installed iOS 6 and erase nothing, or take it out again with everything installed through it.

    `live`: iOS 6 running, over SSH. Without it the installer adds it, from DFU.
    """
    if not add:
        if live is None:
            raise N0irError("removing the jailbreak needs iOS 6 running, with SSH on it (docs/install.md); "
                            "without SSH, `n0ir install --no-jailbreak` starts fresh and erases the device")
        console.step("Removing the jailbreak")
        jb.remove(live)
        console.ok("Cydia, its packages and the added certificates are gone")
        return
    if live is None and not DEVICE.reached("install"):          # prepare() keeps its installer from writing
        raise N0irError(f"{DEVICE.product_type} is at \"{DEVICE.status}\", so the jailbreak can only be added over SSH, with iOS 6 "
                        "running, or together with iOS 6: `n0ir install --untested --jailbreak`, which erases the device")
    image = path("ios6_root.dmg")
    if not (ready(INSTALLER) and os.path.isfile(image) and os.path.isfile(converter())):
        raise N0irError("the files are not built yet; run `n0ir prepare` first")
    tree = jailbreak_files(image)
    if live:
        jb.install(live, tree)
        console.ok("Cydia is on the home screen; the device's screen restarts once now")
        return
    link, _ = start_installer()
    try:
        disk, parts = read_table(link)
        if parts is None or not gpt.is_ios6(disk, parts):
            raise N0irError("there is no iOS 6 on this device; nothing was changed")
        link.screen(-1, "Adding the jailbreak", "Nothing is erased")
        with _volumes(link):
            build = link.cat("/mnt1/System/Library/CoreServices/SystemVersion.plist") or b""
            if b"10B350" not in build:
                raise N0irError("this device does not have n0ir's iOS 6; nothing was changed")
            if link.cat("/mnt2" + jb.STATE[len("/" + flash.VAR):] + "/new") is not None:
                raise N0irError("the jailbreak is installed already")
            with sources.mounted(image) as stock, tempfile.TemporaryDirectory() as tmp:
                more = jb.offline(tree, *flash.items(stock, path(TREE), DEVICE.without), tmp,
                                  lambda rel: link.cat("/mnt2" + rel[len(flash.VAR):]))
                for (_, folder, _, _), what in zip(VOLUMES, more):
                    link.untar(folder, flash.size(what), lambda out: flash.write(what, out))
            link.ask("sync")
        link.screen(100, "Jailbreak added", "Now enter DFU to start iOS 6", "Hold Home and Power")
    except N0irError as exc:
        with contextlib.suppress(N0irError, OSError):
            link.screen(-2, "Not added", "Your computer has the details", "Hold Home and Power")
        raise exc
    finally:
        link.close()
    console.ok("Cydia is on the device. Enter DFU once more to start iOS 6.")
    dfu.guide(model=DEVICE)
    boot_ios6()


@contextlib.contextmanager
def _volumes(link: agent.Installer):
    """Both partitions, checked and mounted."""
    mounted = []
    try:
        for dev, folder, _, _ in VOLUMES:
            link.run("/sbin/fsck_hfs", "-fy", f"/dev/r{dev}")       # the device was probably not shut down
            link.ask("mount", dev, folder)
            mounted.append(folder)
        yield
    finally:
        for folder in mounted:
            with contextlib.suppress(OSError):
                link.ask("umount", folder)


def clear_passcode() -> None:
    """Remove a forgotten iOS 6 passcode from DFU; everything else stays."""
    if not ready(INSTALLER):
        raise N0irError("the installer is not built yet; run `n0ir prepare` first")
    link, _ = start_installer()
    dev, folder, _, _ = VOLUMES[1]
    try:
        link.screen(-1, "Clearing the passcode", "Nothing is erased")
        link.run("/sbin/fsck_hfs", "-fy", f"/dev/r{dev}")       # the device was probably not shut down
        link.ask("mount", dev, folder)
        empty = tarfile.TarInfo("./" + ios6.PASSCODE_FILE)
        empty.mode = 0o600
        try:
            link.untar(folder, len(empty.tobuf()), lambda out: _tar(out, empty))
            link.ask("sync")
        finally:
            link.ask("umount", folder)
        link.screen(100, "Passcode cleared", "Now enter DFU to start iOS 6", "Hold Home and Power")
    finally:
        link.close()
    console.ok("The passcode is gone. Enter DFU and run `n0ir boot`.")


def _tar(out, *what: tarfile.TarInfo) -> None:
    with tarfile.open(fileobj=out, mode="w|", format=tarfile.GNU_FORMAT) as tar:
        for ti in what:
            tar.addfile(ti)


def try_installer(opt: Options) -> None:
    """Boot the installer, show its screens and read the storage. Writes nothing on the device.

    With `full_kernel` it runs on the kernel iOS 6 gets, with every patch, to see that one start before anything is erased.
    """
    if opt.full_kernel:
        DEVICE.need("ram")
        if DEVICE.reached("install"):
            raise N0irError(f"{DEVICE.product_type} already starts iOS 6 with this kernel; there is nothing to test")
    if not DEVICE.reached("install"):   # quick when nothing changed; not the one of `--untested`, which can write
        prepare(opt, system=False)
    elif not ready(INSTALLER):
        prepare(opt)
    if not DEVICE.reached("ram"):
        console.warn(f"Nobody has started this on {DEVICE.product_type} yet.")
        console.info("It runs from memory and n0ir writes nothing on the device. Afterwards, hold Home and Power until")
        console.info("the logo shows: the device should start its own iOS again.")
        if not console.ask("Try it?", default=False):
            raise N0irError("stopped; nothing was started")
    try:
        link, hello = start_installer(trial=True, name=FULL_KERNEL if opt.full_kernel else INSTALLER,
                                      fresh=opt.full_kernel)
    except DeviceError:
        if opt.full_kernel:
            console.info("Nothing was written. Hold Home and Power until the logo shows; the device starts its own iOS again.")
            console.info("Add --verbose to see on its screen how far the kernel gets.")
        raise
    try:
        console.field("colours", f"#{hello.body} body, #{hello.glass} front")
        show_storage(*read_table(link))
        for pc in range(0, 101, 4):
            link.screen(pc, "Testing the screen", "Nothing is erased")
            time.sleep(0.15)
        link.screen(100, "Test finished", "Nothing was changed", "Hold Home and Power to leave")
        console.ok("The installer works. Nothing on the device was changed.")
        if opt.full_kernel:
            console.ok("The kernel starts with every patch iOS 6 needs. This does not show yet that iOS 6 itself runs on it.")
        if DEVICE.reached("install"):
            console.info("Go on with `n0ir install`, or enter DFU and run `n0ir boot`.")
        console.field("screen", link.hello().display)
    finally:
        link.close()
