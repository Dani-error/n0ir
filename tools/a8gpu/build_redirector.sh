#!/bin/bash
# Build the OpenGLES redirector for the A8 GPU bridge.
#
# The rebuild step renames the whole iOS 10 GL stack to a self-consistent
# "OpenGLE1" (so GLEngine/libGFXShared/etc. can coexist with iOS 6's cached
# copies). But iOS 6's QuartzCore imports two-level from "OpenGLES". So we drop a
# tiny redirector at the real OpenGLES path whose only job is to re-export
# OpenGLE1: dyld loads it (once the cache LC_ID is flipped, see ios6_gpu_push.sh)
# and forwards every "from OpenGLES" import into our stack.
#
# CRITICAL: stamp compatibility_version 1.0.0. QuartzCore's LC_LOAD_DYLIB for
# OpenGLES requires compat >= 1.0.0; a default 0.0.0 stamp makes backboardd
# crash-loop with "Incompatible library version: ... OpenGLES provides 0.0.0".
set -e
OUT=${N0IR_GPU_OUT:-work/a8gpu/se_hardware}
OGLE1="$OUT/System/Library/Frameworks/OpenGLE1.framework/OpenGLE1"
DEST="$OUT/System/Library/Frameworks/OpenGLES.framework/OpenGLES"
TMP=$(mktemp -d)

echo '' | xcrun clang -x c -target armv7s-apple-ios6.0 -c -o "$TMP/empty.o" -
xcrun ld -arch armv7s -dylib -platform_version ios 6.0 6.0 \
  -compatibility_version 1.0.0 -current_version 1.0.0 \
  -install_name /System/Library/Frameworks/OpenGLES.framework/OpenGLES \
  -reexport_library "$OGLE1" \
  -o "$DEST" "$TMP/empty.o"
codesign -f -s - "$DEST"
rm -rf "$TMP"

echo "redirector -> $DEST"
xcrun dyld_info "$DEST" | grep -iE 'malformed|error' && echo "WARN: malformed" || echo "dyld_info clean"
otool -l "$DEST" | grep -A4 LC_ID_DYLIB | grep -iE 'name|version'
