# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""tools/device/tweaks/n0ir_tweakfix.c, built for this computer and run on small hand-made libraries."""
import hashlib
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import unittest

from n0ir import ios6

HERE = os.path.dirname(os.path.abspath(__file__))
WAS = bytes.fromhex("382d0ed3002c07d0a0690099")
NOW = bytes.fromhex("a07a4c2808d1c046a0690099")


def signature(code: bytes) -> bytes:
    pages = [hashlib.sha1(code[i:i + 4096]).digest() for i in range(0, len(code), 4096)]
    cd = struct.pack(">9I4BI", 0xFADE0C02, 44 + 20 * len(pages), 0x20001, 0, 44, 44, 0, len(pages), len(code), 20, 1, 0, 12, 0)
    cd += b"".join(pages)
    return struct.pack(">5I", 0xFADE0CC0, 20 + len(cd), 1, 0, 20) + cd


def library(link_at: int, text: bytes = b"", filetype: int = 6, magic: int = 0xFEEDFACE) -> bytes:
    """__TEXT, __DATA and a signed __LINKEDIT, whose address is `link_at`."""
    sig_len = len(signature(bytes(0x3000)))

    def segment(name, va, size, off, filesize):
        return struct.pack("<2I16s8I", 1, 56, name, va, size, off, filesize, 7, 7, 0, 0)
    cmds = (segment(b"__TEXT", 0, 0x2000, 0, 0x2000) + segment(b"__DATA", 0x2000, 0x1000, 0x2000, 0x1000)
            + segment(b"__LINKEDIT", link_at, 0x1000, 0x3000, sig_len) + struct.pack("<4I", 0x1D, 16, 0x3000, sig_len))
    code = struct.pack("<7I", magic, 12, 9, filetype, 4, len(cmds), 0) + cmds
    code = (code.ljust(0x1000, b"\0") + text).ljust(0x3000, b"\0")
    return code + signature(code)


