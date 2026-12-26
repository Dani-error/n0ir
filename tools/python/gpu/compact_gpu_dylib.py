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
# Adapted for n0ir (iPod touch 6G / A8): 16K-page-safe segment placement.
# Assisted-by: Claude Code

"""Compact sparse iOS 10 dyld_shared_cache segment vmaddrs in standalone armv7s
Mach-O dylibs so __TEXT, __DATA*, and __LINKEDIT are contiguous (reducing 436 MB
virtual address reservations down to <1 MB so all 8 GPU + OpenGL ES dylibs fit
effortlessly inside a 32-bit iOS 6 process).

Relocates:
  1. Thumb-2 movw/movt + add rX, pc pairs in __TEXT,__text
  2. ARM stub/stub_helper literal rel32 offsets in __TEXT,__stubs / __stub_helper
  3. All internal rebase pointers in __DATA* (from LC_DYLD_INFO rebase stream)
  4. LC_SEGMENT / section vmaddrs, LC_SYMTAB n_value, and LC_DYLD_INFO export trie
"""
import os
import struct
import sys
from link_se_gpu_compat import read_uleb, encode_uleb
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
from n0ir import sign


def decode_movw_movt(hw1, hw2):
    # Thumb-2 T3 encoding:
    # hw1: 11110 i 10 0100 imm4  (movw) or 11110 i 10 1100 imm4 (movt)
    # hw2: 0 imm3 Rd imm8
    i = (hw1 >> 10) & 1
    imm4 = hw1 & 0xf
    imm3 = (hw2 >> 12) & 0x7
    rd = (hw2 >> 8) & 0xf
    imm8 = hw2 & 0xff
    imm16 = (imm4 << 12) | (i << 11) | (imm3 << 8) | imm8
    return rd, imm16


def encode_movw_movt(is_movt, rd, imm16):
    imm4 = (imm16 >> 12) & 0xf
    i = (imm16 >> 11) & 1
    imm3 = (imm16 >> 8) & 0x7
    imm8 = imm16 & 0xff
    op = 0xf2c0 if is_movt else 0xf240
    hw1 = op | (i << 10) | imm4
    hw2 = (imm3 << 12) | (rd << 8) | imm8
    return hw1, hw2


def is_movw(hw1, hw2):
    return (hw1 & 0xfbf0) == 0xf240 and (hw2 & 0x8000) == 0


def is_movt(hw1, hw2):
    return (hw1 & 0xfbf0) == 0xf2c0 and (hw2 & 0x8000) == 0


def is_thumb32(hw):
    top = hw >> 11
    return top in (0x1d, 0x1e, 0x1f)


def parse_rebase_offsets(stream):
    """Return list of (seg_idx, seg_off) from LC_DYLD_INFO rebase stream."""
    out = []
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
            break
        elif op == 0x10:
            pass
        elif op == 0x20:
            seg_idx = imm
            seg_off, pos = read_uleb(stream, pos)
        elif op == 0x30:
            add, pos = read_uleb(stream, pos)
            seg_off = (seg_off + add) & 0xffffffff
        elif op == 0x40:
            seg_off = (seg_off + imm * 4) & 0xffffffff
        elif op == 0x50:
            for _ in range(imm):
                out.append((seg_idx, seg_off))
                seg_off += 4
        elif op == 0x60:
            cnt, pos = read_uleb(stream, pos)
            for _ in range(cnt):
                out.append((seg_idx, seg_off))
                seg_off += 4
        elif op == 0x70:
            skp, pos = read_uleb(stream, pos)
            out.append((seg_idx, seg_off))
            seg_off = (seg_off + 4 + skp) & 0xffffffff
        elif op == 0x80:
            cnt, pos = read_uleb(stream, pos)
            skp, pos = read_uleb(stream, pos)
            for _ in range(cnt):
                out.append((seg_idx, seg_off))
                seg_off = (seg_off + 4 + skp) & 0xffffffff
    return out


