#!/bin/bash
# Build the armv7 helpers `n0ir ios6` installs on the booted iPod.
# Usage: tools/build_ios6_helpers.sh [out dir]      (needs Xcode)
#
# -marm: current ld drops the Thumb bit in __mod_init_func, so a Thumb constructor is
# entered as ARM code and the host process dies.
set -euo pipefail
cd "$(dirname "$0")"
OUT=${1:-../work/ios6_helpers}
mkdir -p "$OUT"
OBJ=$(mktemp -d)
CFLAGS=(-target armv7-apple-ios6.0 -marm -Os -ffreestanding -fno-builtin -fno-stack-protector -w)
LD=(xcrun ld -arch armv7 -platform_version ios 6.0 6.0)

exe() {
    xcrun clang "${CFLAGS[@]}" -c "$1.c" -o "$OBJ/$1.o"
    "${LD[@]}" -e _main -o "$OUT/$1" "$OBJ/$1.o" ios6_libSystem.tbd
    codesign -f -s - --entitlements ios6_helpers.ent.plist "$OUT/$1"
}
dylib() {
    xcrun clang "${CFLAGS[@]}" -c "$1.c" -o "$OBJ/$1.o"
    "${LD[@]}" -dylib -install_name "/usr/lib/$1.dylib" -o "$OUT/$1.dylib" "$OBJ/$1.o" ios6_libSystem.tbd
    codesign -f -s - "$OUT/$1.dylib"
}
fw() { # <file> <install name> <symbols>
    printf -- "--- !tapi-tbd\ntbd-version: 4\ntargets: [ armv7-ios ]\ninstall-name: '%s'\nexports:\n  - targets: [ armv7-ios ]\n    symbols: [ %s ]\n...\n" "$2" "$3" > "$OBJ/$1.tbd"
}
fw IOKit /System/Library/Frameworks/IOKit.framework/Versions/A/IOKit "_kIOMasterPortDefault, _IOServiceMatching, \
_IOServiceGetMatchingService, _IOServiceOpen, _IOServiceClose, _IOObjectRelease, _IOConnectCallScalarMethod, \
_IOConnectCallStructMethod, _IOConnectCallMethod, _IORegistryEntryCreateCFProperty"
fw CF /System/Library/Frameworks/CoreFoundation.framework/CoreFoundation "_CFStringCreateWithCString, _CFStringGetCString, \
_CFArrayGetCount, _CFArrayGetValueAtIndex, _CFDictionaryGetValue, _CFGetTypeID, _CFStringGetTypeID, _CFArrayGetTypeID, \
_CFBooleanGetTypeID, _CFBooleanGetValue, _CFRelease"
xcrun clang "${CFLAGS[@]}" -c n0ir_wifiloader.c -o "$OBJ/wl.o"
"${LD[@]}" -e _main -o "$OUT/n0ir_wifiloader" "$OBJ/wl.o" "$OBJ/IOKit.tbd" "$OBJ/CF.tbd" ios6_libSystem.tbd
codesign -f -s - --entitlements n0ir_wifiloader.ent.plist "$OUT/n0ir_wifiloader"
exe n0ir_poke
exe n0ir_stackshot
exe n0ir_prof
exe n0ir_gltest
exe n0ir_catest
exe n0ir_ioreg
exe n0ir_chroot
dylib n0ir_frametrace
dylib n0ir_crashlog
xcrun clang "${CFLAGS[@]}" -c n0ir_keywrap.c -o "$OBJ/kw.o"
"${LD[@]}" -dylib -install_name /usr/lib/n0ir_keywrap.dylib -o "$OUT/n0ir_keywrap.dylib" "$OBJ/kw.o" "$OBJ/IOKit.tbd" ios6_libSystem.tbd
codesign -f -s - "$OUT/n0ir_keywrap.dylib"
ls -l "$OUT"
