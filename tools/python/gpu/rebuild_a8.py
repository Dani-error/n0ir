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
# /usr/lib/libn0irGPUCompat.dylib.
# Assisted-by: Claude Code

"""Make the libraries extract_a8gpu.py cut out loadable on their own: rebuild LC_DYLD_INFO (rebase, bind, export),
align the segments, rename what clashes with iOS 6 (IOAccelerator -> IOAccelerat10, ...), point iOS 10 symbols at
libn0irGPUCompat.dylib and sign. Run by build_stack.py, which sets N0IR_DSC10 (iOS 10's dyld_shared_cache_armv7s) and
N0IR_GPU_OUT (where the libraries are)."""
import os
import shutil
import struct
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from link_se_gpu_compat import (
    rewrite_bind_stream, encode_uleb, read_uleb, read_sleb, encode_sleb,
    COMPAT_PATH, COMPAT_SYMS
)

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
from n0ir import sign

DSC10 = os.environ["N0IR_DSC10"]
_OUT = os.environ["N0IR_GPU_OUT"]
OLD_IOACCEL = b"/System/Library/PrivateFrameworks/IOAccelerator.framework/IOAccelerator"
NEW_IOACCEL = b"/System/Library/PrivateFrameworks/IOAccelerat10.framework/IOAccelerat10"
assert len(OLD_IOACCEL) == len(NEW_IOACCEL) == 71

PATH_REWRITES = [
    (OLD_IOACCEL, NEW_IOACCEL),
    # iOS 6 has its own GPUSupport in the shared cache, and it asks the iOS 10 kernel for iOS 6 sizes
    (b"/System/Library/PrivateFrameworks/GPUSupport.framework/libGPUSupportMercury.dylib",
     b"/System/Library/PrivateFrameworks/GPUSupport.framework/libGPUSupportMercur1.dylib"),
    (b"/System/Library/Frameworks/OpenGLES.framework/OpenGLES",
     b"/System/Library/Frameworks/OpenGLE1.framework/OpenGLE1"),
    (b"/System/Library/Frameworks/OpenGLES.framework/GLEngine.bundle/GLEngine",
     b"/System/Library/Frameworks/OpenGLE1.framework/GLEngin1.bundle/GLEngin1"),
    (b"/GLEngine.bundle/GLEngine",
     b"/GLEngin1.bundle/GLEngin1"),
    (b"/System/Library/Frameworks/OpenGLES.framework/libGFXShared.dylib",
     b"/System/Library/Frameworks/OpenGLE1.framework/libGFXShar10.dylib"),
    (b"/System/Library/Frameworks/OpenGLES.framework/libGLProgrammability.dylib",
     b"/System/Library/Frameworks/OpenGLE1.framework/libGLProgrammabilit1.dylib"),
]
for _a, _b in PATH_REWRITES:
    assert len(_a) == len(_b), f"len mismatch: {_a} vs {_b}"

GLES10_TARGETS = [
    ("/System/Library/Frameworks/OpenGLES.framework/OpenGLES",
     _OUT+"/System/Library/Frameworks/OpenGLE1.framework/OpenGLE1"),
    ("/System/Library/Frameworks/OpenGLES.framework/GLEngine.bundle/GLEngine",
     _OUT+"/System/Library/Frameworks/OpenGLE1.framework/GLEngin1.bundle/GLEngin1"),
    ("/System/Library/Frameworks/OpenGLES.framework/libGFXShared.dylib",
     _OUT+"/System/Library/Frameworks/OpenGLE1.framework/libGFXShar10.dylib"),
    ("/System/Library/Frameworks/OpenGLES.framework/libGLProgrammability.dylib",
     _OUT+"/System/Library/Frameworks/OpenGLE1.framework/libGLProgrammabilit1.dylib"),
]

TARGETS = [
    ("/System/Library/PrivateFrameworks/GPUSupport.framework/libGPUSupportMercury.dylib",
     _OUT+"/System/Library/PrivateFrameworks/GPUSupport.framework/libGPUSupportMercur1.dylib"),
    ("/System/Library/Extensions/AGXGLDriver.bundle/AGXGLDriver",
     _OUT+"/System/Library/Extensions/AGXGLDriver.bundle/AGXGLDriver"),
    ("/System/Library/PrivateFrameworks/AGXCompilerConnection.framework/AGXCompilerConnection",
     _OUT+"/System/Library/PrivateFrameworks/AGXCompilerConnection.framework/AGXCompilerConnection"),
    ("/System/Library/PrivateFrameworks/IOAccelerator.framework/IOAccelerator",
     _OUT+"/System/Library/PrivateFrameworks/IOAccelerat10.framework/IOAccelerat10"),
]


def load_slide_info2(f, maps):
    f.seek(0x38)
    slide_off, slide_sz = struct.unpack("<QQ", f.read(16))
    f.seek(slide_off)
    ver, page_size, page_starts_off, page_starts_cnt, page_extras_off, page_extras_cnt, delta_mask, value_add = \
        struct.unpack("<IIIIIIQQ", f.read(40))
    assert ver == 2, f"Expected slide_info v2, got {ver}"
    data_vm, data_sz, data_fo, _, _ = maps[1]
    f.seek(slide_off + page_starts_off)
    page_starts = struct.unpack(f"<{page_starts_cnt}H", f.read(page_starts_cnt * 2))
    f.seek(slide_off + page_extras_off)
    page_extras = struct.unpack(f"<{page_extras_cnt}H", f.read(page_extras_cnt * 2))
    delta_shift = (delta_mask & -delta_mask).bit_length() - 1
    return {
        "page_size": page_size,
        "page_starts": page_starts,
        "page_extras": page_extras,
        "delta_mask": delta_mask,
        "delta_shift": delta_shift,
        "value_add": value_add,
        "data_vm": data_vm,
        "data_fo": data_fo,
    }


