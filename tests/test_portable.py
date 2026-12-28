# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""What replaces macOS's own tools: reading disk images, signing, and building the device's programs."""
import contextlib
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from n0ir import devices, devicetools, hfs, roots, sign, sources
from n0ir.errors import N0irError

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAC = sys.platform == "darwin"


RIGHTS = os.path.join(ROOT, "tools", "device", "entitlements", "debug.plist")


def library(kind: int = 6) -> bytes:
    """A 32-bit library (or program: 2) with the parts a signature needs, unsigned."""
    text = struct.pack("<II16sIIIIIIII", 1, 56, b"__TEXT", 0, 0x4000, 0, 0x4000, 5, 5, 0, 0)
    link = struct.pack("<II16sIIIIIIII", 1, 56, b"__LINKEDIT", 0x4000, 0x4000, 0x4000, 0x105, 1, 1, 0, 0)
    ident = struct.pack("<IIIIII", 0xD, 24 + 24, 24, 0, 0x10000, 0x10000) + b"/usr/lib/libt.dylib".ljust(24, b"\0")
    uuid = struct.pack("<II", 0x1B, 24) + bytes(range(16))
    version = struct.pack("<IIII", 0x25, 16, 0x60000, 0x60000)
    commands = text + link + ident + uuid + version
    head = struct.pack("<IIIIIII", 0xFEEDFACE, 12, 11, kind, 5, len(commands), 0x85) + commands
    return head.ljust(0x4000, b"\0") + bytes(i * 7 & 255 for i in range(0x105))


class TestSigning(unittest.TestCase):
    def test_signing_twice_or_taking_it_off_changes_nothing_else(self):
        once = sign.signed(library(), "libt")
        self.assertEqual(sign.signed(once, "libt"), once)
        self.assertEqual(bytes(sign.unsigned(once))[0x4000:0x4105], library()[0x4000:])
        self.assertEqual(sign.unsigned(library()), library())

    @unittest.skipUnless(MAC and shutil.which("codesign"), "needs macOS")
    def test_codesign_makes_the_same(self):
        with open(RIGHTS, "rb") as f:
            rights = f.read()
        # The names differ in length, because the padding depends on it.
        for name, kind, given in (("libt.dylib", 6, None), ("prog", 2, None), *(("prog" + "x" * n, 2, rights) for n in range(8))):
            with self.subTest(name), tempfile.TemporaryDirectory() as d:
                theirs, ours = (os.path.join(d, n, name) for n in "ab")
                for path in (theirs, ours):
                    os.mkdir(os.path.dirname(path))
                    with open(path, "wb") as f:
                        f.write(library(kind))
                subprocess.run(["codesign", "-f", "-s", "-", *(["--entitlements", RIGHTS] if given else []), theirs],
                               check=True, capture_output=True)
                sign.sign(ours, given)
                subprocess.run(["codesign", "-v", "--strict", ours], check=True, capture_output=True)
                with open(theirs, "rb") as a, open(ours, "rb") as b:
                    self.assertEqual(a.read(), b.read())

    def test_one_architecture_of_a_fat_file(self):
        fat = struct.pack(">II5I5I", 0xCAFEBABE, 2, 12, 11, 64, 3, 0, 0x100000C, 0, 80, 4, 0).ljust(64, b"\0") + b"old".ljust(16, b"\0") + b"new!"
        self.assertEqual(sign.thin(fat, 0x100000C), b"new!")
        with self.assertRaises(N0irError):
            sign.thin(fat, 7)