def unsigned_program() -> bytes:
    """A program as iOS 6 packages have them: no signature, and a last page that is not full."""
    def segment(name, va, size, off, filesize, sections=b""):
        return struct.pack("<2I16s8I", 1, 56 + len(sections), name, va, size, off, filesize, 7, 7, len(sections) // 68, 0) + sections
    text = struct.pack("<16s16s9I", b"__text", b"__TEXT", 0x1800, 0x100, 0x800, 2, 0, 0, 0, 0, 0)
    cmds = segment(b"__TEXT", 0x1000, 0x2000, 0, 0x2000, text) + segment(b"__LINKEDIT", 0x3000, 0x1000, 0x2000, 0x233)
    code = struct.pack("<7I", 0xFEEDFACE, 12, 6, 2, 2, len(cmds), 0) + cmds
    return code.ljust(0x2233, b"\1").replace(b"\1" * (0x800 - len(code)), bytes(0x800 - len(code)), 1)


def fat(*slices: bytes) -> bytes:
    out, off = struct.pack(">2I", 0xCAFEBABE, len(slices)), 0x4000
    for s in slices:
        out += struct.pack(">5I", 12, 9, off, len(s), 14)
        off += 0x4000
    return b"".join([out.ljust(0x4000, b"\0")] + [s.ljust(0x4000, b"\0") for s in slices])


def hooks() -> tuple[bytes, bytes]:
    """Substrate's routine that puts a changed page in place, and ours."""
    with open(os.path.join(HERE, "../tools/device/tweaks/n0ir_tweakfix.c")) as f:
        source = f.read()
    was, now = (bytes(int(x, 16) for x in re.findall(r"0x(..)", re.search(name + r"\[\] = \{(.*?)\}", source, re.S)[1]))
                for name in ("by_file", "by_memory"))
    return was, now


class Converter(unittest.TestCase):
    """The converter of one model."""
    model = "iPod7,1"

    @classmethod
    def setUpClass(cls):
        cls.tools = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.tools)
        cls.exe = os.path.join(cls.tools, "tweakfix")
        linux = [] if sys.platform == "darwin" else ["-DN0IR_OPENSSL"]
        subprocess.run(["cc", *linux, "-Wno-deprecated-declarations", "-fsanitize=address,undefined", "-fno-sanitize-recover",
                        "-I", os.path.join(HERE, "../tools/models", cls.model),
                        os.path.join(HERE, "../tools/device/tweaks/n0ir_tweakfix.c"), "-o", cls.exe, *(["-lcrypto"] if linux else [])], check=True, capture_output=True)

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)

    def convert(self, name: str, data: bytes, rc: int = 0) -> bytes:
        path = os.path.join(self.dir, name)
        with open(path, "wb") as f:
            f.write(data)
        os.chmod(path, 0o755)
        r = subprocess.run([self.exe, self.dir], capture_output=True, text=True)
        self.assertEqual(r.returncode, rc, r.stdout + r.stderr)
        self.assertEqual(os.listdir(self.dir), [name])
        self.assertEqual(os.stat(path).st_mode & 0o7777, 0o755)
        with open(path, "rb") as f:
            return f.read()

    def check_signature(self, code: bytes, was: bytes) -> None:
        """Every page hash and the lengths in the headers are right, and the program itself is the same."""
        cmds = 28 + struct.unpack_from("<I", was, 20)[0]
        self.assertEqual(struct.unpack_from("<2I", code, 16), (3, cmds - 28 + 16))
        kind, size, at, room = struct.unpack_from("<4I", code, cmds)
        self.assertEqual((kind, size, at, at + room), (0x1D, 16, 0x2240, len(code)))
        self.assertEqual(code[cmds + 16:0x2233], was[cmds + 16:0x2233])
        link = cmds - 56
        self.assertEqual(struct.unpack_from("<I", code, link + 36)[0], len(code) - 0x2000)
        magic, total, blobs, _, cd_at, slot, req_at = struct.unpack_from(">7I", code, at)
        self.assertEqual((magic, blobs, slot), (0xFADE0CC0, 2, 2))
        self.assertLessEqual(total, room)
        cd = code[at + cd_at:at + req_at]
        _, length, _, flags, hashes, _, special, pages, limit = struct.unpack_from(">9I", cd)
        self.assertEqual((length, flags, special, pages, limit), (len(cd), 2, 2, 3, at))
        for i in range(pages):
            self.assertEqual(cd[hashes + 20 * i:hashes + 20 * i + 20], hashlib.sha1(code[i * 4096:min((i + 1) * 4096, limit)]).digest())
        self.assertEqual(cd[hashes - 40:hashes - 20], hashlib.sha1(code[at + req_at:at + total]).digest())


