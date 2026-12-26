#!/bin/bash
# Build n0ir_installer, the program the install ramdisk runs (arm64).
# Usage: tools/installer/build.sh <output file>      (see ../common/toolchain.sh)
set -euo pipefail
OUT=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
cd "$(dirname "$0")"
. ../common/toolchain.sh
ios_program64 installer.c "$OUT" CoreFoundation
ios_sign "$OUT" installer.ent.plist
