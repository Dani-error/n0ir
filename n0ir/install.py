# n0ir - iOS 6 on the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""`n0ir install`: from an iPod on Apple's latest iOS to iOS 6.

prepare()  on the computer only: collect the inputs, build every file once, keep them in work/.
install()  boot the installer (a ramdisk that runs tools/installer/installer.c) and drive it:
           partition, format, copy both volumes, check. Everything it decides is decided here.
"""
from __future__ import annotations

import contextlib
import hashlib
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from dataclasses import dataclass

from . import agent, boot, bootlogo, console, dfu, firmware, flash, gpt, images, ios6, sources, toolchain
from . import jailbreak as jb
from .errors import DeviceError, N0irError
from .targets import IPOD_TOUCH_6

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_TOOLS = os.path.join(_ROOT, "tools")
SPARE = 512 << 20           # free space iOS 6 keeps on its system partition


@dataclass
class Options:
    keychain: bool = False
    jailbreak: bool = False         # with Cydia
    ssh: bool = False
    verbose: bool = False
    folders: tuple[str, ...] = ()   # where to look for the IPSWs
    yes: bool = False               # download without asking


def path(name: str) -> str:
    return os.path.join(sources.home(), name)


BOOT, INSTALLER, TREE = "boot", "installer", "ios6_adapted"
HELPERS, GPU, KEYS, DEBS = "ios6_helpers", "ios6_gpu", "ssh", "jailbreak/debs"


# ---------------------------------------------------------------- on the computer
def check_computer() -> None:
    if platform.system() != "Darwin":
        raise N0irError("preparing iOS 6 needs macOS with Xcode (to mount Apple's images and build for the iPod)")
    toolchain.find("irecovery")
    try:
        import lzss  # noqa: F401
        import pyimg4  # noqa: F401
        from Crypto.Cipher import AES  # noqa: F401
    except ImportError as exc:
        raise N0irError(f"a Python package is missing ({exc.name}); run: pip install -e .") from exc
    if subprocess.run(["xcrun", "--sdk", "iphoneos", "--show-sdk-path"], capture_output=True).returncode:
        raise N0irError("Xcode with the iOS SDK is needed to build the iPod's helper programs")


def fingerprint(*parts: object) -> str:
    """A hash over texts and files (folders: every file in them), wherever they are."""
    h = hashlib.sha256()
    for part in parts:
        names = [str(part)]
        if os.path.isdir(names[0]):
            names = sorted(os.path.join(b, n) for b, d, f in os.walk(names[0]) for n in f
                           if "__pycache__" not in b and not n.startswith("."))
        for name in names:
            known = os.path.exists(str(part))
            h.update((os.path.relpath(name, os.path.dirname(str(part))) if known else name).encode() + b"\0")
            if os.path.isfile(name):
                with open(name, "rb") as f:
                    h.update(hashlib.sha256(f.read()).digest())
    return h.hexdigest()


def _script(what: str, *argv: str) -> None:
    console.info(f"· {what}")
    r = subprocess.run(argv, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if r.returncode:
        tail = (r.stderr + r.stdout).strip().splitlines()[-8:]
        raise N0irError(f"{what} failed:\n    " + "\n    ".join(tail))


def _tool(*names: str) -> list[str]:
    return [os.path.join(_TOOLS, n) for n in names]


def _replace(new: str, old: str) -> None:
    if os.path.exists(old):
        shutil.rmtree(old)
    os.rename(new, old)


def _need_space(size: int) -> None:
    free = shutil.disk_usage(sources.home()).free
    if free < size:
        raise N0irError(f"{sources.human(size)} of free space needed in {sources.home()}, {sources.human(free)} left")


def prepare(opt: Options) -> dict[str, str]:
    """Build what is missing or out of date. Nothing here touches the iPod.

    Returns where the inputs are, by name.
    """
    check_computer()
    os.makedirs(sources.home(), exist_ok=True)
    memory = sources.Memory(path("prepared.json"))
    sources.vendored(yes=opt.yes)
    found = sources.collect(memory, list(opt.folders), yes=opt.yes)
    ipsw10, ipsw6 = found[sources.IOS10.name], found[sources.IOS6.name]
    ticket, ffmpeg = found[sources.TICKET.name], found[sources.FFMPEG.name]
    x264 = os.path.join(sources.VENDOR, "x264")

    def todo(name: str, output: str, *inputs: object) -> str | None:
        """The new fingerprint when `output` has to be made, else None."""
        now = fingerprint(name, *inputs)
        return None if os.path.exists(path(output)) and memory.get(name) == now else now

    console.step("Building the iPod's files (only what changed)")
    ours = [os.path.join(sources.VENDOR, m) for m in sources.MODULES if "/" not in m and m != "x264"]
    if new := todo("tools", toolchain.BUILT, *_tool("host"), *ours):
        _script("gaster, img4 and iBoot64Patcher", *_tool("host/build.sh"), path(toolchain.BUILT))
        memory.set("tools", new)
    if new := todo("helpers", HELPERS, *_tool("build.sh", "common", "system", "tweaks", "debug", "gpu/n0ir_chroot.c",
                                              "gpu/n0ir_gltest.c", "media/n0ir_h6isp.c")):
        _script("helper programs", *_tool("build.sh"), path(HELPERS))
        memory.set("helpers", new)
    for name, plugin, script, tars in (("encoder", "H264H2.videoencoder", "media/build_encoder.sh", [x264]),
                                       ("decoder", "H264H2.videodecoder", "media/build_decoder.sh", [ffmpeg, x264])):
        if new := todo(name, f"{HELPERS}/{plugin}", *_tool(script, f"media/n0ir_h264{name[:3]}.c", f"media/{name}.tbd", "common/cc.sh"),
                       x264, sources.FFMPEG.sha256):
            _script(f"video {name} (takes a minute or two)", *_tool(script), *tars, path(HELPERS))
            memory.set(name, new)

    gpu = todo("gpu", GPU, *_tool("gpu"), path(f"{HELPERS}/n0ir_chroot"))
    package = [os.path.join(_ROOT, "n0ir", n) for n in ("ios6.py", "data")]
    ssh = (jb.ssh_root(path(DEBS), path("ssh_root")), path(KEYS)) if opt.ssh else None
    with_ssh = [os.path.join(ssh[0], f) for f in ios6.SSH_FILES] + [ssh[1]] if ssh else []
    tree = todo("tree", TREE, *package, path(HELPERS), gpu or memory.get("gpu"), opt.keychain, *with_ssh)
    if gpu or tree:
        if not os.path.exists(path("ios6_root.dmg")):
            _need_space(2100 << 20)
        image6 = sources.ios6_image(ipsw6)
        _need_space((3400 if gpu else 2600) << 20)
        with contextlib.ExitStack() as stack:
            root10 = stack.enter_context(sources.mounted(stack.enter_context(sources.ios10_image(ipsw10))))
            if gpu:
                shutil.rmtree(path(GPU + ".new"), ignore_errors=True)
                _script("GPU drawing", sys.executable, *_tool("gpu/build_overlay.py"), root10, path(HELPERS),
                        path(GPU + ".new"))
                _replace(path(GPU + ".new"), path(GPU))
                memory.set("gpu", gpu)
            root6 = stack.enter_context(sources.mounted(image6))
            shutil.rmtree(path(TREE + ".new"), ignore_errors=True)
            ios6.build_tree(root6, path(TREE + ".new"), helpers=path(HELPERS), ios10=root10, gpu=path(GPU),
                            keychain=opt.keychain, ssh=ssh)
            _replace(path(TREE + ".new"), path(TREE))
            memory.set("tree", fingerprint("tree", *package, path(HELPERS), memory.get("gpu"), opt.keychain, *with_ssh))

    chain = [os.path.join(_ROOT, "n0ir", n) for n in ("images.py", "bootlogo.py", "keys.py", "kernel")] + [memory.get("tools")]
    fw = firmware.Firmware(ipsw10)
    if new := todo("boot", BOOT, *chain, opt.verbose):
        console.info("· boot images for iOS 6")
        images.Preparer(fw, IPOD_TOUCH_6, workdir=path(BOOT)).build(
            ticket, boot_args=images.ios6_boot_args(verbose=opt.verbose), max_stage=3)
        with sources.mounted(sources.ios6_image(ipsw6)) as root6:
            bootlogo.build(root6, path(BOOT))
        memory.set("boot", new)
    if new := todo("installer", INSTALLER, *chain, *_tool("installer"), opt.verbose):
        console.info("· boot images for the installer")
        prep = images.Preparer(fw, IPOD_TOUCH_6, workdir=path(INSTALLER))
        prep.build(ticket, boot_args=images.installer_boot_args(verbose=opt.verbose), max_stage=2)
        _ramdisk(prep)
        memory.set("installer", new)
    if opt.jailbreak:
        jb.fetch(path(DEBS))
    console.ok(f"Everything is ready in {sources.home()}")
    return found


def _ramdisk(prep: images.Preparer) -> None:
    """Apple's restore ramdisk with our installer in place of its restore program."""
    program, dmg = prep._path("n0ir_installer"), prep.payload(firmware.RESTORE_RAMDISK, "ramdisk.dmg")
    _script("the installer", *_tool("installer/build.sh"), program)
    with sources.mounted(dmg, write=True) as root:
        # The image is full and the stock program is stored compressed: writing over it would expand it
        # first and fail. Without it there is room.
        target = os.path.join(root, "usr/local/bin/restored_external")
        os.remove(target)
        shutil.copyfile(program, target)
        os.chmod(target, 0o755)
    prep._stitch(dmg, "ramdisk.img4", "rdsk")


