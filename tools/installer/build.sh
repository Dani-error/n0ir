#!/bin/bash
# Build n0ir_installer, the program the install ramdisk runs (arm64).
# Usage: tools/installer/build.sh <output file>      (needs Xcode)
set -euo pipefail
OUT=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
cd "$(dirname "$0")"
xcrun --sdk iphoneos clang -arch arm64 -mios-version-min=10.0 -Os -Wall -Wno-unused-function \
    installer.c -framework CoreFoundation -o "$OUT"
codesign -f -s - --entitlements installer.ent.plist "$OUT"