def collect_bound_slots(streams_with_lazy):
    """Return set of (seg_idx, seg_off) already bound by bind/weak/lazy streams."""
    bound = set()
    for stream, is_lazy in streams_with_lazy:
        if not stream:
            continue
        pos = 0
        n = len(stream)
        seg_idx = 0
        seg_off = 0
        while pos < n:
            b = stream[pos]
            pos += 1
            op = b & 0xf0
            imm = b & 0x0f
            if op == 0x00:
                if not is_lazy:
                    break
            elif op in (0x10, 0x30, 0x50):
                pass
            elif op == 0x20:
                _, pos = read_uleb(stream, pos)
            elif op == 0x40:
                pos = stream.index(0, pos) + 1
            elif op == 0x60:
                _, pos = read_sleb(stream, pos)
            elif op == 0x70:
                seg_idx = imm
                seg_off, pos = read_uleb(stream, pos)
            elif op == 0x80:
                add, pos = read_uleb(stream, pos)
                seg_off = (seg_off + add) & 0xffffffff
            elif op == 0x90:
                bound.add((seg_idx, seg_off))
                seg_off += 4
            elif op == 0xa0:
                bound.add((seg_idx, seg_off))
                add, pos = read_uleb(stream, pos)
                seg_off = (seg_off + 4 + add) & 0xffffffff
            elif op == 0xb0:
                bound.add((seg_idx, seg_off))
                seg_off += 4 + imm * 4
            elif op == 0xc0:
                cnt, pos = read_uleb(stream, pos)
                skp, pos = read_uleb(stream, pos)
                for _ in range(cnt):
                    bound.add((seg_idx, seg_off))
                    seg_off += 4 + skp
    return bound


def collect_rebases_for_seg(f, si, seg_vm, seg_sz, seg_pad, dylib_ranges, out_buf, seg_new_fo,
                            seg_idx, bound_slots, sel_sections, text_range, va2fo_fn, sel_pool, sel_map, sel_base_va):
    """Return sorted list of offsets within the (padded) segment that hold internal pointers,
    unmask slide_info_v2 delta bits in out_buf, and materialize external DSC10 ObjC selector
    strings (from __objc_selrefs / __objc_const) into sel_pool."""
    page_size = si["page_size"]
    data_vm = si["data_vm"]
    data_fo = si["data_fo"]
    delta_mask = si["delta_mask"]
    delta_shift = si["delta_shift"]
    value_add = si["value_add"]
    text_lo, text_hi = text_range

    if seg_vm < data_vm or seg_sz == 0:
        return [], 0
    first_pg = (seg_vm - data_vm) // page_size
    last_pg = ((seg_vm + seg_sz - 1) - data_vm) // page_size
    offsets = []
    sels_fixed = 0

    for pg in range(max(0, first_pg), min(len(si["page_starts"]), last_pg + 1)):
        ps = si["page_starts"][pg]
        if ps == 0xffff:
            continue
        if ps & 0x8000:
            idx = ps & 0x3fff
            chain_starts = []
            while True:
                e = si["page_extras"][idx]
                idx += 1
                chain_starts.append((e & 0x7fff) * 4)
                if e & 0x8000:
                    break
        else:
            chain_starts = [ps * 4]

        pg_fo = data_fo + pg * page_size
        f.seek(pg_fo)
        pg_bytes = f.read(page_size)
        pg_vm = data_vm + pg * page_size

        for start in chain_starts:
            off = start
            while off < page_size:
                raw = struct.unpack_from("<I", pg_bytes, off)[0]
                delta = (raw & delta_mask) >> delta_shift
                val = (raw & ~delta_mask)
                if val:
                    val += value_add
                cur_vm = pg_vm + off
                if seg_vm <= cur_vm < seg_vm + seg_sz:
                    seg_off = seg_pad + (cur_vm - seg_vm)
                    if any(lo <= val < hi for lo, hi in dylib_ranges):
                        struct.pack_into("<I", out_buf, seg_new_fo + seg_off, val & 0xffffffff)
                        offsets.append(seg_off)
                    elif ((seg_idx, seg_off) not in bound_slots
                          and text_lo <= val < text_hi
                          and sel_base_va is not None
                          and any(slo <= cur_vm < shi for slo, shi in sel_sections)):
                        # Materialize external DSC10 ObjC selector string into sel_pool
                        if val not in sel_map:
                            sfo = va2fo_fn(val)
                            if sfo is not None:
                                saved_pos = f.tell()
                                f.seek(sfo)
                                cstr = f.read(256).split(b"\x00")[0] + b"\x00"
                                f.seek(saved_pos)
                                sel_map[val] = sel_base_va + len(sel_pool)
                                sel_pool.extend(cstr)
                        if val in sel_map:
                            struct.pack_into("<I", out_buf, seg_new_fo + seg_off, sel_map[val])
                            offsets.append(seg_off)
                            sels_fixed += 1
                        else:
                            struct.pack_into("<I", out_buf, seg_new_fo + seg_off, val & 0xffffffff)
                    else:
                        struct.pack_into("<I", out_buf, seg_new_fo + seg_off, val & 0xffffffff)
                if delta == 0:
                    break
                off += delta * 4

    offsets.sort()
    return offsets, sels_fixed


def build_multi_seg_rebase_stream(seg_offsets_list):
    """seg_offsets_list: list of (seg_idx, sorted_offsets)."""
    out = bytearray()
    any_rebases = False
    for seg_idx, offsets in seg_offsets_list:
        if not offsets:
            continue
        if not any_rebases:
            out.append(0x10 | 1) # REBASE_OPCODE_SET_TYPE_IMM (REBASE_TYPE_POINTER = 1)
            any_rebases = True
        out.append(0x20 | (seg_idx & 0xf)) # REBASE_OPCODE_SET_SEGMENT_AND_OFFSET_ULEB
        out.extend(encode_uleb(offsets[0]))
        prev = offsets[0]
        for off in offsets[1:]:
            diff = off - prev - 4
            if diff == 0:
                out.append(0x50 | 1)
            else:
                out.append(0x50 | 1)
                out.append(0x30) # ADD_ADDR_ULEB
                out.extend(encode_uleb(diff))
            prev = off
        out.append(0x50 | 1)
    if any_rebases:
        out.append(0x00) # REBASE_OPCODE_DONE
    return bytes(out)