def ready(name: str = BOOT) -> bool:
    return os.path.isfile(path(f"{name}/kernelcache.img4"))


# ---------------------------------------------------------------- on the iPod
def boot_ios6(*, tweaks: bool = True) -> None:
    """`tweaks` False: this start only, nothing installed through Cydia is loaded into iOS 6 or its apps."""
    if not ready():
        raise N0irError("nothing to boot yet; run `n0ir install` first")
    chain = boot.BootImages.from_dir(path(BOOT))
    if not tweaks:
        chain.ibec = images.ibec_without_tweaks(path(BOOT))
        console.info("Tweaks stay off until the next `n0ir boot`. Remove the one that causes trouble in Cydia.")
    boot.boot_images(chain)


def start_installer() -> tuple[agent.Installer, agent.Hello]:
    try:
        link, hello = agent.find(1)         # still running from `n0ir install --test`
    except DeviceError:
        boot.boot_images(boot.BootImages.from_dir(path(INSTALLER)))
        console.info("Waiting for the installer to start on the iPod")
        link, hello = agent.find()
    if (hello.model, hello.board.upper()) != (IPOD_TOUCH_6.product_type, "N102AP"):
        link.close()
        raise N0irError(f"this is a {hello.model} ({hello.board}), not an iPod touch 6G; nothing was changed")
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
            raise N0irError("the iPod did not keep the new partition table")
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


