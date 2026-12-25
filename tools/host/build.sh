#!/bin/bash
# Build the programs n0ir runs on the Mac, from the sources in vendor/: gaster, img4 and iBoot64Patcher.
# Usage: tools/host/build.sh <out dir>      (needs Xcode)
# Everything is built in a copy; vendor/ stays as it is.
set -euo pipefail
[ $# -eq 1 ] || { sed -n 2,4p "$0"; exit 2; }
VENDOR=$(cd "$(dirname "$0")/../../vendor" && pwd)
mkdir -p "$1"
OUT=$(cd "$1" && pwd)
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
cp -R "$VENDOR"/{gaster,img4lib,iBoot64Patcher,libgeneral,libinsn,libpatchfinder} "$TMP"
cd "$TMP"

quiet() { "$@" > log 2>&1 || { grep -iE "error|undefined" log | head; exit 1; }; }

quiet make -C gaster macos
quiet make -C img4lib/lzfse
quiet make -C img4lib COMMONCRYPTO=1 img4

# iBoot64Patcher and its libraries use autoconf and cmake, only to find each other and to fill in these headers.
headers=libgeneral/include/libgeneral
sed 's/@LIBGENERAL_CLEANUP_IS_DISABLED@/0/' $headers/macros.h.in > $headers/macros.h
flags=(-mmacosx-version-min=11.0 -O2 -std=gnu++20 -w -DHAVE_MEMMEM -DVERSION_COMMIT_COUNT='"n0ir"' -DVERSION_COMMIT_SHA='"vendor"'
       -I"$TMP/libgeneral/include" -I"$TMP/libinsn/include" -I"$TMP/libpatchfinder/include")
mkdir obj
build() {
    local i=0 f pids=()
    for f in iBoot64Patcher/src/main.cpp $(find libgeneral/libgeneral libinsn/libinsn libpatchfinder/libpatchfinder \
                                               -name '*.cpp' ! -name main.cpp); do
        i=$((i + 1))
        xcrun clang++ "${flags[@]}" -c "$f" -o obj/$i.o &
        pids+=($!)
        if [ ${#pids[@]} -ge "$(sysctl -n hw.ncpu)" ]; then wait "${pids[0]}"; pids=("${pids[@]:1}"); fi
    done
    for f in ${pids[@]+"${pids[@]}"}; do wait "$f"; done
    xcrun clang++ -mmacosx-version-min=11.0 obj/*.o -o iBoot64Patcher/iBoot64Patcher
}
quiet build

for p in gaster/gaster img4lib/img4 iBoot64Patcher/iBoot64Patcher; do
    install -m 755 $p "$OUT/"
done
ls -l "$OUT"
