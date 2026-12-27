#!/bin/bash
# Build H264H2.videodecoder, iOS 6's H.264 decoder plug-in, on FFmpeg's libavcodec (LGPL-2.1-or-later as configured
# here).
#
# usage: build_video_decoder.sh <ffmpeg-6.1.6.tar.xz> <x264 source folder> <output folder>
#
# FFmpeg: https://ffmpeg.org/releases/ffmpeg-6.1.6.tar.xz
# (sha256 d4fcb164028dd3beee5d92c0ac72e46aac6973c75ea12dc14de07bf8f407370a)
# x264 is only needed for its gas-preprocessor.pl.
set -euo pipefail
[ $# -eq 3 ] || {
    echo "usage: build_video_decoder.sh <ffmpeg-6.1.6.tar.xz> <x264 source folder> <output folder>"
    exit 2
}
. "$(dirname "$0")/lib/toolchain.sh"
FFMPEG=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
X264=$(cd "$2" && pwd)
OUT=$(full_path "$3")
CC=$TOOLS/scripts/lib/cc.sh
make_tmp

mkdir "$TMP/src" "$TMP/build"
tar xf "$FFMPEG" -C "$TMP/src" --strip-components 1
cd "$TMP/build"

"$TMP/src/configure" --enable-cross-compile --target-os=darwin --arch=arm --cpu=swift \
    --cc="$CC" --ar="$IOS_AR" --ranlib="$IOS_RANLIB" \
    --as="$X264/tools/gas-preprocessor.pl -arch arm -as-type apple-clang -- $CC" \
    --disable-everything --disable-autodetect --disable-iconv --disable-programs --disable-doc \
    --disable-avdevice --disable-avformat --disable-avfilter --disable-swscale --disable-swresample \
    --disable-postproc --disable-network --disable-debug \
    --enable-decoder=h264 --enable-pic > configure.out 2>&1 ||
    { tail -20 configure.out; exit 1; }
# configure only compiles its tests, so it also finds what iOS 6 lacks.
edit 's/#define HAVE_(MEMALIGN|SCHED_GETAFFINITY|CLOCK_GETTIME|ALIGNED_MALLOC) 1/#define HAVE_\1 0/' config.h
# iOS puts _ before every name. configure asks nm, and Linux's cannot read iOS's files.
edit 's/^#define EXTERN_PREFIX ""/#define EXTERN_PREFIX "_"/; s/^#define EXTERN_ASM *$/#define EXTERN_ASM _/' config.h
make -j"$(getconf _NPROCESSORS_ONLN)" libavcodec/libavcodec.a libavutil/libavutil.a > make.out 2>&1 ||
    { grep -i error: make.out | head; exit 1; }

"$CC" -O2 -fno-stack-protector -D_FORTIFY_SOURCE=0 -I"$TMP/src" -I. -c "$DEVICE/media/n0ir_h264dec.c" -o plugin.o
ios_ld -arch armv7s -platform_version ios 6.0 6.0 -dylib -dead_strip \
    -install_name /System/Library/VideoDecoders/H264H2.videodecoder -exported_symbol _H264H2Register \
    -o "$OUT/H264H2.videodecoder" plugin.o $(ios_library libavcodec/libavcodec.a) $(ios_library libavutil/libavutil.a) \
    "$SYMBOLS/video_decoder.tbd"
ios_sign "$OUT/H264H2.videodecoder"
