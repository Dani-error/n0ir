#!/usr/bin/env python3
# n0ir - iOS 6 on 64-bit iOS devices. SPDX-License-Identifier: GPL-2.0-or-later
# Assisted-by: Claude Code
"""Build the iOS 10.2.1 GL stack for iOS 6 in one go: extract, bind to the shim, rebuild, pack, sign.

usage: build_stack.py <iOS 10.2.1 iPod7,1 dyld_shared_cache_armv7s> <new output directory>

Packing matters: straight out of the cache each library reserves up to 425 MB of address space, so
after a few of them dlopen fails with "out of address space" and no GL context can be created.
"""
import os
import struct
import subprocess
import sys


def fix_commpage(path):
    """iOS 10 code reads the 32-bit commpage at 0xffff4000; our kernel maps it at iOS 6's 0xffff1000."""
    from compact_gpu_dylib import decode_movw_movt, encode_movw_movt, is_movt, is_movw
    buf = bytearray(open(path, "rb").read())
    fixed = 0
    for o in range(0, len(buf) - 8, 2):
        a, b, c, d = struct.unpack_from("<4H", buf, o)
        if not (is_movw(a, b) and is_movt(c, d)):
            continue
        (r1, lo), (r2, hi) = decode_movw_movt(a, b), decode_movw_movt(c, d)
        if r1 == r2 and hi == 0xffff and 0x4000 <= lo < 0x4400:
            struct.pack_into("<HH", buf, o, *encode_movw_movt(False, r1, lo - 0x3000))
            fixed += 1
    if fixed:
        open(path, "wb").write(buf)
        print(f"  {os.path.basename(path)}: {fixed} commpage address(es) moved to 0xffff1000")


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    dsc, out = map(os.path.abspath, sys.argv[1:])
    if os.path.exists(out) and os.listdir(out):
        sys.exit(f"{out} is not empty")
    os.environ.update(N0IR_DSC10=dsc, N0IR_GPU_OUT=out)
    here = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, here)
    import compact_gpu_dylib, extract_a8gpu, link_se_gpu_compat, rebuild_a8
    targets = rebuild_a8.TARGETS + rebuild_a8.GLES10_TARGETS
    with open(dsc, "rb") as f:
        hdr = f.read(0x100)
        map_off, map_cnt, img_off, img_cnt = struct.unpack_from("<4I", hdr, 0x10)
        f.seek(map_off)
        maps = [struct.unpack("<QQQII", f.read(32)) for _ in range(map_cnt)]
        f.seek(img_off)
        imgs = {}
        for addr, _, _, po, _ in struct.iter_unpack("<QQQII", f.read(32 * img_cnt)):
            f.seek(po)
            imgs[f.read(256).split(b"\0")[0].decode(errors="ignore")] = addr
        for src, dst in targets:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            extract_a8gpu.extract_one(f, maps, imgs[src], dst)
            link_se_gpu_compat.patch_binary(dst)
    for extra in ([], ["--gles10"]):
        subprocess.check_call([sys.executable, os.path.join(here, "rebuild_a8.py"), *extra])
    for _, dst in targets:
        fix_commpage(dst)
        compact_gpu_dylib.compact_dylib(dst)
        os.chmod(dst, 0o755)


if __name__ == "__main__":
    main()
