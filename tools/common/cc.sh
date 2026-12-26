#!/bin/bash
# clang for armv7s iOS 6, for other projects' build systems. The SDK has no 32-bit libSystem, so a link becomes a
# compile check.
. "$(dirname "$0")/toolchain.sh"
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
ios_clang ${link:+-c} -target armv7s-apple-ios6.0 -marm -mfpu=neon \
    -Wno-incompatible-function-pointer-types -Wno-unused-command-line-argument "${args[@]}"
