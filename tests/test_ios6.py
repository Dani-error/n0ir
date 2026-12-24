# n0ir - checkm8/PongoOS boot framework for the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Tests for the iOS 6 userland recipe (n0ir/ios6.py). No Apple files needed."""
import os
import plistlib
import re
import shutil
import struct
import tempfile
import unittest
from unittest import mock

from n0ir import images, ios6
from n0ir.errors import N0irError
from n0ir.kernel import KernelCache
from n0ir.kernel import patches

from ._fixtures import build_macho


def edit(off, old, new):
    return ios6.ByteEdit(off, new, (ios6.digest(old),))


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
    def test_edits_are_in_range_sorted_and_disjoint(self):
        for rel, (size, edits) in ios6.load_edits().items():
            end = 0
            for e in edits:
                self.assertGreaterEqual(e.off, end, rel)
                self.assertTrue(e.new and e.old, rel)
                end = e.off + len(e.new)
            self.assertLessEqual(end, size, rel)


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

    def __call__(self, cmd, stdin):
        m = re.match(r"cat (\S+) 2>/dev/null$", cmd)
        if m:
            return (0, self.files[m[1]]) if m[1] in self.files else (1, b"")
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
        raise AssertionError(cmd)


class TestLive(Tmp):
    def live(self, cache):
        self.file("tree/etc/a", b"new")
        self.file("tree/" + ios6.CACHE, b"")
        self.file("h/n0ir_poke", b"p")
        self.file("h/n0ir_stackshot", b"s")
        self.file("h/n0ir_prof", b"r")
        for name in ("n0ir_gltest", "n0ir_catest", "n0ir_ioreg", "n0ir_chroot"):
            self.file("h/" + name, b"x")
        dev = Device({"/" + ios6.CACHE: cache, "/etc/a": b"old"})
        long_old, long_new = b"L" * 70, b"M" * 70
        recipe = {ios6.CACHE: (100, [edit(2, b"AA", b"xx"), edit(10, long_old, long_new)])}
        patcher = mock.patch.object(ios6, "load_edits", return_value=recipe)
        patcher.start()
        self.addCleanup(patcher.stop)
        return dev, ios6.Live(os.path.join(self.dir, "tree"), "", os.path.join(self.dir, "h"),
                              runner=dev)

    def test_check_reports_without_writing(self):
        cache = b"..AA......" + b"L" * 70 + b"." * 20
        dev, live = self.live(cache)
        before = dict(dev.files)
        self.assertEqual(live.sync(write=False), 3)
        self.assertEqual(dev.files, before)

    def test_apply_then_check_is_clean(self):
        dev, live = self.live(b"..AA......" + b"L" * 70 + b"." * 20)
        self.assertEqual(live.sync(write=True), 0)
        self.assertEqual(dev.files["/etc/a"], b"new")
        self.assertEqual(dev.files["/" + ios6.CACHE], b"..xx......" + b"M" * 70 + b"." * 20)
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
        self.assertTrue(images.ios6_boot_args("disk0s2").startswith("-v "))
        self.assertNotIn("-v", images.ios6_boot_args("disk0s2", verbose=False).split())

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


if __name__ == "__main__":
    unittest.main()
