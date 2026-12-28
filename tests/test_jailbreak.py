# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
import hashlib
import io
import os
import plistlib
import shutil
import sqlite3
import subprocess
import tarfile
import tempfile
import unittest
from unittest import mock

from n0ir import ios6, jailbreak, roots, sources
from n0ir.errors import N0irError


def deb(name: str, files, scripts=()) -> bytes:
    """files: (path, contents or None for a folder or "->target", mode)"""
    def pack(entries):
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode="w:gz") as tar:
            for path, data, mode in entries:
                ti = tarfile.TarInfo("./" + path)
                ti.mode, ti.uid = mode, 0
                if data is None:
                    ti.type = tarfile.DIRTYPE
                elif isinstance(data, str):
                    ti.type, ti.linkname = tarfile.SYMTYPE, data[2:]
                else:
                    ti.size = len(data)
                tar.addfile(ti, io.BytesIO(data) if isinstance(data, bytes) else None)
        return out.getvalue()
    control = [("control", f"Package: {name}\nVersion: 1\nArchitecture: iphoneos-arm\n".encode(), 0o644), *scripts]
    out = b"!<arch>\n"
    for part, data in (("debian-binary", b"2.0\n"), ("control.tar.gz", pack(control)), ("data.tar.gz", pack(files))):
        out += f"{part:<16}{0:<12}{0:<6}{0:<6}{100644:<8}{len(data):<10}`\n".encode() + data + b"\n" * (len(data) % 2)
    return out


