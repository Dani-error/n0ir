#!/bin/bash
# Build the armv7 APFS mount helper for the iOS 6 userland (iPod5,1 rootfs =
# A5 = plain armv7, NOT armv7s). Dynamic + ad-hoc signed WITH the
# com.apple.private.security.disk-device-access entitlement (the one the real
# iOS 10 mount_apfs carries -- without it the sandbox denies raw-device access
# to /dev/disk0s1sN, so fresh mounts and rw remounts fail EPERM).
# Usage: build_mount_apfs.sh <out> <compat_libSystem_armv7.tbd>
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
OUT=${1:?out} TBD=${2:?libSystem armv7 tbd}
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
xcrun clang -target armv7-apple-ios6.0 -arch armv7 -marm -O1 -fno-stack-protector -Wall \
  -c "$HERE/n0ir_mount_apfs.c" -o "$T/m.o" 2>&1 | grep -v "sysroot" || true
xcrun ld -arch armv7 -platform_version ios 6.0 6.0 -e _amain -o "$OUT" "$T/m.o" "$TBD"
codesign -f -s - --entitlements "$HERE/mount_apfs.ent.plist" "$OUT"
echo "built armv7 (entitled) $OUT"
