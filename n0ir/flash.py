# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The files of a fresh install, as two tar streams: stock iOS 6 with the adapted tree over it.

`system` goes to disk0s2 (/) and `data` to disk0s1 (/private/var). Nothing is written on the computer.
Permissions come from the mounted image. It is mounted without owners, so they are set here: root:wheel
with iOS 6's known exceptions.
"""
from __future__ import annotations

import os
import stat
import tarfile
from dataclasses import dataclass

from . import ios6

VAR = "private/var"
EMPTY = (VAR, "dev")            # only the folder itself: these are mounted over
SKIP = {".DS_Store", ".fseventsd", ".Trashes", ".Spotlight-V100", ".TemporaryItems", ".journal", ".journal_info_block"}


@dataclass(frozen=True)
class Item:
    name: str                   # path on the volume
    source: str                 # file on this computer
    mode: int
    owner: tuple[int, int]


# the owners in Apple's image that are not root:wheel; a folder's rule covers what is inside it
OWNERS = {
    **dict.fromkeys(("Applications", "Library"), (0, 80)),
    **dict.fromkeys((".file", "Developer", "cores", "etc", "tmp", "var", "System/Library/Caches/com.apple.dyld"), (0, 80)),
    "Library/LaunchAgents": (0, 0),
    "private/var/Keychains": (64, 0),
    "private/var/empty": (0, 3),
    "private/var/run": (0, 1),
    "private/var/wireless": (25, 25),
    **dict.fromkeys(("private/var/mobile", "private/var/ea", "private/var/Managed Preferences/mobile",
                     "private/var/MobileDevice/ProvisioningProfiles", "private/var/db/lsd", "private/var/logs/mediaserverd",
                     "private/var/spool/mdt"), (501, 501)),
}


def owner(rel: str) -> tuple[int, int]:
    """(user, group) for a path from /."""
    while rel:
        if rel in OWNERS:
            return OWNERS[rel]
        rel = rel.rpartition("/")[0]
    return 0, 0


def _listing(root: str) -> dict[str, str]:
    """{path from /: file} without following links."""
    out = {}
    for base, folders, names in os.walk(root):
        folders[:] = [d for d in folders if d not in SKIP]
        rel = os.path.relpath(base, root)
        for n in folders + [n for n in names if n not in SKIP and not n.endswith(".tmp")]:
            out[n if rel == "." else f"{rel}/{n}"] = os.path.join(base, n)
    return out


def items(stock: str, adapted: str, without: tuple[str, ...] = ()) -> tuple[list[Item], list[Item]]:
    """What goes on the system and on the data partition; folders before their contents. `without`: files or folders to
    leave out, besides ios6.REMOVED."""
    if missing := [rel for rel in without if not os.path.lexists(os.path.join(stock, rel))]:
        raise N0irError(f"stock iOS 6 has no {', '.join(missing)}")
    files, changed = _listing(stock), _listing(adapted)
    left_out = (*ios6.REMOVED, *without)
    system, data = [], []
    for rel in sorted(files.keys() | changed.keys()):
        if any(rel == w or rel.startswith(w + "/") for w in left_out):
            continue
        # A replaced file keeps the stock permissions, except that our own programs can need more.
        source = changed.get(rel, files.get(rel))
        mode = stat.S_IMODE(os.lstat(files.get(rel, source)).st_mode)
        if rel in changed and rel not in files:
            mode = stat.S_IMODE(os.lstat(source).st_mode)
        kind = os.lstat(source).st_mode
        if stat.S_ISLNK(kind):
            mode = 0o755                    # Linux always says 0o777
        if not (stat.S_ISREG(kind) or stat.S_ISDIR(kind) or stat.S_ISLNK(kind)):
            continue
        if rel.startswith(VAR + "/"):
            data.append(Item(rel[len(VAR) + 1:], source, mode, owner(rel)))
        elif rel in EMPTY or not rel.startswith(tuple(e + "/" for e in EMPTY)):
            system.append(Item(rel, source, mode, owner(rel)))
    return system, data


def header(item: Item) -> tarfile.TarInfo:
    """The tar entry for an item, without its contents."""
    st = os.lstat(item.source)
    ti = tarfile.TarInfo("./" + item.name)
    ti.mode, (ti.uid, ti.gid), ti.mtime = item.mode, item.owner, max(0, int(st.st_mtime))
    if stat.S_ISDIR(st.st_mode):
        ti.type = tarfile.DIRTYPE
    elif stat.S_ISLNK(st.st_mode):
        ti.type, ti.linkname = tarfile.SYMTYPE, os.readlink(item.source)
    else:
        ti.size = st.st_size
    return ti


def size(what: list[Item]) -> int:
    """Bytes `write` will produce, give or take the padding at the end."""
    total = 0
    for item in what:
        ti = header(item)
        total += len(ti.tobuf(tarfile.GNU_FORMAT)) + -(-ti.size // 512) * 512
    return total


def content(what: list[Item]) -> int:
    """Bytes the files take on the device, in 4 KB blocks."""
    return sum(-(-os.lstat(i.source).st_size // 4096) * 4096 for i in what)


def write(what: list[Item], out) -> None:
    with tarfile.open(fileobj=out, mode="w|", format=tarfile.GNU_FORMAT, bufsize=1 << 19) as tar:
        for item in what:
            ti = header(item)
            if ti.size:             # /.file is empty and unreadable, so empty files are not opened
                with open(item.source, "rb") as f:
                    tar.addfile(ti, f)
            else:
                tar.addfile(ti)
