#!/bin/bash
# clang for armv7s iOS 6, for other projects' build systems. The SDK has no 32-bit libSystem, so a link becomes a
# compile check. N0IR_SDK must hold the iPhoneOS SDK path.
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
