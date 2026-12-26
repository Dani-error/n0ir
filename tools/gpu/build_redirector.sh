#!/bin/bash
# Build the stand-in for OpenGLES. Usage: tools/gpu/build_redirector.sh <out dir>      (see common/toolchain.sh)
#
# iOS 10's GL libraries get new names (OpenGLE1, ...) so that they can live next to iOS 6's own in the shared cache. But
# iOS 6's QuartzCore asks for OpenGLES. This library takes its place, for backboardd only, and passes everything on to
# OpenGLE1.
#
# compatibility_version must be 1.0.0: with 0.0.0 backboardd does not start ("Incompatible library version").
set -euo pipefail
OUT=$(cd "${1:?usage: build_redirector.sh <out dir>}" && pwd)
. "$(dirname "$0")/../common/toolchain.sh"
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
printf -- "--- !tapi-tbd\ntbd-version: 4\ntargets: [ armv7s-ios ]\ninstall-name: '/System/Library/Frameworks/OpenGLE1.framework/OpenGLE1'\n...\n" > "$TMP/OpenGLE1.tbd"
echo '' | ios_clang -x c -target armv7s-apple-ios6.0 -c -o "$TMP/empty.o" -
ios_ld -arch armv7s -dylib -platform_version ios 6.0 6.0 -compatibility_version 1.0.0 -current_version 1.0.0 \
    -install_name /System/Library/Frameworks/OpenGLES.framework/OpenGLES -reexport_library "$TMP/OpenGLE1.tbd" \
    -o "$OUT/OpenGLES" "$TMP/empty.o"
ios_sign "$OUT/OpenGLES"
