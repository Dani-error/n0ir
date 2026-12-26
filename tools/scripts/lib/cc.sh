#!/bin/bash
# clang for armv7s iOS 6, for the build systems of x264 and FFmpeg.
# The SDK has no 32-bit libSystem, so when they want to link a test program this only compiles it.
. "$(dirname "$0")/toolchain.sh"

arguments=()
links=yes
skip_next=
for argument in "$@"; do
    if [ -n "$skip_next" ]; then
        skip_next=
        continue
    fi
    case $argument in
        -arch)
            skip_next=yes
            continue ;;
        -l* | -Wl,* | -falign-loops*)
            continue ;;
        -c | -S | -E | -dumpversion | --version | -print-multiarch)
            links= ;;
    esac
    arguments+=("$argument")
done

ios_clang ${links:+-c} -target armv7s-apple-ios6.0 -marm -mfpu=neon \
    -Wno-incompatible-function-pointer-types -Wno-unused-command-line-argument "${arguments[@]}"
