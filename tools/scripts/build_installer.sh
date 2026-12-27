#!/bin/bash
# Build n0ir_installer, the program that the install ramdisk runs (arm64).
#
# usage: build_installer.sh <output folder>
set -euo pipefail
OUT=${1:?usage: build_installer.sh <output folder>}
. "$(dirname "$0")/lib/toolchain.sh"
OUT=$(full_path "$OUT")

ios_program64 "$DEVICE/installer/installer.c" "$OUT/n0ir_installer" CoreFoundation
ios_sign "$OUT/n0ir_installer" "$ENTITLEMENTS/n0ir_installer.plist"
