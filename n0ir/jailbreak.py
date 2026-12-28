# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The optional jailbreak: Cydia, Cydia Substrate and the tools they need, as one tar for /.

The packages are Saurik's originals. They are unpacked here and entered into dpkg's database as installed, so none
of their setup programs runs on the device. Those would move folders to the data partition, where this kernel runs no
library, and put Substrate into launchd, where a mistake is a kernel panic. What they would do that is needed is
done here. Everything loadable goes through tools/device/tweaks/n0ir_tweakfix.c, which also runs on the device for later packages.
"""
from __future__ import annotations

import hashlib
import io
import lzma
import os
import plistlib
import shlex
import shutil
import subprocess
import tarfile
import tempfile
from collections.abc import Iterable

from . import console, flash, ios6, roots, sources
from .errors import N0irError

LIST = os.path.join(os.path.dirname(__file__), "data", "jailbreak.txt")
REPO = "http://apt.saurik.com/"
# SpringBoard gets our library, which loads Substrate if it is there, from its launchd job. Apps are started by
# backboardd, which has a debugging switch of Apple's: with it every app is given the library "guard malloc", which
# iOS 6 does not contain. Ours is there instead.
APPS_LIBRARY = "usr/lib/libgmalloc.dylib"
# Services get it from launchd, which reads this file when it starts. The library itself leaves those alone that no tweak
# asks for. Example: WinterBoard has to be in lsd, which draws the icons.
LAUNCHD_CONF = "private/etc/launchd.conf"
# The second line keeps launchd's socket: see --keep-socket in tools/device/tweaks/n0ir_tweakfix.c.
LAUNCHD_CONF_TEXT = (f"setenv DYLD_INSERT_LIBRARIES /{APPS_LIBRARY}\n"
                     f"bsexec .. /{ios6.TWEAKFIX_TOOL} --keep-socket\n").encode()
APPS_SWITCH = "BKGuardMallocAlways"
BACKBOARDD_PREFS = "private/var/mobile/Library/Preferences/com.apple.backboardd.plist"
DPKG = "private/var/lib/dpkg"
MOVE = "usr/libexec/cydia/move.sh"
MOVE_SH = b"""#!/bin/bash
# n0ir: Cydia's version moves folders to /var/stash. This kernel loads no library from there and iOS 6 has room.
# Also read by free.sh with ".", so there is no exit.
for n0ir_dir; do case ${n0ir_dir} in -*) ;; *) [[ -e ${n0ir_dir} ]] || mkdir -p "${n0ir_dir}";; esac; done
"""
UNAME = "bin/uname"
UNAME_SH = b"""#!/bin/bash
# n0ir: the real one looks up the processor among those iOS 6 knows and says "unknown" on the A8.
# Cydia registers the iOS version only for "arm".
[[ $# == 1 && $1 == -p ]] && echo arm || exec /bin/uname.cydia "$@"
"""
DPKG_TOOL = "usr/bin/dpkg"
GUARD = os.path.join(os.path.dirname(__file__), "data", "dpkg_guard.sh")
# Cydia adds Saurik's repo by itself. Its other defaults are gone (ModMyi, ZodTTD, ultrasn0w; checked 2026-12-25) and
# would only give errors. This is where it keeps its list; it writes apt's from it.
CYDIA_PREFS = {"CydiaVersion": 1, "CydiaSources": {"deb:http://apt.thebigboss.org/repofiles/cydia/:stable": {
    "Type": "deb", "URI": "http://apt.thebigboss.org/repofiles/cydia/", "Distribution": "stable", "Sections": ["main"]}}}
# Its files are empty: a script swaps Apple's /sbin/mount and others in and out around the unpacking.
NO_FILES = {"firmware-sbin"}
NOTIFY = (b"\0/etc/notify.conf\0", b"\0/etc/notify.n0ir\0")
CYDIA = "Applications/Cydia.app/Cydia"
SSH_DEBS = os.path.join(sources.VENDOR, "ssh")     # OpenSSH and OpenSSL
SSH_PACKAGES = {"bash", "coreutils", "coreutils-bin", "findutils", "grep", "ncurses", "readline", "shell-cmds", "system-cmds",
                "tar"}
HOLD = {"cydia", "mobilesubstrate"}     # their setup programs must not run: see data/dpkg_guard.sh
STATE = "/private/var/root/n0ir_jailbreak"


def packages(path: str = LIST) -> list[tuple[str, str]]:
    """[(SHA-256, path in the repo)]"""
    with open(path) as f:
        return [tuple(line.split()) for line in f if line.strip() and line[0] != "#"]


def fetch(folder: str, names: Iterable[str] = ()) -> list[str]:
    """Download what is missing; returns the files. Each must have the known SHA-256. `names`: only these packages."""
    import urllib.request
    os.makedirs(folder, exist_ok=True)
    out = []
    for digest, rel in packages():
        path = os.path.join(folder, os.path.basename(rel))
        if names and os.path.basename(rel).split("_")[0] not in names:
            continue
        out.append(path)
        if os.path.isfile(path) and hashlib.sha256(_file(path)).hexdigest() == digest:
            continue
        console.info(f"· downloading {os.path.basename(rel)}")
        request = urllib.request.Request(REPO + rel, headers={"User-Agent": "curl/8"})
        try:
            with urllib.request.urlopen(request, timeout=60) as r:
                data = r.read()
        except OSError as exc:
            raise N0irError(f"cannot download {REPO}{rel}: {exc}") from exc
        if hashlib.sha256(data).hexdigest() != digest:
            raise N0irError(f"{os.path.basename(rel)} is not the file n0ir knows (wrong SHA-256)")
        with open(path, "wb") as f:
            f.write(data)
    return out


def _file(path: str) -> bytes:
    with open(path, "rb") as f:
        return f.read()


def _members(data: bytes) -> dict[str, bytes]:
    """The parts of an ar archive."""
    if data[:8] != b"!<arch>\n":
        raise N0irError("not a Debian package")
    out, at = {}, 8
    while at + 60 <= len(data):
        name, size = data[at:at + 16].decode().strip().rstrip("/"), int(data[at + 48:at + 58])
        out[name] = data[at + 60:at + 60 + size]
        at += 60 + size + size % 2
    return out


def _tar(parts: dict[str, bytes], stem: str) -> list[tuple[tarfile.TarInfo, bytes]]:
    for name, data in parts.items():
        if name.startswith(stem + ".tar"):
            if name.endswith((".lzma", ".xz")):
                data = lzma.decompress(data)
            with tarfile.open(fileobj=io.BytesIO(data)) as tar:
                return [(m, tar.extractfile(m).read() if m.isreg() else b"") for m in tar if m.name not in (".", "")]
    raise N0irError(f"package without {stem}.tar")


def place(name: str) -> str:
    """Where a path of a package really is: /etc, /var and /tmp are links in iOS."""
    name = os.path.normpath(name.lstrip("/")).lstrip("/")
    if name.startswith(".."):
        raise N0irError(f"package with an odd path: {name}")
    return f"private/{name}" if name.split("/")[0] in ("etc", "var", "tmp") else name


def ssh_root(debs: str, out: str) -> str:
    """The files SSH needs (ios6.SSH_FILES), unpacked from Cydia's packages into `out`."""
    own = [os.path.join(SSH_DEBS, n) for n in sorted(os.listdir(SSH_DEBS)) if n.endswith(".deb")]
    shutil.rmtree(out, ignore_errors=True)
    for deb in [*own, *fetch(debs, SSH_PACKAGES)]:
        for m, data in _tar(_members(_file(deb)), "data"):
            rel = place(m.name)
            if rel not in ios6.SSH_FILES:
                continue
            to = os.path.join(out, rel)
            os.makedirs(os.path.dirname(to), exist_ok=True)
            if m.issym():
                os.symlink(m.linkname, to)
                continue
            with open(to, "wb") as f:
                f.write(data)
            os.chmod(to, m.mode & 0o777)
    return out


class Tree:
    """{path from /: (header, contents)}"""

    def __init__(self):
        self.files: dict[str, tuple[tarfile.TarInfo, bytes]] = {}

    def add(self, rel: str, data: bytes = b"", mode: int = 0o644, owner: tuple[int, int] = (0, 0), *,
            kind: bytes = tarfile.REGTYPE, link: str = "", mtime: int = 0) -> None:
        ti = tarfile.TarInfo(rel)
        ti.type, ti.linkname, ti.mode, (ti.uid, ti.gid), ti.size, ti.mtime = kind, link, mode, owner, len(data), mtime
        self.files[rel] = ti, data

    def folder(self, rel: str, mode: int = 0o755, owner: tuple[int, int] = (0, 0)) -> None:
        self.add(rel, mode=mode, owner=owner, kind=tarfile.DIRTYPE)

    def package(self, path: str) -> str:
        """Unpack one package and return its paragraph for dpkg's status file."""
        parts = _members(_file(path))
        control = {place(m.name): (m, data) for m, data in _tar(parts, "control") if m.isreg()}
        text = control.pop("control")[1].decode("utf-8", "replace").strip("\n")
        name = next(line[9:].strip() for line in text.splitlines() if line.startswith("Package: "))
        listed = ["/."]
        for m, data in [] if name in NO_FILES else _tar(parts, "data"):
            rel = place(m.name)
            if rel.split("/")[0] == "dev" or rel in ("private/tmp", "private/etc", "private/var", "private/var/tmp"):
                continue
            listed.append("/" + os.path.normpath(m.name))
            if m.isdir() and rel in self.files:
                continue
            if m.islnk():               # a hard link: a copy is simpler and the files are small
                source, data = self.files[place(m.linkname)]
                self.add(rel, data, source.mode, (source.uid, source.gid), mtime=int(m.mtime))
            elif m.isreg() or m.isdir() or m.issym():
                self.add(rel, data, m.mode, (m.uid, m.gid), kind=m.type, link=m.linkname, mtime=int(m.mtime))
            else:
                raise N0irError(f"{name}: /{rel} is no ordinary file")
        self.add(f"{DPKG}/info/{name}.list", "".join(p + "\n" for p in listed).encode())
        for script, (m, data) in control.items():
            self.add(f"{DPKG}/info/{name}.{script}", data, m.mode)
        want = "hold" if name in HOLD else "install"
        lines = [line for line in text.splitlines() if not line.startswith("Status:")]
        return "\n".join([lines[0], f"Status: {want} ok installed", *lines[1:]]) + "\n"

    def convert(self, tool: str) -> int:
        """Run the converter (built for this computer) over everything it knows; returns how many files changed."""
        with tempfile.TemporaryDirectory() as tmp:
            where = {}
            for i, (rel, (_, data)) in enumerate(self.files.items()):
                if data[:4] in (b"\xca\xfe\xba\xbe", b"\xce\xfa\xed\xfe"):
                    os.mkdir(os.path.join(tmp, str(i)))
                    where[rel] = os.path.join(tmp, str(i), os.path.basename(rel))
                    with open(where[rel], "wb") as f:
                        f.write(data)
            r = subprocess.run([tool, tmp], capture_output=True, text=True)
            if r.returncode:
                raise N0irError("a package could not be converted:\n" + (r.stdout + r.stderr).strip())
            changed = 0
            for rel, path in where.items():
                ti, old = self.files[rel]
                new = _file(path)
                changed += new != old
                ti.size = len(new)
                self.files[rel] = ti, new
        return changed

    def checksums(self) -> None:
        """What dpkg keeps of every package to find damaged files, after converting."""
        for rel in [r for r in self.files if r.startswith(f"{DPKG}/info/") and r.endswith(".list")]:
            sums = []
            for name in self.files[rel][1].decode().splitlines():
                at = place(name) if name != "/." else ""
                at = at if at + ".cydia" not in self.files else at + ".cydia"
                if at in self.files and self.files[at][0].isreg():
                    sums.append(f"{hashlib.md5(self.files[at][1]).hexdigest()}  {name[1:]}\n")
            self.add(rel[:-5] + ".md5sums", "".join(sums).encode())

    def write(self, path: str) -> None:
        with tarfile.open(path, "w", format=tarfile.GNU_FORMAT) as tar:
            for rel in sorted(self.files):
                ti, data = self.files[rel]
                tar.addfile(ti, io.BytesIO(data))


def springboard_job(stock: bytes) -> bytes:
    """SpringBoard's launchd job, with Substrate."""
    job = plistlib.loads(ios6.springboard_job(stock))
    job.setdefault("EnvironmentVariables", {})["DYLD_INSERT_LIBRARIES"] = "/" + APPS_LIBRARY
    return plistlib.dumps(job, fmt=plistlib.FMT_BINARY)


def app_switch(prefs: bytes, on: bool) -> bytes:
    """backboardd's settings with Substrate in apps on or off."""
    pl = plistlib.loads(prefs) if prefs else {}
    pl.pop(APPS_SWITCH, None)
    if on:
        pl[APPS_SWITCH] = True
    return plistlib.dumps(pl, fmt=plistlib.FMT_BINARY)


def _settings(live: ios6.Live, on: bool) -> None:
    """The two files that also hold the user's own settings: change our part of them only."""
    certs = roots.system_roots()
    for rel, change, owner in ((BACKBOARDD_PREFS, lambda old: app_switch(old, on), "501:501"),
                               (roots.STORE, lambda old: roots.update(old, certs, remove=not on), "64:0")):
        path = f"/{rel}"
        old = live.run(f"[ ! -e {path} ] || cat {path}")
        live.run(f"cat > {path}.n0ir-new", change(old))
        live.run(f"chown {owner} {path}.n0ir-new && chmod 600 {path}.n0ir-new && mv {path}.n0ir-new {path}")
    live.run("killall securityd; true")         # it starts again when needed and reads the new list


def without_reboot(cydia: bytes) -> bytes:
    """Cydia offers "Reboot Device" instead of a respring when a package changed /etc/notify.conf (WinterBoard does).
    This device does not come back from a reboot without the computer. Cydia skips the check when there is no such file."""
    if NOTIFY[0] not in cydia:
        raise N0irError("Cydia is not the version n0ir knows")
    return cydia.replace(*NOTIFY)


def diversions(rels) -> bytes:
    """dpkg's list of files that belong to nobody: a package's own version goes to <name>.cydia, and stays the only
    one that is replaced or deleted with the package. dpkg compares names as written, so both spellings are given."""
    out = []
    for rel in sorted(set(rels)):
        names = ["/" + rel]
        if rel.startswith("private/"):
            names.append(rel[len("private"):])
        out += [f"{name}\n{name}.cydia\n:\n" for name in names]
    return "".join(out).encode()


def build(debs: list[str], rootfs: str, helpers: str, programs: str, tool: str, protect: list[str] = ()) -> Tree:
    """`rootfs` is stock iOS 6, `helpers` and `programs` as for ios6.build_tree. `tool` is this model's converter for the computer.

    `protect`: the files n0ir made or changed in iOS 6, which no package may replace or delete."""
    tree = Tree()
    status = [tree.package(path) for path in debs]
    ti, data = tree.files[CYDIA]
    tree.files[CYDIA] = ti, without_reboot(data)
    tree.add(f"{DPKG}/status", "\n".join(status).encode())
    for name in ("available", "lock"):
        tree.add(f"{DPKG}/{name}")
    # Ours in place of the packages' own; dpkg knows, and puts the file of a newer package beside ours, too.
    diverted = {MOVE: MOVE_SH, UNAME: UNAME_SH, DPKG_TOOL: _file(GUARD)}
    for rel, script in diverted.items():
        ti, data = tree.files.pop(rel)
        tree.add(rel + ".cydia", data, ti.mode, (ti.uid, ti.gid))
        tree.add(rel, script, 0o755)
    tree.add("private/var/mobile/Library/Preferences/com.saurik.Cydia.plist",
             plistlib.dumps(CYDIA_PREFS, fmt=plistlib.FMT_BINARY), 0o600, (501, 501))
    tree.add("User", mode=0o755, kind=tarfile.SYMTYPE, link="/var/mobile")
    tree.add(".cydia_no_stash")         # or Cydia "prepares the filesystem" and resprings every time it is opened
    tree.folder("n0t", 0o1777)          # Substrate's library for function hooks: see the converter
    for rel in ("Cydia", "Caches/com.saurik.Cydia"):
        tree.folder(f"private/var/mobile/Library/{rel}", owner=(501, 501))
    # Folders iOS has keep their permissions, and some are links there.
    tree.files = {rel: (ti, data) for rel, (ti, data) in tree.files.items()
                  if not (ti.isdir() and os.path.lexists(os.path.join(rootfs, rel)))}
    changed = tree.convert(tool)
    tree.checksums()
    # The shell tools of `--ssh` are the same files as in the packages, which own them from here on.
    protected = {rel for rel in protect if rel not in tree.files and not rel.startswith("private/var/mobile/")}
    packaged = set(tree.files) - {".cydia_no_stash"}
    tree.add(APPS_LIBRARY, ios6._helper(helpers, "n0ir_tweaks.dylib"), 0o755)
    with tempfile.TemporaryDirectory() as tmp:
        for rel in ios6._add_tweakfix(tmp, programs):
            tree.add(rel, _file(os.path.join(tmp, rel)), os.stat(os.path.join(tmp, rel)).st_mode & 0o7777)
    tree.add(LAUNCHD_CONF, LAUNCHD_CONF_TEXT)
    tree.add(ios6.SPRINGBOARD_PLIST, springboard_job(ios6._read(rootfs, ios6.SPRINGBOARD_PLIST)))
    protected |= set(diverted) | (set(tree.files) - packaged)
    tree.add(f"{DPKG}/diversions", diversions(protected))
    console.ok(f"{len(protected)} files of n0ir protected from packages")
    console.ok(f"{len(debs)} packages, {len(tree.files)} files and folders, {changed} converted")
    return tree


def _restart_ui(live: ios6.Live) -> None:
    """SpringBoard with its new launchd job, and backboardd with its new settings."""
    job = "/" + ios6.SPRINGBOARD_PLIST
    live.run(f"launchctl unload {job}; launchctl load {job}; killall backboardd; true")


def install(live: ios6.Live, tree: Tree) -> None:
    """Add it to a running iOS 6. What it replaces is kept on the device for `remove`."""
    if live.run(f"[ -e {STATE}/new ] && echo yes || true").strip():
        raise N0irError("the jailbreak is installed already")
    names = {rel: ti.isdir() for rel, (ti, _) in tree.files.items()}
    text = "".join(f"/{rel}\n" for rel in sorted(names))
    live.run(f"mkdir -p {STATE} && cat > {STATE}/all", text.encode())
    # Files that are there already (kept in old.tar), and what is new, so that removing it is exact.
    live.run(f'cd {STATE} && : > old && : > fresh && while IFS= read -r f; do if [ -h "$f" ] || [ -e "$f" ]; then '
             f'[ -d "$f" ] || echo "$f" >> old; else echo "$f" >> fresh; fi; done < all && tar cPf old.tar -T old')
    with tempfile.NamedTemporaryFile() as f:
        tree.write(f.name)
        live.run("cd / && tar xpf - --no-overwrite-dir", _file(f.name))
    live.run(f"mv {STATE}/fresh {STATE}/new")
    _settings(live, True)
    live.run(f"launchctl setenv DYLD_INSERT_LIBRARIES /{APPS_LIBRARY}; killall -9 lsd; true")
    live.run(f"launchctl load /{ios6.TWEAKFIX_JOB} /Library/LaunchDaemons/com.saurik.Cydia.Startup.plist")
    live.flush()
    _restart_ui(live)


def offline(tree: Tree, system: list[flash.Item], data: list[flash.Item], folder: str,
            read) -> tuple[list[flash.Item], list[flash.Item]]:
    """What `install` does, for an iOS 6 that is not running: the files to add on each partition.

    `system` and `data` are what is on it (flash.items), `folder` is for our files until they are copied, and
    `read(path from /)` gives a settings file that is there, or None.
    """
    base = {i.name: i for i in system} | {f"{flash.VAR}/{i.name}": i for i in data}
    out: dict[str, flash.Item] = {}

    def put(rel: str, contents: bytes, mode: int, owner: tuple[int, int], *, kind: bytes = tarfile.REGTYPE,
            link: str = "", mtime: int = 0) -> None:
        source = os.path.join(folder, str(len(out)))
        if kind == tarfile.SYMTYPE:
            os.symlink(link, source)
        elif kind == tarfile.DIRTYPE:
            os.mkdir(source)
        else:
            with open(source, "wb") as f:
                f.write(contents)
            os.utime(source, (mtime, mtime))
        out[rel] = flash.Item(rel, source, mode, owner)

    old, new = [], []
    for rel, (ti, contents) in sorted(tree.files.items()):
        if rel in base and ti.isdir():
            continue
        (old if rel in base else new).append(rel)
        put(rel, contents, ti.mode, (ti.uid, ti.gid), kind=ti.type, link=ti.linkname, mtime=int(ti.mtime))
    kept = io.BytesIO()
    with tarfile.open(fileobj=kept, mode="w", format=tarfile.GNU_FORMAT) as tar:
        for rel in old:
            item = base[rel]
            ti = flash.header(item)
            ti.name = "/" + rel
            tar.addfile(ti, io.BytesIO(_file(item.source)) if ti.size else None)
    state = STATE.lstrip("/")
    put(state, b"", 0o755, (0, 0), kind=tarfile.DIRTYPE)
    put(f"{state}/old.tar", kept.getvalue(), 0o644, (0, 0))
    for name, rels in (("old", old), ("new", new)):
        put(f"{state}/{name}", "".join(f"/{rel}\n" for rel in rels).encode(), 0o644, (0, 0))
    put(BACKBOARDD_PREFS, app_switch(read(BACKBOARDD_PREFS) or b"", True), 0o600, (501, 501))
    put(roots.STORE, roots.update(read(roots.STORE) or b"", roots.system_roots()), 0o600, (64, 0))
    var = flash.VAR + "/"
    return ([i for rel, i in out.items() if not rel.startswith(var)],
            [flash.Item(rel[len(var):], i.source, i.mode, i.owner) for rel, i in out.items() if rel.startswith(var)])


def remove(live: ios6.Live) -> None:
    """Put everything back as `install` found it; packages added since are removed through dpkg first."""
    # First of all: a program cannot start with a library that is gone.
    live.run("launchctl unsetenv DYLD_INSERT_LIBRARIES; killall -9 lsd; true")
    ours = " ".join(shlex.quote(os.path.basename(rel).split("_")[0]) for _, rel in packages())
    live.run(f"[ -e {STATE}/new ]")
    live.run(f'cd / && for l in /{DPKG}/info/*.list; do p=${{l##*/}}; p=${{p%.list}}; case " {ours} " in *" $p "*) ;; '
             f'*) dpkg --purge --force-all "$p" ;; esac; done; true')
    live.run("launchctl unload /Library/LaunchDaemons/com.saurik.Cydia.Startup.plist; "
             f"launchctl unload /{ios6.TWEAKFIX_JOB}; true")
    _settings(live, False)
    live.run("cd / && rm -rf /Applications/Cydia.app && su mobile -c uicache; true")      # forget its icon
    live.run(f"cd / && tar xpPf {STATE}/old.tar")
    # Folders last and deepest first; bash is alone by then, so it reads the list into memory and calls rmdir last.
    live.run(f"mapfile -t f < {STATE}/new; d=(); for ((i=${{#f[@]}}-1; i>=0; i--)); do p=${{f[i]}}; "
             'if [ -d "$p" ] && [ ! -h "$p" ]; then d+=("$p"); else case "$p" in /usr/bin/rmdir|/bin/rmdir) ;; '
             '*) rm -f "$p";; esac; fi; done; '
             f"rm -rf /{DPKG} /private/var/lib/apt /private/var/cache/apt /private/var/lib/cydia /private/var/stash "
             "/private/var/mobile/Library/{Cydia,Caches/com.saurik.Cydia,Logs/Cydia,"
             "Preferences/com.saurik.Cydia.plist}; "
             'for p in "${d[@]}"; do rmdir "$p" 2>/dev/null; done; rm -f /usr/bin/rmdir /bin/rmdir; '
             f"rm -rf {STATE}")
    live.run("rm -rf /private/var/mobile/Library/Caches/{com.apple.IconsCache,com.n0ir.tweaks,com.n0ir.old-icons}; "
             "killall -9 lsd; true")                        # icons drawn with a theme
    live.flush()
    _restart_ui(live)
