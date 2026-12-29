# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The installer's computer side, against a pretend device. No Apple files or device needed."""
import contextlib
import io
import os
import plistlib
import re
import shutil
import socket
import stat
import struct
import subprocess
import sys
import tarfile
import tempfile
import threading
import unittest
from unittest import mock

from n0ir import agent, cli, console, devices, flash, gpt, install, ios6, jailbreak, sources
from n0ir.devices import IPOD7_1
from n0ir.errors import N0irError

DISK = gpt.Disk(4096, 7812500)          # the 32 GB iPod7,1


def setUpModule():
    """A test that gets this far would wait for a real device, or start something on it."""
    real = mock.patch("n0ir.dfu.guide", side_effect=AssertionError("a test asked for a device in DFU mode"))
    found = mock.patch("n0ir.boot.detect", side_effect=AssertionError("a test looked for a device"))
    connected = mock.patch("n0ir.device.detect_all", return_value=[])      # not what is plugged into this computer
    real.start(), found.start(), connected.start()
    unittest.addModuleCleanup(mock.patch.stopall)
    install.use(IPOD7_1)


def quiet(test):
    def run(self):
        with contextlib.redirect_stdout(io.StringIO()):
            test(self)
    return run


class TestGpt(unittest.TestCase):
    def test_layout_and_round_trip(self):
        parts = gpt.layout(DISK)
        self.assertEqual([(p.first, p.last) for p in parts], [(786438, 7812494), (6, 786437)])
        mbr, primary, backup = gpt.build(DISK, parts)
        self.assertEqual((len(mbr), len(primary), len(backup)), (4096, 5 * 4096, 5 * 4096))
        self.assertEqual(gpt.parse(DISK, primary), parts)
        self.assertTrue(gpt.is_ios6(DISK, gpt.parse(DISK, primary)))
        self.assertEqual(DISK.backup, 7812495)
        self.assertEqual(primary[4096:], backup[:4 * 4096])
        own, other = struct.unpack_from("<QQ", backup, 4 * 4096 + 24)
        self.assertEqual((own, other), (7812499, 1))

    def test_stock_layout_is_not_ios6_and_damage_is_noticed(self):
        apfs = [gpt.Partition(gpt.APFS, 6, 7812494, "Container")]
        table = gpt.build(DISK, apfs)[1]
        self.assertEqual(gpt.parse(DISK, table), apfs)
        self.assertFalse(gpt.is_ios6(DISK, apfs))
        for at in (40, 4096 + 40):
            bad = bytearray(table)
            bad[at] ^= 1
            with self.assertRaises(N0irError):
                gpt.parse(DISK, bytes(bad))

    def test_unexpected_storage_is_refused(self):
        for disk in (gpt.Disk(512, 62500000), gpt.Disk(4096, 1000000)):
            with self.assertRaises(N0irError):
                gpt.layout(disk)


