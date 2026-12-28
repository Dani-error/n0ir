#!/usr/bin/env python3
# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Checksums of what `n0ir prepare` made, to compare two computers. Run it after `n0ir prepare --jailbreak`.

usage: checksums.py <model> <file for the full list>      prints one line per group; a model is iPod7,1, for example

It covers the images for both starts, our programs, and everything an install writes to the device: names, contents,
permissions, owners and dates. Left out are the root certificates, which each computer has its own list of, and the
jailbreak's copy of the files it replaces, which holds the time they were built.

The device's programs, and what contains them, are only the same with the same compiler.
"""
import contextlib
import hashlib
import os
import stat
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from n0ir import devices, flash, install, roots, sources  # noqa: E402
from n0ir import jailbreak as jb  # noqa: E402

LEFT_OUT = {"/" + roots.STORE, jb.STATE + "/old.tar"}


def content(source) -> str:
    if not isinstance(source, str):
        return hashlib.sha256(source).hexdigest()
    st = os.lstat(source)
    if stat.S_ISLNK(st.st_mode):
        return "-> " + os.readlink(source)
    if stat.S_ISDIR(st.st_mode):
        return "folder"
    if not st.st_size:              # root can open /.file, others cannot
        return "empty"
    return sources.sha256(source) if os.access(source, os.R_OK) else f"unreadable, {st.st_size} bytes"


def main() -> None:
    device = devices.by_product_type(sys.argv[1]) if len(sys.argv) == 3 else None
    if not device:
        sys.exit(__doc__)
    install.use(device)
    groups: dict[str, list[str]] = {}
    for folder in (install.BOOT, install.INSTALLER):
        for name in sorted(os.listdir(install.path(folder))):
            if name.endswith(".img4"):
                groups[f"{folder}/{name}"] = [content(install.path(f"{folder}/{name}"))]
    programs = sorted((n, f"{d}/{n}") for d in (install.HELPERS, install.PROGRAMS) for n in os.listdir(install.path(d)))
    groups["programs"] = [f"{n} {content(install.path(rel))}" for n, rel in programs]

    image, tree = install.path("ios6_root.dmg"), install.path(install.TREE)
    with contextlib.redirect_stdout(sys.stderr):
        extra = install.jailbreak_files(image)
        with sources.mounted(image) as stock, tempfile.TemporaryDirectory() as tmp:
            volumes = flash.items(stock, tree, install.DEVICE.without)
            more = jb.offline(extra, *volumes, tmp, lambda rel: install._stock_file(stock, rel))
            for kind, lists in (("iOS 6", volumes), ("jailbreak", more)):
                for place, items in zip(("", "/" + flash.VAR), lists):
                    for i in items:
                        name = f"{place}/{i.name}"
                        if kind == "jailbreak" and name in LEFT_OUT:
                            continue
                        dated = isinstance(i.source, str) and i.source.startswith(stock + os.sep)
                        date = int(os.lstat(i.source).st_mtime) if dated else "-"
                        group = f"{kind}: {place or '/' + (i.name.split('/')[0] if kind == 'iOS 6' else '')}"
                        line = f"{name} {i.mode:o} {i.owner[0]}:{i.owner[1]} {date} {content(i.source)}"
                        groups.setdefault(group, []).append(line)

    with open(sys.argv[2], "w", encoding="utf-8") as f:
        for group, lines in groups.items():
            f.writelines(f"{group}\t{line}\n" for line in lines)
    total = hashlib.sha256()
    for group, lines in groups.items():
        digest = hashlib.sha256("\n".join(lines).encode()).hexdigest()
        total.update(f"{group} {digest}\n".encode())
        print(f"{digest[:16]}  {len(lines):>6}  {group}")
    print(f"{total.hexdigest()[:16]}  everything")


if __name__ == "__main__":
    main()