@unittest.skipUnless(MAC and shutil.which("hdiutil"), "makes its images with macOS")
class TestImages(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.src = os.path.join(self.dir, "src")
        os.makedirs(f"{self.src}/usr/local/bin")
        os.makedirs(f"{self.src}/many")
        self.big = b"".join(struct.pack("<I", i * 2654435761 & 0xFFFFFFFF) for i in range(200000))
        for name, data in (("usr/local/bin/prog", self.big), ("usr/empty", b""), ("text", b"hello " * 5000),
                           *((f"many/{i:04}", b"%d" % i) for i in range(600))):
            with open(os.path.join(self.src, name), "wb") as f:
                f.write(data)
        os.chmod(f"{self.src}/usr/local/bin/prog", 0o711)
        os.symlink("../usr/empty", f"{self.src}/many/link")
        os.utime(f"{self.src}/text", (1366881062, 1366881062))

    def image(self, kind: str) -> str:
        out = os.path.join(self.dir, f"{kind}.dmg")
        subprocess.run(["hdiutil", "create", "-quiet", "-fs", "HFS+", "-format", kind, "-srcfolder", self.src, "-ov", out],
                       check=True, capture_output=True)
        return out

    def test_the_files_come_out_as_they_went_in(self):
        out = os.path.join(self.dir, "out")
        with contextlib.closing(hfs.Image(self.image("UDZO"))) as image:
            hfs.Volume(image).extract(out)
        for base, _, names in os.walk(self.src):
            for name in names:
                a = os.path.join(base, name)
                b = os.path.join(out, os.path.relpath(a, self.src))
                if os.path.islink(a):
                    self.assertEqual(os.readlink(a), os.readlink(b))
                    continue
                with open(a, "rb") as f, open(b, "rb") as g:
                    self.assertEqual(f.read(), g.read(), name)
                self.assertEqual(os.stat(a).st_mode, os.stat(b).st_mode)
                self.assertEqual(int(os.stat(a).st_mtime), int(os.stat(b).st_mtime))
        os.chmod(f"{out}/many", 0o333)
        hfs.remove(out)
        self.assertFalse(os.path.exists(out))

    def test_only_some_files(self):
        with mock.patch.dict(os.environ, {"N0IR_PORTABLE": "1", "N0IR_HOME": self.dir}):
            with sources.mounted(self.image("UDZO"), only=("usr/local", "text")) as root:
                self.assertEqual(sorted(os.listdir(root)), ["text", "usr"])
                self.assertEqual(os.listdir(f"{root}/usr"), ["local"])
            self.assertFalse(os.path.exists(root))

    def test_replacing_a_file(self):
        raw = os.path.join(self.dir, "raw")
        subprocess.run(["hdiutil", "create", "-quiet", "-layout", "NONE", "-fs", "HFS+", "-format", "UDTO", "-srcfolder", self.src, "-ov", raw],
                       check=True, capture_output=True)
        raw += ".cdr"
        new = self.big[::-1][:300001]
        hfs.replace(raw, "usr/local/bin/prog", new)
        with contextlib.closing(hfs.Image(raw)) as image:
            volume = hfs.Volume(image)
            entry = volume.entry("usr/local/bin/prog")
            self.assertEqual((volume.read(entry), entry.mode & 0o7777), (new, 0o755))
            self.assertEqual(volume.read(volume.entry("text")), b"hello " * 5000)
        disk = subprocess.run(["hdiutil", "attach", "-nomount", "-readonly", "-imagekey", "diskimage-class=CRawDiskImage", raw],
                              check=True, capture_output=True, text=True).stdout.split()[0]
        try:
            check = subprocess.run(["fsck_hfs", "-n", "-f", disk], capture_output=True, text=True)
        finally:
            subprocess.run(["hdiutil", "detach", disk], capture_output=True)
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
        with self.assertRaises(N0irError):
            hfs.replace(raw, "usr/local/bin/prog", bytes(200 << 20))


class TestPrograms(unittest.TestCase):
    """Which compiler builds the device's programs, and when again."""

    def build(self, folder: str, memory: sources.Memory, xcode: bool, model: str = "iPod7,1") -> list[tuple[str, dict | None]]:
        ran = []

        def script(what, *argv, env=None):
            ran.append((os.path.basename(argv[0]), env))
            for name in {"build_device.sh": ["n0ir_ui"], "build_model.sh": ["n0ir_wifiloader"],
                         "build_video_encoder.sh": ["H264H2.videoencoder"],
                         "build_video_decoder.sh": ["H264H2.videodecoder"]}[ran[-1][0]]:
                with open(os.path.join(argv[-1], name), "wb"):
                    pass

        with mock.patch.object(devicetools, "script", script), mock.patch.object(devicetools, "xcode", return_value=xcode), \
                mock.patch.dict(os.environ, {"N0IR_LD": sys.executable}):
            devicetools.build(folder, "/ffmpeg.tar.xz", memory, model=model, programs=f"{folder}/{model}")
        return ran

    def test_with_and_without_xcode(self):
        with tempfile.TemporaryDirectory() as d:
            memory = sources.Memory(f"{d}/m.json")
            everything = ["build_device.sh", "build_video_encoder.sh", "build_video_decoder.sh", "build_model.sh"]
            self.assertEqual(self.build(d, memory, True), [(n, None) for n in everything])
            self.assertEqual(self.build(d, memory, True), [])
            self.assertEqual(self.build(d, memory, True, "iPhone6,1"), [("build_model.sh", None)])
            ran = self.build(d, memory, False)
            self.assertEqual([n for n, _ in ran], everything)
            self.assertTrue(all(e["N0IR_PORTABLE"] == "1" and e["N0IR_LD"] == sys.executable for _, e in ran))
            os.remove(f"{d}/H264H2.videodecoder")
            self.assertEqual([n for n, _ in self.build(d, memory, False)], ["build_video_decoder.sh"])

    def test_every_model_has_its_folder_in_tools(self):
        names = set()
        for device in devices.ALL:
            folder = os.path.join(ROOT, "tools", "models", device.product_type)
            with open(os.path.join(folder, "model.h")) as f:
                values = dict(line.split()[1:3] for line in f if line.startswith("#define"))
            names.add(tuple(values))
            self.assertEqual(int(values["PROGRAM_PAGE_SIZE"].rstrip("u"), 16), device.page_size, device.product_type)
            with open(os.path.join(folder, "programs")) as f:
                programs = set(f.read().split())
            self.assertIn("tweaks", programs, "every model can have the jailbreak")
            kinds = {type(p).__name__ for p in device.parts}
            for part, program in (("CpuSpeed", "cpu_speed"), ("Wifi", "wifi"), ("Gpu", "gpu"), ("Camera", "camera"), ("Thermal", "thermal"),
                                  ("BluetoothAudio", "bluetooth_audio")):
                self.assertEqual(part in kinds, program in programs, f"{device.product_type}: {program}")
            calibrated = any(getattr(p, "calibrated", False) for p in device.parts)
            self.assertEqual(calibrated, "bluetooth_calibration" in programs, device.product_type)
        self.assertEqual(len(names), 1, "every model.h defines the same names")

    def test_the_linker_is_not_downloaded_without_asking(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"N0IR_HOME": d}), contextlib.redirect_stdout(None), \
                mock.patch.object(devicetools, "script") as script, mock.patch.object(devicetools.console, "ask", return_value=False):
            os.environ.pop("N0IR_LD", None)
            with self.assertRaises(N0irError):
                devicetools._linker(False)
            script.assert_not_called()