class TestTweakfix(Converter):
    def test_an_old_library_is_converted_and_its_signature_fits(self):
        got = self.convert("a.dylib", library(0x3000))
        self.assertEqual(got, library(0x4000))
        self.assertEqual(got[:0x3000], ios6.realign_linkedit_16k(library(0x3000))[:0x3000])

    def test_a_good_library_and_other_files_are_not_touched(self):
        for data in (library(0x4000), library(0x3000, filetype=2), library(0x3000, magic=0xFEEDFACF), b"#!/bin/sh\n" * 9, b""):
            self.assertEqual(self.convert("a", data), data)

    def test_a_program_without_a_signature_gets_one(self):
        got = self.convert("tool", unsigned_program())
        self.check_signature(got, unsigned_program())
        self.assertEqual(self.convert("tool", got), got)

    def test_so_does_one_in_a_universal_file(self):
        got = self.convert("tool", fat(unsigned_program(), library(0x3000, filetype=2)))
        parts = [struct.unpack_from(">5I", got, 8 + 20 * i) for i in range(2)]
        self.assertEqual([p[2] % 0x4000 for p in parts], [0, 0])
        self.check_signature(got[parts[0][2]:parts[0][2] + parts[0][3]], unsigned_program())
        self.assertEqual(got[parts[1][2]:parts[1][2] + parts[1][3]], library(0x3000, filetype=2))

    def test_a_program_without_room_for_a_signature_is_left_alone(self):
        full = bytearray(unsigned_program())
        full[28 + struct.unpack_from("<I", full, 20)[0] + 4] = 1
        self.assertEqual(self.convert("tool", bytes(full)), bytes(full))

    def test_objective_c_lists_are_moved_to_where_ios_6_looks(self):
        def made(name, section):
            sect = struct.pack("<16s16s9I", section, name, 0x2000, 8, 0x2000, 2, 0, 0, 0, 0, 0)
            cmds = struct.pack("<2I16s8I", 1, 56 + 68, name, 0x2000, 0x1000, 0x2000, 0x1000, 3, 3, 1, 0) + sect
            sig = len(signature(bytes(0x3000)))
            cmds += struct.pack("<2I16s8I", 1, 56, b"__LINKEDIT", 0x4000, 0x1000, 0x3000, sig, 1, 1, 0, 0) + struct.pack("<4I", 0x1D, 16, 0x3000, sig)
            code = (struct.pack("<7I", 0xFEEDFACE, 12, 9, 6, 3, len(cmds), 0) + cmds).ljust(0x3000, b"\0")
            return code + signature(code)
        self.assertEqual(self.convert("a.dylib", made(b"__DATA_CONST", b"__objc_imageinfo")), made(b"__DATA", b"__objc_imageinfo"))
        plain = made(b"__DATA_CONST", b"__const")
        self.assertEqual(self.convert("a.dylib", plain), plain)

    def test_every_part_of_a_universal_file_is_converted(self):
        got = self.convert("a.dylib", fat(library(0x3000), library(0x4000), library(0x3000)))
        self.assertEqual(got, fat(library(0x4000), library(0x4000), library(0x4000)))

    def test_incomplete_files_are_left_alone(self):
        whole = library(0x3000)
        for size in (30, 200, 0x1000, 0x2FFF, len(whole) - 1):
            self.assertEqual(self.convert("a.dylib", whole[:size], 1), whole[:size])
        cut = fat(whole, whole)[:0x9000]
        self.assertEqual(self.convert("a.dylib", cut, 1), cut)

    def test_nonsense_in_the_headers_does_not_crash_it(self):
        for kind, whole in (("dylib", library(0x3000)), ("tool", unsigned_program()), ("fat", fat(unsigned_program()))):
            for at in list(range(4, 28 + 3 * 56 + 16, 4)) + list(range(0x3000, 0x3000 + 64, 4)):
                for bad in (b"\xff\xff\xff\xff", b"\0\0\0\0", b"\xf0\xff\xff\x7f"):
                    with open(os.path.join(self.dir, f"{at:x}-{bad.hex()}.{kind}"), "wb") as f:
                        f.write(whole[:at] + bad + whole[at + 4:])
        r = subprocess.run([self.exe, self.dir], capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stderr), (1, ""), "some are broken, none may stop it")

    @unittest.skipUnless(sys.platform == "darwin", "only the device watches its folders")
    def test_watching_converts_what_arrives_later(self):
        folder = os.path.join(self.dir, "Library/MobileSubstrate/DynamicLibraries")       # does not exist yet
        p = subprocess.Popen([self.exe, "--watch", folder], stdout=subprocess.PIPE)
        self.addCleanup(lambda: (p.kill(), p.wait(), p.stdout.close()))
        time.sleep(0.3)
        for name in ("first", "second"):
            os.makedirs(folder, exist_ok=True)
            with open(os.path.join(folder, name), "wb") as f:
                f.write(library(0x3000))
            self.assertIn(name.encode() + b": converted", p.stdout.readline())
            with open(os.path.join(folder, name), "rb") as f:
                self.assertEqual(f.read(), library(0x4000))

    def test_substrate_skips_only_what_was_not_converted(self):
        got = self.convert("SubstrateLoader.dylib", library(0x4000, b"\1\2" + WAS))
        self.assertEqual(got, library(0x4000, b"\1\2" + NOW))
        self.assertEqual(self.convert("SubstrateLoader.dylib", got), got)
        os.remove(os.path.join(self.dir, "SubstrateLoader.dylib"))
        self.assertEqual(self.convert("other.dylib", library(0x4000, WAS)), library(0x4000, WAS))

    def test_substrate_writes_its_library_where_it_can_be_loaded(self):
        data = library(0x4000, b"\0TMPDIR\0%s/x\0/tmp\0")
        self.assertEqual(self.convert("CydiaSubstrate", data), library(0x4000, b"\0N0TDIR\0%s/x\0/n0t\0"))

    def test_substrate_hooks_in_memory(self):
        """It wrote and loaded a library for every hook, which held up the disk for 10 to 15 s of every start."""
        was, now = hooks()
        self.assertEqual(len(was), len(now))
        names, moved = b"\0TMPDIR\0%s/x\0/tmp\0", b"\0N0TDIR\0%s/x\0/n0t\0"
        got = self.convert("CydiaSubstrate", library(0x4000, names + was))
        self.assertEqual(got, library(0x4000, moved + now))
        self.assertEqual(self.convert("CydiaSubstrate", got), got)
        self.assertEqual(self.convert("CydiaSubstrate", library(0x4000, moved + was)), got, "converted before this edit existed")

    def test_the_64_bit_part_of_a_program_is_hidden(self):
        def label(data, cpu):
            return data[:28] + struct.pack(">I", cpu) + data[32:]
        for kind, hidden in ((2, 0x7F00000C), (6, 0x0100000C)):
            data = fat(library(0x4000, filetype=kind), library(0x4000, magic=0xFEEDFACF, filetype=kind))
            self.assertEqual(self.convert("a", label(data, 0x0100000C)), label(data, hidden))

    def test_an_unknown_substrate_is_left_alone(self):
        data = library(0x4000, b"something else")
        self.assertEqual(self.convert("SubstrateLoader.dylib", data, 1), data)


