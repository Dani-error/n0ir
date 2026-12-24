#!/bin/bash
# Build libn0irGPUCompat.dylib (armv7) and the arm64 shader compiler daemon.
# Usage: tools/a8gpu/build_shim.sh <out dir>      (needs Xcode)
# -marm: current ld drops the Thumb bit of constructors, see tools/build_ios6_helpers.sh.
set -euo pipefail
cd "$(dirname "$0")"
OUT=${1:?usage: build_shim.sh <out dir>}; mkdir -p "$OUT"
T=$(mktemp -d)
tbd() { # <file> <install name> <symbols>
    printf -- "--- !tapi-tbd\ntbd-version: 4\ntargets: [ armv7-ios ]\ninstall-name: '%s'\nexports:\n  - targets: [ armv7-ios ]\n    symbols: [ %s ]\n...\n" "$2" "$3" > "$T/$1.tbd"
}
tbd cf /System/Library/Frameworks/CoreFoundation.framework/CoreFoundation \
    "_CFBooleanGetTypeID, _CFBooleanGetValue, _CFDictionaryCreate, _CFGetTypeID, _CFRelease"
tbd mg /usr/lib/libMobileGestalt.dylib "_MGCopyAnswer"
tbd sys /usr/lib/libSystem.B.dylib "_cosf, _sinf, _dispatch_queue_create, _dispatch_set_target_queue, _dlopen, _dlsym, \
_free, _malloc, _pthread_once, _memcpy, _strlcat, _strlcpy, _socket, _connect, _close, __dyld_register_func_for_add_image, _setsockopt, ___error, _read, _write, _getprogname, \
_xpc_dictionary_get_data, _xpc_dictionary_get_uint64, _xpc_dictionary_create, _xpc_retain, _xpc_dictionary_set_bool, \
_xpc_dictionary_set_data, __xpc_error_connection_invalid, dyld_stub_binder"
for f in n0ir_gpucompat n0ir_gl_rowbytes; do
    xcrun clang -target armv7-apple-ios6.0 -marm -Os -ffreestanding -fno-builtin -fno-stack-protector -Wall ${N0IR_CFLAGS:-} \
        -c $f.c -o "$T/$f.o"
done
xcrun ld -arch armv7 -platform_version ios 6.0 6.0 -dylib -install_name /usr/lib/libn0irGPUCompat.dylib \
    -compatibility_version 1.0.0 -current_version 1.0.0 -o "$OUT/libn0irGPUCompat.dylib" "$T/n0ir_gpucompat.o" "$T/n0ir_gl_rowbytes.o" "$T/cf.tbd" "$T/mg.tbd" "$T/sys.tbd"
codesign -f -s - "$OUT/libn0irGPUCompat.dylib"
xcrun --sdk iphoneos clang -arch arm64 -miphoneos-version-min=10.0 -Os -Wall -Wl,-no_fixup_chains \
    -o "$OUT/agx_compilerd" agx_compilerd.c
codesign -f -s - "$OUT/agx_compilerd"