def confirm(erase: bool) -> None:
    console.info("")
    console.warn(f"{console.BOLD}This erases the iPod: every photo, app, account and setting on it.{console.RESET}")
    console.info("Going back to iOS 12 later is possible: enter DFU and restore with Finder or iTunes.")
    console.info("iOS 6 needs this computer to start: every time the iPod was off, enter DFU and run `n0ir boot`.")
    if erase:
        return
    if not sys.stdin.isatty():
        raise N0irError("not erasing without being asked: add --erase")
    if input(f"  {console.YELLOW}?{console.RESET} Type erase to go on: ").strip().lower() != "erase":
        raise N0irError("stopped; the iPod was not changed")


def install(opt: Options, *, erase: bool = False) -> None:
    image = sources.ios6_image(prepare(opt)[sources.IOS6.name])
    extra = jailbreak_files(image) if opt.jailbreak else None
    confirm(erase)
    link, _ = start_installer()
    try:
        disk, parts = read_table(link)
        show_storage(disk, parts)
        if not partition(link):
            link.screen(-1, "One more DFU", "Follow your computer", "Hold Home and Power")
            console.warn("The new partitions only show after another start. Nothing went wrong.")
            link.close()
            dfu.guide()
            link, _ = start_installer()
            if not partition(link):
                raise N0irError("the iPod does not show its new partitions; run `n0ir install` again")
        with sources.mounted(image) as stock, tempfile.TemporaryDirectory() as tmp:
            system, data = flash.items(stock, path(TREE))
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
    console.info("Enter DFU once more to start it. From now on, starting the iPod is always: DFU, then `n0ir boot`.")
    console.info("The first start opens iOS 6's Setup. Choose to set the iPod up as new there, not to restore a backup.")
    dfu.guide()
    boot_ios6()


