#!/bin/bash
# Build H264H2.videoencoder, iOS 6's H.264 encoder plug-in on x264 (n0ir_h264enc.c).
# Usage: tools/media/build_encoder.sh <x264 source dir> <out dir>      (needs Xcode)
# Source: vendor/x264 (GPL-2.0-or-later).
#
# The SDK has no 32-bit libSystem, so configure only compiles its probes and the one real link is against
# encoder.tbd, which lists only symbols iOS 6.1.4 exports.
set -euo pipefail
[ $# -eq 2 ] || { sed -n 2,4p "$0"; exit 2; }
SRC=$(cd "$1" && pwd)
cd "$(dirname "$0")"
TOOLS=$PWD
OUT=$2
mkdir -p "$OUT"
OUT=$(cd "$OUT" && pwd)
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
cp -R "$SRC" "$TMP/src"
rm -rf "$TMP/src/.git"              # x264 would put git's state into its version
SRC=$TMP/src
export N0IR_SDK
N0IR_SDK=$(xcrun --sdk iphoneos --show-sdk-path)
mkdir "$TMP/build"
cd "$TMP/build"
CC=$TOOLS/../common/cc.sh AS="$SRC/tools/gas-preprocessor.pl -arch arm -as-type apple-clang -- $TOOLS/../common/cc.sh" \
    "$SRC/configure" --host=arm-apple-darwin --enable-static --disable-cli --disable-opencl --disable-interlaced \
    --bit-depth=8 --chroma-format=420 --enable-pic \
    --extra-cflags=-Dpthread_create=n0ir_pthread_create > configure.out 2>&1 || { tail -20 configure.out config.log; exit 1; }
sed -i '' 's/HAVE_CLOCK_GETTIME 1/HAVE_CLOCK_GETTIME 0/' config.h     # iOS 10 and later
sed -i '' 's/-mcpu=cortex-a8/-mcpu=swift/' config.mak
make -j"$(sysctl -n hw.ncpu)" lib-static > make.out 2>&1 || { grep -i error make.out | head; exit 1; }
"$TOOLS/../common/cc.sh" -O2 -Wall -fno-stack-protector -D_FORTIFY_SOURCE=0 -I"$SRC" -I. -c "$TOOLS/n0ir_h264enc.c" -o enc.o
xcrun ld -arch armv7s -platform_version ios 6.0 6.0 -dylib -dead_strip \
    -install_name /System/Library/VideoEncoders/H264H2.videoencoder -exported_symbol _H264H2EncoderRegister \
    -o "$OUT/H264H2.videoencoder" enc.o libx264.a "$TOOLS/encoder.tbd"
codesign -f -s - "$OUT/H264H2.videoencoder"
ls -l "$OUT/H264H2.videoencoder"
