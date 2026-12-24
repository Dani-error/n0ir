#!/usr/bin/env python3
"""Build the HFS+ flash image (root.tar + data.tar + manifest) for the iOS 6 single-boot.

Usage: build_hfs_flash.py <mounted stock 6.1.4 rootfs> <tree from `n0ir ios6 build`> <out dir>

root.tar  = the rootfs with /private/var emptied and the adapted tree laid over it.
            Extracts at the Root volume (disk0s2).
data.tar  = /private/var contents, likewise. Extracts at the Data volume (disk0s1).

Owners: root:wheel plus the known iOS 6 exceptions. Modes come from the mount
(noowners preserves mode bits) and, for replaced files, from the stock file.
"""
import os, sys, tarfile, stat

MNT   = sys.argv[1]          # mounted decrypted rootfs
ADAPT = sys.argv[2]          # dir with patched usr/lib/dyld + dyld_shared_cache_armv7
OUT   = sys.argv[3]          # output dir

SKIP  = {".DS_Store", ".fseventsd", ".Trashes", ".Spotlight-V100", ".TemporaryItems",
         ".journal", ".journal_info_block"}
# adapted files: path relative to the volume root -> file on disk
SUBST = {}
for _b, _d, _n in os.walk(ADAPT):
    for _f in _n:
        if not _f.endswith(".tmp"):
            SUBST[os.path.relpath(os.path.join(_b, _f), ADAPT)] = os.path.join(_b, _f)
VAR = "private/var/"
ROOT_SUBST = {r: p for r, p in SUBST.items() if not r.startswith(VAR)}
VAR_SUBST = {r[len(VAR):]: p for r, p in SUBST.items() if r.startswith(VAR)}

def owner_root(rel):
    # rel is relative to / (no leading slash)
    if rel == "Applications" or rel.startswith("Applications/"):
        return 0, 80
    return 0, 0

def owner_var(rel):
    # rel is relative to /private/var (no leading slash)
    top = rel.split("/", 1)[0]
    if top == "mobile":
        return 501, 501
    if top == "Keychains":
        return 64, 0
    if top == "wireless":
        return 25, 25
    return 0, 0

def add(tf, fullpath, arcname, uid, gid, subst_src=None, extra_data=None):
    ti = tf.gettarinfo(fullpath, arcname)
    if ti is None:                                  # socket / device / unsupported
        return None
    ti.uid, ti.gid = uid, gid
    ti.uname = ti.gname = ""
    if extra_data is not None:                      # synthetic regular file
        ti.size = len(extra_data)
        import io
        tf.addfile(ti, io.BytesIO(extra_data))
    elif subst_src is not None:                     # replace file contents
        ti.size = os.path.getsize(subst_src)
        with open(subst_src, "rb") as f:
            tf.addfile(ti, f)
    elif ti.isreg():
        try:
            with open(fullpath, "rb") as f:
                tf.addfile(ti, f)
        except PermissionError:
            import io
            sys.stderr.write(f"  unreadable, writing empty: {arcname} (size {ti.size})\n")
            ti.size = 0
            tf.addfile(ti, io.BytesIO(b""))
    else:                                           # dir, symlink, etc.
        tf.addfile(ti)
    return ti

def walk_tar(tf, base, rel_prefix, owner_fn, skip_var_contents, counters):
    """Walk base/, add entries with arcname './<rel>'. rel_prefix maps disk rel->owner rel."""
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = [d for d in dirnames if d not in SKIP]
        # order: dir entry first (os.walk is top-down)
        rel_dir = os.path.relpath(dirpath, base)
        entries = ["."] if rel_dir == "." else []
        entries += filenames + dirnames  # but dirs are added when visited; add files+symlinks here
        # Add the directory itself
        if rel_dir != ".":
            disk = dirpath
            rel = rel_dir
            uid, gid = owner_fn(rel_prefix(rel))
            add(tf, disk, "./" + rel, uid, gid); counters[0]+=1
        else:
            # root of this tar
            uid, gid = owner_fn(rel_prefix(""))
            # don't add "." for data.tar root dir of var? we DO add var contents only.
            pass
        # add files and symlinks in this dir
        for name in filenames:
            if name in SKIP: continue
            disk = os.path.join(dirpath, name)
            rel = name if rel_dir == "." else rel_dir + "/" + name
            arc = "./" + rel
            uid, gid = owner_fn(rel_prefix(rel))
            if rel in VAR_SUBST:
                add(tf, disk, arc, uid, gid, subst_src=VAR_SUBST[rel]); used.add(rel)
            else:
                add(tf, disk, arc, uid, gid)
            counters[0]+=1
        # symlinked dirs: os.walk won't recurse (followlinks=False default) but lists them in dirnames;
        # they are added above as the directory entry. If a dirname is actually a symlink, add as symlink.
        for d in list(dirnames):
            dp = os.path.join(dirpath, d)
            if os.path.islink(dp):
                rel = d if rel_dir == "." else rel_dir + "/" + d
                uid, gid = owner_fn(rel_prefix(rel))
                add(tf, dp, "./" + rel, uid, gid); counters[0]+=1
                dirnames.remove(d)  # don't descend

