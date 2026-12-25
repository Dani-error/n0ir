#!/bin/bash
# Build H264H2.videoencoder, iOS 6's H.264 encoder plug-in on x264 (n0ir_h264enc.c).
# Usage: tools/build_ios6_x264.sh <x264 source dir or tarball> [out dir]      (needs Xcode)
# Source: https://code.videolan.org/videolan/x264/-/archive/stable/x264-stable.tar.bz2 (GPL-2.0-or-later;
# built and tested with the one of sha256 740126cb48549ca4e2f09b4ae13beed592d5b54744044e38f28662fd96d0ba56)
#
# The SDK has no 32-bit libSystem, so configure only compiles its probes and the one real link is against
# ios6_x264.tbd, which lists only symbols iOS 6.1.4 exports.
set -euo pipefail
[ $# -ge 1 ] || { sed -n 2,4p "$0"; exit 2; }
SRC=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
cd "$(dirname "$0")"
TOOLS=$PWD
OUT=${2:-../work/ios6_helpers}
mkdir -p "$OUT"
OUT=$(cd "$OUT" && pwd)
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
if [ -f "$SRC" ]; then
    mkdir "$TMP/src"
    tar xf "$SRC" -C "$TMP/src" --strip-components 1
    SRC=$TMP/src
fi
export N0IR_SDK
N0IR_SDK=$(xcrun --sdk iphoneos --show-sdk-path)
cat > "$TMP/cc" <<'CC'
#!/bin/bash
args=(); link=1; skip=
for a in "$@"; do
    [ -n "$skip" ] && { skip=; continue; }
    case $a in
        -arch) skip=1; continue ;;
        -l*|-Wl,*|-falign-loops*) continue ;;
        -c|-S|-E|-dumpversion|--version|-print-multiarch) link= ;;
    esac
    args+=("$a")
done
exec xcrun clang ${link:+-c} -target armv7s-apple-ios6.0 -isysroot "$N0IR_SDK" -marm -mfpu=neon \
    -Wno-incompatible-sysroot -Wno-incompatible-function-pointer-types -Wno-unused-command-line-argument "${args[@]}"
CC
chmod +x "$TMP/cc"
mkdir "$TMP/build"
cd "$TMP/build"
CC=$TMP/cc AS="$SRC/tools/gas-preprocessor.pl -arch arm -as-type apple-clang -- $TMP/cc" \
    "$SRC/configure" --host=arm-apple-darwin --enable-static --disable-cli --disable-opencl --disable-interlaced \
    --bit-depth=8 --chroma-format=420 --enable-pic > configure.out 2>&1 || { tail -20 configure.out config.log; exit 1; }
sed -i '' 's/HAVE_CLOCK_GETTIME 1/HAVE_CLOCK_GETTIME 0/' config.h     # iOS 10 and later
sed -i '' 's/-mcpu=cortex-a8/-mcpu=swift/' config.mak
make -j"$(sysctl -n hw.ncpu)" lib-static > make.out 2>&1 || { grep -i error make.out | head; exit 1; }
"$TMP/cc" -O2 -Wall -fno-stack-protector -D_FORTIFY_SOURCE=0 -I"$SRC" -I. -c "$TOOLS/n0ir_h264enc.c" -o enc.o
xcrun ld -arch armv7s -platform_version ios 6.0 6.0 -dylib -dead_strip \
    -install_name /System/Library/VideoEncoders/H264H2.videoencoder -exported_symbol _H264H2EncoderRegister \
    -o "$OUT/H264H2.videoencoder" enc.o libx264.a "$TOOLS/ios6_x264.tbd"
codesign -f -s - "$OUT/H264H2.videoencoder"
ls -l "$OUT/H264H2.videoencoder"
