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

"""Inject LC_LOAD_DYLIB /usr/lib/libSkeuSECompat.dylib and rebind the 18 iOS 10+
symbols in the native 32-bit armv7s Apple A9 GPU binaries (AGXMetalA9,
AppleMetalGLRenderer, Metal, IOAccelerator) to libSkeuSECompat.dylib so they
load cleanly on iOS 6.1.4 dyld with two-level namespace intact.
"""
import os
import struct
import sys

COMPAT_PATH = b"/usr/lib/libn0irGPUCompat.dylib"
COMPAT_SYMS = {
    b"__CFRuntimeCreateInstance",
    b"___sincosf_stret",
    b"___strlcat_chk",
    b"___strlcpy_chk",
    b"_IOSurfaceAllowsPixelSizeCasting",
    b"_MGGetBoolAnswer",
    b"___NSDictionary0__",
    b"__os_activity_create",
    b"__os_activity_current",
    b"__os_log_default",
    b"__os_log_impl",
    b"__os_nospin_lock_lock",
    b"__os_nospin_lock_unlock",
    b"_dispatch_pthread_root_queue_copy_current",
    b"_dispatch_queue_attr_make_with_qos_class",
    b"_dispatch_queue_create_with_target$V2",
    b"_fscache_get_cache_keys",
    b"_fscache_open_with_key",
    b"_kdebug_trace",
    b"_kdebug_trace_string",
    b"_os_activity_scope_enter",
    b"_os_activity_scope_leave",
    b"_os_log_type_enabled",
    b"__os_trace_with_buffer",
    b"_fscache_maps_async",
    b"_xpc_connection_send_message_with_reply_sync",
}


def read_uleb(buf, pos):
    res = 0
    shift = 0
    while True:
        b = buf[pos]
        pos += 1
        res |= (b & 0x7f) << shift
        if (b & 0x80) == 0:
            break
        shift += 7
    return res, pos


def read_sleb(buf, pos):
    res = 0
    shift = 0
    while True:
        b = buf[pos]
        pos += 1
        res |= (b & 0x7f) << shift
        shift += 7
        if (b & 0x80) == 0:
            if b & 0x40:
                res |= -(1 << shift)
            break
    return res, pos


def encode_uleb(v):
    out = bytearray()
    while True:
        b = v & 0x7f
        v >>= 7
        if v:
            b |= 0x80
        out.append(b)
        if not v:
            break
    return bytes(out)


def encode_sleb(v):
    out = bytearray()
    more = True
    while more:
        b = v & 0x7f
        v >>= 7
        if (v == 0 and (b & 0x40) == 0) or (v == -1 and (b & 0x40) != 0):
            more = False
        else:
            b |= 0x80
        out.append(b)
    return bytes(out)


def emit_dylib_ord(ord_val):
    if 0 <= ord_val <= 15:
        return bytes([0x10 | ord_val])
    elif ord_val > 15:
        return bytes([0x20]) + encode_uleb(ord_val)
    else:
        return bytes([0x30 | (ord_val & 0x0f)])


def rewrite_bind_stream(stream, compat_ord, is_lazy=False):
    """Rewrite a dyld bind / lazy_bind opcode stream so any symbol in COMPAT_SYMS
    temporarily sets dylib_ordinal = compat_ord and restores the previous ordinal
    for subsequent symbols."""
    out = bytearray()
    pos = 0
    n = len(stream)
    cur_ord = 0
    emitted_ord = None
    rebound = 0

    while pos < n:
        op_byte = stream[pos]
        pos += 1
        op = op_byte & 0xf0
        imm = op_byte & 0x0f

        if op == 0x00: # BIND_OPCODE_DONE
            out.append(op_byte)
            if not is_lazy:
                break
        elif op == 0x10: # SET_DYLIB_ORDINAL_IMM
            cur_ord = imm
            out.append(op_byte)
            emitted_ord = cur_ord
        elif op == 0x20: # SET_DYLIB_ORDINAL_ULEB
            val, pos = read_uleb(stream, pos)
            cur_ord = val
            out.extend(emit_dylib_ord(cur_ord))
            emitted_ord = cur_ord
        elif op == 0x30: # SET_DYLIB_SPECIAL_IMM
            cur_ord = (imm - 16) if imm >= 8 else imm
            out.append(op_byte)
            emitted_ord = cur_ord
        elif op == 0x40: # SET_SYMBOL_TRAILING_FLAGS_IMM
            end = stream.index(0, pos)
            sym = bytes(stream[pos:end])
            pos = end + 1
            if sym in COMPAT_SYMS:
                out.extend(emit_dylib_ord(compat_ord))
                emitted_ord = compat_ord
                rebound += 1
            elif emitted_ord != cur_ord:
                out.extend(emit_dylib_ord(cur_ord))
                emitted_ord = cur_ord
            out.append(op_byte)
            out.extend(sym)
            out.append(0)
        elif op == 0x50: # SET_TYPE_IMM
            out.append(op_byte)
        elif op == 0x60: # SET_ADDEND_SLEB
            val, pos = read_sleb(stream, pos)
            out.append(op_byte)
            out.extend(encode_sleb(val))
        elif op == 0x70: # SET_SEGMENT_AND_OFFSET_ULEB
            val, pos = read_uleb(stream, pos)
            out.append(op_byte)
            out.extend(encode_uleb(val))
        elif op == 0x80: # ADD_ADDR_ULEB
            val, pos = read_uleb(stream, pos)
            out.append(op_byte)
            out.extend(encode_uleb(val))
        elif op == 0x90: # DO_BIND
            out.append(op_byte)
        elif op == 0xa0: # DO_BIND_ADD_ADDR_ULEB
            val, pos = read_uleb(stream, pos)
            out.append(op_byte)
            out.extend(encode_uleb(val))
        elif op == 0xb0: # DO_BIND_ADD_ADDR_IMM_SCALED
            out.append(op_byte)
        elif op == 0xc0: # DO_BIND_ULEB_TIMES_SKIPPING_ULEB
            cnt, pos = read_uleb(stream, pos)
            skp, pos = read_uleb(stream, pos)
            out.append(op_byte)
            out.extend(encode_uleb(cnt))
            out.extend(encode_uleb(skp))
        else:
            raise RuntimeError(f"Unknown bind opcode {op_byte:#x}")
    return bytes(out), rebound


