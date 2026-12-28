#!/bin/bash
# Build the programs n0ir runs on the computer: gaster, img4 and iBoot64Patcher from vendor/, and the tweak converter.
#
# usage: build_host.sh <output folder>
#
# Needs Xcode; on Linux clang, make, xxd, libusb and OpenSSL. N0IR_PORTABLE=1 builds the Linux way on a Mac.
# Everything is built in a copy, so vendor/ stays as it is.
set -euo pipefail
[ $# -eq 1 ] || { echo "usage: build_host.sh <output folder>"; exit 2; }
TOOLS=$(cd "$(dirname "$0")/.." && pwd)
VENDOR=$TOOLS/../vendor
mkdir -p "$1"
OUT=$(cd "$1" && pwd)
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
cp -R "$VENDOR"/{gaster,img4lib,iBoot64Patcher,libgeneral,libinsn,libpatchfinder} "$TMP"
cd "$TMP"

# Run a command. Show what it says only if it fails, and then the errors first.
quiet() {
    "$@" > log 2>&1 && return
    grep -iE 'error|undefined|referenced from|^  "' log | head -30 | grep . || tail -30 log
    exit 1
}

# usage: change <sed expression> <file>
change() {
    sed "$1" "$2" > changed
    mv changed "$2"
}

# ---- gaster, img4 and the tweak converter
# The converter depends on the model's page size, so there is one for each: tweakfix_iPod7,1 ...
# usage: build_tweakfix <compiler and flags> [-- <libraries>]
build_tweakfix() {
    local folder compiler=() libraries=()
    while [ $# -gt 0 ] && [ "$1" != -- ]; do
        compiler+=("$1")
        shift
    done
    [ $# -eq 0 ] || libraries=("${@:2}")
    for folder in "$TOOLS"/models/*/; do
        quiet "${compiler[@]}" -Os -Wall -Wno-deprecated-declarations -I"$folder" \
            -o "tweakfix_$(basename "$folder")" "$TOOLS/device/tweaks/n0ir_tweakfix.c" ${libraries[@]+"${libraries[@]}"}
    done
}

if [ "$(uname)" = Darwin ] && [ -z "${N0IR_PORTABLE:-}" ]; then
    CXX=(xcrun clang++ -mmacosx-version-min=11.0)
    quiet make -C gaster macos
    quiet make -C img4lib/lzfse
    quiet make -C img4lib COMMONCRYPTO=1 img4
    build_tweakfix cc
else
    CXX=(clang++ -pthread)
    # Linked like every other program: the static libusb and OpenSSL of Linux need more libraries than the Makefile names.
    change 's/ -static$//' gaster/Makefile
    quiet make -C gaster libusb CC=clang
    # OpenSSL 4 no longer has this call. Every version since 1.1 cleans up by itself.
    change '/ERR_remove_state(0);/d' img4lib/libvfs/vfs_img4.c
    quiet make -C img4lib/lzfse CC=clang
    quiet make -C img4lib CC=clang LD=clang img4
    build_tweakfix clang -DN0IR_OPENSSL -- -lcrypto
fi

# ---- iBoot64Patcher
# It and its libraries use autoconf and cmake, only to find each other and to fill in this header.
MACROS=libgeneral/include/libgeneral/macros.h
sed 's/@LIBGENERAL_CLEANUP_IS_DISABLED@/0/' $MACROS.in > $MACROS

# These tables are assigned to, which C++ forbids with a const member. Only some compilers let it pass.
for set in arm thumb; do
    change 's/const insn_type_test_func next_stage_decoder;/insn_type_test_func next_stage_decoder;/' \
        libinsn/libinsn/arm32_${set}_decode.cpp
done

# n0ir patches the kernel itself, and that part of libpatchfinder needs Apple's headers.
cat > no_kernel.cpp <<'END'
#include <stdexcept>
#include <libpatchfinder/kernelpatchfinder/kernelpatchfinder32.hpp>
#include <libpatchfinder/kernelpatchfinder/kernelpatchfinder64.hpp>

using namespace tihmstar::patchfinder;

kernelpatchfinder32 *kernelpatchfinder32::make_kernelpatchfinder32(const char *) {
    throw std::runtime_error("built for iBoot only");
}

kernelpatchfinder64 *kernelpatchfinder64::make_kernelpatchfinder64(const char *) {
    throw std::runtime_error("built for iBoot only");
}
END

FLAGS=(
    -O2 -std=gnu++20 -w
    -include cstdint -include cstring -include cstdlib -include unistd.h        # missing in places
    -DHAVE_MEMMEM -DVERSION_COMMIT_COUNT='"n0ir"' -DVERSION_COMMIT_SHA='"vendor"'
    -I"$TMP/libgeneral/include" -I"$TMP/libinsn/include" -I"$TMP/libpatchfinder/include"
)

patcher_sources() {
    echo no_kernel.cpp
    echo iBoot64Patcher/src/main.cpp
    find libgeneral/libgeneral libinsn/libinsn libpatchfinder/libpatchfinder -name '*.cpp' \
        ! -name main.cpp ! -name 'macho*' ! -path '*/kernelpatchfinder/*'
}

# Compile as many files at once as the computer has processors.
build_patcher() {
    local jobs number=0 source job running=()
    jobs=$(getconf _NPROCESSORS_ONLN)
    mkdir objects
    for source in $(patcher_sources); do
        number=$((number + 1))
        "${CXX[@]}" "${FLAGS[@]}" -c "$source" -o objects/$number.o &
        running+=($!)
        if [ ${#running[@]} -ge "$jobs" ]; then
            wait "${running[0]}" || return 1
            running=("${running[@]:1}")
        fi
    done
    for job in ${running[@]+"${running[@]}"}; do
        wait "$job" || return 1
    done
    "${CXX[@]}" objects/*.o -o iBoot64Patcher/iBoot64Patcher
}
quiet build_patcher

install -m 755 gaster/gaster img4lib/img4 iBoot64Patcher/iBoot64Patcher tweakfix_* "$OUT/"
ls -l "$OUT"
