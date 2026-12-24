#!/usr/bin/env python3
# Skeuse - iOS 6.1.4 on iPhone SE (1st gen, A9).
# Copyright (C) 2026  KiwiOnGit
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 2 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.
#
# Adapted for n0ir (iPod touch 6G, iPod7,1 / A8 T7000) from the A9 original:
# retargeted to the iOS 10.2.1 (14D27) armv7s GPU stack, rebinds to
# /usr/lib/libn0irGPUCompat.dylib, paths via env (see extract_a8gpu.py).
# Assisted-by: Claude Code

"""Extract raw standalone armv7s Mach-Os for the iOS 10 OpenGL ES-on-Metal stack
from work/mnt_ios10/System/Library/Caches/com.apple.dyld/dyld_shared_cache_armv7s
into deploy/se_hardware/System/Library/Frameworks/OpenGLE1.framework/ so
tools/rebuild_gpu_dyld_info.py can reconstruct their LC_DYLD_INFO and rebind
them to /usr/lib/libSkeuSECompat.dylib.
"""
import os, struct, sys

# iOS 10.2.1 (14D27) iPod7,1 armv7s shared cache, and the staging tree to build
# into. Override with env vars so this is not tied to any one scratch dir:
#   N0IR_DSC10     path to dyld_shared_cache_armv7s extracted from the iOS 10.2.1 IPSW
#   N0IR_GPU_OUT   staging rootfs (…/se_hardware) the rebuilt dylibs land in
DSC10 = os.environ.get("N0IR_DSC10", "work/dsc10/dyld_shared_cache_armv7s")
OUT = os.environ.get("N0IR_GPU_OUT", "work/a8gpu/se_hardware")

GLES10_TARGETS = [
    ("/System/Library/Frameworks/OpenGLES.framework/OpenGLES",
     OUT+"/System/Library/Frameworks/OpenGLE1.framework/OpenGLE1"),
    ("/System/Library/Frameworks/OpenGLES.framework/GLEngine.bundle/GLEngine",
     OUT+"/System/Library/Frameworks/OpenGLE1.framework/GLEngin1.bundle/GLEngin1"),
    ("/System/Library/Frameworks/OpenGLES.framework/libGFXShared.dylib",
     OUT+"/System/Library/Frameworks/OpenGLE1.framework/libGFXShar10.dylib"),
    ("/System/Library/Frameworks/OpenGLES.framework/libGLProgrammability.dylib",
     OUT+"/System/Library/Frameworks/OpenGLE1.framework/libGLProgrammabilit1.dylib"),
    ("/System/Library/Extensions/AGXGLDriver.bundle/AGXGLDriver",
     OUT+"/System/Library/Extensions/AGXGLDriver.bundle/AGXGLDriver"),
    ("/System/Library/Extensions/AGXMetalA8.bundle/AGXMetalA8",
     OUT+"/System/Library/Extensions/AGXMetalA8.bundle/AGXMetalA8"),
    ("/System/Library/Frameworks/Metal.framework/Metal",
     OUT+"/System/Library/Frameworks/Metal.framework/Metal"),
    ("/System/Library/PrivateFrameworks/IOAccelerator.framework/IOAccelerator",
     OUT+"/System/Library/PrivateFrameworks/IOAccelerator.framework/IOAccelerator"),
]

