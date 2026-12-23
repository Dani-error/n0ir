#!/bin/bash
# Build the armv7 APFS mount helper for the iOS 6 userland (iPod5,1 rootfs =
# A5 = plain armv7, so NOT armv7s). Dynamic + ad-hoc signed, Skeuse-style.
# Usage: build_mount_apfs.sh <out> <compat_libSystem_armv7.tbd>
set -e
OUT=${1:?out} TBD=${2:?libSystem armv7 tbd}
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
xcrun clang -target armv7-apple-ios6.0 -arch armv7 -marm -O1 -fno-stack-protector -Wall \
  -c "$(dirname "$0")/n0ir_mount_apfs.c" -o "$T/m.o" 2>&1 | grep -v "sysroot" || true
xcrun ld -arch armv7 -platform_version ios 6.0 6.0 -e _amain -o "$OUT" "$T/m.o" "$TBD"
codesign -f -s - "$OUT"
echo "built armv7 $OUT"
