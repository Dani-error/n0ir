#!/bin/bash
# Build the programs n0ir runs on the computer: gaster, img4 and iBoot64Patcher from vendor/, and the tweak converter.
# Usage: tools/host/build.sh <out dir>      (needs Xcode; on Linux clang, make, xxd, libusb and OpenSSL)
# Everything is built in a copy; vendor/ stays as it is. N0IR_PORTABLE=1 builds the Linux way on a Mac.
set -euo pipefail
[ $# -eq 1 ] || { sed -n 2,4p "$0"; exit 2; }
VENDOR=$(cd "$(dirname "$0")/../../vendor" && pwd)
TOOLS=$(cd "$(dirname "$0")/.." && pwd)
mkdir -p "$1"
OUT=$(cd "$1" && pwd)
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
cp -R "$VENDOR"/{gaster,img4lib,iBoot64Patcher,libgeneral,libinsn,libpatchfinder} "$TMP"
cd "$TMP"

quiet() { "$@" > log 2>&1 || { grep -iE 'error|undefined|referenced from|^  "' log | head -30 | grep . || tail -30 log; exit 1; }; }
change() { sed "$1" "$2" > changed; mv changed "$2"; }

if [ "$(uname)" = Darwin ] && [ -z "${N0IR_PORTABLE:-}" ]; then
    cxx=(xcrun clang++ -mmacosx-version-min=11.0)
    quiet make -C gaster macos
    quiet make -C img4lib/lzfse
    quiet make -C img4lib COMMONCRYPTO=1 img4
    quiet cc -Os -Wall -Wno-deprecated-declarations -o tweakfix_host "$TOOLS/tweaks/n0ir_tweakfix.c"
else
    cxx=(clang++ -pthread)
    quiet make -C gaster libusb CC=clang
    # OpenSSL 4 no longer has this call. Every version since 1.1 cleans up by itself.
    change '/ERR_remove_state(0);/d' img4lib/libvfs/vfs_img4.c
    quiet make -C img4lib/lzfse CC=clang
    quiet make -C img4lib CC=clang LD=clang img4
    quiet clang -Os -Wall -Wno-deprecated-declarations -DN0IR_OPENSSL -o tweakfix_host "$TOOLS/tweaks/n0ir_tweakfix.c" -lcrypto
fi

# iBoot64Patcher and its libraries use autoconf and cmake, only to find each other and to fill in these headers.
headers=libgeneral/include/libgeneral
sed 's/@LIBGENERAL_CLEANUP_IS_DISABLED@/0/' $headers/macros.h.in > $headers/macros.h
# The headers after -include are missing in places.
flags=(-O2 -std=gnu++20 -w -include cstdint -include cstring -include cstdlib -include unistd.h -DHAVE_MEMMEM -DVERSION_COMMIT_COUNT='"n0ir"' -DVERSION_COMMIT_SHA='"vendor"'
       -I"$TMP/libgeneral/include" -I"$TMP/libinsn/include" -I"$TMP/libpatchfinder/include")
# These tables are assigned to, which C++ forbids with a const member. Only some compilers let it pass.
for f in arm thumb; do
    change 's/const insn_type_test_func next_stage_decoder;/insn_type_test_func next_stage_decoder;/' libinsn/libinsn/arm32_${f}_decode.cpp
done
mkdir obj
# n0ir patches the kernel itself, and that part of libpatchfinder needs Apple's headers.
cat > nokernel.cpp <<'END'
#include <stdexcept>
#include <libpatchfinder/kernelpatchfinder/kernelpatchfinder32.hpp>
#include <libpatchfinder/kernelpatchfinder/kernelpatchfinder64.hpp>
using namespace tihmstar::patchfinder;
kernelpatchfinder32 *kernelpatchfinder32::make_kernelpatchfinder32(const char *) { throw std::runtime_error("built for iBoot only"); }
kernelpatchfinder64 *kernelpatchfinder64::make_kernelpatchfinder64(const char *) { throw std::runtime_error("built for iBoot only"); }
END
build() {
    local i=0 f pids=()
    for f in nokernel.cpp iBoot64Patcher/src/main.cpp $(find libgeneral/libgeneral libinsn/libinsn libpatchfinder/libpatchfinder \
                                               -name '*.cpp' ! -name main.cpp ! -name 'macho*' ! -path '*/kernelpatchfinder/*'); do
        i=$((i + 1))
        "${cxx[@]}" "${flags[@]}" -c "$f" -o obj/$i.o &
        pids+=($!)
        if [ ${#pids[@]} -ge "$(getconf _NPROCESSORS_ONLN)" ]; then wait "${pids[0]}" || return 1; pids=("${pids[@]:1}"); fi
    done
    for f in ${pids[@]+"${pids[@]}"}; do wait "$f" || return 1; done
    "${cxx[@]}" obj/*.o -o iBoot64Patcher/iBoot64Patcher
}
quiet build

for p in gaster/gaster img4lib/img4 iBoot64Patcher/iBoot64Patcher tweakfix_host; do
    install -m 755 $p "$OUT/"
done
ls -l "$OUT"