class TestPackages(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)

    def write(self, rel, data):
        path = os.path.join(self.dir, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
        return path

    def test_ssh_files_come_out_of_the_packages(self):
        own = [r for r in ios6.SSH_FILES if "ssh" in r or "crypto" in r]
        rest = [r for r in ios6.SSH_FILES if r not in own]
        self.write("own/openssh.deb", deb("openssh", [(r, b"ssh", 0o755) for r in own] + [("etc/moduli", b"no", 0o644)]))
        bash = self.write("bash.deb", deb("bash", [(r, "->bash" if r == "bin/sh" else b"tool", 0o555) for r in rest]))
        out = os.path.join(self.dir, "out")
        with mock.patch.object(jailbreak, "SSH_DEBS", os.path.join(self.dir, "own")), \
             mock.patch.object(jailbreak, "fetch", return_value=[bash]):
            jailbreak.ssh_root("debs", out)
            jailbreak.ssh_root("debs", out)     # again, over the read-only files
        found = {os.path.relpath(os.path.join(d, f), out) for d, _, fs in os.walk(out) for f in fs}
        self.assertEqual(found, set(ios6.SSH_FILES))
        self.assertEqual(os.readlink(os.path.join(out, "bin/sh")), "bash")
        self.assertEqual(os.stat(os.path.join(out, "bin/cat")).st_mode & 0o777, 0o555)

    def test_ssh_packages_are_known(self):
        names = {os.path.basename(rel).split("_")[0] for _, rel in jailbreak.packages()}
        self.assertLessEqual(jailbreak.SSH_PACKAGES, names)
        with open(os.path.join(jailbreak.SSH_DEBS, "SHA256SUMS")) as f:
            for digest, name in (line.split() for line in f):
                with open(os.path.join(jailbreak.SSH_DEBS, name), "rb") as d:
                    self.assertEqual(hashlib.sha256(d.read()).hexdigest(), digest)

    def test_a_copy_without_submodules_is_noticed(self):
        with mock.patch.object(sources, "VENDOR", self.dir), mock.patch.object(sources, "_ROOT", self.dir), \
             self.assertRaisesRegex(N0irError, "recurse-submodules"):
            sources.vendored(yes=True)

    def test_the_whole_set(self):
        cydia = deb("cydia", [("usr", None, 0o755), ("usr/libexec/cydia/cydo", b"root program", 0o6755),
                              (jailbreak.MOVE, b"moves", 0o755), ("bin/uname", b"uname", 0o755),
                              (jailbreak.CYDIA, b"code\0/etc/notify.conf\0more", 0o755),
                              ("usr/bin/dpkg", b"dpkg", 0o755), ("bin/bash", b"bash", 0o755),
                              ("etc/apt/x", b"1", 0o644), ("var/lib/cydia", None, 0o755)],
                    [("postinst", b"#!/bin/sh\n", 0o755)])
        substrate = deb("mobilesubstrate", [("Library/MobileSubstrate/MobileSubstrate.dylib", "->/x", 0o755)])
        sbin = deb("firmware-sbin", [("sbin/mount", b"", 0o644)])
        paths = [self.write(f"{i}.deb", d) for i, d in enumerate((cydia, substrate, sbin))]
        self.write("root/" + ios6.SPRINGBOARD_PLIST, plistlib.dumps({"Label": "sb"}))
        os.makedirs(os.path.join(self.dir, "root/usr"))
        self.write("programs/n0ir_tweakfix", b"program")
        self.write("helpers/n0ir_tweaks.dylib", b"loader")
        with mock.patch.object(jailbreak.console, "ok"):
            tree = jailbreak.build(paths, os.path.join(self.dir, "root"), os.path.join(self.dir, "helpers"),
                                   os.path.join(self.dir, "programs"), "true",
                                   ["usr/sbin/sshd", "bin/bash", "private/etc/ssh/sshd_config",
                                    "private/var/mobile/Library/Preferences/x.plist"])
        files = tree.files
        self.assertNotIn("usr", files, "a folder of iOS keeps its permissions")
        self.assertNotIn("sbin/mount", files, "Apple's own stays")
        self.assertEqual(files["usr/libexec/cydia/cydo"][0].mode, 0o6755)
        self.assertEqual(files["private/etc/apt/x"][1], b"1")
        self.assertEqual(files[jailbreak.MOVE][1], jailbreak.MOVE_SH)
        self.assertEqual(files[jailbreak.MOVE + ".cydia"][1], b"moves")
        self.assertIn(f"/bin/uname\n/bin/uname.cydia\n:\n".encode(), files[jailbreak.DPKG + "/diversions"][1])
        diverted = files[jailbreak.DPKG + "/diversions"][1].decode().split("\n")[::3]
        for path in ("/usr/sbin/sshd", "/etc/ssh/sshd_config", "/private/etc/ssh/sshd_config", "/usr/bin/dpkg",
                     "/.cydia_no_stash", "/" + jailbreak.APPS_LIBRARY, "/" + ios6.SPRINGBOARD_PLIST, "/" + ios6.TWEAKFIX_TOOL,
                     "/etc/launchd.conf"):
            self.assertIn(path, diverted)
        self.assertFalse([p for p in diverted if "mobile" in p or p.endswith(("/bash", "/User", "cydo"))], "not n0ir's")
        self.assertEqual(files[jailbreak.CYDIA][1], b"code\0/etc/notify.n0ir\0more")
        with self.assertRaises(N0irError):
            jailbreak.without_reboot(b"another")
        self.assertEqual(files["usr/bin/dpkg.cydia"][1], b"dpkg")
        self.assertIn(hashlib.md5(b"uname").hexdigest() + "  bin/uname\n",
                      files[jailbreak.DPKG + "/info/cydia.md5sums"][1].decode())
        self.assertEqual(files[jailbreak.DPKG + "/info/cydia.postinst"][0].mode, 0o755)
        status = files[jailbreak.DPKG + "/status"][1].decode()
        self.assertIn("Package: cydia\nStatus: hold ok installed\n", status)
        self.assertIn("Package: mobilesubstrate\nStatus: hold ok installed\n", status)
        self.assertEqual(files[jailbreak.APPS_LIBRARY][1], b"loader")
        self.assertIn(".cydia_no_stash", files)
        self.assertEqual(files[jailbreak.LAUNCHD_CONF][1], b"setenv DYLD_INSERT_LIBRARIES /usr/lib/libgmalloc.dylib\n"
                         b"bsexec .. /usr/libexec/n0ir_tweakfix --keep-socket\n")
        job = plistlib.loads(files[ios6.SPRINGBOARD_PLIST][1])
        self.assertEqual(job["EnvironmentVariables"]["DYLD_INSERT_LIBRARIES"], "/" + jailbreak.APPS_LIBRARY)
        self.assertEqual(job["ThrottleInterval"], 1)
        out = os.path.join(self.dir, "out.tar")
        tree.write(out)
        with tarfile.open(out) as tar:
            self.assertEqual({m.name for m in tar}, set(files))
            self.assertEqual(tar.getmember("private/var/mobile/Library/Cydia").uid, 501)

    def guard(self, *args):
        """Run the guard with stand-ins; returns (exit code, what was called)."""
        log = os.path.join(self.dir, "log")
        open(log, "w").close()
        with open(jailbreak.GUARD) as f:
            text = f.read()
        for name, tool in (("/usr/bin/dpkg.cydia", "dpkg"), ("/usr/libexec/n0ir_tweakfix", "convert"), ("dpkg-deb ", "name")):
            path = self.write(tool, f"#!/bin/bash\necho {tool} \"$@\" >> {log}\n".encode())
            if tool == "name":
                self.write(tool, b'#!/bin/bash\nn=${2##*/}; echo "${n%%_*}"\n')
            os.chmod(path, 0o755)
            self.assertIn(name, text)
            text = text.replace(name, path + (" " if name[-1] == " " else ""))
        r = subprocess.run(["bash", self.write("guard", text.encode()), *args], capture_output=True, text=True)
        with open(log) as f:
            return r.returncode, f.read().splitlines()

    def test_the_guard(self):
        for bad in (["--unpack", "/a/x_1.deb", "/a/cydia_1.deb"], ["-i", "mobilesubstrate_2.deb"],
                    ["--force-depends", "--remove", "cydia:iphoneos-arm"], ["-P", "mobilesubstrate"]):
            self.assertEqual(self.guard(*bad), (2, []), bad)
        self.assertEqual(self.guard("--status-fd", "5", "--unpack", "a b_1.deb"),
                         (0, ["dpkg --status-fd 5 --unpack a b_1.deb", "convert"]))
        self.assertEqual(self.guard("--configure", "cydia-lproj"), (0, ["convert", "dpkg --configure cydia-lproj", "convert"]))
        self.assertEqual(self.guard("--force-all", "-i", "x_1.deb", "y_1.deb"),
                         (0, ["dpkg --force-all --unpack x_1.deb y_1.deb", "convert", "dpkg --force-all --configure x y"]))
        self.assertEqual(self.guard("-l", "cydia"), (0, ["dpkg -l cydia"]))
        self.assertEqual(self.guard("--remove", "x"), (0, ["dpkg --remove x"]))

    def test_odd_paths_are_refused(self):
        path = self.write("bad.deb", deb("bad", [("../../etc/passwd", b"x", 0o644)]))
        with self.assertRaises(N0irError):
            jailbreak.Tree().package(path)

    def test_the_list_is_complete(self):
        names = {os.path.basename(rel).split("_")[0] for digest, rel in jailbreak.packages() if len(digest) == 64}
        self.assertEqual(len(names), 32)
        self.assertLessEqual({"cydia", "dpkg", "mobilesubstrate", "apt7-lib"}, names)

    def test_the_app_switch_keeps_other_settings(self):
        on = jailbreak.app_switch(plistlib.dumps({"InvertColorsEnabled": True}), True)
        self.assertEqual(plistlib.loads(on), {"InvertColorsEnabled": True, jailbreak.APPS_SWITCH: True})
        self.assertEqual(plistlib.loads(jailbreak.app_switch(on, False)), {"InvertColorsEnabled": True})
        self.assertTrue(plistlib.loads(jailbreak.app_switch(b"", True))[jailbreak.APPS_SWITCH])


class TestRoots(unittest.TestCase):
    @staticmethod
    def cert(org: bytes, version: bool = True) -> bytes:
        e = roots._encode
        name = e(0x30, e(0x31, e(0x30, e(6, b"\x55\x04\x0a") + e(0x13, org))) + e(0x31, e(0x30, e(6, b"\x55\x04\x03") + e(0x0C, b"Mixed  Case"))))
        fields = (e(0xA0, e(2, b"\2")) if version else b"") + e(2, b"\1") + e(0x30, b"") + e(0x30, b"") + e(0x30, b"") + name
        return e(0x30, e(0x30, fields) + bytes(200))

    def test_the_subject_is_written_as_ios_6_looks_it_up(self):
        for version in (True, False):
            got = roots.subject(self.cert(b" Some  Company, Inc. ", version))
            self.assertIn(b"\x13\x12SOME COMPANY, INC.", got)
            self.assertIn(b"\x0c\x0bMixed  Case", got)
            self.assertEqual(got[0], 0x31)

    def test_adding_and_removing_leaves_the_users_own(self):
        own, new = self.cert(b"Own"), self.cert(b"New")
        store = roots.update(b"", [own])
        both = roots.update(roots.update(store, [new]), [new])
        with tempfile.TemporaryDirectory() as tmp:
            for data, want in ((both, {own, new}), (roots.update(both, [new], remove=True), {own})):
                path = os.path.join(tmp, "db")
                with open(path, "wb") as f:
                    f.write(data)
                db = sqlite3.connect(path)
                rows = db.execute("SELECT sha1, data FROM tsettings").fetchall()
                db.close()
                self.assertEqual({d for _, d in rows}, want)
                self.assertTrue(all(hashlib.sha1(d).digest() == s for s, d in rows))

    def test_a_damaged_database_is_not_replaced(self):
        with self.assertRaises(N0irError):
            roots.update(b"nonsense" * 200, [self.cert(b"X")])


if __name__ == "__main__":
    unittest.main()
