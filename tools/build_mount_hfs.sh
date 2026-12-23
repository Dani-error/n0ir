#!/bin/bash
# Build the arm64 HFS+ mount helper ("mhfs") for the iOS 10 SSH ramdisk.
# The stock /sbin/mount_hfs refuses to mount in a bare restore ramdisk
# ("Could not create property for re-key environment check"); this stub calls
# mount(2) directly with the XNU hfs_mount_args struct, skipping that probe.
# Bake it into the ramdisk SSH payload (e.g. ./bin/mhfs) and run:
#   mhfs /dev/disk0s2 /mnt1            (root, rw)
#   mhfs -o nosuid,nodev /dev/disk0s1 /mnt2   (data)
# Usage: build_mount_hfs.sh <out>
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
OUT=${1:?out}
SDK=$(xcrun --sdk iphoneos --show-sdk-path)
xcrun --sdk iphoneos clang -target arm64-apple-ios10.0 -arch arm64 -isysroot "$SDK" \
  -O1 -fno-stack-protector -Wall "$HERE/n0ir_mount_hfs.c" -o "$OUT"
codesign -f -s - --entitlements "$HERE/mount_hfs.ent.plist" "$OUT"
echo "built arm64 (entitled) $OUT"
