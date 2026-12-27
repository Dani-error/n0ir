#!/bin/bash
# Build H264H2.videoencoder, iOS 6's H.264 encoder plug-in, on x264 (vendor/x264, GPL-2.0-or-later).
#
# usage: build_video_encoder.sh <x264 source folder> <output folder>
set -euo pipefail
[ $# -eq 2 ] || { echo "usage: build_video_encoder.sh <x264 source folder> <output folder>"; exit 2; }
. "$(dirname "$0")/lib/toolchain.sh"
X264=$(cd "$1" && pwd)
OUT=$(full_path "$2")
CC=$TOOLS/scripts/lib/cc.sh
make_tmp

cp -R "$X264" "$TMP/src"
rm -rf "$TMP/src/.git"                  # x264 would put git's state into its version
mkdir "$TMP/build"
cd "$TMP/build"

# configure only compiles its tests. The one real link is ours, below, against a list of symbols that iOS 6.1.4 has.
CC=$CC AR=$IOS_AR RANLIB=$IOS_RANLIB \
    AS="$TMP/src/tools/gas-preprocessor.pl -arch arm -as-type apple-clang -- $CC" \
    "$TMP/src/configure" --host=arm-apple-darwin --enable-static --enable-pic \
    --disable-cli --disable-opencl --disable-interlaced --bit-depth=8 --chroma-format=420 \
    --extra-cflags=-Dpthread_create=n0ir_pthread_create > configure.out 2>&1 ||
    { tail -20 configure.out config.log; exit 1; }
edit 's/HAVE_CLOCK_GETTIME 1/HAVE_CLOCK_GETTIME 0/' config.h        # iOS 10 and later
edit 's/-mcpu=cortex-a8/-mcpu=swift/' config.mak
make -j"$(getconf _NPROCESSORS_ONLN)" lib-static > make.out 2>&1 || { grep -i error make.out | head; exit 1; }

"$CC" -O2 -Wall -fno-stack-protector -D_FORTIFY_SOURCE=0 -I"$TMP/src" -I. -c "$DEVICE/media/n0ir_h264enc.c" -o plugin.o
ios_ld -arch armv7s -platform_version ios 6.0 6.0 -dylib -dead_strip \
    -install_name /System/Library/VideoEncoders/H264H2.videoencoder -exported_symbol _H264H2EncoderRegister \
    -o "$OUT/H264H2.videoencoder" plugin.o $(ios_library libx264.a) "$SYMBOLS/video_encoder.tbd"
ios_sign "$OUT/H264H2.videoencoder"
