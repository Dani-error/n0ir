#!/bin/bash
# Build H264H2.videodecoder, iOS 6's H.264 decoder plug-in on libavcodec (n0ir_h264dec.c).
# Usage: tools/build_ios6_h264dec.sh <ffmpeg-6.1.6.tar.xz> <x264 tarball> [out dir]      (needs Xcode)
# x264 is only needed for its gas-preprocessor.pl. FFmpeg: https://ffmpeg.org/releases/ffmpeg-6.1.6.tar.xz
# (LGPL-2.1-or-later as configured here; sha256 d4fcb164028dd3beee5d92c0ac72e46aac6973c75ea12dc14de07bf8f407370a)
set -euo pipefail
[ $# -ge 2 ] || { sed -n 2,5p "$0"; exit 2; }
FF=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
X264=$(cd "$(dirname "$2")" && pwd)/$(basename "$2")
cd "$(dirname "$0")"
TOOLS=$PWD
OUT=${3:-../work/ios6_helpers}
mkdir -p "$OUT"
OUT=$(cd "$OUT" && pwd)
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
mkdir "$TMP/src" "$TMP/x264" "$TMP/build"
tar xf "$FF" -C "$TMP/src" --strip-components 1
tar xf "$X264" -C "$TMP/x264" --strip-components 1
export N0IR_SDK
N0IR_SDK=$(xcrun --sdk iphoneos --show-sdk-path)
cd "$TMP/build"
"$TMP/src/configure" --enable-cross-compile --target-os=darwin --arch=arm --cpu=swift --cc="$TOOLS/ios6_cc.sh" \
    --as="$TMP/x264/tools/gas-preprocessor.pl -arch arm -as-type apple-clang -- $TOOLS/ios6_cc.sh" \
    --disable-everything --disable-autodetect --disable-iconv --disable-programs --disable-doc --disable-avdevice --disable-avformat \
    --disable-avfilter --disable-swscale --disable-swresample --disable-postproc --disable-network --disable-debug \
    --enable-decoder=h264 --enable-pic > configure.out 2>&1 || { tail -20 configure.out; exit 1; }
# The compile-only probes also find what iOS 6 lacks.
sed -i '' -E 's/#define HAVE_(MEMALIGN|SCHED_GETAFFINITY|CLOCK_GETTIME|ALIGNED_MALLOC) 1/#define HAVE_\1 0/' config.h
make -j"$(sysctl -n hw.ncpu)" libavcodec/libavcodec.a libavutil/libavutil.a > make.out 2>&1 \
    || { grep -i error: make.out | head; exit 1; }
"$TOOLS/ios6_cc.sh" -O2 -fno-stack-protector -D_FORTIFY_SOURCE=0 -I"$TMP/src" -I. -c "$TOOLS/n0ir_h264dec.c" -o dec.o
xcrun ld -arch armv7s -platform_version ios 6.0 6.0 -dylib -dead_strip \
    -install_name /System/Library/VideoDecoders/H264H2.videodecoder -exported_symbol _H264H2Register \
    -o "$OUT/H264H2.videodecoder" dec.o libavcodec/libavcodec.a libavutil/libavutil.a "$TOOLS/ios6_h264dec.tbd"
codesign -f -s - "$OUT/H264H2.videodecoder"
ls -l "$OUT/H264H2.videodecoder"