class TestCertificates(unittest.TestCase):
    def test_the_list_of_a_linux_computer(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"N0IR_PORTABLE": "1"}):
            path = f"{d}/certs"
            with open(path, "w", encoding="utf-8") as f:
                f.write("# a comment\n-----BEGIN CERTIFICATE-----\nAAEC\n-----END CERTIFICATE-----\n" * 60)
            with mock.patch.object(roots, "LINUX", (f"{d}/none", path)):
                self.assertEqual(roots.system_roots(), [b"\0\1\2"] * 60)
            with mock.patch.object(roots, "LINUX", (f"{d}/none",)), self.assertRaises(N0irError):
                roots.system_roots()


HARNESS = """
#define main installer_main
#include "%s"
#undef main
int main(int argc, char **argv) {
    int s = listen_on(0);
    struct sockaddr_in a;
    socklen_t n = sizeof a;
    getsockname(s, (struct sockaddr *)&a, &n);
    printf("%%d\\n", ntohs(a.sin_port));
    fflush(stdout);
    introduce((void *)(intptr_t)s);
}
"""


@unittest.skipUnless(MAC and shutil.which("cc"), "needs a Mac with a C compiler")
class TestIntroduction(unittest.TestCase):
    """The installer's answer to Linux's usbmuxd."""

    def test_only_usbmuxd_gets_an_answer(self):
        with tempfile.TemporaryDirectory() as d:
            with open(f"{d}/t.c", "w", encoding="utf-8") as f:
                f.write(HARNESS % os.path.join(ROOT, "tools/device/installer/installer.c"))
            subprocess.run(["cc", "-w", f"{d}/t.c", "-o", f"{d}/t", "-framework", "CoreFoundation"], check=True)
            with subprocess.Popen([f"{d}/t"], stdout=subprocess.PIPE, text=True) as p:
                try:
                    port = int(p.stdout.readline())

                    def ask(who: str) -> bytes:
                        text = f"<plist><dict><key>Label</key><string>{who}</string><key>Request</key><string>QueryType</string></dict></plist>".encode()
                        with contextlib.suppress(ConnectionResetError), \
                                socket.create_connection(("127.0.0.1", port), timeout=5) as s:
                            s.sendall(struct.pack(">I", len(text)) + text)
                            head = s.recv(4, socket.MSG_WAITALL)
                            return s.recv(struct.unpack(">I", head)[0], socket.MSG_WAITALL) if head else b""
                        return b""
                    self.assertEqual(ask("iTunes"), b"")
                    self.assertIn(b"<string>com.apple.mobile.restored</string>", ask("usbmuxd"))
                    self.assertEqual(ask("x" * 5000), b"")
                    self.assertIn(b"QueryType", ask("usbmuxd"))
                finally:
                    p.kill()


if __name__ == "__main__":
    unittest.main()
