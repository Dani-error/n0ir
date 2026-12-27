# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""tools/sdk, our own headers for the device's programs, against the SDK from Xcode."""
import os
import re
import subprocess
import unittest

from n0ir import devicetools

TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools")
SDK = os.path.join(TOOLS, "sdk")
OPAQUE = ("DIR", "pthread_attr_t")
MACROS = ("_IOR(65, 79, int)", "_IOR(65, 79, long long)", "SIG_IGN == (void (*)(int))1", "MACH_MSGH_BITS(19, 21)", "MACH_MSGH_BITS_COMPLEX",
          "S_ISREG(0100644)", "S_ISDIR(040755)", "htons(0x1234)", "(long)RTLD_DEFAULT", "sizeof(errno)", "DISPATCH_PROC_EXIT")


def headers() -> list[str]:
    return sorted(os.path.relpath(os.path.join(base, f), SDK) for base, _, files in os.walk(SDK) for f in files)


def source_text() -> str:
    text = ""
    for name in headers():
        with open(os.path.join(SDK, name), encoding="utf-8") as f:
            text += re.sub(r"/\*.*?\*/", "", f.read(), flags=re.S)
    return text


def expressions() -> list[str]:
    """The size and place of every field, every constant, and the size and sign of every type."""
    text = source_text()
    out = []
    for name, body in re.findall(r"struct (\w+) \{(.*?)\};", text, re.S):
        out.append(f"sizeof(struct {name})")
        for part in re.split("[;,]", re.sub(r"union \{[^}]*\}", "int", body)):
            field = re.search(r"(\w+)\s*(?:\[[^\]]*\])?$", part.strip())
            if field and "n0ir" not in field[1]:
                out += [f"__builtin_offsetof(struct {name}, {field[1]})", f"sizeof(((struct {name} *)0)->{field[1]})"]
    for body in re.findall(r"enum \{(.*?)\};", text, re.S):
        out += [e.split("=")[0].strip() for e in body.split(",")]
    for name in sorted(set(re.findall(r"\b(?:\w+_t|Dl_info|CF\w+Ref|CFIndex|CFTypeID|CFOptionFlags)\b", text)) - set(OPAQUE)):
        out.append(f"sizeof({name})")
        if re.search(rf"typedef [\w ]*\b(?:int|long|unsigned|u?int\d+_t)\b[\w\s,]*\b{name}\b", text):
            out.append(f"({name})-1 < ({name})1")
    out += re.findall(r"^#define ([A-Z_]\w*) +(?:\(-?\w+\)|[\d.][\w.]*|__builtin_\w+\([^)]*\))$", text, re.M)
    return out + list(MACROS)


@unittest.skipUnless(devicetools.xcode(), "needs Xcode")
class TestHeaders(unittest.TestCase):
    def test_they_say_the_same_as_apples(self):
        sdk = subprocess.run(["xcrun", "--sdk", "iphoneos", "--show-sdk-path"], capture_output=True, text=True, check=True).stdout.strip()
        wanted = expressions()
        self.assertGreater(len(wanted), 300)
        source = "".join(f"#include <{h}>\n" for h in headers() if h != "darwin.h")
        source += "".join(f"typeof(({e}) + 0) v{i} = ({e});\n" for i, e in enumerate(wanted))
        source += "pthread_mutex_t mutex = PTHREAD_MUTEX_INITIALIZER;\npthread_once_t once = PTHREAD_ONCE_INIT;\n"
        for target in ("armv7-apple-ios6.0", "arm64-apple-ios10.0"):
            values = []
            for flags in (["-nostdlibinc", "-isystem", SDK], ["-isysroot", sdk]):
                made = subprocess.run(["xcrun", "clang", "-target", target, *flags, "-w", "-fno-zero-initialized-in-bss",
                                       "-S", "-x", "c", "-", "-o", "-"], input=source, capture_output=True, text=True)
                self.assertEqual(made.returncode, 0, made.stderr[:2000])
                text = re.sub(r"\s*;.*", "", made.stdout)
                values.append(dict(re.findall(r"^_(v\d+|mutex|once):\n((?:\s+\.(?:quad|long|space|zero|byte|short).*\n)+)", text, re.M)))
            ours, theirs = values
            self.assertEqual(len(ours), len(wanted) + 2)
            wrong = [wanted[int(k[1:])] if k[0] == "v" else k for k in ours if ours[k] != theirs.get(k)]
            self.assertEqual(wrong, [], target)

    def test_macros_are_macros(self):
        """FFmpeg asks `#if EDOM > 0`. That is false for an enum, and the video decoder never stopped."""
        names = {e.split("=")[0].strip() for body in re.findall(r"enum \{(.*?)\};", source_text(), re.S) for e in body.split(",")}
        source = "".join(f"#include <{h}>\n" for h in headers() if h != "darwin.h")
        made = subprocess.run(["xcrun", "--sdk", "iphoneos", "clang", "-target", "arm64-apple-ios10.0", "-dM", "-E", "-x", "c", "-"],
                              input=source, capture_output=True, text=True, check=True)
        self.assertEqual(names & set(re.findall(r"^#define (\w+)", made.stdout, re.M)), set())


if __name__ == "__main__":
    unittest.main()
