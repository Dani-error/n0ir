#!/usr/bin/env python3
# n0ir A8 GPU bridge — locate the OpenGLES LC_ID bytes to flip in an armv7s
# dyld_shared_cache. Flipping OpenGLES -> OpenGL6S in the OpenGLES image's own
# LC_ID_DYLIB string makes dyld stop serving the cached OpenGLES for the real
# path, so it falls through to the on-disk redirector (see ios6_gpu_push.sh).
# Prints the two 'E' byte offsets (the two "OpenGLES" components of the install
# path, 19 bytes apart) to poke from 0x45 ('E') to 0x36 ('6').
#
# Usage:  python3 -I find_opengles_lcid.py <dyld_shared_cache_armv7s>
#
# Assisted-by: Claude Code
import struct, sys

def main(path):
    data = open(path, "rb").read()
    mo, mc = struct.unpack_from("<II", data, 0x10)
    io, ic = struct.unpack_from("<II", data, 0x18)
    maps = [struct.unpack_from("<QQQII", data, mo + i * 32) for i in range(mc)]

    def va2fo(va):
        for a, s, fo, _, _ in maps:
            if a <= va < a + s:
                return fo + (va - a)
        return None

    target = "/System/Library/Frameworks/OpenGLES.framework/OpenGLES"
    for i in range(ic):
        a, _mt, _ino, po, _ = struct.unpack_from("<QQQII", data, io + i * 32)
        p = data[po:data.index(b"\0", po)].decode("latin1")
        if p != target:
            continue
        fo = va2fo(a)
        nc = struct.unpack_from("<I", data, fo + 16)[0]
        o = fo + 28
        for _ in range(nc):
            cmd, sz = struct.unpack_from("<II", data, o)
            if cmd == 0xd:  # LC_ID_DYLIB
                noff = struct.unpack_from("<I", data, o + 8)[0]
                so = o + noff
                s = data[so:data.index(b"\0", so)].decode("latin1")
                e1 = so + s.index("OpenGLES") + 6
                e2 = so + s.rindex("OpenGLES") + 6
                assert data[e1] == data[e2] == 0x45, "expected 'E' (0x45)"
                print(f"LC_ID string : {s}")
                print(f"flip offsets : {hex(e1)} {hex(e2)}  ({e2 - e1} apart; 0x45 'E' -> 0x36 '6')")
                print(f"n0ir_poke    : n0ir_poke <cache> {hex(e1)} 36 45 ; {hex(e2)} 36 45")
                return 0
    print("OpenGLES image not found in cache", file=sys.stderr)
    return 1

if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1]))