def extract_one(f, maps, addr, out_path):
    def va2fo(va):
        for a, s, fo, _, _ in maps:
            if a <= va < a + s:
                return fo + (va - a)
        return None

    fo = va2fo(addr)
    f.seek(fo)
    hdr_buf = bytearray(f.read(0x4000))
    magic, cputype, cpusubtype, filetype, ncmds, sizeofcmds, flags = struct.unpack_from("<7I", hdr_buf, 0)
    assert magic == 0xfeedface, f"bad magic 0x{magic:x}"

    segs = []
    symtab_off = dysymtab_off = dyld_info_off = fnstarts_off = dicode_off = None
    o = 28
    for _ in range(ncmds):
        cmd, sz = struct.unpack_from("<II", hdr_buf, o)
        if cmd == 1: # LC_SEGMENT
            sn = bytes(hdr_buf[o+8:o+24].split(b"\x00")[0])
            vm, vsz, sfo, sfsz, maxp, initp, nsects, sflags = struct.unpack_from("<8I", hdr_buf, o + 24)
            segs.append((o, sn, vm, vsz, sfo, sfsz, nsects))
        elif cmd == 2:
            symtab_off = o
        elif cmd == 0xb:
            dysymtab_off = o
        elif cmd in (0x22, 0x80000022):
            dyld_info_off = o
        elif cmd == 0x26:
            fnstarts_off = o
        elif cmd == 0x29:
            dicode_off = o
        o += sz

    out = bytearray()
    seg_new_fo = {}
    linkedit_cmd_off = None
    for cmd_off, sn, vm, vsz, sfo, sfsz, nsects in segs:
        if sn == b"__LINKEDIT":
            linkedit_cmd_off = cmd_off
            continue
        while len(out) % 0x1000:
            out.append(0)
        new_fo = len(out)
        seg_new_fo[sn] = new_fo
        f.seek(va2fo(vm))
        out.extend(f.read(sfsz))
        # Update segment fileoff in header
        struct.pack_into("<I", out, cmd_off + 32, new_fo)
        # Update section offsets
        sect_o = cmd_off + 56
        for _ in range(nsects):
            sec_addr, sec_size, sec_off = struct.unpack_from("<III", out, sect_o + 32)
            if sec_off != 0:
                if vm <= sec_addr < vm + vsz:
                    new_sec_off = new_fo + (sec_addr - vm)
                else:
                    new_sec_off = 0
                struct.pack_into("<I", out, sect_o + 40, new_sec_off)
            sect_o += 68

    # Build a self-contained __LINKEDIT with local symbols + indirect symtab + dyld_info
    while len(out) % 0x1000:
        out.append(0)
    le_start = len(out)

    # Copy LC_DYLD_INFO blobs
    if dyld_info_off is not None:
        di = list(struct.unpack_from("<10I", out, dyld_info_off + 8))
        new_di = [0] * 10
        for ioff, isz in [(0,1), (2,3), (4,5), (6,7), (8,9)]:
            bo, bs = di[ioff], di[isz]
            if bo and bs:
                while len(out) % 4: out.append(0)
                new_di[ioff] = len(out)
                new_di[isz] = bs
                f.seek(bo)
                out.extend(f.read(bs))
        struct.pack_into("<10I", out, dyld_info_off + 8, *new_di)

    # Copy function starts & data in code
    for lcoff in (fnstarts_off, dicode_off):
        if lcoff is not None:
            bo, bs = struct.unpack_from("<II", out, lcoff + 8)
            if bo and bs:
                while len(out) % 4: out.append(0)
                struct.pack_into("<I", out, lcoff + 8, len(out))
                f.seek(bo)
                out.extend(f.read(bs))
            else:
                struct.pack_into("<II", out, lcoff + 8, 0, 0)

    # Extract only this image's symtab range (ilocalsym..iundefsym+nundefsym) & strings
    if symtab_off is not None and dysymtab_off is not None:
        symoff, nsyms, stroff, strsize = struct.unpack_from("<4I", out, symtab_off + 8)
        dys = list(struct.unpack_from("<18I", out, dysymtab_off + 8))
        # dys: ilocalsym, nlocalsym, iextdefsym, nextdefsym, iundefsym, nundefsym, ...
        # indirectsymoff=dys[12], nindirectsyms=dys[13]
        f.seek(symoff)
        raw_syms = f.read(nsyms * 12)
        f.seek(stroff)
        raw_strs = f.read(strsize)

        # Keep only the symbols belonging to this image (local + extdef + undef)
        new_syms = bytearray()
        new_strs = bytearray(b"\x00")
        str_map = {b"": 0}
        old_to_new_idx = {}

        def add_sym(old_idx):
            if old_idx in old_to_new_idx:
                return old_to_new_idx[old_idx]
            n_strx, n_type, n_sect, n_desc, n_val = struct.unpack_from("<IBBHI", raw_syms, old_idx * 12)
            end = raw_strs.index(0, n_strx)
            s = raw_strs[n_strx:end]
            if s not in str_map:
                str_map[s] = len(new_strs)
                new_strs.extend(s + b"\x00")
            new_idx = len(new_syms) // 12
            old_to_new_idx[old_idx] = new_idx
            new_syms.extend(struct.pack("<IBBHI", str_map[s], n_type, n_sect, n_desc, n_val))
            return new_idx

        new_iloc = 0
        for i in range(dys[0], dys[0] + dys[1]): add_sym(i)
        new_nloc = len(new_syms) // 12 - new_iloc

        new_iext = len(new_syms) // 12
        for i in range(dys[2], dys[2] + dys[3]): add_sym(i)
        new_next = len(new_syms) // 12 - new_iext

        new_iund = len(new_syms) // 12
        for i in range(dys[4], dys[4] + dys[5]): add_sym(i)
        new_nund = len(new_syms) // 12 - new_iund

        # Indirect symtab
        ind_off, nind = dys[12], dys[13]
        new_ind = bytearray()
        if ind_off and nind:
            f.seek(ind_off)
            raw_ind = struct.unpack(f"<{nind}I", f.read(nind * 4))
            for idx in raw_ind:
                if idx in (0x80000000, 0x40000000, 0xc0000000):
                    new_ind.extend(struct.pack("<I", idx))
                else:
                    new_ind.extend(struct.pack("<I", old_to_new_idx.get(idx, 0)))

        while len(out) % 4: out.append(0)
        new_symoff = len(out)
        out.extend(new_syms)
        while len(out) % 4: out.append(0)
        new_indoff = len(out) if new_ind else 0
        out.extend(new_ind)
        while len(out) % 4: out.append(0)
        new_stroff = len(out)
        out.extend(new_strs)
        while len(out) % 4: out.append(0)

        struct.pack_into("<4I", out, symtab_off + 8, new_symoff, len(new_syms) // 12, new_stroff, len(new_strs))
        new_dys = [0] * 18
        new_dys[0], new_dys[1] = new_iloc, new_nloc
        new_dys[2], new_dys[3] = new_iext, new_next
        new_dys[4], new_dys[5] = new_iund, new_nund
        new_dys[12], new_dys[13] = new_indoff, nind
        struct.pack_into("<18I", out, dysymtab_off + 8, *new_dys)

    if linkedit_cmd_off is not None:
        le_fsz = len(out) - le_start
        le_vsz = (le_fsz + 0x3fff) & ~0x3fff
        struct.pack_into("<III", out, linkedit_cmd_off + 28, le_vsz, le_start, le_fsz)

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "wb") as wf:
        wf.write(out)
    print(f"Extracted {os.path.basename(out_path)} ({len(out)} bytes)")

def main():
    with open(DSC10, "rb") as f:
        hdr = f.read(0x100)
        map_off, map_cnt = struct.unpack_from("<II", hdr, 0x10)
        img_off, img_cnt = struct.unpack_from("<II", hdr, 0x18)
        f.seek(map_off)
        maps = [struct.unpack("<QQQII", f.read(32)) for _ in range(map_cnt)]
        f.seek(img_off)
        imgs = {}
        for _ in range(img_cnt):
            addr, mod, ino, po, _ = struct.unpack("<QQQII", f.read(32))
            cur = f.tell()
            f.seek(po)
            p = f.read(160).split(b"\x00")[0].decode(errors="ignore")
            f.seek(cur)
            imgs[p] = addr
        for dsc_p, out_p in GLES10_TARGETS:
            assert dsc_p in imgs, f"Missing {dsc_p}"
            extract_one(f, maps, imgs[dsc_p], out_p)

if __name__ == "__main__":
    main()