os.makedirs(OUT, exist_ok=True)
used = set()


def add_new(tf, subst, base, owner_fn, counter):
    """Append adapted files the stock tree does not have (their directories must exist)."""
    for rel in sorted(set(subst) - used):
        if not os.path.isdir(os.path.join(base, os.path.dirname(rel))):
            sys.exit(f"stock tree has no directory for {rel}")
        add(tf, subst[rel], "./" + rel, *owner_fn(rel)); counter[0] += 1
    used.clear()


# ---- data.tar : /private/var contents ----
var_base = os.path.join(MNT, "private/var")
dcount=[0]
with tarfile.open(f"{OUT}/data.tar", "w", format=tarfile.GNU_FORMAT) as tf:
    walk_tar(tf, var_base, lambda r: r, owner_var, False, dcount)
    add_new(tf, VAR_SUBST, var_base, owner_var, dcount)
print(f"data.tar  entries={dcount[0]}")

# ---- root.tar : whole rootfs, private/var emptied, fstab + substitutions ----
rcount=[0]
with tarfile.open(f"{OUT}/root.tar", "w", format=tarfile.GNU_FORMAT) as tf:
    for dirpath, dirnames, filenames in os.walk(MNT):
        dirnames[:] = [d for d in dirnames if d not in SKIP]
        rel_dir = os.path.relpath(dirpath, MNT)
        # empty out private/var: keep the dir, drop its contents
        if rel_dir == "private/var":
            uid,gid = owner_root(rel_dir); add(tf, dirpath, "./"+rel_dir, uid, gid); rcount[0]+=1
            dirnames[:] = []; filenames[:] = []
            continue
        # skip /dev contents (keep dir), /cores
        if rel_dir == "dev":
            uid,gid = owner_root(rel_dir); add(tf, dirpath, "./"+rel_dir, uid, gid); rcount[0]+=1
            dirnames[:] = []; filenames[:] = []
            continue
        if rel_dir != ".":
            uid,gid = owner_root(rel_dir)
            if os.path.islink(dirpath):
                add(tf, dirpath, "./"+rel_dir, uid, gid); rcount[0]+=1; continue
            add(tf, dirpath, "./"+rel_dir, uid, gid); rcount[0]+=1
        for name in filenames:
            if name in SKIP: continue
            disk = os.path.join(dirpath, name)
            rel = name if rel_dir=="." else rel_dir+"/"+name
            uid,gid = owner_root(rel)
            if rel in ROOT_SUBST:
                add(tf, disk, "./"+rel, uid, gid, subst_src=ROOT_SUBST[rel]); used.add(rel)
            else:
                add(tf, disk, "./"+rel, uid, gid)
            rcount[0]+=1
        for d in list(dirnames):
            dp = os.path.join(dirpath, d)
            if os.path.islink(dp):
                rel = d if rel_dir=="." else rel_dir+"/"+d
                uid,gid = owner_root(rel)
                add(tf, dp, "./"+rel, uid, gid); rcount[0]+=1
                dirnames.remove(d)
    add_new(tf, ROOT_SUBST, MNT, owner_root, rcount)
print(f"root.tar  entries={rcount[0]}")

with open(f"{OUT}/manifest.txt","w") as f:
    f.write(f"root.tar entries={rcount[0]}\n")
    f.write(f"data.tar entries={dcount[0]}\n")
print("manifest written")