def rewrite_export_trie(trie, text_vm, map_va):
    """Rebuild export trie adjusting any symbol offset whose VA moved."""
    if not trie:
        return trie
    # Parse all exports (name -> (flags, addr, other))
    exports = []
    def walk(node_off, prefix):
        pos = node_off
        term_sz, pos = read_uleb(trie, pos)
        if term_sz > 0:
            end_term = pos + term_sz
            flags, pos = read_uleb(trie, pos)
            if (flags & 0x08): # REEXPORT
                ord_val, pos = read_uleb(trie, pos)
                end_s = trie.index(0, pos)
                imp = trie[pos:end_s]
                exports.append((prefix, flags, ord_val, imp))
            else:
                sym_off, pos = read_uleb(trie, pos)
                extra = trie[pos:end_term]
                old_va = text_vm + sym_off
                new_va = map_va(old_va)
                exports.append((prefix, flags, new_va - text_vm, extra))
            pos = end_term
        nchild = trie[pos]
        pos += 1
        for _ in range(nchild):
            end_e = trie.index(0, pos)
            edge = trie[pos:end_e]
            pos = end_e + 1
            child_off, pos = read_uleb(trie, pos)
            walk(child_off, prefix + edge)
    walk(0, b"")

    # Check if anything actually changed
    changed = False
    # Rebuild compact trie only if any export offset changed
    def check_changed(node_off):
        pos = node_off
        term_sz, pos = read_uleb(trie, pos)
        if term_sz > 0:
            end_term = pos + term_sz
            flags, p2 = read_uleb(trie, pos)
            if not (flags & 0x08):
                sym_off, _ = read_uleb(trie, p2)
                if map_va(text_vm + sym_off) != text_vm + sym_off:
                    return True
            pos = end_term
        nchild = trie[pos]
        pos += 1
        for _ in range(nchild):
            pos = trie.index(0, pos) + 1
            child_off, pos = read_uleb(trie, pos)
            if check_changed(child_off):
                return True
        return False

    if not check_changed(0):
        return trie

    # Build radix tree and serialize
    class Node:
        __slots__ = ("term", "children", "off")
        def __init__(self):
            self.term = None
            self.children = {}
            self.off = 0
    root = Node()
    for name, flags, val, extra in exports:
        cur = root
        for b in name:
            ch = bytes([b])
            if ch not in cur.children:
                cur.children[ch] = Node()
            cur = cur.children[ch]
        if flags & 0x08:
            cur.term = encode_uleb(flags) + encode_uleb(val) + extra + b"\x00"
        else:
            cur.term = encode_uleb(flags) + encode_uleb(val) + extra

    # Compress single-child non-terminal edges
    def compress(n):
        new_ch = {}
        for k, v in n.children.items():
            compress(v)
            while v.term is None and len(v.children) == 1:
                ck, cv = next(iter(v.children.items()))
                k = k + ck
                v = cv
            new_ch[k] = v
        n.children = new_ch
    compress(root)

    nodes = []
    def collect(n):
        nodes.append(n)
        for k in sorted(n.children):
            collect(n.children[k])
    collect(root)

    # Fixed-point offset calculation
    for _ in range(16):
        cur_off = 0
        moved = False
        for n in nodes:
            if n.off != cur_off:
                n.off = cur_off
                moved = True
            t = n.term or b""
            sz = len(encode_uleb(len(t))) + len(t) + 1
            for k in sorted(n.children):
                sz += len(k) + 1 + len(encode_uleb(n.children[k].off))
            cur_off += sz
        if not moved:
            break

    out = bytearray()
    for n in nodes:
        t = n.term or b""
        out.extend(encode_uleb(len(t)))
        out.extend(t)
        out.append(len(n.children))
        for k in sorted(n.children):
            out.extend(k)
            out.append(0)
            out.extend(encode_uleb(n.children[k].off))
    while len(out) % 4:
        out.append(0)
    return bytes(out)


