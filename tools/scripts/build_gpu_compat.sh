#!/bin/bash
# Build libn0irGPUCompat.dylib (armv7), what iOS 10's GPU libraries miss on iOS 6, and the shader compiler service (arm64).
#
# usage: build_gpu_compat.sh <output folder>
set -euo pipefail
OUT=${1:?usage: build_gpu_compat.sh <output folder>}
. "$(dirname "$0")/lib/toolchain.sh"
OUT=$(full_path "$OUT")
make_tmp

write_tbd "$TMP/CoreFoundation.tbd" armv7 /System/Library/Frameworks/CoreFoundation.framework/CoreFoundation \
    "_CFBooleanGetTypeID, _CFBooleanGetValue, _CFDictionaryCreate, _CFGetTypeID, _CFRelease"
write_tbd "$TMP/MobileGestalt.tbd" armv7 /usr/lib/libMobileGestalt.dylib \
    "_MGCopyAnswer"
write_tbd "$TMP/libSystem.tbd" armv7 /usr/lib/libSystem.B.dylib \
    "_cosf, _sinf, _dispatch_queue_create, _dispatch_set_target_queue, _dlopen, _dlsym, _free, _malloc, _pthread_once, \
     _memcpy, _strlcat, _strlcpy, _socket, _connect, _close, __dyld_register_func_for_add_image, _setsockopt, \
     ___error, _read, _write, _getprogname, _xpc_dictionary_get_data, _xpc_dictionary_get_uint64, _xpc_dictionary_create, \
     _xpc_retain, _xpc_dictionary_set_bool, _xpc_dictionary_set_data, __xpc_error_connection_invalid, dyld_stub_binder"

# -marm: see build_device.sh.
for name in n0ir_gpucompat n0ir_gl_rowbytes; do
    ios_clang -target armv7-apple-ios6.0 -marm -Os -ffreestanding -fno-builtin -fno-stack-protector \
        -D_FORTIFY_SOURCE=0 -Wall ${N0IR_CFLAGS:-} -c "$DEVICE/gpu/$name.c" -o "$TMP/$name.o"
done
ios_ld -arch armv7 -platform_version ios 6.0 6.0 -dylib \
    -install_name /usr/lib/libn0irGPUCompat.dylib -compatibility_version 1.0.0 -current_version 1.0.0 \
    -o "$OUT/libn0irGPUCompat.dylib" "$TMP/n0ir_gpucompat.o" "$TMP/n0ir_gl_rowbytes.o" \
    "$TMP/CoreFoundation.tbd" "$TMP/MobileGestalt.tbd" "$TMP/libSystem.tbd"
ios_sign "$OUT/libn0irGPUCompat.dylib"

ios_program64 "$DEVICE/gpu/agx_compilerd.c" "$OUT/agx_compilerd"
ios_sign "$OUT/agx_compilerd"
