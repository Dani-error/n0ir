#!/bin/bash
# Build Apple's open-source linker, from cctools-port. Only computers without Xcode need it.
# It has Apple's own licence (APSL 2.0), so it is not part of n0ir.
#
# usage: build_linker.sh <output folder>
#
# Needs git, make, clang, and on Linux cmake. Downloads from GitHub.
set -euo pipefail
[ $# -eq 1 ] || { echo "usage: build_linker.sh <output folder>"; exit 2; }
mkdir -p "$1"
OUT=$(cd "$1" && pwd)
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
cd "$TMP"
JOBS=$(getconf _NPROCESSORS_ONLN)

# Run a command. Show what it says only if it fails, and then the errors first.
quiet() {
    "$@" > log 2>&1 && return
    grep -E 'error:|undefined|cannot find|not installed' log | head -20 | grep . || tail -20 log
    exit 1
}

# usage: get <project> <commit>
get() {
    git init -q "$1"
    quiet git -C "$1" fetch --depth 1 "https://github.com/tpoechtrager/$1" "$2"
    git -C "$1" checkout -q FETCH_HEAD
}

# macOS has libdispatch; few Linux distributions package it.
dispatch=()
if [ "$(uname)" != Darwin ]; then
    get apple-libdispatch 75d416fbffb9ef05e94559d193917ffb007c6f0d
    quiet cmake -S apple-libdispatch -B dispatch -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_C_COMPILER=clang -DCMAKE_CXX_COMPILER=clang++ \
        -DCMAKE_INSTALL_PREFIX="$OUT" -DCMAKE_INSTALL_LIBDIR=lib -DBUILD_TESTING=OFF
    quiet cmake --build dispatch -j "$JOBS"
    quiet cmake --install dispatch
    dispatch=(--with-libdispatch="$OUT" --with-libblocksruntime="$OUT")
    export LD_LIBRARY_PATH=$OUT/lib
fi

get cctools-port 7c795a0577400813459beed403ac1399197cd9a5
mkdir build
cd build
quiet ../cctools-port/cctools/configure --target=arm-apple-darwin11 CC=clang CXX=clang++ \
    ${dispatch[@]+"${dispatch[@]}"}
quiet make -C ld64 -j"$JOBS"
cp ld64/src/ld/ld "$OUT/ld"