class TestWith4KbPages(Converter):
    """iOS 6's libraries fit as they are; what the kernel and iOS 6 need stays."""
    model = "iPhone6,1"

    def test_libraries_and_the_loaders_check_are_left_alone(self):
        for data in (library(0x3000), library(0x4000), fat(library(0x3000), library(0x3000))):
            self.assertEqual(self.convert("a.dylib", data), data)
        os.remove(os.path.join(self.dir, "a.dylib"))
        for text in (WAS, b"another version"):
            self.assertEqual(self.convert("SubstrateLoader.dylib", library(0x3000, text)), library(0x3000, text))

    def test_programs_still_get_a_signature(self):
        got = self.convert("tool", fat(unsigned_program(), library(0x3000, filetype=2)))
        parts = [struct.unpack_from(">5I", got, 8 + 20 * i) for i in range(2)]
        self.assertEqual([(p[2] % 0x4000, p[4]) for p in parts], [(0, 14), (0, 14)])
        code = got[parts[0][2]:parts[0][2] + parts[0][3]]
        self.check_signature(code, unsigned_program())
        link = 28 + struct.unpack_from("<I", unsigned_program(), 20)[0] - 56
        self.assertEqual(struct.unpack_from("<I", code, link + 28)[0], 0x1000)

    def test_substrates_hooks_and_64_bit_programs_are_still_changed(self):
        names, moved = b"\0TMPDIR\0%s/x\0/tmp\0", b"\0N0TDIR\0%s/x\0/n0t\0"
        was, now = hooks()
        self.assertEqual(self.convert("CydiaSubstrate", library(0x3000, names + was)), library(0x3000, moved + now))
        os.remove(os.path.join(self.dir, "CydiaSubstrate"))
        both = bytearray(fat(library(0x3000, filetype=2), library(0x3000, magic=0xFEEDFACF, filetype=2)))
        both[28:32] = struct.pack(">I", 0x0100000C)
        got = self.convert("tool", bytes(both))
        self.assertEqual((got[28:32], got[32:]), (struct.pack(">I", 0x7F00000C), bytes(both[32:])))


if __name__ == "__main__":
    unittest.main()