class Trees(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        for rel, data, mode in (
                ("stock/Applications/A.app/A", b"app", 0o755), ("stock/usr/lib/x", b"old", 0o644),
                ("stock/private/var/mobile/m", b"m", 0o600), ("stock/private/var/Keychains/k", b"k", 0o600),
                ("stock/dev/null", b"", 0o666), ("stock/.file", b"", 0), ("stock/.fseventsd/z", b"", 0o600),
                ("stock/" + ios6.REMOVED[0], b"no", 0o755),
                ("stock/" + ios6.REMOVED[-1] + "/AirFair", b"no", 0o755),      # a whole folder
                ("new/usr/lib/x", b"patched", 0o755), ("new/usr/libexec/ours", b"p", 0o755),
                ("new/private/var/root/.ssh/authorized_keys", b"key", 0o600)):
            path = os.path.join(self.dir, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(data)
            os.chmod(path, mode)
        os.symlink("private/var", os.path.join(self.dir, "stock/var"))
        os.link(os.path.join(self.dir, "new/usr/libexec/ours"), os.path.join(self.dir, "new/usr/libexec/twin"))
        self.system, self.data = flash.items(os.path.join(self.dir, "stock"), os.path.join(self.dir, "new"))


class TestFlash(Trees):
    def test_what_goes_where(self):
        system = {i.name: i for i in self.system}
        data = {i.name: i for i in self.data}
        self.assertEqual(set(system), {
            ".file", "Applications", "Applications/A.app", "Applications/A.app/A", "dev", "private", "private/var", "usr",
            "usr/lib", "usr/lib/x", "usr/libexec", "usr/libexec/ours", "usr/libexec/twin", "var",
            "System", "System/Library", "System/Library/SyncBundles"})
        self.assertEqual(set(data), {"mobile", "mobile/m", "Keychains", "Keychains/k", "root", "root/.ssh",
                                     "root/.ssh/authorized_keys"})
        self.assertEqual(system["Applications/A.app/A"].owner, (0, 80))
        self.assertEqual(system["usr/lib/x"].owner, (0, 0))
        self.assertEqual(system["usr/lib/x"].mode, 0o644)       # replaced files keep the stock permissions
        self.assertEqual(system["usr/libexec/ours"].mode, 0o755)
        self.assertEqual((data["mobile/m"].owner, data["Keychains/k"].owner), ((501, 501), (64, 0)))

    def test_owners_follow_the_image(self):
        """lsd runs as mobile: with its folder owned by root it could not save the apps' identifiers."""
        for rel, who in (("private/var/db/lsd", (501, 501)), ("private/var/db", (0, 0)), ("private/var/mobile/Library/x", (501, 501)),
                         ("private/var/mobile2", (0, 0)), ("private/var/run", (0, 1)), ("private/var/empty", (0, 3)),
                         ("private/var/wireless/Library", (25, 25)), ("Library/Ringtones/a.m4r", (0, 80)),
                         ("Library/LaunchAgents", (0, 0)), ("System/Library/Caches/com.apple.dyld/x", (0, 80)),
                         ("System/Library/Caches", (0, 0)), ("usr/bin/x", (0, 0))):
            self.assertEqual(flash.owner(rel), who, rel)

    def test_stream(self):
        out = io.BytesIO()
        flash.write(self.system, out)
        with tarfile.open(fileobj=io.BytesIO(out.getvalue())) as tar:
            self.assertEqual(tar.extractfile("./usr/lib/x").read(), b"patched")
            self.assertEqual(tar.extractfile("./usr/libexec/twin").read(), b"p")
            self.assertEqual(tar.getmember("./var").linkname, "private/var")
            self.assertFalse([m for m in tar if m.islnk()])
            names = tar.getnames()
        self.assertLess(names.index("./usr"), names.index("./usr/lib/x"))
        self.assertLess(abs(len(out.getvalue()) - flash.size(self.system)), 1 << 19)


class FakeDevice(threading.Thread):
    """Speaks the installer's protocol over a socket and keeps the storage in memory."""

    def __init__(self, sock, state):
        super().__init__(daemon=True)
        self.f, self.state = sock.makefile("rwb"), state

    def line(self, text, data=b""):
        self.f.write(text.encode() + b"\n" + data)
        self.f.flush()

    def table(self):
        raw = b"".join(self.state["blocks"].get(b, bytes(4096)) for b in range(1, 6))
        return gpt.parse(DISK, raw)

    def run(self):
        with contextlib.suppress(OSError, ValueError):
            for raw in self.f:
                word, *a = raw.decode().rstrip("\n").split("\t")
                self.state["log"].append((word, *a))
                getattr(self, "do_" + word)(*a)

    def do_hello(self):
        self.line("ok 1\t%s\tN102AP\te1ccb7\te1e4e3\tdirect" % self.state.get("model", "iPod7,1"))

    def do_blocks(self, dev):
        if dev == "disk0":
            return self.line("ok 4096 7812500")
        i = int(dev[-1]) - 1
        shown = self.state["shown"]
        self.line(f"ok 4096 {shown[i].blocks}" if i < len(shown) else "err no such device")

    def do_read(self, dev, off, n):
        first = int(off) // 4096
        self.line(f"ok {n}", b"".join(self.state["blocks"].get(first + i, bytes(4096)) for i in range(int(n) // 4096)))

    def do_write(self, dev, off, n):
        data = self.f.read(int(n))
        if dev == "disk0":
            for i in range(0, len(data), 4096):
                self.state["blocks"][(int(off) + i) // 4096] = data[i:i + 4096]
        self.line("ok")

    def do_probe(self):
        if self.state["probe_works"]:
            self.state["shown"] = self.table()
        self.line("ok")

    def do_run(self, *argv):
        out = b"done\n"
        status = 8 if argv[0] == self.state.get("fails") else 0
        self.line(f"ok {status} {len(out)}", out)

    def do_mount(self, dev, folder):
        self.state["mounted"].add(folder)
        self.line("ok")

    def do_umount(self, folder):
        self.line("ok" if folder in self.state["mounted"] else "err not mounted")
        self.state["mounted"].discard(folder)

    def do_untar(self, folder, total):
        data = b""
        while n := struct.unpack("<I", self.f.read(4))[0]:
            data += self.f.read(n)
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            self.state["files"][folder] = tar.getnames()
            self.state["tars"] = {**self.state.get("tars", {}), folder: data}
        self.line("ok 1 2 3")

    def do_cat(self, path):
        data = self.state.get("cat", {}).get(path)
        self.line("ok -1" if data is None else f"ok {len(data)}", data or b"")

    def do_other(self, *a):
        self.line("ok")

    do_screen = do_sync = do_reboot = do_other


class TestInstall(Trees):
    def setUp(self):
        super().setUp()
        stock = gpt.build(DISK, [gpt.Partition(gpt.APFS, 6, 7812494, "Container")])[1]
        self.state = {"blocks": {1 + i: stock[i * 4096:(i + 1) * 4096] for i in range(5)}, "probe_works": True,
                      "shown": gpt.parse(DISK, stock), "log": [], "files": {},
                      "mounted": set()}

    def link(self):
        ours, theirs = socket.socketpair()
        FakeDevice(theirs, self.state).start()
        link = agent.Installer(ours)
        self.addCleanup(link.close)
        self.addCleanup(theirs.close)
        return link

    @quiet
    def test_partition_format_copy_check(self):
        link = self.link()
        self.assertTrue(install.partition(link))
        writes = [int(e[2]) // 4096 for e in self.state["log"] if e[0] == "write"]
        self.assertEqual(writes, [0, DISK.backup, 1])       # the copy at the end first, the live table last
        install.fill(link, self.system, self.data)
        self.assertIn("./usr/lib/x", self.state["files"]["/mnt1"])
        self.assertIn("./mobile/m", self.state["files"]["/mnt2"])
        ran = [e[1:] for e in self.state["log"] if e[0] == "run"]
        self.assertEqual([r[0] for r in ran], ["/sbin/newfs_hfs"] * 2 + ["/sbin/fsck_hfs"] * 2)
        self.assertEqual([r[-1] for r in ran], ["/dev/rdisk0s2", "/dev/rdisk0s1"] * 2)
        self.assertEqual(self.state["mounted"], set())

    def named_by_another_tool(self):
        parts = [gpt.Partition(p.kind, p.first, p.last, name) for p, name in zip(gpt.layout(DISK), ("Data", "SkeuSE_Root"))]
        table = gpt.build(DISK, parts)[1]
        self.state["blocks"] = {1 + i: table[i * 4096:(i + 1) * 4096] for i in range(5)}
        self.state["shown"] = parts

    @quiet
    def test_partition_names_of_another_tool_are_replaced(self):
        self.named_by_another_tool()
        link = self.link()
        self.assertTrue(install.partition(link))
        self.assertEqual(install.read_table(link)[1], gpt.layout(DISK))
        self.assertEqual([p.name for p in gpt.layout(DISK)], ["Data", "n0ir_Root"])

    @quiet
    def test_a_name_that_cannot_change_does_not_stop_the_install(self):
        self.named_by_another_tool()
        link = self.link()
        with mock.patch.object(link, "write", side_effect=N0irError("read-only")):
            self.assertTrue(install.partition(link))
        self.state["blocks"][1] = bytes(4096)               # but no table at all does
        with mock.patch.object(link, "write", side_effect=N0irError("read-only")), self.assertRaises(N0irError):
            install.partition(link)

    @quiet
    def test_needs_a_second_start_then_resumes(self):
        self.state["probe_works"] = False
        self.assertFalse(install.partition(self.link(), wait=0))
        self.state["shown"] = gpt.layout(DISK)              # what the next start sees
        self.state["log"].clear()
        self.assertTrue(install.partition(self.link(), wait=0))
        self.assertNotIn("write", [e[0] for e in self.state["log"]])

    @quiet
    def test_failures_are_reported(self):
        link = self.link()
        install.partition(link)
        self.state["fails"] = "/sbin/newfs_hfs"
        with self.assertRaisesRegex(N0irError, "newfs_hfs failed"):
            install.fill(link, self.system, self.data)
        self.assertEqual(self.state["files"], {})

    @quiet
    def test_another_model_is_refused_before_any_write(self):
        self.state["model"] = "iPhone7,2"
        link = self.link()
        with mock.patch.object(install.boot, "boot_images"), mock.patch.object(install.boot.BootImages, "from_dir"), \
                mock.patch.object(agent, "find", return_value=(link, link.hello())):
            with self.assertRaisesRegex(N0irError, "nothing was changed"):
                install.start_installer()
        self.assertEqual([e[0] for e in self.state["log"]], ["hello"])

    @quiet
    def test_boot_sends_the_other_ibec_only_without_tweaks(self):
        for tweaks in (True, False):
            with mock.patch.object(install, "ready", return_value=True), mock.patch.object(install.boot, "boot_images") as sent, \
                    mock.patch.object(install.images, "ibec_without_tweaks", return_value="other"):
                install.boot_ios6(tweaks=tweaks)
            self.assertEqual(sent.call_args[0][0].ibec == "other", not tweaks)

    @quiet
    def test_test_mode_writes_nothing(self):
        link = self.link()
        with mock.patch.object(install, "ready", return_value=True), mock.patch.object(install.time, "sleep"), \
                mock.patch.object(install, "start_installer", return_value=(link, link.hello())):
            install.try_installer(install.Options())
        self.assertLessEqual({e[0] for e in self.state["log"]}, {"hello", "blocks", "read", "screen"})

    def on_iphone6_1(self):
        install.use(devices.IPHONE6_1)
        self.addCleanup(install.use, devices.IPOD7_1)

    @quiet
    def test_the_full_kernel_test_sends_its_own_images_and_writes_nothing(self):
        self.on_iphone6_1()
        link = self.link()
        hello = mock.Mock(model="iPhone6,1", board="N51AP", body="000000", glass="000000", display="640x1136")
        with mock.patch.object(install, "prepare") as prepare, mock.patch.object(install.time, "sleep"), \
                mock.patch.object(install.agent, "find", side_effect=[install.DeviceError("none"), (link, hello)]), \
                mock.patch.object(install.boot.BootImages, "from_dir") as chosen, \
                mock.patch.object(install.boot, "boot_images"):
            install.try_installer(install.Options(full_kernel=True))
        self.assertTrue(prepare.called)
        self.assertEqual(chosen.call_args[0][0], install.path("installer_full_kernel"))
        self.assertIn("iPhone6,1", chosen.call_args[0][0])
        self.assertLessEqual({e[0] for e in self.state["log"]}, {"hello", "blocks", "read", "screen"})

    @quiet
    def test_iphone6_1_is_not_installed_without_untested(self):
        self.on_iphone6_1()
        with mock.patch.object(install, "prepare") as prepare, mock.patch.object(install, "start_installer") as start:
            self.assertRaises(N0irError, install.install, install.Options(), erase=True)
        prepare.assert_not_called()
        start.assert_not_called()

    @quiet
    def test_a_first_install_always_asks(self):
        self.on_iphone6_1()
        opt = install.Options(untested=True)
        with mock.patch.object(install, "prepare"), mock.patch.object(install.sources, "ios6_image"), \
                mock.patch.object(install, "start_installer") as start, mock.patch.object(install.sys, "stdin") as stdin, \
                mock.patch("builtins.input", return_value="yes") as asked:
            for tty in (False, True):
                stdin.isatty.return_value = tty
                self.assertRaises(N0irError, install.install, opt, erase=True)
        asked.assert_called_once()
        start.assert_not_called()

    @quiet
    def test_a_first_install_does_not_use_a_test_installer(self):
        self.on_iphone6_1()
        with mock.patch.object(install, "prepare"), mock.patch.object(install.sources, "ios6_image"), \
                mock.patch.object(install, "confirm"), mock.patch.object(install.boot, "boot_images") as sent, \
                mock.patch.object(install.agent, "find", return_value=(mock.Mock(), mock.Mock())):
            with self.assertRaisesRegex(N0irError, "already running"):
                install.install(install.Options(untested=True))
        sent.assert_not_called()

    def test_the_jailbreak_uses_the_models_own_converter(self):
        self.on_iphone6_1()
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"N0IR_HOME": d}), \
                mock.patch.object(jailbreak, "fetch", return_value=[]), mock.patch.object(jailbreak, "build") as build, \
                mock.patch.object(install.ios6, "Live"), mock.patch.object(install.console, "step"), \
                mock.patch.object(install.sources, "mounted", return_value=contextlib.nullcontext("stock")):
            install.jailbreak_files("image")
            self.assertEqual(build.call_args.args[2:5], (f"{d}/ios6_helpers", f"{d}/iPhone6,1/ios6_programs", f"{d}/tools/tweakfix_iPhone6,1"))

    def test_the_trial_installer_does_not_add_the_jailbreak(self):
        """Below "install" its kernel cannot write."""
        self.on_iphone6_1()
        with mock.patch.object(install, "start_installer") as start, \
                self.assertRaisesRegex(N0irError, "only be added over SSH"):
            install.jailbreak(None)
        start.assert_not_called()

    def test_a_missing_converter_is_noticed(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"N0IR_HOME": d}), \
                mock.patch.object(install, "ready", return_value=True), mock.patch.object(install, "jailbreak_files") as files:
            open(os.path.join(d, "ios6_root.dmg"), "w").close()
            self.assertRaisesRegex(N0irError, "n0ir prepare", install.jailbreak, mock.Mock())
        files.assert_not_called()

    def test_every_device_has_its_own_choices(self):
        self.on_iphone6_1()
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"N0IR_HOME": d}):
            args = cli.build_parser().parse_args(["install", "--keychain", "--ssh", "--no-jailbreak"])
            self.assertFalse(cli._options(args).jailbreak)
            self.assertTrue(os.path.isfile(os.path.join(d, "iPhone6,1", "choices.json")))
            self.assertFalse(os.path.exists(os.path.join(d, "choices.json")))

    def test_a_running_installer_does_not_count_as_the_full_kernel(self):
        self.on_iphone6_1()
        with mock.patch.object(install, "prepare"), mock.patch.object(install.boot, "boot_images") as sent, \
                mock.patch.object(install.agent, "find", return_value=(mock.Mock(), mock.Mock())):
            with self.assertRaisesRegex(N0irError, "already running"):
                install.try_installer(install.Options(full_kernel=True))
        sent.assert_not_called()

    @quiet
    def test_the_full_kernel_test_is_not_for_ipod7_1_or_a_real_install(self):
        with mock.patch.object(install, "prepare") as prepare:
            self.assertRaises(N0irError, install.try_installer, install.Options(full_kernel=True))
            args = cli.build_parser().parse_args(["install", "--full-kernel"])
            self.assertRaises(N0irError, args.func, args)
        prepare.assert_not_called()

    @quiet
    def test_a_new_device_is_only_tried_after_a_yes(self):
        import dataclasses
        install.use(dataclasses.replace(devices.IPHONE6_1, status="study", tested="nobody yet"))
        self.addCleanup(install.use, devices.IPOD7_1)
        with mock.patch.object(install, "ready", return_value=True), mock.patch.object(install.boot, "boot_images") as sent, \
                mock.patch.object(install.console, "ask", return_value=False):
            for refused in (lambda: install.try_installer(install.Options()), install.start_installer, install.boot_ios6,
                            install.clear_passcode, lambda: install.install(install.Options(), erase=True)):
                self.assertRaises(N0irError, refused)
        sent.assert_not_called()

    def test_each_device_has_its_own_folder(self):
        def places() -> list[str]:
            return [os.path.relpath(install.path(n), install.sources.home()) for n in ("boot/iBEC.img4", "ios6_gpu.new", "ssh")]
        self.assertEqual(places(), ["iPod7,1/boot/iBEC.img4", "iPod7,1/ios6_gpu.new", "ssh"])
        install.use(devices.IPHONE6_1)
        self.addCleanup(install.use, devices.IPOD7_1)
        self.assertEqual(places(), ["iPhone6,1/boot/iBEC.img4", "iPhone6,1/ios6_gpu.new", "ssh"])

    @quiet
    def test_images_are_not_sent_to_another_model(self):
        ipod = install.boot.checkm8.Device(install.boot.Mode.PWNED_DFU, cpid=0x7000, bdid=0x10)
        with mock.patch.object(install.boot, "detect", return_value=ipod), mock.patch.object(install.boot, "only"), \
                mock.patch.object(install.boot.toolchain, "run") as sent, \
                mock.patch.object(install.boot.checkm8, "reset"):
            with self.assertRaisesRegex(N0irError, "iPhone6,1"):
                install.boot.boot_images(mock.Mock(), devices.IPHONE6_1)
        sent.assert_not_called()

    @quiet
    def test_the_ipods_boot_chain(self):
        boot = install.boot
        dev = boot.checkm8.Device(boot.Mode.PWNED_DFU, cpid=0x7000, bdid=0x10)
        imgs = mock.Mock(ibss="IBSS", ibec="IBEC", devicetree="DT", kernelcache="KC", ramdisk=None, logo=None)
        with mock.patch.object(boot, "detect", return_value=dev), mock.patch.object(boot, "only"), \
                mock.patch.object(boot.toolchain, "run") as run, \
                mock.patch.object(boot.checkm8, "reset") as reset, mock.patch.object(boot, "_wait_for_recovery"), \
                mock.patch.object(boot.time, "sleep"):
            boot.boot_images(imgs, devices.IPOD7_1)
        self.assertTrue(reset.called)
        self.assertEqual(["".join(c.args[1]) for c in run.call_args_list],
                         ["-fIBSS", "-fIBEC", "-fDT", "-cdevicetree", "-fKC", "-cbootx"])

    def boot_iphone6_1(self, *outcomes):
        """What goes to iPhone6,1, in order, when the uploads end like this; every later one works."""
        boot, log = install.boot, []
        results = iter(outcomes)
        rom = boot.checkm8.Device(boot.Mode.PWNED_DFU, cpid=0x8960, bdid=0)
        imgs = mock.Mock(ibss="IBSS", ibec="IBEC", devicetree="DT", ramdisk="RD", kernelcache="KC", logo=None)

        def upload(path):
            log.append(path)
            return next(results, boot.Sent.DONE)

        def run(_tool, args, **_):
            log.append(args[1])
            return subprocess.CompletedProcess(args, 0, "", "")

        with mock.patch.object(boot, "detect", side_effect=[rom] + [boot.checkm8.Device(boot.Mode.RECOVERY)] * 9), \
                mock.patch.object(boot, "only"), \
                mock.patch.object(boot, "_upload", side_effect=upload), mock.patch.object(boot.toolchain, "run", side_effect=run), \
                mock.patch.object(boot, "_ask_replug", side_effect=lambda: log.append("replug")), \
                mock.patch.object(boot.checkm8, "reset") as reset, mock.patch.object(boot.time, "sleep"):
            try:
                boot.boot_images(imgs, devices.IPHONE6_1)
            except N0irError:
                log.append("stopped")
        reset.assert_not_called()
        return log

    @quiet
    def test_iphone6_1_boot_chain(self):
        S = install.boot.Sent
        rest = ["DT", "devicetree", "RD", "ramdisk", "KC", "bootx"]
        self.assertEqual(self.boot_iphone6_1(), ["IBSS", "IBEC"] + rest)
        by_hand = ["IBSS", "IBEC", "IBEC", "IBSS", "IBEC", "replug", "IBEC"] + rest
        self.assertEqual(self.boot_iphone6_1(S.SILENT, S.STUCK, S.SILENT, S.DONE, S.NO_DEVICE), by_hand)
        self.assertEqual(self.boot_iphone6_1(S.DONE, S.STUCK, S.STUCK, S.DONE, S.NO_DEVICE), by_hand)
        self.assertEqual(self.boot_iphone6_1(S.DONE, S.NO_DEVICE), ["IBSS", "IBEC", "replug", "IBEC"] + rest)
        self.assertEqual(self.boot_iphone6_1(S.SILENT, S.STUCK, S.SILENT), ["IBSS", "IBEC", "IBEC", "IBSS", "IBEC"] + rest)

    @quiet
    def test_iphone6_1_boot_stops_at_anything_else(self):
        S = install.boot.Sent
        self.assertEqual(self.boot_iphone6_1(S.NO_DEVICE), ["IBSS", "stopped"])
        self.assertEqual(self.boot_iphone6_1(S.SILENT, S.STUCK, S.SILENT, S.SILENT), ["IBSS", "IBEC", "IBEC", "IBSS", "stopped"])
        self.assertEqual(self.boot_iphone6_1(S.SILENT, S.STUCK, S.SILENT, S.DONE, S.NO_DEVICE, S.STUCK)[-3:], ["replug", "IBEC", "stopped"])
        self.assertEqual(self.boot_iphone6_1(S.DONE, S.DONE, S.STUCK), ["IBSS", "IBEC", "DT", "stopped"])

    @quiet
    def test_reading_irecovery(self):
        """With a stand-in that prints like irecovery and then ends or hangs."""
        S, tool = install.boot.Sent, os.path.join(self.dir, "irecovery")
        for script, expected in (
                ("printf '\\r[== ] 50.0%%'; printf '\\r[====] 100.0%%\\n'", S.DONE),
                ("printf '\\r[== ] 83.5%%'; exec sleep 60", S.STUCK),
                ("printf '\\r[====] 100.0%%'; sleep 1; echo", S.DONE),          # still finishing: not stopped
                ("exit 0", S.SILENT),
                ("exec sleep 60", S.SILENT),
                ("echo 'ERROR: Unable to connect to device' >&2; exit 255", S.NO_DEVICE),
                ("printf '\\r[== ] 50.0%%'; echo 'ERROR: broken' >&2; exit 1", S.FAILED)):
            with open(tool, "w") as f:
                f.write("#!/bin/sh\n" + script + "\n")
            os.chmod(tool, 0o755)
            with mock.patch.object(install.boot.toolchain, "find", return_value=tool):
                self.assertIs(install.boot._upload("x.img4", stall=0.5, silence=1.5), expected, script)

    def test_a_trial_does_not_start_as_a_restore(self):
        self.assertIn("-restore", install.images.installer_boot_args())
        for word in ("-restore", "nand-enable-reformat"):
            self.assertNotIn(word, install.images.installer_boot_args(writing=False))

    def test_ipod7_1_adds_no_extra_boot_args_but_iphone6_1_does(self):
        self.assertEqual(devices.IPOD7_1.extra_args, "")
        for args in (install.images.ios6_boot_args(), install.images.installer_boot_args()):
            self.assertNotIn("hwpagesize", args)
        for build in (install.images.ios6_boot_args, install.images.installer_boot_args):
            self.assertIn("radar_20804515=0 -use_hwpagesize", build(extra=devices.IPHONE6_1.extra_args))

    @quiet
    def test_clearing_the_passcode_touches_only_that_file(self):
        link = self.link()
        with mock.patch.object(install, "ready", return_value=True), \
                mock.patch.object(install, "start_installer", return_value=(link, link.hello())):
            install.clear_passcode()
        self.assertEqual(list(self.state["files"].values()), [["./db/n0ir_passcode"]])
        self.assertFalse({"write"} & {e[0] for e in self.state["log"]})
        self.assertFalse([e for e in self.state["log"] if e[0] == "run" and "newfs" in e[1]])
        self.assertFalse(self.state["mounted"])

    def add_jailbreak(self, link):
        tree = jailbreak.Tree()
        tree.folder("usr/lib")
        tree.add("usr/lib/x", b"cydia's", 0o755)
        tree.add("usr/libexec/cydo", b"root program", 0o6755)
        tree.add("private/var/lib/dpkg/status", b"status")
        tree.add("User", kind=tarfile.SYMTYPE, link="/var/mobile", mode=0o755)
        with mock.patch.object(install, "ready", return_value=True), mock.patch.object(install.os.path, "isfile", return_value=True), \
                mock.patch.object(install, "jailbreak_files", return_value=tree), \
                mock.patch.object(install.sources, "mounted", return_value=contextlib.nullcontext("stock")), \
                mock.patch.object(install.flash, "items", return_value=(self.system, self.data)), \
                mock.patch.object(jailbreak.roots, "system_roots", return_value=[]), \
                mock.patch.object(install.dfu, "guide"), mock.patch.object(install, "boot_ios6") as booted, \
                mock.patch.object(install, "start_installer", return_value=(link, link.hello())):
            install.jailbreak(None)
        self.assertTrue(booted.called)

    @quiet
    def test_the_jailbreak_is_added_without_erasing(self):
        version = "/mnt1/System/Library/CoreServices/SystemVersion.plist"
        prefs = "/mnt2/mobile/Library/Preferences/com.apple.backboardd.plist"
        own = plistlib.dumps({"InvertColorsEnabled": True})
        link = self.link()
        with self.assertRaisesRegex(N0irError, "no iOS 6"):
            self.add_jailbreak(link)
        link = self.link()
        install.partition(link)
        self.state["log"].clear()
        for there, message in (({}, "does not have"), ({version: b"10B350", "/mnt2/root/n0ir_jailbreak/new": b""}, "already")):
            self.state["cat"] = there
            with self.assertRaisesRegex(N0irError, message):
                self.add_jailbreak(self.link())
        self.assertEqual((self.state["files"], self.state["mounted"]), ({}, set()))
        self.state["cat"] = {version: b"10B350", prefs: own}
        self.add_jailbreak(self.link())
        self.assertFalse([e for e in self.state["log"] if e[0] == "write" or "newfs" in str(e)])
        self.assertEqual(self.state["mounted"], set())
        with tarfile.open(fileobj=io.BytesIO(self.state["tars"]["/mnt1"])) as tar:
            self.assertEqual(sorted(tar.getnames()), ["./User", "./usr/lib/x", "./usr/libexec/cydo"])
            self.assertEqual(tar.getmember("./usr/libexec/cydo").mode, 0o6755)
        with tarfile.open(fileobj=io.BytesIO(self.state["tars"]["/mnt2"])) as tar:
            state = "./root/n0ir_jailbreak/"
            self.assertEqual(tar.extractfile(state + "old").read(), b"/usr/lib/x\n")
            self.assertEqual(tar.extractfile(state + "new").read(),
                             b"/User\n/private/var/lib/dpkg/status\n/usr/libexec/cydo\n")
            with tarfile.open(fileobj=tar.extractfile(state + "old.tar")) as old:
                self.assertEqual(old.extractfile("/usr/lib/x").read(), b"patched")
            got = plistlib.loads(tar.extractfile("./mobile/Library/Preferences/com.apple.backboardd.plist").read())
            self.assertEqual(got, {"InvertColorsEnabled": True, jailbreak.APPS_SWITCH: True})
            self.assertEqual(tar.getmember("./Keychains/TrustStore.sqlite3").uid, 64)

    @quiet
    def test_removing_the_jailbreak_without_ssh_says_how(self):
        with self.assertRaisesRegex(N0irError, "--no-jailbreak"):
            install.jailbreak(None, add=False)

    @quiet
    def test_erasing_needs_the_word(self):
        with mock.patch.object(install.sys.stdin, "isatty", return_value=True, create=True):
            for typed, stops in (("y", True), ("", True), ("erase", False)):
                with mock.patch("builtins.input", return_value=typed):
                    if stops:
                        with self.assertRaises(N0irError):
                            install.confirm(False)
                    else:
                        install.confirm(False)
        with mock.patch.object(install.sys.stdin, "isatty", return_value=False, create=True):
            with self.assertRaises(N0irError):
                install.confirm(False)


HARNESS = """
#include <CoreFoundation/CoreFoundation.h>
#include <unistd.h>
#define chown(p, u, g) 0
#define lchown(p, u, g) 0
#define fchown(p, u, g) 0
#define main installer_main
#include "%s"
#undef main
int main(int argc, char **argv) {
    char line[4096];
    conn = 0;                       /* a socket on stdin */
    for (int i = 0; i < 4096; i++) {
        if (!get(line + i, 1)) return 1;
        if (line[i] == '\\n') break;
    }
    do_untar(argv[1], 1);
    return 0;
}
"""


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("cc"), "needs a Mac with a C compiler")
class TestUnpackingCode(Trees):
    """The device's own unpacking code, compiled for this computer. Owners are left out: they need root."""

    def test_round_trip(self):
        long = "usr/lib/" + "/".join(["a long folder name"] * 9) + "/" + "f" * 120
        path = os.path.join(self.dir, "new", long)
        os.makedirs(os.path.dirname(path))
        with open(path, "wb") as f:
            f.write(b"z" * 700001)
        less, _ = flash.items(os.path.join(self.dir, "stock"), os.path.join(self.dir, "new"), ("usr",))
        self.assertFalse([i.name for i in less if i.name.split("/")[0] == "usr"])
        what, _ = flash.items(os.path.join(self.dir, "stock"), os.path.join(self.dir, "new"))
        code = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools/device/installer/installer.c")
        src, prog, out = (os.path.join(self.dir, n) for n in ("t.c", "t", "out"))
        with open(src, "w", encoding="utf-8") as f:
            f.write(HARNESS % code)
        subprocess.run(["cc", "-w", src, "-o", prog, "-framework", "CoreFoundation"], check=True)
        os.mkdir(out)
        ours, theirs = socket.socketpair()
        with subprocess.Popen([prog, out], stdin=theirs, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL):
            theirs.close()
            link = agent.Installer(ours)
            self.addCleanup(link.close)
            counts = link.untar(out, flash.size(what), lambda f: flash.write(what, f))
        self.assertEqual(sum(map(int, counts.split())), len(what))
        for item in what:
            got = os.lstat(os.path.join(out, item.name))
            want = os.lstat(item.source)
            if stat.S_ISLNK(want.st_mode):
                self.assertEqual(os.readlink(os.path.join(out, item.name)), os.readlink(item.source))
                continue
            self.assertEqual(stat.S_IMODE(got.st_mode), item.mode, item.name)
            if stat.S_ISREG(want.st_mode) and want.st_size:
                self.assertEqual(int(got.st_mtime), int(want.st_mtime))
                with open(item.source, "rb") as a, open(os.path.join(out, item.name), "rb") as b:
                    self.assertEqual(a.read(), b.read(), item.name)


class TestSources(unittest.TestCase):
    @quiet
    def test_wrong_files_are_not_used_and_nothing_downloads_unasked(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"N0IR_HOME": d}):
            with open(os.path.join(d, IPOD7_1.ticket.name), "wb") as f:
                f.write(b"x" * IPOD7_1.ticket.size)
            memory = sources.Memory(os.path.join(d, "m.json"))
            self.assertIsNone(sources.locate(IPOD7_1.ticket, memory, [d]))
            with mock.patch.object(sources, "locate", return_value=None), \
                    mock.patch.object(console, "ask", return_value=False), \
                    mock.patch.object(sources, "download") as download:
                with self.assertRaises(N0irError):
                    sources.collect(memory, [], (IPOD7_1.ticket, sources.IOS6))
                download.assert_not_called()


