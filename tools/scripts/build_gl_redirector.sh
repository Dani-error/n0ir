#!/bin/bash
# Build the stand-in for OpenGLES.
#
# iOS 10's GL libraries get new names (OpenGLE1, ...) so that they can live next to iOS 6's own in the shared cache. But
# iOS 6's QuartzCore asks for OpenGLES. This library takes its place, for backboardd only, and passes everything on to
# OpenGLE1.
#
# usage: build_gl_redirector.sh <output folder>
set -euo pipefail
OUT=${1:?usage: build_gl_redirector.sh <output folder>}
. "$(dirname "$0")/lib/toolchain.sh"
OUT=$(full_path "$OUT")
make_tmp

write_tbd "$TMP/OpenGLE1.tbd" armv7s /System/Library/Frameworks/OpenGLE1.framework/OpenGLE1
echo '' | ios_clang -x c -target armv7s-apple-ios6.0 -c -o "$TMP/empty.o" -

# compatibility_version must be 1.0.0: with 0.0.0 backboardd does not start ("Incompatible library version").
ios_ld -arch armv7s -platform_version ios 6.0 6.0 -dylib \
    -install_name /System/Library/Frameworks/OpenGLES.framework/OpenGLES \
    -compatibility_version 1.0.0 -current_version 1.0.0 \
    -reexport_library "$TMP/OpenGLE1.tbd" -o "$OUT/OpenGLES" "$TMP/empty.o"
ios_sign "$OUT/OpenGLES"