def adjust_bind_stream_seg_pads(stream, seg_pads, is_lazy=False):
    """Add seg_pads[seg_idx] to SET_SEGMENT_AND_OFFSET_ULEB offsets."""
    if not stream or not any(seg_pads.values()):
        return stream
    out = bytearray()
    pos = 0
    n = len(stream)
    while pos < n:
        b = stream[pos]
        pos += 1
        op = b & 0xf0
        imm = b & 0x0f
        if op == 0x00:
            out.append(b)
            if not is_lazy:
                break
        elif op in (0x10, 0x30, 0x50, 0x90, 0xb0):
            out.append(b)
        elif op in (0x20, 0x80, 0xa0):
            val, pos = read_uleb(stream, pos)
            out.append(b)
            out.extend(encode_uleb(val))
        elif op == 0x40:
            end = stream.index(0, pos)
            out.append(b)
            out.extend(stream[pos:end+1])
            pos = end + 1
        elif op == 0x60:
            val, pos = read_sleb(stream, pos)
            out.append(b)
            out.extend(encode_sleb(val))
        elif op == 0x70: # SET_SEGMENT_AND_OFFSET_ULEB
            val, pos = read_uleb(stream, pos)
            val += seg_pads.get(imm, 0)
            out.append(b)
            out.extend(encode_uleb(val))
        elif op == 0xc0:
            c, pos = read_uleb(stream, pos)
            s, pos = read_uleb(stream, pos)
            out.append(b)
            out.extend(encode_uleb(c))
            out.extend(encode_uleb(s))
        else:
            raise RuntimeError(f"Unknown bind opcode {b:#x}")
    return bytes(out)


def align4k(x):
    return (x + 0xfff) & ~0xfff


def decode_t32_branch(hw1, hw2, pc):
    if (hw1 & 0xf800) != 0xf000:
        return None
    if (hw2 & 0xd000) == 0xd000:
        kind = "BL"
    elif (hw2 & 0xd001) == 0xc000:
        kind = "BLX"
    elif (hw2 & 0xd000) == 0x9000:
        kind = "BW"
    else:
        return None
    S = (hw1 >> 10) & 1
    imm10 = hw1 & 0x3ff
    J1 = (hw2 >> 13) & 1
    J2 = (hw2 >> 11) & 1
    imm11 = hw2 & 0x7ff
    I1 = 1 - (J1 ^ S)
    I2 = 1 - (J2 ^ S)
    if kind == "BLX":
        imm = (S << 24) | (I1 << 23) | (I2 << 22) | (imm10 << 12) | ((imm11 & ~1) << 1)
        if S:
            imm -= (1 << 25)
        target = ((pc + 4) & ~3) + imm
    else:
        imm = (S << 24) | (I1 << 23) | (I2 << 22) | (imm10 << 12) | (imm11 << 1)
        if S:
            imm -= (1 << 25)
        target = (pc + 4) + imm
    return kind, target & 0xffffffff


def encode_t32_blx(pc, target):
    assert (target & 3) == 0
    off = target - ((pc + 4) & ~3)
    S = 1 if off < 0 else 0
    I1 = (off >> 23) & 1
    I2 = (off >> 22) & 1
    J1 = (1 - I1) ^ S
    J2 = (1 - I2) ^ S
    imm10 = (off >> 12) & 0x3ff
    imm10L = (off >> 2) & 0x3ff
    hw1 = 0xf000 | (S << 10) | imm10
    hw2 = 0xc000 | (J1 << 13) | (J2 << 11) | (imm10L << 1)
    return hw1, hw2


