# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Tests for the iOS 6 userland recipe (n0ir/ios6.py). No Apple files needed."""
import dataclasses
import json
import os
import plistlib
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from n0ir import images, ios6
from n0ir.devices import IPHONE6_1, IPOD7_1, iphone6_1, ipod7_1
from n0ir.errors import N0irError
from n0ir.kernel import KernelCache
from n0ir.kernel import _apple80211 as wlan
from n0ir.kernel import _camera as cam
from n0ir.kernel import patches
from n0ir.parts import Build, bluetooth, camera, gpu, motion, power, system, wifi

from ._fixtures import build_macho


def edit(off, old, new):
    return ios6.ByteEdit(off, new, (ios6.digest(old),))


IPHONE5_1_CAPS = {
    "capabilities": {"device-name": "iPhone", "marketing-name": "iPhone 5", "telephony": True, "sms": True,
                     "any-telephony": True, "wifi": True, "gas-gauge-battery": True},
    "iconState": {"buttonBar": ["com.apple.mobilephone", "com.apple.mobilemail"],
                  "iconLists": [["com.apple.MobileSMS", "com.apple.camera"],
                                [{"defaultDisplayName": "Utilities",
                                  "iconLists": [["com.apple.compass", "com.apple.calculator"]]}, "com.apple.nike"]]}}


class Capabilities7_1(unittest.TestCase):
    def test_phone_features_go_and_the_rest_stays(self):
        pl = plistlib.loads(ipod7_1.capabilities(plistlib.dumps(IPHONE5_1_CAPS)))
        self.assertEqual(pl["capabilities"], {
            "device-name": "iPod", "marketing-name": "iPod touch", "piezo-clicker": False,
            "any-telephony": True, "wifi": True, "gas-gauge-battery": True})
        self.assertEqual(pl["iconState"]["buttonBar"], ["com.apple.MobileSMS", "com.apple.mobilemail"])
        self.assertEqual(pl["iconState"]["iconLists"], [
            ["com.apple.mobilephone", "com.apple.camera"],
            [{"defaultDisplayName": "Utilities", "iconLists": [["com.apple.calculator"]]}]])