class TestDrive(unittest.TestCase):
    """The check for drives that damage iOS 6's files, such as NTFS ones."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = tmp.name
        home = mock.patch.dict(os.environ, {"N0IR_HOME": os.path.join(tmp.name, "not", "made", "yet")})
        home.start()
        self.addCleanup(home.stop)

    def test_a_good_drive_passes_and_stays_clean(self):
        self.assertEqual(install.lost_by(self.folder, case=False), [])
        with mock.patch("n0ir.sources.portable", return_value=False):
            install.check_drive()
        self.assertEqual(os.listdir(self.folder), [])

    def test_permissions_that_are_ignored(self):
        with mock.patch("os.chmod"):                        # NTFS on Linux: no error, and no effect
            self.assertEqual(install.lost_by(self.folder, case=False), ["file permissions"])
            with self.assertRaisesRegex(N0irError, "does not keep file permissions.*NTFS"):
                install.check_drive()
        self.assertEqual(os.listdir(self.folder), [])

    def test_no_symlinks(self):
        with mock.patch("os.symlink", side_effect=PermissionError(1, "Operation not permitted")):
            self.assertEqual(install.lost_by(self.folder, case=False), ["symlinks"])

    def test_a_folder_that_cannot_be_written(self):
        with mock.patch("tempfile.TemporaryDirectory", side_effect=PermissionError(13, "Permission denied")):
            with self.assertRaisesRegex(N0irError, "cannot write to .*Permission denied"):
                install.check_drive()


class TestChoices(unittest.TestCase):
    @quiet
    def test_the_jailbreak_is_asked_once_and_off_by_default(self):
        parse = cli.build_parser().parse_args
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"N0IR_HOME": d}):
            with mock.patch.object(console, "ask", side_effect=lambda q, default: default) as ask:
                self.assertFalse(cli._options(parse(["prepare", "--no-keychain"])).jailbreak)
                self.assertFalse(cli._options(parse(["prepare"])).jailbreak)
                self.assertEqual(ask.call_count, 1)
                self.assertTrue(cli._options(parse(["install", "--jailbreak"])).jailbreak)
                self.assertTrue(cli._options(parse(["install"])).jailbreak)
                self.assertFalse(cli._options(parse(["install", "--no-jailbreak"])).jailbreak)
                self.assertEqual(ask.call_count, 1)


class TestLooks(unittest.TestCase):
    def test_terminal_and_installer_share_the_logo(self):
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools/device/installer/screen.h")
        with open(path, encoding="utf-8") as f:
            body = re.search(r"LOGO\[[^=]*=\s*\{(.*?)\};", f.read(), re.S).group(1)
        self.assertEqual(re.findall(r'"([^"]*)"', body), console.LOGO)


if __name__ == "__main__":
    unittest.main()