def main():
    ioa10_dir = _OUT+"/System/Library/PrivateFrameworks/IOAccelerat10.framework"
    os.makedirs(ioa10_dir, exist_ok=True)
    ioa10_bin = os.path.join(ioa10_dir, "IOAccelerat10")
    ioa_orig = _OUT+"/System/Library/PrivateFrameworks/IOAccelerator.framework/IOAccelerator"
    if not os.path.exists(ioa10_bin) and os.path.exists(ioa_orig):
        shutil.copy2(ioa_orig, ioa10_bin)
    for src, dst in [
        ("work/mnt_ios10/System/Library/PrivateFrameworks/IOAccelerator.framework/Info.plist",
         os.path.join(ioa10_dir, "Info.plist")),
        ("work/mnt_ios10/System/Library/Frameworks/Metal.framework/Info.plist",
         _OUT+"/System/Library/Frameworks/Metal.framework/Info.plist"),
    ]:
        if os.path.exists(src):
            shutil.copy2(src, dst)

    with open(DSC10, "rb") as f:
        hdr = f.read(0x100)
        map_off, map_cnt = struct.unpack_from("<II", hdr, 0x10)
        img_off, img_cnt = struct.unpack_from("<II", hdr, 0x18)
        f.seek(map_off)
        maps = [struct.unpack("<QQQII", f.read(32)) for _ in range(map_cnt)]
        si = load_slide_info2(f, maps)

        def va2fo(va):
            for a, s, fo, _, _ in maps:
                if a <= va < a + s:
                    return fo + (va - a)
            return None

        f.seek(img_off)
        imgs = {}
        for _ in range(img_cnt):
            addr, mod, ino, po, _ = struct.unpack("<QQQII", f.read(32))
            cur = f.tell()
            f.seek(po)
            p = f.read(160).split(b"\x00")[0].decode(errors="ignore")
            f.seek(cur)
            imgs[p] = addr

        targets = GLES10_TARGETS if "--gles10" in sys.argv else TARGETS
        for dsc_path, out_path in targets:
            addr = imgs[dsc_path]
            fo = va2fo(addr)
            f.seek(fo)
            dsc_hdr = f.read(0x2000)
            ncmds = struct.unpack_from("<I", dsc_hdr, 16)[0]
            o = 28
            orig_di = None
            orig_segs_dsc = []
            for _ in range(ncmds):
                cmd, sz = struct.unpack_from("<II", dsc_hdr, o)
                if cmd == 1:
                    sn = dsc_hdr[o+8:o+24].split(b"\x00")[0]
                    vm, vsz, sfo, sfsz = struct.unpack_from("<IIII", dsc_hdr, o + 24)
                    orig_segs_dsc.append((sn, vm, vsz))
                elif cmd in (0x22, 0x80000022):
                    orig_di = struct.unpack_from("<10I", dsc_hdr, o + 8)
                o += sz

            def read_blob(boff, bsz):
                if not boff or not bsz:
                    return b""
                f.seek(boff)
                return f.read(bsz)

            bind_blob = read_blob(orig_di[2], orig_di[3])
            weak_blob = read_blob(orig_di[4], orig_di[5])
            lazy_blob = read_blob(orig_di[6], orig_di[7])
            exp_blob  = read_blob(orig_di[8], orig_di[9])

            sign.unsign(out_path)
            src_buf = bytearray(open(out_path, "rb").read())
            # Strip LC_CODE_SIGNATURE if still present as last load command
            _nc, _szc = struct.unpack_from("<II", src_buf, 16)
            _o = 28
            _last_o = None
            _last_cmd = None
            _last_sz = None
            for _ in range(_nc):
                _c, _s = struct.unpack_from("<II", src_buf, _o)
                _last_o, _last_cmd, _last_sz = _o, _c, _s
                _o += _s
            if _last_cmd == 0x1d:
                src_buf[_last_o:_last_o + _last_sz] = b"\x00" * _last_sz
                struct.pack_into("<II", src_buf, 16, _nc - 1, _szc - _last_sz)
            # Un-shadow IOAccelerator / OpenGLES / GLEngine / libGFXShared / libGLProgrammability in-place
            ioa_hits = 0
            for old_p, new_p in PATH_REWRITES:
                spos = 0
                while True:
                    idx = src_buf.find(old_p, spos)
                    if idx == -1:
                        break
                    src_buf[idx:idx + len(new_p)] = new_p
                    ioa_hits += 1
                    spos = idx + len(new_p)

            # Parse segments and load commands of existing extracted file
            encmds, esizeofcmds = struct.unpack_from("<II", src_buf, 16)
            eo = 28
            segs = [] # (cmd_off, segname, vm, vsz, fo, fsz, nsects)
            di_cmd_off = symtab_off = dysymtab_off = fnstarts_off = dicode_off = codesig_off = None
            compat_ord = None
            nlibs = 0
            for _ in range(encmds):
                cmd, sz = struct.unpack_from("<II", src_buf, eo)
                if cmd == 1:
                    sn = src_buf[eo+8:eo+24].split(b"\x00")[0]
                    vm, vsz, sfo, sfsz, maxp, initp, nsects, flags = struct.unpack_from("<8I", src_buf, eo + 24)
                    segs.append((eo, sn, vm, vsz, sfo, sfsz, nsects))
                elif cmd == 2:
                    symtab_off = eo
                elif cmd == 0xb:
                    dysymtab_off = eo
                elif cmd == 0x1d:
                    codesig_off = eo
                elif cmd in (0x22, 0x80000022):
                    di_cmd_off = eo
                elif cmd == 0x26:
                    fnstarts_off = eo
                elif cmd == 0x29:
                    dicode_off = eo
                elif cmd in (0xc, 0x18, 0x80000018, 0x8000001f):
                    nlibs += 1
                    noff = struct.unpack_from("<I", src_buf, eo + 8)[0]
                    nm = src_buf[eo+noff:eo+sz].split(b"\x00")[0]
                    if nm == COMPAT_PATH:
                        compat_ord = nlibs
                eo += sz

            # Rebuild file with every segment 4KB-aligned in vmaddr and fileoff
            out_buf = bytearray()
            seg_pads = {}
            new_seg_meta = [] # (seg_idx, cmd_off, sn, new_vm, new_vsz, new_fo, new_fsz, orig_fo, pad, nsects)
            orig_le_fo = new_le_fo = None
            orig_le_end = None

            for idx_s, (cmd_off, sn, vm, vsz, sfo, sfsz, nsects) in enumerate(segs):
                # Align output file offset to 4KB
                if len(out_buf) % 0x1000:
                    out_buf.extend(b"\x00" * (0x1000 - (len(out_buf) % 0x1000)))
                new_fo = len(out_buf)
                orig_pad = orig_segs_dsc[idx_s][1] & 0xfff if idx_s < len(orig_segs_dsc) else 0
                pad = vm & 0xfff # non-zero only if src_buf hasn't been padded yet
                seg_pads[idx_s] = orig_pad
                new_vm = vm - pad

                if sn == b"__LINKEDIT":
                    orig_le_fo = sfo
                    new_le_fo = new_fo
                    # Only copy up to original symtab/strtab (drop old appended dyld_info if re-running)
                    le_data = src_buf[sfo:sfo + sfsz]
                    out_buf.extend(le_data)
                    new_fsz = len(le_data)
                    new_vsz = align4k(max(vsz, new_fsz))
                else:
                    out_buf.extend(b"\x00" * pad)
                    out_buf.extend(src_buf[sfo:sfo + sfsz])
                    new_fsz = align4k(pad + sfsz)
                    if len(out_buf) < new_fo + new_fsz:
                        out_buf.extend(b"\x00" * (new_fo + new_fsz - len(out_buf)))
                    new_vsz = align4k(pad + max(vsz, sfsz))

                new_seg_meta.append((idx_s, cmd_off, sn, new_vm, new_vsz, new_fo, new_fsz, sfo, pad, nsects))

            # Patch segment & section headers in out_buf (which live at start of __TEXT, offset 0)
            linkedit_cmd_off = None
            for idx_s, cmd_off, sn, new_vm, new_vsz, new_fo, new_fsz, orig_fo, pad, nsects in new_seg_meta:
                struct.pack_into("<4I", out_buf, cmd_off + 24, new_vm, new_vsz, new_fo, new_fsz)
                if sn == b"__LINKEDIT":
                    linkedit_cmd_off = cmd_off
                else:
                    delta_fo = (new_fo + pad) - orig_fo
                    if delta_fo != 0:
                        for j in range(nsects):
                            sect_off = cmd_off + 56 + j * 68
                            old_so = struct.unpack_from("<I", out_buf, sect_off + 40)[0]
                            if old_so != 0:
                                struct.pack_into("<I", out_buf, sect_off + 40, old_so + delta_fo)

            le_delta = new_le_fo - orig_le_fo
            if symtab_off is not None:
                symoff, nsyms, stroff, strsize = struct.unpack_from("<4I", out_buf, symtab_off + 8)
                if symoff:
                    symoff += le_delta
                if stroff:
                    stroff += le_delta
                struct.pack_into("<4I", out_buf, symtab_off + 8, symoff, nsyms, stroff, strsize)
                # Update nlist library ordinals for COMPAT_SYMS
                if compat_ord is not None and symoff and stroff:
                    for i in range(nsyms):
                        n_strx, n_type, n_sect, n_desc, n_value = struct.unpack_from("<IBBHI", out_buf, symoff + i * 12)
                        if (n_type & 0x0e) == 0 and (n_type & 0x01):
                            end = out_buf.index(0, stroff + n_strx)
                            sym = bytes(out_buf[stroff + n_strx:end])
                            if sym in COMPAT_SYMS:
                                n_desc = (n_desc & 0x00ff) | ((compat_ord & 0xff) << 8)
                                struct.pack_into("<H", out_buf, symoff + i * 12 + 6, n_desc)

            if dysymtab_off is not None:
                dy = list(struct.unpack_from("<18I", out_buf, dysymtab_off + 8))
                for k in (6, 8, 10, 12, 14, 16): # file offset fields in dysymtab_command
                    if dy[k]:
                        dy[k] += le_delta
                struct.pack_into("<18I", out_buf, dysymtab_off + 8, *dy)

            for lc_off in (fnstarts_off, dicode_off, codesig_off):
                if lc_off is not None:
                    doff, dsz = struct.unpack_from("<2I", out_buf, lc_off + 8)
                    if doff:
                        struct.pack_into("<I", out_buf, lc_off + 8, doff + le_delta)

            # Rewrite bind / weak / lazy streams for COMPAT_SYMS + seg_pads
            rebound = 0
            if compat_ord is not None:
                if bind_blob:
                    bind_blob, c1 = rewrite_bind_stream(bind_blob, compat_ord, is_lazy=False)
                    rebound += c1
                if lazy_blob:
                    lazy_blob, c2 = rewrite_bind_stream(lazy_blob, compat_ord, is_lazy=True)
                    rebound += c2

            bind_blob = adjust_bind_stream_seg_pads(bind_blob, seg_pads, is_lazy=False)
            weak_blob = adjust_bind_stream_seg_pads(weak_blob, seg_pads, is_lazy=False)
            lazy_blob = adjust_bind_stream_seg_pads(lazy_blob, seg_pads, is_lazy=True)

            # Merge lazy_blob into eager bind_blob! iOS 6 dyld ignores MH_BINDATLOAD on
            # dlopen(..., RTLD_LAZY) (used by NSBundle to load AGXMetalA9.bundle), leaving
            # __la_symbol_ptr with raw DSC10 addresses if left in lazy_bind.
            if lazy_blob:
                # Strip trailing BIND_OPCODE_DONE(0x00) from bind_blob and all per-entry 0x00 from lazy_blob
                def strip_done_opcodes(stream, is_lazy=True):
                    out = bytearray()
                    pos = 0
                    n = len(stream)
                    while pos < n:
                        b = stream[pos]
                        pos += 1
                        op = b & 0xf0
                        if op == 0x00:
                            if not is_lazy:
                                break
                            continue
                        elif op in (0x10, 0x30, 0x50, 0x90, 0xb0):
                            out.append(b)
                        elif op in (0x20, 0x80, 0xa0):
                            val, pos = read_uleb(stream, pos)
                            out.append(b)
                            out.extend(encode_uleb(val))
                        elif op == 0x40:
                            end = stream.index(0, pos)
                            out.append(b)
                            out.extend(stream[pos:end+1])
                            pos = end + 1
                        elif op == 0x60:
                            val, pos = read_sleb(stream, pos)
                            out.append(b)
                            out.extend(encode_sleb(val))
                        elif op == 0x70:
                            val, pos = read_uleb(stream, pos)
                            out.append(b)
                            out.extend(encode_uleb(val))
                        elif op == 0xc0:
                            c, pos = read_uleb(stream, pos)
                            s, pos = read_uleb(stream, pos)
                            out.append(b)
                            out.extend(encode_uleb(c))
                            out.extend(encode_uleb(s))
                    return bytes(out)
                eager_b = strip_done_opcodes(bind_blob, is_lazy=False) if bind_blob else b""
                eager_l = strip_done_opcodes(lazy_blob, is_lazy=True)
                bind_blob = eager_b + eager_l + b"\x00"
                lazy_blob = b""

            # Collect __objc_selrefs and __objc_const ranges for DSC10 shared-selector materialization
            sel_sections = []
            dc_meta = None
            for idx_s, cmd_off, sn, new_vm, new_vsz, new_fo, new_fsz, orig_fo, pad, nsects in new_seg_meta:
                orig_sn = orig_segs_dsc[idx_s][0] if idx_s < len(orig_segs_dsc) else sn
                if orig_sn == b"__DATA_CONST":
                    dc_meta = (idx_s, cmd_off, new_vm, new_vsz, new_fo, new_fsz)
                if sn != b"__LINKEDIT":
                    for j in range(nsects):
                        so = cmd_off + 56 + j * 68
                        sname = out_buf[so:so+16].split(b"\x00")[0]
                        if sname in (b"__objc_selrefs", b"__objc_const"):
                            saddr, ssize = struct.unpack_from("<2I", out_buf, so + 32)
                            sel_sections.append((saddr, saddr + ssize))

            # Reserve 32KB (8 pages) at the end of __DATA_CONST for materialized ObjC selectors if needed
            # Wait: we can insert sel_pool right after __DATA_CONST by reserving space only if sels exist,
            bound_slots = collect_bound_slots([(bind_blob, False), (weak_blob, False), (lazy_blob, True)])
            dylib_ranges = [(vm, vm + vsz) for sn, vm, vsz in orig_segs_dsc if sn != b"__LINKEDIT"]
            seg_new_fos = {idx_s: new_fo for idx_s, _, _, _, _, new_fo, _, _, _, _ in new_seg_meta}
            text_range = (maps[0][0], maps[0][0] + maps[0][1])

            sel_pool = bytearray()
            sel_map = {}
            sel_base_va = (dc_meta[2] + dc_meta[3]) if dc_meta else None

            seg_rebases = []
            total_rebases = 0
            total_sels = 0
            for idx_s, (sn, orig_vm, orig_vsz) in enumerate(orig_segs_dsc):
                if sn in (b"__DATA", b"__DATA_CONST", b"__DATA_DIRTY"):
                    roffs, sfix = collect_rebases_for_seg(
                        f, si, orig_vm, orig_vsz, seg_pads.get(idx_s, 0),
                        dylib_ranges, out_buf, seg_new_fos[idx_s],
                        idx_s, bound_slots, sel_sections, text_range, va2fo,
                        sel_pool, sel_map, sel_base_va
                    )
                    total_sels += sfix
                    if roffs:
                        seg_rebases.append((idx_s, roffs))
                        total_rebases += len(roffs)

            # Helper: materialize an external DSC10 protocol_t pointer (recursively including
            # parent protocol_list_t!) into 40-byte stubs in sel_pool.
            proto_stub_map = {}
            proto_rebase_adds = {} # seg_idx -> set of seg_offs
            def dsc_read_ptr(va):
                pfo = va2fo(va)
                if pfo is None:
                    return 0
                f.seek(pfo)
                raw = struct.unpack("<I", f.read(4))[0]
                if not raw:
                    return 0
                # If inside DSC10 DATA mapping, unmask slide_info_v2 delta bits
                if maps[1][0] <= va < maps[1][0] + maps[1][1]:
                    v = (raw & ~si["delta_mask"])
                    if v:
                        v += si["value_add"]
                    return v & 0xffffffff
                return raw

            def materialize_proto(val):
                if val in proto_stub_map:
                    return proto_stub_map[val]
                if not val or va2fo(val) is None:
                    return None
                np = dsc_read_ptr(val + 4)
                nfo = va2fo(np)
                if nfo is None:
                    return None
                f.seek(nfo)
                pname = f.read(128).split(b"\x00")[0] + b"\x00"
                # Reserve stub slot first to break any cycles
                while len(sel_pool) % 4:
                    sel_pool.append(0)
                name_va = sel_base_va + len(sel_pool)
                sel_pool.extend(pname)
                while len(sel_pool) % 4:
                    sel_pool.append(0)
                stub_off_in_pool = len(sel_pool)
                stub_va = sel_base_va + stub_off_in_pool
                stub = bytearray(40)
                struct.pack_into("<I", stub, 4, name_va)
                struct.pack_into("<I", stub, 32, 40)
                sel_pool.extend(stub)
                proto_stub_map[val] = stub_va
                proto_rebase_adds.setdefault(dc_meta[0], set()).add(dc_meta[3] + stub_off_in_pool + 4)

                # Recursively materialize parent protocol_list_t at val + 8
                parent_pl = dsc_read_ptr(val + 8)
                if parent_pl and va2fo(parent_pl) is not None:
                    f.seek(va2fo(parent_pl))
                    pcnt = struct.unpack("<I", f.read(4))[0]
                    if 0 < pcnt <= 64:
                        parent_stubs = []
                        for pk in range(pcnt):
                            pp = dsc_read_ptr(parent_pl + 4 + pk * 4)
                            psva = materialize_proto(pp)
                            if psva is not None:
                                parent_stubs.append(psva)
                        if parent_stubs:
                            while len(sel_pool) % 4:
                                sel_pool.append(0)
                            pl_off = len(sel_pool)
                            pl_va = sel_base_va + pl_off
                            sel_pool.extend(struct.pack("<I", len(parent_stubs)))
                            for pi, psva in enumerate(parent_stubs):
                                sel_pool.extend(struct.pack("<I", psva))
                                proto_rebase_adds.setdefault(dc_meta[0], set()).add(dc_meta[3] + pl_off + 4 + pi * 4)
                            struct.pack_into("<I", sel_pool, stub_off_in_pool + 8, pl_va)
                            proto_rebase_adds.setdefault(dc_meta[0], set()).add(dc_meta[3] + stub_off_in_pool + 8)
                return stub_va

            def find_seg_for_va(va):
                for idx_s, _, sn, new_vm, new_vsz, new_fo, new_fsz, _, _, _ in new_seg_meta:
                    if sn != b"__LINKEDIT" and new_vm <= va < new_vm + new_fsz:
                        return idx_s, new_vm, new_fo
                return None

            def fix_method_list_at(ml_va):
                # Clear DSC10 fixed_up_method_list flags (0xf -> 12) so iOS 6 libobjc
                # registers & sorts every method selector (safe now that __DATA_CONST is RW!)
                if not ml_va:
                    return
                loc = find_seg_for_va(ml_va)
                if not loc:
                    return
                _, nvm, nfo = loc
                fo_ml = nfo + (ml_va - nvm)
                ef = struct.unpack_from("<I", out_buf, fo_ml)[0]
                if (ef & ~3) == 12:
                    struct.pack_into("<I", out_buf, fo_ml, 12)

            def fix_proto_list_at(pl_va):
                if not pl_va or sel_base_va is None:
                    return
                loc = find_seg_for_va(pl_va)
                if not loc:
                    return
                sidx, nvm, nfo = loc
                fo_pl = nfo + (pl_va - nvm)
                cnt = struct.unpack_from("<I", out_buf, fo_pl)[0]
                if cnt > 256:
                    return
                for k in range(cnt):
                    slot_fo = fo_pl + 4 + k * 4
                    # Always read original pointer from DSC10 so re-runs are 100% idempotent!
                    val = dsc_read_ptr(pl_va + 4 + k * 4)
                    if val and not any(lo <= val < hi for lo, hi in dylib_ranges):
                        sva = materialize_proto(val)
                        if sva is not None:
                            struct.pack_into("<I", out_buf, slot_fo, sva)
                            proto_rebase_adds.setdefault(sidx, set()).add((pl_va - nvm) + 4 + k * 4)

            # Walk __objc_protorefs, __objc_protolist, __objc_classlist, __objc_catlist
            for idx_s, cmd_off, sn, new_vm, new_vsz, new_fo, new_fsz, orig_fo, pad, nsects in new_seg_meta:
                if sn == b"__LINKEDIT":
                    continue
                for j in range(nsects):
                    so = cmd_off + 56 + j * 68
                    sname = out_buf[so:so+16].split(b"\x00")[0]
                    saddr, ssz, sfo_s = struct.unpack_from("<3I", out_buf, so + 32)
                    if sname == b"__objc_protorefs" and sel_base_va is not None:
                        for k in range(ssz // 4):
                            val = dsc_read_ptr(saddr + k * 4)
                            if val and not any(lo <= val < hi for lo, hi in dylib_ranges):
                                sva = materialize_proto(val)
                                if sva is not None:
                                    struct.pack_into("<I", out_buf, sfo_s + k * 4, sva)
                                    proto_rebase_adds.setdefault(idx_s, set()).add((saddr - new_vm) + k * 4)
                    elif sname == b"__objc_protolist":
                        for k in range(ssz // 4):
                            pr = struct.unpack_from("<I", out_buf, sfo_s + k * 4)[0]
                            loc = find_seg_for_va(pr)
                            if not loc:
                                continue
                            _, pvm, pfo = loc
                            base_p = pfo + (pr - pvm)
                            fix_proto_list_at(struct.unpack_from("<I", out_buf, base_p + 8)[0])
                            for mo in (12, 16, 20, 24):
                                fix_method_list_at(struct.unpack_from("<I", out_buf, base_p + mo)[0])
                    elif sname == b"__objc_classlist":
                        for k in range(ssz // 4):
                            cls = struct.unpack_from("<I", out_buf, sfo_s + k * 4)[0]
                            loc_c = find_seg_for_va(cls)
                            if not loc_c:
                                continue
                            _, cvm, cfo = loc_c
                            meta = struct.unpack_from("<I", out_buf, cfo + (cls - cvm))[0]
                            for c_va in (cls, meta):
                                lc = find_seg_for_va(c_va)
                                if not lc:
                                    continue
                                _, xvm, xfo = lc
                                ro = struct.unpack_from("<I", out_buf, xfo + (c_va - xvm) + 16)[0] & ~1
                                lro = find_seg_for_va(ro)
                                if not lro:
                                    continue
                                _, rvm, rfo = lro
                                base_r = rfo + (ro - rvm)
                                fix_method_list_at(struct.unpack_from("<I", out_buf, base_r + 20)[0])
                                fix_proto_list_at(struct.unpack_from("<I", out_buf, base_r + 24)[0])
                    elif sname == b"__objc_catlist":
                        for k in range(ssz // 4):
                            cat = struct.unpack_from("<I", out_buf, sfo_s + k * 4)[0]
                            lc = find_seg_for_va(cat)
                            if not lc:
                                continue
                            _, cvm, cfo = lc
                            base_c = cfo + (cat - cvm)
                            fix_method_list_at(struct.unpack_from("<I", out_buf, base_c + 8)[0])
                            fix_method_list_at(struct.unpack_from("<I", out_buf, base_c + 12)[0])
                            fix_proto_list_at(struct.unpack_from("<I", out_buf, base_c + 16)[0])

            for s_i, offs_set in proto_rebase_adds.items():
                found_s = False
                for m_i, (si_k, ro_k) in enumerate(seg_rebases):
                    if si_k == s_i:
                        new_list = sorted(set(ro_k) | offs_set)
                        total_rebases += len(new_list) - len(ro_k)
                        seg_rebases[m_i] = (si_k, new_list)
                        found_s = True
                        break
                if not found_s:
                    new_list = sorted(offs_set)
                    seg_rebases.append((s_i, new_list))
                    total_rebases += len(new_list)

            # If we materialized any ObjC selector strings, splice them at the end of __DATA_CONST!
            if sel_pool and dc_meta is not None:
                dc_idx, dc_cmd_off, dc_vm, dc_vsz, dc_fo, dc_fsz = dc_meta
                extra_sz = align4k(len(sel_pool))
                sel_padded = bytes(sel_pool) + b"\x00" * (extra_sz - len(sel_pool))
                insert_fo = dc_fo + dc_fsz
                out_buf[insert_fo:insert_fo] = sel_padded
                # Grow __DATA_CONST vmsize & filesize
                struct.pack_into("<4I", out_buf, dc_cmd_off + 24, dc_vm, dc_vsz + extra_sz, dc_fo, dc_fsz + extra_sz)
                # Shift fileoff of every segment after __DATA_CONST (including __LINKEDIT!)
                for idx_s, cmd_off, sn, new_vm, new_vsz, new_fo, new_fsz, orig_fo, pad, nsects in new_seg_meta:
                    if new_fo >= insert_fo:
                        struct.pack_into("<I", out_buf, cmd_off + 32, new_fo + extra_sz)
                        if sn != b"__LINKEDIT":
                            for j in range(nsects):
                                so = cmd_off + 56 + j * 68
                                old_so = struct.unpack_from("<I", out_buf, so + 40)[0]
                                if old_so != 0:
                                    struct.pack_into("<I", out_buf, so + 40, old_so + extra_sz)
                new_le_fo += extra_sz
                # Shift LINKEDIT-relative load commands by extra_sz
                if symtab_off is not None:
                    symoff, nsyms, stroff, strsize = struct.unpack_from("<4I", out_buf, symtab_off + 8)
                    if symoff:
                        symoff += extra_sz
                    if stroff:
                        stroff += extra_sz
                    struct.pack_into("<4I", out_buf, symtab_off + 8, symoff, nsyms, stroff, strsize)
                if dysymtab_off is not None:
                    dy = list(struct.unpack_from("<18I", out_buf, dysymtab_off + 8))
                    for k in (6, 8, 10, 12, 14, 16):
                        if dy[k]:
                            dy[k] += extra_sz
                    struct.pack_into("<18I", out_buf, dysymtab_off + 8, *dy)
                for lc_off in (fnstarts_off, dicode_off, codesig_off):
                    if lc_off is not None:
                        doff, dsz = struct.unpack_from("<2I", out_buf, lc_off + 8)
                        if doff:
                            struct.pack_into("<I", out_buf, lc_off + 8, doff + extra_sz)

            rebase_blob = build_multi_seg_rebase_stream(seg_rebases)

            def append_blob(blob):
                if not blob:
                    return 0, 0
                while len(out_buf) % 4:
                    out_buf.append(0)
                pos = len(out_buf)
                out_buf.extend(blob)
                return pos, len(blob)

            r_off, r_sz = append_blob(rebase_blob)
            b_off, b_sz = append_blob(bind_blob)
            w_off, w_sz = append_blob(weak_blob)
            l_off, l_sz = append_blob(lazy_blob)
            e_off, e_sz = append_blob(exp_blob)

            struct.pack_into("<10I", out_buf, di_cmd_off + 8,
                             r_off, r_sz, b_off, b_sz, w_off, w_sz, l_off, l_sz, e_off, e_sz)

            # Restore __TEXT,__picsymbolstub4 entries from DSC direct jumps back to
            # indirect __la_symbol_ptr / __nl_symbol_ptr stubs, AND rewrite any DSC10-inlined
            # direct BL instructions in __TEXT,__text back to BLX <stub_va>!
            stub_sect = None
            text_sect = None
            text_vm_range = None
            ptr_sects = []
            for idx_s, cmd_off, sn, new_vm, new_vsz, new_fo, new_fsz, orig_fo, pad, nsects in new_seg_meta:
                if sn == b"__LINKEDIT":
                    continue
                if sn == b"__TEXT":
                    text_vm_range = (new_vm, new_vm + new_vsz)
                for j in range(nsects):
                    so = cmd_off + 56 + j * 68
                    sname = out_buf[so:so+16].split(b"\x00")[0]
                    saddr, ssize, sfo_s, _, _, _, sflags, r1, r2 = struct.unpack_from("<9I", out_buf, so + 32)
                    stype = sflags & 0xff
                    if sname == b"__text":
                        text_sect = (saddr, ssize, sfo_s)
                    elif stype == 8 and sname == b"__picsymbolstub4":
                        stub_sect = (saddr, ssize, sfo_s, r1, r2 or 16)
                    elif stype in (6, 7): # S_NON_LAZY_SYMBOL_POINTERS / S_LAZY_SYMBOL_POINTERS
                        ptr_sects.append((saddr, ssize, sfo_s, r1))

            stubs_fixed = 0
            branches_fixed = 0
            if stub_sect and dysymtab_off is not None:
                ind_off, ind_cnt = struct.unpack_from("<2I", out_buf, dysymtab_off + 8 + 48)
                ind_syms = struct.unpack_from(f"<{ind_cnt}I", out_buf, ind_off)
                sym_to_ptr_va = {}
                for p_addr, p_sz, _, p_r1 in ptr_sects:
                    for k in range(p_sz // 4):
                        sym_to_ptr_va[ind_syms[p_r1 + k]] = p_addr + k * 4

                st_addr, st_sz, st_fo, st_r1, st_entsz = stub_sect
                assert st_entsz == 16
                # Build DSC10 target_va -> stub_va map from the original DSC10 __picsymbolstub4 bytes!
                dsc_tgt_to_stub = {}
                dsc_st_fo = va2fo(st_addr)
                if dsc_st_fo is not None:
                    f.seek(dsc_st_fo)
                    orig_stubs = f.read(st_sz)
                    for k in range(st_sz // 16):
                        w0, w1, w2, w3 = struct.unpack_from("<4I", orig_stubs, k * 16)
                        if w0 == 0xe59fc000 and w1 == 0xe08ff00c:
                            s_va = st_addr + k * 16
                            tgt = ((s_va + 12) + w2) & 0xfffffffe
                            dsc_tgt_to_stub[tgt] = s_va

                for k in range(st_sz // 16):
                    sym_idx = ind_syms[st_r1 + k]
                    ptr_va = sym_to_ptr_va.get(sym_idx)
                    if ptr_va is None:
                        raise RuntimeError(f"{out_path}: stub[{k}] sym_idx={sym_idx} not in la/nl_symbol_ptr")
                    s_va = st_addr + k * 16
                    delta = (ptr_va - (s_va + 12)) & 0xffffffff
                    # ldr ip, [pc, #4]; add ip, pc, ip; ldr pc, [ip]; .word delta
                    struct.pack_into("<4I", out_buf, st_fo + k * 16,
                                     0xe59fc004, 0xe08fc00c, 0xe59cf000, delta)
                    stubs_fixed += 1

                # Rewrite DSC10-inlined external BLs in __TEXT,__text back to BLX <stub_va>
                if text_sect and text_vm_range and dsc_tgt_to_stub:
                    t_addr, t_sz, t_fo = text_sect
                    t_lo, t_hi = text_vm_range
                    ti = 0
                    while ti + 4 <= t_sz:
                        hw1 = struct.unpack_from("<H", out_buf, t_fo + ti)[0]
                        if (hw1 & 0xf800) in (0xe800, 0xf000, 0xf800):
                            hw2 = struct.unpack_from("<H", out_buf, t_fo + ti + 2)[0]
                            res = decode_t32_branch(hw1, hw2, t_addr + ti)
                            if res:
                                kind, tgt = res
                                if not (t_lo <= tgt < t_hi) and (tgt & ~1) in dsc_tgt_to_stub:
                                    s_va = dsc_tgt_to_stub[tgt & ~1]
                                    if kind == "BL":
                                        nhw1, nhw2 = encode_t32_blx(t_addr + ti, s_va)
                                        struct.pack_into("<2H", out_buf, t_fo + ti, nhw1, nhw2)
                                        branches_fixed += 1
                            ti += 4
                        else:
                            ti += 2

            # Clear OBJC_IMAGE_IS_OPTIMIZED_BY_DYLD (0x8) in __objc_imageinfo AND rename
            # __DATA_CONST -> __DATA (in both segment & section headers) so iOS 6 libobjc
            # (which only searches segment "__DATA") discovers __objc_imageinfo, __objc_classlist,
            # __objc_catlist, __objc_protolist, and __objc_const!
            for idx_s, cmd_off, sn, new_vm, new_vsz, new_fo, new_fsz, orig_fo, pad, nsects in new_seg_meta:
                if sn == b"__LINKEDIT":
                    continue
                orig_sn = orig_segs_dsc[idx_s][0] if idx_s < len(orig_segs_dsc) else sn
                rename_to_data = (orig_sn == b"__DATA_CONST")
                if rename_to_data:
                    out_buf[cmd_off+8:cmd_off+24] = b"__DATA".ljust(16, b"\x00")
                    # Ensure __DATA_CONST is RW (maxprot=3, initprot=3) so iOS 6 libobjc fixupMethodList can write!
                    struct.pack_into("<2I", out_buf, cmd_off + 40, 3, 3)
                for j in range(nsects):
                    so = cmd_off + 56 + j * 68
                    if rename_to_data:
                        out_buf[so+16:so+32] = b"__DATA".ljust(16, b"\x00")
                    sname = out_buf[so:so+16].split(b"\x00")[0]
                    if sname == b"__objc_imageinfo":
                        ii_fo = struct.unpack_from("<I", out_buf, so + 40)[0]
                        ii_ver, ii_flags = struct.unpack_from("<2I", out_buf, ii_fo)
                        struct.pack_into("<2I", out_buf, ii_fo, ii_ver, ii_flags & ~0x8)

            # Set MH_BINDATLOAD (0x8) in Mach-O header flags
            mh_flags = struct.unpack_from("<I", out_buf, 24)[0]
            struct.pack_into("<I", out_buf, 24, mh_flags | 0x8)

            # Final __LINKEDIT filesize & vmsize
            new_le_fsz = len(out_buf) - new_le_fo
            new_le_vsz = align4k(new_le_fsz)
            struct.pack_into("<3I", out_buf, linkedit_cmd_off + 28, new_le_vsz, new_le_fo, new_le_fsz)

            with open(out_path, "wb") as outf:
                outf.write(out_buf)
            pass  # codesign disabled: sign once after patch_binary
            print(f"  {os.path.basename(out_path):24s}: ioa10={ioa_hits} stubs={stubs_fixed:3d} blfix={branches_fixed:3d} "
                  f"sels={total_sels:4d}({len(sel_pool)}B) rebases={total_rebases:5d} compat={rebound}")


if __name__ == "__main__":
    main()