class Tmp(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)

    def file(self, rel, data):
        path = os.path.join(self.dir, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
        return path

    def read(self, rel):
        with open(os.path.join(self.dir, rel), "rb") as f:
            return f.read()


class TestRecipeFile(unittest.TestCase):
    def test_iphone6_1_gets_neither_the_edits_of_ipod7_1_nor_those_for_16_kb_pages(self):
        def offsets(device):
            return {(rel, e.off) for rel, (_, edits) in ios6.load_edits(device).items() for e in edits}
        with open(ios6.DATA, encoding="utf-8") as f:
            every = [((rel, int(e["off"], 16)), e.get("only")) for rel, ent in json.load(f)["files"].items() for e in ent["edits"]]
        ipod, phone = offsets(IPOD7_1), offsets(IPHONE6_1)
        self.assertEqual(ipod, {k for k, only in every if only in (None, "iPod7,1", "pages-16k")})
        self.assertEqual(phone, {k for k, only in every if only in (None, "iPhone6,1")})
        self.assertNotIn("usr/lib/dyld", ios6.load_edits(IPHONE6_1))
        self.assertNotIn((ios6.CACHE, 0x51B4224), phone, "JavaScriptCore's page size: random crashes on 4 KB pages")
        self.assertIn((ios6.CACHE, 0x28), phone, "the cache's header fits both page sizes")

    def test_every_edit_says_what_it_does_and_who_it_is_for(self):
        with open(ios6.DATA, encoding="utf-8") as f:
            for rel, ent in json.load(f)["files"].items():
                for e in ent["edits"]:
                    self.assertTrue(e.get("note"), (rel, e["off"]))
                    self.assertIn(e.get("only"), (None, "iPod7,1", "iPhone6,1", "pages-16k"), (rel, e["off"]))

    def test_iphone6_1_is_in_ios6s_lists_of_models(self):
        edits = ios6.load_edits(IPHONE6_1)
        for rel, off, old in ((ios6.CACHE, 0x165CC5B, b"78"), (ios6.CACHE, 0x17770DE, b"78"), ("usr/libexec/locationd", 0x38A07A, b"78"),
                              ("Library/Audio/Plug-Ins/HAL/VirtualAudio.plugin/VirtualAudio", 0x20D3DA, b"42")):
            (e,) = [e for e in edits[rel][1] if e.off == off]
            self.assertEqual((e.new, e.state(old)), (b"51", "todo"))        # N78 or N42 -> N51

    def test_only_our_video_encoder_registers_on_iphone6_1(self):
        def edit_at(device):
            return [e for e in ios6.load_edits(device)[ios6.CACHE][1] if e.off == 0x8158B64]     # H264H4EncoderRegister
        (e,) = edit_at(IPHONE6_1)
        self.assertEqual((e.new, e.state(bytes.fromhex("80b5"))), (bytes.fromhex("7047"), "todo"))      # push {r7, lr} -> bx lr
        self.assertEqual(edit_at(IPOD7_1), [], "the A8 kernel has no AppleVXE380Driver")

    def test_edits_are_in_range_sorted_and_disjoint(self):
        for rel, (size, edits) in [*ios6.load_edits(IPOD7_1).items(), *ios6.load_edits(IPHONE6_1).items()]:
            end = 0
            for e in edits:
                self.assertGreaterEqual(e.off, end, rel)
                self.assertTrue(e.new and e.old, rel)
                end = e.off + len(e.new)
            self.assertLessEqual(end, size, rel)


@unittest.skipUnless(sys.platform == "darwin", "the passcode service needs Apple's headers")
class TestPasscode(Tmp):
    """tools/device/system/n0ir_passcoded.c: setting, checking, changing, removing, and a damaged file."""

    def test_rules(self):
        here = os.path.dirname(os.path.abspath(__file__))
        exe, note = os.path.join(self.dir, "check"), os.path.join(self.dir, "code")
        subprocess.run(["cc", f"-I{here}/../tools/device/system", f'-DPC_FILE="{note}"', os.path.join(here, "passcode_check.c"), "-o", exe],
                       check=True, capture_output=True)
        subprocess.run([exe], check=True, capture_output=True)


class TestPatchFile(Tmp):
    def test_applies_then_is_idempotent(self):
        p = self.file("f", b"AAAABBBBCCCC")
        edits = [edit(0, b"AA", b"xx"), edit(8, b"CCCC", b"yyyy")]
        self.assertEqual(ios6.patch_file(p, 12, edits), 2)
        self.assertEqual(self.read("f"), b"xxAABBBByyyy")
        self.assertEqual(ios6.patch_file(p, 12, edits), 0)

    def test_unexpected_bytes_write_nothing(self):
        p = self.file("f", b"AAAABBBB")
        with self.assertRaises(N0irError):
            ios6.patch_file(p, 8, [edit(0, b"AA", b"xx"), edit(4, b"ZZ", b"yy")])
        self.assertEqual(self.read("f"), b"AAAABBBB")

    def test_wrong_size_is_refused(self):
        with self.assertRaises(N0irError):
            ios6.patch_file(self.file("f", b"AAAA"), 5, [])


def macho32(linkedit_va):
    seg = lambda n, va: struct.pack("<II16s8I", 1, 56, n, va, 0, 0, 0, 0, 0, 0, 0)  # noqa: E731
    cmds = seg(b"__TEXT", 0) + seg(b"__LINKEDIT", linkedit_va)
    return struct.pack("<7I", 0xFEEDFACE, 12, 11, 8, 2, len(cmds), 0) + cmds


class TestRealign(unittest.TestCase):
    def test_only_linkedit_vmaddr_moves(self):
        self.assertEqual(ios6.realign_linkedit_16k(macho32(0x3000)), macho32(0x4000))
        self.assertEqual(ios6.realign_linkedit_16k(macho32(0x4000)), macho32(0x4000))

    def test_rejects_other_files(self):
        with self.assertRaises(N0irError):
            ios6.realign_linkedit_16k(b"#!/bin/sh\n" * 10)


class Device:
    """A dict of files that answers the few commands Live sends."""

    def __init__(self, files):
        self.files = files
        self.no_exec, self.flushed = set(), False

    fresh = False           # installed a moment ago: no helper programs yet

    def __call__(self, cmd, stdin):
        m = re.match(r"cat (\S+) 2>/dev/null \|\| true$", cmd)
        if m:
            return 0, self.files.get(m[1], b"")
        m = re.match(r"cat (\S+)(?: 2>/dev/null)?$", cmd)
        if m:
            return (0, self.files[m[1]]) if m[1] in self.files else (1, b"")
        if cmd == "[ -x /var/root/n0ir_poke ]":
            return int(self.fresh and "/private/var/root/n0ir_poke" not in self.files), b""
        m = re.match(r"mkdir -p \S+ && cat > (\S+)$", cmd)
        if m:
            self.files[m[1]] = stdin
            return 0, b""
        m = re.match(r"ls -ln (\S+)$", cmd)
        if m:
            return 0, b"-rw-r--r-- 1 0 0 %d x" % len(self.files[m[1]])
        m = re.search(r"mv (\S+) (\S+)$", cmd)
        if m:
            self.files[m[2]] = self.files.pop(m[1])
            self.no_exec.discard(m[2])
            return 0, b""
        m = re.match(r"\S+ -r (\S+) (.*)$", cmd)
        if m:
            d, out = self.files[m[1]], []
            for span in m[2].split():
                o, n = (int(x, 16) for x in span.split(":"))
                out.append(d[o:o + n].hex())
            return 0, "\n".join(out).encode()
        if cmd.startswith("set -e; "):
            for c in cmd[8:].split("; "):
                _, path, off, new, old = c.split()
                d, o = bytearray(self.files[path]), int(off, 16)
                assert d[o:o + len(old) // 2].hex() == old
                d[o:o + len(new) // 2] = bytes.fromhex(new)
                self.files[path] = bytes(d)
            return 0, b""
        if "[ ! -e" in cmd:
            return 0, "".join(n + "\n" for n in cmd[9:cmd.index(";")].split() if n in self.files).encode()
        if cmd.startswith("for f in "):
            names = cmd[9:cmd.index(";")].split()
            return 0, "".join(n + "\n" for n in names if n in self.no_exec or n not in self.files).encode()
        if cmd.endswith("n0ir_poke -s"):
            self.flushed = True
            return 0, b""
        if cmd.startswith(("touch ", ": >> ", "rm -f ")):
            return 0, b""
        raise AssertionError(cmd)


class TestBuildTree(Tmp):
    """build_tree on a made-up root filesystem."""

    def setUp(self):
        super().setUp()
        root, sb = "root/", system.SPRINGBOARD
        self.file(root + sb + "/N41AP.plist", plistlib.dumps(IPHONE5_1_CAPS))
        self.file(root + ios6.BACKBOARDD_PLIST, plistlib.dumps(
            {"Label": "com.apple.backboardd", "ProgramArguments": ["/usr/libexec/backboardd"]}))
        self.file(root + ios6.SPRINGBOARD_PLIST, plistlib.dumps({"Label": "sb", "ThrottleInterval": 5}))
        self.file(root + system.USB_PLIST, plistlib.dumps({"configurations": {"standardMuxOnly": {"x": 1}}}))
        self.file(root + ios6.FTP_PROXY_JOB, plistlib.dumps({"Sockets": {"Listeners": {"SockNodeName": "localhost"}}}))
        self.file(root + bluetooth.BTSERVER_JOB, plistlib.dumps({"UserName": "mobile"}))
        self.file(root + ios6.FAIRPLAY_JOB, plistlib.dumps({"Label": "fp", "LimitLoadToHardware": {"machine": ["iPhone5,1"]}}))
        for rel in ios6.realign_list():
            self.file(root + rel, macho32(0x3000))
        for name in ("n0ir_ui", "n0ir_gltest", "n0ir_passcoded", "n0ir_passcode.dylib", "n0ir_thermal", "n0ir_btaudio.dylib"):
            self.file("helpers/" + name, b"program")
        self.helpers = os.path.join(self.dir, "helpers")
        patcher = mock.patch.object(ios6, "load_edits", return_value={})
        patcher.start()
        self.addCleanup(patcher.stop)

    def build(self, **kw):
        return ios6.build_tree(IPOD7_1, os.path.join(self.dir, "root"), os.path.join(self.dir, "out"), **{"helpers": self.helpers, **kw})

    def test_the_tweak_converter_is_left_to_the_jailbreak(self):
        programs = os.path.dirname(self.file("programs/n0ir_tweakfix", b"program"))
        self.assertNotIn(ios6.TWEAKFIX_TOOL, self.build())
        self.assertFalse(os.path.exists(os.path.join(self.dir, "out", ios6.TWEAKFIX_JOB)))
        ios6._add_tweakfix(os.path.join(self.dir, "out"), programs)
        with open(os.path.join(self.dir, "out", ios6.TWEAKFIX_JOB), "rb") as f:
            job = plistlib.load(f)
        self.assertEqual(job["ProgramArguments"], ["/" + ios6.TWEAKFIX_TOOL, "--watch"])

    def test_plugins_are_realigned_and_the_launcher_starts_the_ui(self):
        done = self.build()
        self.assertGreater(len(ios6.realign_list()), 100)
        for rel in ios6.realign_list():
            self.assertIn(rel, done)
            self.assertEqual(self.read("out/" + rel), macho32(0x4000))
        job = plistlib.loads(self.read("out/" + ios6.BACKBOARDD_PLIST))
        self.assertEqual(job["ProgramArguments"], ["/usr/libexec/n0ir_ui"])
        self.assertTrue(os.access(os.path.join(self.dir, "out", ios6.UI_LAUNCHER), os.X_OK))
        job = plistlib.loads(self.read("out/" + ios6.SPRINGBOARD_PLIST))
        self.assertEqual(job, {"Label": "sb", "ThrottleInterval": 1}, "no 5 s of black screen while iOS starts")
        self.assertEqual(plistlib.loads(self.read("out/" + ios6.FAIRPLAY_JOB)), {"Label": "fp"}, "for music from Finder")
        usb = plistlib.loads(self.read("out/" + system.USB_PLIST))["configurations"]
        self.assertEqual(usb, {"standardMuxOnly": {"x": 1}, "stdMuxPTPEthValIDA": {"x": 1}})

    def test_two_parts_cannot_write_the_same_file(self):
        twice = dataclasses.replace(IPOD7_1, parts=(*IPOD7_1.parts, power.Thermal()))
        with self.assertRaisesRegex(N0irError, "com.n0ir.thermal.plist"):
            ios6.build_tree(twice, os.path.join(self.dir, "root"), os.path.join(self.dir, "out"), helpers=self.helpers)

    def test_4_kb_pages_need_no_realigned_plugins(self):
        small = dataclasses.replace(IPOD7_1, page_size=0x1000)
        done = ios6.build_tree(small, os.path.join(self.dir, "root"), os.path.join(self.dir, "out"), helpers=self.helpers)
        self.assertFalse(set(done) & set(ios6.realign_list()))

    def test_the_first_start_opens_setup(self):
        """SpringBoard opens Setup.app as long as com.apple.purplebuddy.plist does not say that it is done."""
        self.assertFalse([rel for rel in self.build() if "purplebuddy" in rel])

    def test_touch_survives_the_screen_lock(self):
        pl = plistlib.loads(system.touch_settings(plistlib.dumps({"C1F58,1": {"ResetInterval": 1}})))
        self.assertEqual(pl, {"C1F58,1": {"ResetInterval": 1, "DisablePowerForUILock": True}})

    def test_nothing_needs_a_shell(self):
        """Stock iOS 6 has none, so a script would not start on a fresh install."""
        for rel in gpu.GPU_NEEDS:
            self.file("gpu/" + rel, b"gl")
        for rel in self.build(gpu=os.path.join(self.dir, "gpu")):
            self.assertNotEqual(self.read("out/" + rel)[:2], b"#!", rel)

    def test_ssh_is_opt_in_and_key_only(self):
        self.assertFalse([r for r in self.build() if "ssh" in r])
        for rel in ios6.SSH_FILES:
            self.file("boot/" + rel, b"tool")
        done = self.build(ssh=(os.path.join(self.dir, "boot"), os.path.join(self.dir, "keys")))
        self.assertIn("usr/sbin/sshd", done)
        self.assertEqual(self.read("out/private/var/root/.ssh/authorized_keys"), self.read("keys/id_ed25519.pub"))
        self.assertIn(b"PasswordAuthentication no", self.read("out/private/etc/ssh/sshd_config"))

    def test_gpu_overlay_is_merged_and_checked(self):
        with self.assertRaises(N0irError):
            self.build(gpu=os.path.join(self.dir, "root"))
        for rel in gpu.GPU_NEEDS:
            self.file("gpu/" + rel, b"gl")
        self.assertIn(gpu.GPU_NEEDS[0], self.build(gpu=os.path.join(self.dir, "gpu")))
        self.assertEqual(self.read("out/" + gpu.GPU_NEEDS[0]), b"gl")


    def test_iphone6_1_gets_its_own_programs_and_names(self):
        caps = plistlib.loads(iphone6_1.capabilities(plistlib.dumps(IPHONE5_1_CAPS)))["capabilities"]
        self.assertEqual(caps["marketing-name"], "iPhone 5s")
        self.assertTrue(caps["telephony"])
        used = {type(p): p for p in IPHONE6_1.parts}
        self.assertEqual(used[system.Capabilities].board, "N51AP")
        self.assertEqual(used[wifi.Wifi].firmware, "usr/share/firmware/wifi/43342a0")

    def test_a_models_own_program_comes_before_the_shared_one(self):
        for name, data in (("helpers/a", b"shared"), ("helpers/b", b"shared"), ("programs/a", b"own")):
            self.file(name, data)
        b = Build("", *(os.path.join(self.dir, n) for n in ("out", "helpers")), programs=os.path.join(self.dir, "programs"))
        b.program("x/a"), b.program("x/b")
        self.assertEqual((self.read("out/x/a"), self.read("out/x/b")), (b"own", b"shared"))
        self.assertEqual([b.has(n) for n in ("x/a", "x/b", "x/c")], [True, True, False])

    def test_wifi_files_and_jobs(self):
        root = "root/"
        self.file(root + wifi.WIFI_JOB, plistlib.dumps({"ProgramArguments": ["/usr/libexec/wifiFirmwareLoader"]}))
        self.file(root + wifi.CAPTIVE_PLIST, plistlib.dumps({"Enabled": True, "x": 1}))
        self.file("fw/bacchus.trx", b"fw")
        self.file("fw/notes.md", b"no")
        part, b = wifi.Wifi("fw"), Build(*(os.path.join(self.dir, n) for n in ("root", "out", "helpers")), self.dir)
        with self.assertRaises(N0irError):
            part.add(b)
        self.file("helpers/n0ir_wifiloader", b"loader")
        done = part.add(b)
        self.assertIn("fw/bacchus.trx", done)
        self.assertNotIn("fw/notes.md", done)
        self.assertEqual(plistlib.loads(self.read("out/" + wifi.WIFI_JOB))["ProgramArguments"],
                         ["/usr/libexec/n0ir_wifiloader"])
        self.assertEqual(plistlib.loads(self.read("out/" + wifi.CAPTIVE_PLIST)), {"Enabled": False, "x": 1})


    def test_keychain_is_opt_in_and_keeps_the_job(self):
        self.file("root/" + ios6.SECURITYD_JOB, plistlib.dumps({"UserName": "_securityd"}))
        self.assertNotIn(ios6.KEYWRAP_LIB, self.build())
        with self.assertRaises(N0irError):
            self.build(keychain=True)
        self.file("helpers/n0ir_keywrap.dylib", b"lib")
        done = self.build(keychain=True)
        self.assertIn(ios6.KEYWRAP_LIB, done)
        self.assertEqual(plistlib.loads(self.read("out/" + ios6.SECURITYD_JOB)),
                         {"UserName": "_securityd",
                          "EnvironmentVariables": {"DYLD_INSERT_LIBRARIES": "/usr/lib/n0ir_keywrap.dylib"}})


    def test_bluetooth_firmware_is_cut_out_whole(self):
        def hcd(label):
            return (b"\x4c\xfc\x04abcd" + 14 * (b"\x4c\xfc\xc8" + bytes(200)) + b"\x4c\xfc" + bytes([len(label)]) + label + b"\x4c\xfc\x02zz"
                    + b"\x4e\xfc\x04\xff\xff\xff\xff")
        want = hcd(b"BCM4345B0 Bacchus USI")
        tool = b"Bacchus USI in a table\0" + hcd(b"BCM4345B0 Bacchus TDK") + want + b"tail"
        self.assertEqual(bluetooth.bluetooth_firmware(tool, b"Bacchus USI"), want)
        with self.assertRaises(N0irError):
            bluetooth.bluetooth_firmware(tool.replace(b"Bacchus USI", b"Bacchus MUR"), b"Bacchus USI")
        self.file(bluetooth.BLUETOOL, tool)
        part = next(p for p in IPOD7_1.parts if isinstance(p, bluetooth.Bluetooth))
        self.file("root/" + bluetooth.BLUETOOL_JOB, plistlib.dumps({"Label": "bt"}))
        self.file("programs/n0ir_btcal.dylib", b"lib")
        done = part.add(Build(os.path.join(self.dir, "root"), os.path.join(self.dir, "out"), ios10=self.dir,
                              programs=os.path.join(self.dir, "programs")))
        self.assertEqual(plistlib.loads(self.read("out/" + bluetooth.BLUETOOL_JOB)),
                         {"Label": "bt", "EnvironmentVariables": {"DYLD_INSERT_LIBRARIES": "/usr/lib/n0ir_btcal.dylib"}})
        boot = f"{bluetooth.BT_DIR}/{part.product_id}.boot.script"
        self.assertIn(boot, done)
        self.assertIn(f"bcm -w /etc/bluetool/{part.hcd}\n".encode(), self.read("out/" + boot))
        self.assertEqual(self.read(f"out/{bluetooth.BT_DIR}/{part.hcd}"), want)

    def test_bluetooth_audio_library_goes_into_btserver_only(self):
        self.file("root/" + bluetooth.BTSERVER_JOB, plistlib.dumps({"UserName": "mobile"}))
        self.file("programs/n0ir_btaudio.dylib", b"lib")
        b = Build(os.path.join(self.dir, "root"), os.path.join(self.dir, "out"), programs=os.path.join(self.dir, "programs"))
        self.assertEqual(bluetooth.BluetoothAudio().add(b), [bluetooth.AUDIO_LIB, bluetooth.BTSERVER_JOB])
        self.assertEqual(plistlib.loads(self.read("out/" + bluetooth.BTSERVER_JOB)),
                         {"UserName": "mobile", "EnvironmentVariables": {"DYLD_INSERT_LIBRARIES": "/usr/lib/n0ir_btaudio.dylib"}})


class TestLauncher(Tmp):
    """tools/device/system/n0ir_ui.c picks software drawing whenever the GPU cannot be proven to work."""

    @classmethod
    def setUpClass(cls):
        cls.bin = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.bin)
        cc = shutil.which("cc") or shutil.which("clang")
        if not cc:
            raise unittest.SkipTest("no C compiler")
        src = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "device", "system", "n0ir_ui.c")
        subprocess.run([cc, "-w", src, "-o", os.path.join(cls.bin, "ui")], check=True)

    def launch(self, **files):
        for name, data in files.items():
            self.file(name, data)
        env = {"PATH": os.environ["PATH"], "N0IR_LOGS": self.dir, "N0IR_BACKBOARDD": "/usr/bin/env",
               "N0IR_GLTEST": os.path.join(self.dir, "missing")}
        self.file("bb.log", b"")
        subprocess.run([os.path.join(self.bin, "ui")], env=env, check=True)
        return self.read("bb.log").decode()

    def test_no_gl_stack_means_software(self):
        log = self.launch()
        self.assertIn("software drawing (no GL stack)", log)
        self.assertIn("CA_NO_ACCEL=1\n", log)
        self.assertNotIn("DYLD_FRAMEWORK_PATH", log)

    def test_no_log_unless_asked_for(self):
        env = {"PATH": os.environ["PATH"], "N0IR_LOGS": self.dir, "N0IR_BACKBOARDD": "/usr/bin/true", "N0IR_GLTEST": "/missing"}
        subprocess.run([os.path.join(self.bin, "ui")], env=env, check=True, stdout=subprocess.DEVNULL)
        self.assertEqual(os.listdir(self.dir), ["ui_starts"])
        self.assertIn(b"\nn0ir_ui: software drawing (no GL stack)\n", self.read("ui_starts"))

    def crash_report(self, when):
        self.file("CrashReporter/LatestCrash-backboardd.plist", b"")
        os.utime(os.path.join(self.dir, "CrashReporter/LatestCrash-backboardd.plist"), (when, when))

    def test_repeated_crashes_mean_software(self):
        now = int(time.time())
        self.crash_report(now)
        self.assertIn("crashed 3 times in a row", self.launch(ui_starts=b"%d 2 1\n" % (now - 30)))
        self.assertIn("no GL stack", self.launch(ui_starts=b"%d 1 1\n" % (now - 30)))
        self.assertIn("no GL stack", self.launch(ui_starts=b"%d 2 1\n" % (now - 500)))
        self.assertIn("no GL stack", self.launch(ui_starts=b"garbage"))
        self.assertIn("no GL stack", self.launch(ui_starts=b"%d 7\n" % now), "the file as earlier versions wrote it")

    def test_resprings_are_not_crashes(self):
        now = int(time.time())
        self.crash_report(now - 100)
        for _ in range(6):
            self.assertIn("no GL stack", self.launch())

    def test_a_loop_without_crash_reports_ends_too(self):
        self.assertIn("started 10 times in a row", self.launch(ui_starts=b"%d 0 9\n" % int(time.time())))

    def test_the_user_can_force_software(self):
        self.assertIn("ui_software is set", self.launch(ui_software=b""))


class TestLive(Tmp):
    def live(self, cache):
        self.file("tree/etc/a", b"new")
        self.file("tree/" + ios6.CACHE, b"")
        self.file("h/n0ir_poke", b"p")
        self.file("h/n0ir_stackshot", b"s")
        self.file("h/n0ir_prof", b"r")
        for name in ("n0ir_catest", "n0ir_ioreg", "n0ir_chroot"):
            self.file("h/" + name, b"x")
        dev = Device({"/" + ios6.CACHE: cache, "/etc/a": b"old"})
        long_old, long_new = b"L" * 70, b"M" * 70
        recipe = {ios6.CACHE: (100, [edit(2, b"AA", b"xx"), edit(10, long_old, long_new)])}
        patcher = mock.patch.object(ios6, "load_edits", return_value=recipe)
        patcher.start()
        self.addCleanup(patcher.stop)
        return dev, ios6.Live(IPOD7_1, os.path.join(self.dir, "tree"), "", os.path.join(self.dir, "h"),
                              runner=dev)

    def test_check_reports_without_writing(self):
        cache = b"..AA......" + b"L" * 70 + b"." * 20
        dev, live = self.live(cache)
        before = dict(dev.files)
        self.assertEqual(live.sync(write=False), 3)
        self.assertEqual(dev.files, before)

    def test_a_fresh_install_gets_the_helpers_first(self):
        dev, live = self.live(b"..xx......" + b"M" * 70 + b"." * 20)
        dev.fresh = True
        live.flush()
        self.assertTrue(dev.flushed)
        self.assertIn("/private/var/root/n0ir_poke", dev.files)

    def test_apply_then_check_is_clean(self):
        dev, live = self.live(b"..AA......" + b"L" * 70 + b"." * 20)
        self.assertEqual(live.sync(write=True), 0)
        self.assertEqual(dev.files["/etc/a"], b"new")
        self.assertEqual(dev.files["/" + ios6.CACHE], b"..xx......" + b"M" * 70 + b"." * 20)
        self.assertEqual(live.sync(write=False), 0)

    def test_parked_services_are_moved_aside(self):
        dev, live = self.live(b"..AA......" + b"L" * 70 + b"." * 20)
        live.sync(write=True)
        ubd = "/" + ios6.REMOVED[1]
        dev.files[ubd] = b"job"
        self.assertEqual(live.sync(write=False), 1)
        self.assertEqual(live.sync(write=True), 0)
        self.assertNotIn(ubd, dev.files)
        self.assertEqual(dev.files[ubd + ".stock"], b"job")

    def test_lost_run_permission_is_found_and_repaired(self):
        dev, live = self.live(b"..AA......" + b"L" * 70 + b"." * 20)
        os.chmod(os.path.join(self.dir, "tree", "etc/a"), 0o755)
        live.sync(write=True)
        self.assertTrue(dev.flushed)
        self.assertEqual(live.sync(write=False), 0)
        dev.no_exec.add("/etc/a")
        self.assertEqual(live.sync(write=False), 1)
        self.assertEqual(live.sync(write=True), 0)

    def test_debug_never_renames_the_binaries(self):
        dev, live = self.live(b"")
        stock = plistlib.dumps({"Label": "com.apple.SpringBoard"})
        dev.files["/" + ios6.SPRINGBOARD_PLIST] = stock
        for name in ("n0ir_frametrace", "n0ir_crashlog"):
            self.file(f"helpers/{name}.dylib", b"x")
        live.helpers = os.path.join(self.dir, "helpers")
        before = set(dev.files)
        live.set_debug(True)
        job = plistlib.loads(dev.files["/" + ios6.SPRINGBOARD_PLIST])
        self.assertEqual(job["EnvironmentVariables"],
                         {"DYLD_INSERT_LIBRARIES": "/usr/lib/n0ir_crashlog.dylib"})
        self.assertFalse([f for f in set(dev.files) - before if f.endswith(".real")])
        live.set_debug(False)
        self.assertEqual(plistlib.loads(dev.files["/" + ios6.SPRINGBOARD_PLIST]), plistlib.loads(stock))

    def test_debug_gives_the_jobs_logs_and_keeps_the_jailbreak(self):
        dev, live = self.live(b"")
        board = plistlib.dumps({"EnvironmentVariables": {"DYLD_INSERT_LIBRARIES": "/usr/lib/tweaks.dylib"}})
        oscar = plistlib.dumps({"Label": "com.n0ir.oscar"})
        dev.files.update({"/" + ios6.SPRINGBOARD_PLIST: board, "/" + motion.MOTION_JOB: oscar})
        for name in ("n0ir_frametrace", "n0ir_crashlog"):
            self.file(f"helpers/{name}.dylib", b"x")
        live.helpers = os.path.join(self.dir, "helpers")
        live.set_debug(True)
        live.set_debug(True)
        self.assertEqual(plistlib.loads(dev.files["/" + ios6.SPRINGBOARD_PLIST])["EnvironmentVariables"],
                         {"DYLD_INSERT_LIBRARIES": "/usr/lib/tweaks.dylib:/usr/lib/n0ir_crashlog.dylib"})
        self.assertEqual(plistlib.loads(dev.files["/" + motion.MOTION_JOB])["StandardErrorPath"], "/var/log/n0ir_oscar.log")
        live.set_debug(False)
        for rel, stock in ((ios6.SPRINGBOARD_PLIST, board), (motion.MOTION_JOB, oscar)):
            self.assertEqual(plistlib.loads(dev.files["/" + rel]), plistlib.loads(stock))

    def test_update_keeps_the_tweaks(self):
        dev, live = self.live(b"..AA......" + b"L" * 70 + b"." * 20)
        self.file("tree/" + ios6.SPRINGBOARD_PLIST, plistlib.dumps({"ThrottleInterval": 1}))
        env = {"EnvironmentVariables": {"DYLD_INSERT_LIBRARIES": "/usr/lib/tweaks.dylib"}}
        dev.files["/" + ios6.SPRINGBOARD_PLIST] = plistlib.dumps(env)
        live.sync(write=True)
        self.assertEqual(plistlib.loads(dev.files["/" + ios6.SPRINGBOARD_PLIST]), {"ThrottleInterval": 1, **env})
        self.assertEqual(live.sync(write=False), 0)

    def test_unknown_cache_is_refused(self):
        dev, live = self.live(b"?" * 100)
        with self.assertRaises(N0irError):
            live.sync(write=True)
        self.assertEqual(dev.files["/" + ios6.CACHE], b"?" * 100)


class TestMisc(unittest.TestCase):
    def test_plists_compare_by_value(self):
        a = plistlib.dumps({"x": 1}, fmt=plistlib.FMT_XML)
        b = plistlib.dumps({"x": 1}, fmt=plistlib.FMT_BINARY)
        self.assertTrue(ios6.same_content("a.plist", a, b))
        self.assertFalse(ios6.same_content("a.bin", a, b))

    def test_quiet_boot_args(self):
        self.assertTrue(images.ios6_boot_args(verbose=True).startswith("-v "))
        self.assertNotIn("-v", images.ios6_boot_args().split())
        self.assertIn("rd=disk0s2", images.ios6_boot_args().split())
        self.assertNotIn("-restore", images.ios6_boot_args().split())
        self.assertIn("-restore", images.installer_boot_args().split())

    def test_location_knows_ipod7_1(self):
        """locationd and CoreLocation look for their model names at the start of "N102AP"."""
        edits = ios6.load_edits(IPOD7_1)
        for rel, off in ((ios6.CACHE, 0x165CC5B), ("usr/libexec/locationd", 0x38A07A)):
            e = next(e for e in edits[rel][1] if e.off == off)
            self.assertEqual((e.new, e.state(b"78"), e.state(b"41")), (b"10", "todo", "unknown"))
        self.assertTrue("N102AP".startswith("N10"))

    def test_connections_from_a_computer_and_crash_reports(self):
        """lockbot must be able to return to root, and ReportCrash must not make a system call that is gone."""
        edits = ios6.load_edits(IPOD7_1)
        (e,) = edits["usr/libexec/lockbot"][1]
        self.assertEqual((e.new.hex(), e.state(bytes.fromhex("2146"))), ("0021", "todo"))      # mov r1, r4 -> movs r1, #0
        alert = edits["System/Library/CoreServices/SpringBoard.app/SpringBoard"][1][3]         # beq -> nop
        self.assertEqual((alert.new.hex(), alert.state(bytes.fromhex("1bd0"))), ("00bf", "todo"))
        wait, call = edits["System/Library/CoreServices/SpringBoard.app/SpringBoard"][1][:3:2] # a new app's icon
        self.assertEqual((wait.off, call.new.hex(), wait.state(bytes(24)), call.state(bytes.fromhex("4bf182e9"))),
                         (0x2720, "3bf7fdfd", "todo", "todo"))
        cloud = edits["System/Library/CoreServices/SpringBoard.app/SpringBoard"][1][1]         # bl -> r0 = 0, "no documents"
        self.assertEqual((cloud.new.hex(), cloud.state(bytes.fromhex("69f708ff"))), ("00200020", "todo"))
        (e,) = edits["usr/libexec/installd"][1]                                                # cputype 12, subtype 11 (armv7s)
        self.assertEqual((e.new.hex(), e.state(bytes.fromhex("2998002120f07f402990"))), ("0c2028900b2029900021", "todo"))
        crash = edits["System/Library/CoreServices/ReportCrash"][1]
        self.assertEqual([x.new.hex() for x in crash], ["4ff0ff30"] * 2)                       # mov.w r0, #-1

    def test_services_get_tweaks_for_any_framework_they_use(self):
        with open(os.path.join(os.path.dirname(images.__file__), "../tools/device/tweaks/n0ir_tweaks.c")) as f:
            src = f.read()
        self.assertIn("|| uses(text)", src)
        self.assertNotIn("com.apple.CFNetwork", src)        # no fixed list: MapsX asks for GeoServices

    def test_an_app_started_by_a_script_is_not_taken_for_ended(self):
        """backboardd must not hold the task itself: it dies when the script execs the real program."""
        with open(os.path.join(os.path.dirname(images.__file__), "../tools/device/tweaks/n0ir_tweaks.c")) as f:
            src = f.read()
        for swap in ("(const void *)name_for_pid, (const void *)task_name_for_pid", "(const void *)info_of, (const void *)task_info"):
            self.assertIn(swap, src)
        self.assertIn("DISPATCH_SOURCE_TYPE_PROC, pid, DISPATCH_PROC_EXIT", src)
        self.assertLess(src.index('in_backboardd = !strcmp(program, "backboardd")'), src.index("wanted(program))) {"))

    def test_a_trap_in_springboard_ends_it(self):
        """The kernel never removes a handler for SIGILL and SIGTRAP, so Substrate's ran forever."""
        with open(os.path.join(os.path.dirname(images.__file__), "../tools/device/tweaks/n0ir_tweaks.c")) as f:
            src = f.read()
        self.assertIn("signals[] = {SIGILL, SIGTRAP}", src)
        self.assertLess(src.index("sigaction(signal, &standard, 0);"), src.index(".sa_sigaction(signal, info, context);"))
        self.assertLess(src.index("dlopen(substrate, RTLD_LAZY);"), src.index("        end_after_crash();"))

    def test_booting_without_tweaks_only_adds_a_word(self):
        with open(os.path.join(os.path.dirname(images.__file__), "../tools/device/tweaks/n0ir_tweaks.c")) as f:
            self.assertIn(f'#define NO_TWEAKS "{images.NO_TWEAKS}"', f.read())

        def tool(name, args, **_kw):
            if name == "iBoot64Patcher":
                calls.append(args[3])
                with open(args[1], "wb") as f:
                    f.write(b"code\0" + args[3].encode() + b"\0more")
            else:
                shutil.copy(args[1], args[3])
        for verbose in (False, True):
            calls, normal = [], images.ios6_boot_args(verbose=verbose)
            with tempfile.TemporaryDirectory() as tmp, mock.patch.object(images.toolchain, "run", tool):
                for name in ("iBEC.dec", "iBEC.img4", "iBEC.patched"):
                    with open(os.path.join(tmp, name), "wb") as f:
                        f.write(b"\1\2" + normal.encode() + b"\0rest")
                out = images.ibec_without_tweaks(tmp)
                self.assertEqual(images.ibec_without_tweaks(tmp), out)
                self.assertEqual(calls, [f"{normal} {images.NO_TWEAKS}"], "made once")

    def _kernel(self, words):
        code = struct.pack("<%dI" % len(words), *words)
        return KernelCache(build_macho([("__TEXT_EXEC", 0xFFFFFFF006000000, code)]))

    def test_sandbox_patch_replaces_only_the_call(self):
        sig = patches._SANDBOX_SEATBELT_SIG
        r = patches.sandbox_seatbelt(self._kernel(
            [0xD503201F] + sig + [0x9400171A, 0xAA0003F3, 0x37F801F3]))
        self.assertEqual([(e.va, e.old, e.new) for e in r.edits],
                         [(0xFFFFFFF006000018, 0x9400171A, 0xD2800000)])

    def test_sandbox_patch_needs_the_call(self):
        r = patches.sandbox_seatbelt(self._kernel(
            patches._SANDBOX_SEATBELT_SIG + [0xD503201F, 0xAA0003F3, 0x37F801F3]))
        self.assertEqual(r.status, "not_found")

    ENTRY = [0xF9408668, 0xF9400D08, 0xB40001C8, 0x528002D7]
    CHROOT = [0xF9408668, 0xF9400D08, 0xB50015E8, 0xA9095BF4, 0xB0000D28,
              0xF9405D08, 0xF9406EA9, 0xF9406D08, 0xEB08013F, 0x54000140]

    def test_chroot_shared_region_edits_all_three_checks(self):
        r = patches.chroot_shared_region(self._kernel(self.ENTRY + self.CHROOT))
        self.assertEqual([(e.va, e.new) for e in r.edits],
                         [(0xFFFFFFF006000008, 0x1400000E), (0xFFFFFFF006000018, 0xD503201F),
                          (0xFFFFFFF006000034, 0x1400000A)])

    def test_chroot_shared_region_needs_the_entry_check(self):
        r = patches.chroot_shared_region(self._kernel(self.CHROOT))
        self.assertEqual(r.status, "not_found")

    def test_chroot_shared_region_needs_the_volume_check(self):
        r = patches.chroot_shared_region(self._kernel(self.ENTRY + self.CHROOT[:-1] + [0xD503201F]))
        self.assertEqual(r.status, "not_found")

    def _wlan(self, spoil=None):
        """A kernel holding only the words apple80211_ios6 checks, plus an empty cave."""
        text, h = 0xFFFFFFF006000000, 0x100
        code = [0xD503201F] * 0x8000
        for off, word in wlan.ANCHOR:
            code[(h + off) // 4] = word
        for off, old, _new, _note in wlan.EDITS:
            code[(h + off) // 4] = old
        if spoil is not None:
            code[(h + wlan.EDITS[spoil][0]) // 4] = 0
        code += [0] * 0x400
        return KernelCache(build_macho([("__TEXT_EXEC", text, struct.pack("<%dI" % len(code), *code))])), text + h

    def test_wifi_patch_hooks_and_returns_where_it_should(self):
        kc, h = self._wlan()
        r = patches.apple80211_ios6(kc)
        self.assertEqual(r.status, "applied")
        new = {e.va: e.new for e in r.edits}
        self.assertEqual(len(new), len(r.edits))
        target = lambda va: va + 4 * (((new[va] & 0x3FFFFFF) ^ 0x2000000) - 0x2000000)  # noqa: E731
        cave = min(e.va for e in r.edits if e.old == 0)
        off, _old, (_c, idx), _n = wlan.EDITS[0]
        self.assertEqual(target(h + off), cave + 4 * idx)
        for i, w in enumerate(wlan.CAVE_WORDS):
            if not isinstance(w, int):
                self.assertEqual(target(cave + 4 * i), h + w[1])

    def _camera(self, spoil=None):
        """A kernel holding only what the two camera patches check, plus an empty cave."""
        text, h = 0xFFFFFFF006000000, 0x1000
        user, xfer, filt = h, h + 0x800, h + 0x900
        code = [0xD503201F] * 0x8000 + [0] * 0x400
        code[0x40:0x43] = [cam.PLANES[0], 0x91006D29, 0x91018C2A]
        for off, w in ((xfer, 0x52BC0000), (xfer + 4, 0x728058E0), (user + 0x40, cam.ACCEL[0]),
                       (user + 0x44, 0x54000101), (user + 0x60, 0x140001E1), (user + 0x8C, 0xD10083BF),
                       (filt, cam.ACCEL[46])):
            code[off // 4] = 0 if off == spoil else w
        rows = [(0, text + xfer, 0, 3, 0xFFFFFFFF, 0), (0, text + user, 0, 3, 0xC8, 0), (0, text, 0, 0, 0, 0),
                (0, text, 0, 0, 0, 0), (0, text + filt, 0, 3, 0x20, 0), (0, text, 0, 0, 0, 1)]
        body = struct.pack("<%dI" % len(code), *code)
        kc = KernelCache(build_macho([
            ("__TEXT_EXEC", text + 0x1000000, bytes(0x4000)), ("__PLK_TEXT_EXEC", text, body),
            ("__PLK_DATA_CONST", 0xFFFFFFF007800000, b"".join(struct.pack("<6Q", *r) for r in rows))]))
        return kc, text + user, text + xfer, text + filt

    def test_camera_calibration_files_match_the_plugin(self):
        """Every file a model's camera.h may ask for is installed, with the size it passes to the ISP."""
        for model, module in (("iPhone6,1", iphone6_1), ("iPod7,1", ipod7_1)):
            path = os.path.join(os.path.dirname(__file__), "..", "tools", "models", model, "camera.h")
            with open(path) as f:
                text = f.read()
            asked, size = {}, None
            for found in re.finditer(r'out_exact_len = (0x[0-9a-f]+)|"(\w+_setfile_\w+\.bin)"', text):
                if found[1]:
                    size = int(found[1], 16)
                else:
                    asked[found[2]] = size
            self.assertTrue(asked)
            self.assertEqual(asked, {name: size for name, _off, size, _sha in module.CAMERA_SETFILES}, model)

    def test_camera_scaler_patch_branches_land_where_they_should(self):
        kc, user, xfer, filt = self._camera()
        r = patches.iosurface_scaler(kc)
        self.assertEqual((r.status, r.note), ("applied", ""))
        new = {e.va: e.new for e in r.edits}
        self.assertEqual(len(new), len(r.edits))
        target = lambda va: va + 4 * (((new[va] & 0x3FFFFFF) ^ 0x2000000) - 0x2000000)  # noqa: E731
        cave = target(user + 0x40)
        self.assertEqual((target(filt), target(xfer)), (cave + 4 * cam.SEL4, cave + 4 * cam.SEL0))
        got = [target(cave + 4 * i) for i, w in enumerate(cam.ACCEL) if not isinstance(w, int)]
        self.assertEqual(got, [user + 0x48, user + 0x64, user + 0x7E4, user + 0x8C, user, filt + 4, user])
        self.assertEqual(new[0xFFFFFFF007800000 + 0x30 * 4 + 0x20], 0xFFFFFFFF)

    def test_camera_patches_refuse_other_code(self):
        self.assertEqual(patches.iosurface_scaler(self._camera(spoil=0x1060)[0]).status, "located")
        self.assertEqual(patches.iosurface_planes(self._kernel([0xD503201F])).status, "not_found")

    def test_camera_planes_patch_and_caves_do_not_overlap(self):
        kc = self._camera()[0]
        spans = []
        for fn in (patches.iosurface_planes, patches.iosurface_scaler):
            r = fn(kc)
            self.assertEqual(r.status, "applied")
            va = [e.va for e in r.edits if e.old == 0]
            spans.append((min(va), max(va) + 4))
        wifi = patches._cave_base(kc, "apple80211_ios6")
        spans.sort()
        self.assertLessEqual(spans[0][1], spans[1][0])
        self.assertLessEqual(spans[1][1], wifi)

    def test_capture_settings_drop_hdr_and_stabilisation(self):
        src = {"AVCaptureDevices": [{"Photo": {"HDR": True, "Width": 3264}, "hdrSupported": True,
                                     "p": {"SupportedStabilizationMethod": 2}}]}
        got = plistlib.loads(camera.capture_settings(plistlib.dumps(src)))
        self.assertEqual(got, {"AVCaptureDevices": [{"Photo": {"HDR": False, "Width": 3264},
                                                     "hdrSupported": False, "p": {}}]})

    def test_capture_settings_record_video_at_720p(self):
        def preset(w, h, rate):
            size = {"Width": w, "Height": h}
            return {"LiveSourceOptions": {"Capture": size, "Sensor": size, "Preview": {"Width": 1136}},
                    "VideoCompressionProperties": {"AverageBitRate": rate}}
        src = {"AVCaptureDevices": [{"AVCaptureSessionPresetHigh": preset(1920, 1080, 17),
                                     "AVCaptureSessionPreset1280x720": preset(1280, 720, 10)}]}
        got = plistlib.loads(camera.capture_settings(plistlib.dumps(src)))["AVCaptureDevices"][0]
        self.assertEqual(got["AVCaptureSessionPresetHigh"], preset(1280, 720, 10))

    def test_motion_loader_needs_the_firmware(self):
        with tempfile.TemporaryDirectory() as src, tempfile.TemporaryDirectory() as out:
            part, b = motion.Motion("chip.image"), Build("", out, src, src)
            with self.assertRaises(N0irError):
                part.add(b)
            for name in ("n0ir_oscar", part.firmware):
                with open(os.path.join(src, name), "wb") as f:
                    f.write(b"x")
            self.assertEqual(len(part.add(b)), 3)
            with open(os.path.join(out, motion.MOTION_JOB), "rb") as f:
                job = plistlib.load(f)
            self.assertTrue(job["KeepAlive"])
            self.assertNotIn("UserName", job)

    def test_cpu_speed_job_runs_as_root_at_boot(self):
        with tempfile.TemporaryDirectory() as helpers, tempfile.TemporaryDirectory() as out:
            self.assertEqual(power.CpuSpeed().add(Build("", out, helpers)), [])
            with open(os.path.join(helpers, "n0ir_clpc"), "wb") as f:
                f.write(b"tool")
            self.assertEqual(len(power.CpuSpeed().add(Build("", out, helpers))), 2)
            with open(os.path.join(out, power.CPU_SPEED_JOB), "rb") as f:
                job = plistlib.load(f)
            self.assertTrue(job["RunAtLoad"])
            self.assertNotIn("UserName", job)
            self.assertEqual(job["ProgramArguments"][0], "/usr/libexec/n0ir_clpc")

    def test_battery_gauge_runs_as_root_all_the_time(self):
        with tempfile.TemporaryDirectory() as programs, tempfile.TemporaryDirectory() as out:
            with open(os.path.join(programs, "n0ir_gauge"), "wb") as f:
                f.write(b"tool")
            self.assertEqual(len(power.BatteryGauge().add(Build("", out, programs=programs))), 2)
            with open(os.path.join(out, power.GAUGE_JOB), "rb") as f:
                job = plistlib.load(f)
            self.assertEqual(job["ProgramArguments"], ["/usr/libexec/n0ir_gauge", "-s"])
            self.assertTrue(job["RunAtLoad"] and job["KeepAlive"])
            self.assertNotIn("UserName", job)

    def _words(self, code):
        return KernelCache(build_macho([
            ("__TEXT_EXEC", 0xFFFFFFF007000000, bytes(0x4000)),
            ("__PLK_TEXT_EXEC", 0xFFFFFFF006000000, struct.pack("<%dI" % len(code), *code).ljust(0x4000, b"\0"))]))

    def test_thermal_limits_are_out_of_reach(self):
        """A limit at or below the level we publish locks the screen or closes apps (tools/device/system/n0ir_thermal.c)."""
        with open(os.path.join(os.path.dirname(__file__), "..", "tools", "device", "system", "n0ir_thermal.c")) as f:
            src = f.read()
        num = lambda name: int(re.search(rf"#define {name}\s+(\d+)", src)[1])
        self.assertGreater(num("NEVER"), num("NO_LIGHT"))
        self.assertIn("== 5 ? NO_LIGHT : NEVER", src)
        self.assertIn("{1, 2, 3, 4, 5, 6, 7, 9, 8}", src)          # 8 marks the table valid: last

        self.assertEqual(num("READY"), 11)
        self.assertIn("LevelForBehavior(10) != READY", src)        # read back, or one bad boot turns the light off for good

    def test_hotspot_service_needs_no_name_lookup(self):
        """Looking up "localhost" waits for mDNSResponder, which can wait for wifid and that for the hotspot service."""
        stock = {"Label": "x", "Sockets": {"Listeners": {"SockNodeName": "localhost", "SockServiceName": "8021"}}}
        job = plistlib.loads(ios6.ftp_proxy_job(plistlib.dumps(stock)))
        self.assertEqual(job["Sockets"]["Listeners"], {"SockNodeName": "127.0.0.1", "SockServiceName": "8021"})

    def test_file_protection_is_accepted_in_one_place(self):
        words = [0xD503201F, 0xD503201F, 0x94000001, 0x37380040, 0x528005B7, 0x1400007D]   # bl; tbnz w0, #7; mov w23, #ENOTSUP; b
        r = patches.file_protection_accept(self._words(words))
        self.assertEqual((r.status, [e.new for e in r.edits]), ("applied", [0x52800017]))
        self.assertEqual(patches.file_protection_accept(self._words(words * 2)).status, "located")
        self.assertEqual(patches.file_protection_accept(self._words(words[:2] + words[3:])).status, "not_found")

    def test_video_plugins_are_optional(self):
        with tempfile.TemporaryDirectory() as helpers, tempfile.TemporaryDirectory() as out:
            self.assertEqual(camera.Video().add(Build("", out, helpers)), [])
            for rel, _what, _script in camera.VIDEO_PLUGINS:
                with open(os.path.join(helpers, os.path.basename(rel)), "wb") as f:
                    f.write(b"plugin")
            self.assertEqual(camera.Video().add(Build("", out, helpers)), [v[0] for v in camera.VIDEO_PLUGINS])
            self.assertTrue(all(os.path.isfile(os.path.join(out, v[0])) for v in camera.VIDEO_PLUGINS))

    def test_wifi_patch_refuses_other_code(self):
        last = max(range(len(wlan.EDITS)), key=lambda i: wlan.EDITS[i][0])
        self.assertEqual(patches.apple80211_ios6(self._wlan(spoil=last)[0]).status, "located")

    def _sendright(self, *rows):
        code = 0xFFFFFFF006000000
        data = b"".join(struct.pack("<6Q", *r) for r in rows)
        return patches.iosurface_sendright(KernelCache(build_macho([
            ("__PLK_TEXT_EXEC", code, bytes(0x100)), ("__PLK_DATA_CONST", 0xFFFFFFF007000000, data)])))

    def test_sendright_relaxes_only_the_output_size(self):
        r = self._sendright((0,) * 6, (0, 0xFFFFFFF006000010, 0, 2, 0, 0x3C8))
        self.assertEqual([(e.va, e.old, e.new) for e in r.edits],
                         [(0xFFFFFFF007000058, 0x3C8, 0xFFFFFFFF)])

    def test_sendright_needs_one_real_method_row(self):
        row = (0, 0xFFFFFFF006000010, 0, 2, 0, 0x3C8)
        self.assertEqual(self._sendright((0, 0x1234, 0, 2, 0, 0x3C8)).status, "not_found")
        self.assertEqual(self._sendright(row, row).status, "located")


if __name__ == "__main__":
    unittest.main()