def compact_dylib(path):
    sign.unsign(path)
    buf = bytearray(open(path, "rb").read())
    ncmds, sizeofcmds = struct.unpack_from("<II", buf, 16)

    # Strip trailing LC_CODE_SIGNATURE if present
    o = 28
    last_o = last_c = last_s = None
    for _ in range(ncmds):
        c, s = struct.unpack_from("<II", buf, o)
        last_o, last_c, last_s = o, c, s
        o += s
    if last_c == 0x1d:
        cs_off = struct.unpack_from("<I", buf, last_o + 8)[0]
        buf[last_o:last_o + last_s] = b"\x00" * last_s
        ncmds -= 1
        sizeofcmds -= last_s
        struct.pack_into("<II", buf, 16, ncmds, sizeofcmds)
        if cs_off and cs_off < len(buf):
            del buf[cs_off:]

    segs = [] # [cmd_off, sn, vm, vsz, fo, fsz, nsects]
    symtab_off = dyld_info_off = None
    o = 28
    for _ in range(ncmds):
        cmd, sz = struct.unpack_from("<II", buf, o)
        if cmd == 1:
            sn = bytes(buf[o+8:o+24].split(b"\x00")[0])
            vm, vsz, fo, fsz, maxp, initp, nsects, sflags = struct.unpack_from("<8I", buf, o + 24)
            segs.append([o, sn, vm, vsz, fo, fsz, nsects])
        elif cmd == 2:
            symtab_off = o
        elif cmd in (0x22, 0x80000022):
            dyld_info_off = o
        o += sz

    text_seg = segs[0]
    assert text_seg[1] == b"__TEXT"
    text_vm = text_seg[2]

    # Assign contiguous 16KB-aligned vmaddrs starting at text_vm
    # n0ir (A8, 16K pages): dyld slides __TEXT to a 16K boundary, so every segment is placed relative
    # to text_vm, on 16K pages of its own and in phase with its file offset. The Skeuse original
    # aligned the absolute address, which puts __DATA on __TEXT's last page when text_vm is only 4K-aligned.
    def place(end, fo):
        return text_vm + ((end - text_vm + 0x3fff) & ~0x3fff) + (fo & 0x3fff)
    cur_vm = text_vm + text_seg[3]
    old_ranges = [] # (old_vm, old_end, delta, seg_idx)
    new_vms = [text_vm]
    old_ranges.append((text_vm, text_vm + text_seg[3], 0, 0))
    for i in range(1, len(segs)):
        cmd_off, sn, vm, vsz, fo, fsz, nsects = segs[i]
        new_vm = place(cur_vm, fo)
        delta = new_vm - vm
        old_ranges.append((vm, vm + vsz, delta, i))
        new_vms.append(new_vm)
        cur_vm = new_vm + vsz

    span_old = (max(s[2] + s[3] for s in segs) - min(s[2] for s in segs)) // (1024 * 1024)
    span_new = (cur_vm - text_vm) // 1024

    def map_va(va):
        for lo, hi, delta, _ in old_ranges:
            if lo <= va < hi:
                return (va + delta) & 0xffffffff
        return va

    def find_delta(va):
        for lo, hi, delta, _ in old_ranges:
            if lo <= va < hi:
                return delta
        return 0

    # Collect __TEXT sections
    text_sects = {}
    so = text_seg[0] + 56
    for _ in range(text_seg[6]):
        secn = bytes(buf[so:so+16].split(b"\x00")[0])
        sa, ss, sfo = struct.unpack_from("<III", buf, so + 32)
        text_sects[secn] = (sa, ss, sfo)
        so += 68

    # 1. Relocate Thumb-2 movw/movt + add rX, pc in __TEXT,__text
    text_hits = 0
    if b"__text" in text_sects:
        tsa, tss, tfo = text_sects[b"__text"]
        # Track recent movw / movt per register (within small window, cleared on branch/call/overwrite)
        # Simpler & super accurate: scan every 2-byte boundary for `add rX, pc` (0x4478..0x447f or 0x44f8..0x44ff)
        # and look back up to 24 bytes for the matching movw rX + movt rX pair!
        end_fo = tfo + tss
        p = tfo
        # First decode instruction stream cleanly from tfo to end_fo
        insns = [] # (fo, va, size, hw1, hw2)
        while p + 2 <= end_fo:
            hw1 = struct.unpack_from("<H", buf, p)[0]
            if is_thumb32(hw1) and p + 4 <= end_fo:
                hw2 = struct.unpack_from("<H", buf, p + 2)[0]
                insns.append((p, tsa + (p - tfo), 4, hw1, hw2))
                p += 4
            else:
                insns.append((p, tsa + (p - tfo), 2, hw1, 0))
                p += 2

        last_movw = {} # rd -> (idx, imm16)
        last_movt = {} # rd -> (idx, imm16)
        for idx, (ifo, iva, isz, hw1, hw2) in enumerate(insns):
            if isz == 4 and is_movw(hw1, hw2):
                rd, imm16 = decode_movw_movt(hw1, hw2)
                last_movw[rd] = (idx, imm16)
            elif isz == 4 and is_movt(hw1, hw2):
                rd, imm16 = decode_movw_movt(hw1, hw2)
                last_movt[rd] = (idx, imm16)
            elif isz == 2 and (hw1 & 0xff78) == 0x4478:
                # add rX, pc : DN = (hw1>>7)&1, Rd = (DN<<3) | (hw1&7)
                rd = ((hw1 >> 4) & 8) | (hw1 & 7)
                if rd in last_movw and rd in last_movt:
                    wi, lo = last_movw[rd]
                    ti, hi = last_movt[rd]
                    if idx - wi <= 10 and idx - ti <= 10:
                        imm32 = ((hi << 16) | lo) & 0xffffffff
                        target = (iva + 4 + imm32) & 0xffffffff
                        delta = find_delta(target)
                        if delta != 0:
                            new_imm32 = (imm32 + delta) & 0xffffffff
                            w_fo = insns[wi][0]
                            t_fo = insns[ti][0]
                            nh1, nh2 = encode_movw_movt(False, rd, new_imm32 & 0xffff)
                            struct.pack_into("<HH", buf, w_fo, nh1, nh2)
                            nh1, nh2 = encode_movw_movt(True, rd, (new_imm32 >> 16) & 0xffff)
                            struct.pack_into("<HH", buf, t_fo, nh1, nh2)
                            text_hits += 1
                last_movw.pop(rd, None)
                last_movt.pop(rd, None)
            elif isz == 2 and (hw1 & 0xf800) == 0x4800:
                # ldr rT, [pc, #imm8*4] - clear tracking for rT
                rd = (hw1 >> 8) & 7
                last_movw.pop(rd, None)
                last_movt.pop(rd, None)

    # 2. Relocate ARM stubs & stub_helper literal offsets
    stub_hits = 0
    for secn in (b"__stubs", b"__picsymbolstub4", b"__stub_helper"):
        if secn not in text_sects:
            continue
        sa, ss, sfo = text_sects[secn]
        p = sfo
        while p + 16 <= sfo + ss:
            w0, w1, w2, w3 = struct.unpack_from("<4I", buf, p)
            # Standard ARM stub: ldr ip,[pc,#4] (e59fc004); add ip,pc,ip (e08fc00c); ldr pc,[ip] (e59cf000); .long rel
            if w0 == 0xe59fc004 and w1 == 0xe08fc00c and w2 == 0xe59cf000:
                add_va = sa + (p - sfo) + 4
                target = (add_va + 8 + w3) & 0xffffffff
                delta = find_delta(target)
                if delta != 0:
                    struct.pack_into("<I", buf, p + 12, (w3 + delta) & 0xffffffff)
                    stub_hits += 1
                p += 16
                continue
            # stub_helper header: ldr ip,[pc,#12] (e59fc00c); add ip,pc,ip (e08fc00c) ...
            if w0 == 0xe59fc00c and w1 == 0xe08fc00c:
                # Two literal pools at +20 (dyld_private) and +24 (dyld_stub_binder)
                for lit_off, add_off in [(20, 4), (24, 16)]:
                    if p + lit_off + 4 <= sfo + ss:
                        rel = struct.unpack_from("<I", buf, p + lit_off)[0]
                        add_va = sa + (p - sfo) + add_off
                        target = (add_va + 8 + rel) & 0xffffffff
                        delta = find_delta(target)
                        if delta != 0:
                            struct.pack_into("<I", buf, p + lit_off, (rel + delta) & 0xffffffff)
                            stub_hits += 1
                p += 28
                continue
            p += 4

    # 3. Relocate all rebase pointers in __DATA*
    rebase_hits = 0
    if dyld_info_off is not None:
        di = list(struct.unpack_from("<10I", buf, dyld_info_off + 8))
        if di[0] and di[1]:
            rb_list = parse_rebase_offsets(bytes(buf[di[0]:di[0]+di[1]]))
            for sidx, soff in rb_list:
                if sidx < len(segs):
                    sfo = segs[sidx][4]
                    if sfo + soff + 4 <= len(buf):
                        val = struct.unpack_from("<I", buf, sfo + soff)[0]
                        nval = map_va(val)
                        if nval != val:
                            struct.pack_into("<I", buf, sfo + soff, nval)
                            rebase_hits += 1

        # 4. Update export trie if any exported data symbol moved
        if di[8] and di[9]:
            old_exp = bytes(buf[di[8]:di[8]+di[9]])
            new_exp = rewrite_export_trie(old_exp, text_vm, map_va)
            if new_exp != old_exp:
                if len(new_exp) <= di[9]:
                    buf[di[8]:di[8]+len(new_exp)] = new_exp
                    di[9] = len(new_exp)
                else:
                    while len(buf) % 4:
                        buf.append(0)
                    di[8] = len(buf)
                    di[9] = len(new_exp)
                    buf.extend(new_exp)
                struct.pack_into("<10I", buf, dyld_info_off + 8, *di)

    # 5. Update LC_SYMTAB n_value
    if symtab_off is not None:
        symoff, nsyms, stroff, strsize = struct.unpack_from("<4I", buf, symtab_off + 8)
        for i in range(nsyms):
            n_strx, n_type, n_sect, n_desc, n_val = struct.unpack_from("<IBBHI", buf, symoff + i * 12)
            if (n_type & 0x0e) == 0x0e: # N_SECT
                nval = map_va(n_val)
                if nval != n_val:
                    struct.pack_into("<I", buf, symoff + i * 12 + 8, nval)

    # 6. Update LC_SEGMENT vmaddrs & section addrs (and __LINKEDIT size if export trie grew)
    for i, (cmd_off, sn, vm, vsz, fo, fsz, nsects) in enumerate(segs):
        delta = new_vms[i] - vm
        struct.pack_into("<I", buf, cmd_off + 24, new_vms[i])
        if sn == b"__LINKEDIT":
            new_fsz = len(buf) - fo
            new_vsz = (new_fsz + 0x3fff) & ~0x3fff
            struct.pack_into("<I", buf, cmd_off + 28, max(vsz, new_vsz))
            struct.pack_into("<I", buf, cmd_off + 36, new_fsz)
        so = cmd_off + 56
        for _ in range(nsects):
            sa = struct.unpack_from("<I", buf, so + 32)[0]
            if vm <= sa < vm + vsz:
                struct.pack_into("<I", buf, so + 32, (sa + delta) & 0xffffffff)
            so += 68

    with open(path, "wb") as wf:
        wf.write(buf)
    sign.sign(path)
    print(f"  {os.path.basename(path):26s}: {span_old:3d} MB -> {span_new:4d} KB  "
          f"(text={text_hits}, stubs={stub_hits}, rebases={rebase_hits})")


if __name__ == "__main__":
    for p in sys.argv[1:]:
        compact_dylib(p)