def _stock_file(root: str, rel: str) -> bytes | None:
    with contextlib.suppress(FileNotFoundError), open(os.path.join(root, rel), "rb") as f:
        return f.read()
    return None


def _over(what: list[flash.Item], more: list[flash.Item]) -> list[flash.Item]:
    """`more` in place of, and after, `what`."""
    names = {i.name for i in more}
    return [i for i in what if i.name not in names] + more


def jailbreak_files(image: str) -> jb.Tree:
    """Cydia and what comes with it, for the prepared iOS 6."""
    console.step("Preparing the jailbreak")
    debs = jb.fetch(path(DEBS))
    ours = [*ios6.Live(path(TREE), "").tree_files(), ios6.CACHE]
    with sources.mounted(image) as stock:
        return jb.build(debs, stock, path(HELPERS), path(f"{HELPERS}/tweakfix_host"), ours)


def jailbreak(live: ios6.Live | None, *, add: bool = True) -> None:
    """Add Cydia to an installed iOS 6 and erase nothing, or take it out again with everything installed through it.

    `live`: iOS 6 running, over SSH. Without it the installer adds it, from DFU.
    """
    if not add:
        if live is None:
            raise N0irError("removing the jailbreak needs iOS 6 running, with SSH on it (docs/install.md); "
                            "without SSH, `n0ir install --no-jailbreak` starts fresh and erases the iPod")
        console.step("Removing the jailbreak")
        jb.remove(live)
        console.ok("Cydia, its packages and the added certificates are gone")
        return
    image = path("ios6_root.dmg")
    if not (ready(INSTALLER) and os.path.isfile(image)):
        raise N0irError("the files are not built yet; run `n0ir prepare` first")
    tree = jailbreak_files(image)
    if live:
        jb.install(live, tree)
        console.ok("Cydia is on the home screen; the iPod's screen restarts once now")
        return
    link, _ = start_installer()
    try:
        disk, parts = read_table(link)
        if parts is None or not gpt.is_ios6(disk, parts):
            raise N0irError("there is no iOS 6 on this iPod; nothing was changed")
        link.screen(-1, "Adding the jailbreak", "Nothing is erased")
        with _volumes(link):
            build = link.cat("/mnt1/System/Library/CoreServices/SystemVersion.plist") or b""
            if b"10B350" not in build:
                raise N0irError("this iPod does not have n0ir's iOS 6; nothing was changed")
            if link.cat("/mnt2" + jb.STATE[len("/" + flash.VAR):] + "/new") is not None:
                raise N0irError("the jailbreak is installed already")
            with sources.mounted(image) as stock, tempfile.TemporaryDirectory() as tmp:
                more = jb.offline(tree, *flash.items(stock, path(TREE)), tmp,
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
    console.ok("Cydia is on the iPod. Enter DFU once more to start iOS 6.")
    dfu.guide()
    boot_ios6()


@contextlib.contextmanager
def _volumes(link: agent.Installer):
    """Both partitions, checked and mounted."""
    mounted = []
    try:
        for dev, folder, _, _ in VOLUMES:
            link.run("/sbin/fsck_hfs", "-fy", f"/dev/r{dev}")       # the iPod was probably not shut down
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
        link.run("/sbin/fsck_hfs", "-fy", f"/dev/r{dev}")       # the iPod was probably not shut down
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
    """Boot the installer, show its screens and read the storage. Writes nothing on the iPod."""
    if not ready(INSTALLER):
        prepare(opt)
    link, hello = start_installer()
    try:
        console.field("colours", f"#{hello.body} body, #{hello.glass} front")
        show_storage(*read_table(link))
        for pc in range(0, 101, 4):
            link.screen(pc, "Testing the screen", "Nothing is erased")
            time.sleep(0.15)
        link.screen(100, "Test finished", "Nothing was changed", "Hold Home and Power to leave")
        console.ok("The installer works. Nothing on the iPod was changed.")
        console.info("Go on with `n0ir install`, or enter DFU and run `n0ir boot`.")
        console.field("screen", link.hello().display)
    finally:
        link.close()