def patch_binary(path):
    buf = bytearray(open(path, "rb").read())
    ncmds, sizeofcmds = struct.unpack_from("<II", buf, 16)
    off = 28
    nlibs = 0
    already_ord = None
    dyld_info_off = None
    linkedit_off = None
    symtab_off = None
    for _ in range(ncmds):
        cmd, sz = struct.unpack_from("<II", buf, off)
        if cmd in (0xc, 0x18, 0x80000018, 0x8000001f):
            nlibs += 1
            name_off = struct.unpack_from("<I", buf, off + 8)[0]
            name = buf[off + name_off:off + sz].split(b"\x00")[0]
            if name == COMPAT_PATH:
                already_ord = nlibs
        elif cmd in (0x22, 0x80000022): # LC_DYLD_INFO[_ONLY]
            dyld_info_off = off
        elif cmd == 1: # LC_SEGMENT
            segname = buf[off+8:off+24].split(b"\x00")[0]
            if segname == b"__LINKEDIT":
                linkedit_off = off
        elif cmd == 2: # LC_SYMTAB
            symtab_off = off
        off += sz

    if already_ord is not None:
        compat_ord = already_ord
    else:
        # Append LC_LOAD_DYLIB for /usr/lib/libSkeuSECompat.dylib
        lc_name = COMPAT_PATH + b"\x00"
        lc_sz = (24 + len(lc_name) + 3) & ~3
        lc_bytes = struct.pack("<IIIIII", 0xc, lc_sz, 24, 2, 0x10000, 0x10000) + lc_name.ljust(lc_sz - 24, b"\x00")
        end_cmds = 28 + sizeofcmds
        if any(b != 0 for b in buf[end_cmds:end_cmds + lc_sz]):
            raise RuntimeError(f"{path}: no zero padding for LC_LOAD_DYLIB")
        buf[end_cmds:end_cmds + lc_sz] = lc_bytes
        struct.pack_into("<II", buf, 16, ncmds + 1, sizeofcmds + lc_sz)
        compat_ord = nlibs + 1

    # Rewrite bind & lazy_bind streams in LC_DYLD_INFO and append at end of __LINKEDIT
    di = list(struct.unpack_from("<10I", buf, dyld_info_off + 8))
    # di: rebase_off, rebase_sz, bind_off, bind_sz, weak_off, weak_sz, lazy_off, lazy_sz, exp_off, exp_sz
    total_rebound = 0
    for idx_off, idx_sz, is_lazy in [(2, 3, False), (6, 7, True)]:
        boff, bsz = di[idx_off], di[idx_sz]
        if boff and bsz:
            new_stream, cnt = rewrite_bind_stream(buf[boff:boff+bsz], compat_ord, is_lazy=is_lazy)
            total_rebound += cnt
            if cnt > 0:
                if len(new_stream) <= bsz:
                    buf[boff:boff+len(new_stream)] = new_stream
                    if len(new_stream) < bsz:
                        buf[boff+len(new_stream):boff+bsz] = b"\x00" * (bsz - len(new_stream))
                    di[idx_sz] = len(new_stream)
                else:
                    # Append to end of file and grow __LINKEDIT filesize/vmsize
                    while len(buf) % 4:
                        buf.append(0)
                    new_off = len(buf)
                    buf.extend(new_stream)
                    di[idx_off] = new_off
                    di[idx_sz] = len(new_stream)
    struct.pack_into("<10I", buf, dyld_info_off + 8, *di)

    # Update __LINKEDIT filesize & vmsize if file grew
    if linkedit_off is not None:
        vmaddr, vmsize, fileoff, filesize = struct.unpack_from("<IIII", buf, linkedit_off + 24)
        new_fsz = len(buf) - fileoff
        if new_fsz > filesize:
            new_vsz = (new_fsz + 0x3fff) & ~0x3fff
            struct.pack_into("<II", buf, linkedit_off + 28, max(vmsize, new_vsz), fileoff)
            struct.pack_into("<I", buf, linkedit_off + 36, new_fsz)

    # Also update nlist n_desc library ordinals for COMPAT_SYMS
    if symtab_off is not None:
        symoff, nsyms, stroff, strsize = struct.unpack_from("<IIII", buf, symtab_off + 8)
        for i in range(nsyms):
            n_strx, n_type, n_sect, n_desc, n_value = struct.unpack_from("<IBBHI", buf, symoff + i * 12)
            if (n_type & 0x0e) == 0 and (n_type & 0x01): # N_UNDF | N_EXT
                end = buf.index(0, stroff + n_strx)
                sym = bytes(buf[stroff + n_strx:end])
                if sym in COMPAT_SYMS:
                    n_desc = (n_desc & 0x00ff) | ((compat_ord & 0xff) << 8)
                    struct.pack_into("<H", buf, symoff + i * 12 + 6, n_desc)

    with open(path, "wb") as f:
        f.write(buf)
    print(f"  {os.path.basename(path)}: added libSkeuSECompat (ord={compat_ord}), "
          f"rebound {total_rebound} symbol entries cleanly.")


if __name__ == "__main__":
    for p in sys.argv[1:]:
        patch_binary(p)
