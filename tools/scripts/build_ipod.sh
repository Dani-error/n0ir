#!/bin/bash
# Build what n0ir puts on the iPod, except the two video plug-ins, which have scripts of their own.
# `n0ir prepare` and `n0ir tools` run this.
#
# usage: build_ipod.sh <output folder>
set -euo pipefail
OUT=${1:?usage: build_ipod.sh <output folder>}
. "$(dirname "$0")/lib/toolchain.sh"
OUT=$(full_path "$OUT")
make_tmp

# The SDK has no 32-bit libSystem. This lists only symbols that iOS 6 has.
LIBSYSTEM=$SYMBOLS/libSystem.tbd
IOKIT=$TMP/IOKit.tbd
COREFOUNDATION=$TMP/CoreFoundation.tbd

write_tbd "$IOKIT" armv7 /System/Library/Frameworks/IOKit.framework/Versions/A/IOKit \
    "_kIOMasterPortDefault, _IOServiceMatching, _IOServiceGetMatchingService, _IOServiceOpen, _IOServiceClose, \
     _IOObjectRelease, _IOConnectCallScalarMethod, _IOConnectCallStructMethod, _IOConnectCallMethod, \
     _IORegistryEntryCreateCFProperty"
write_tbd "$COREFOUNDATION" armv7 /System/Library/Frameworks/CoreFoundation.framework/CoreFoundation \
    "_CFStringCreateWithCString, _CFStringGetCString, _CFArrayGetCount, _CFArrayGetValueAtIndex, \
     _CFDictionaryGetValue, _CFGetTypeID, _CFStringGetTypeID, _CFArrayGetTypeID, _CFBooleanGetTypeID, _CFBooleanGetValue, _CFRelease, \
     _CFDataCreate, _CFDataGetBytePtr, _CFDataGetLength"

# -marm in both: the linker drops the Thumb bit of constructors, and the program that loads the library would crash.

# Compile C that relies on nothing the compiler adds by itself.
# usage: compile_bare <folder> <name>
compile_bare() {
    ios_clang -target armv7-apple-ios6.0 -marm -Os -ffreestanding -fno-builtin -fno-stack-protector \
        -D_FORTIFY_SOURCE=0 -w -c "$IPOD/$1/$2.c" -o "$TMP/$2.o"
}

# Compile ordinary C.
# usage: compile <folder> <name>
compile() {
    ios_clang -target armv7-apple-ios6.0 -marm -Os -fno-stack-protector -D_FORTIFY_SOURCE=0 \
        -Wall -Wno-deprecated-declarations -c "$IPOD/$1/$2.c" -o "$TMP/$2.o"
}

# usage: link_program <name> <entitlements, or ""> [more libraries]
link_program() {
    local name=$1 entitlements=$2
    shift 2
    ios_ld -arch armv7 -platform_version ios 6.0 6.0 -e _main -o "$OUT/$name" "$TMP/$name.o" "$@" "$LIBSYSTEM"
    ios_sign "$OUT/$name" ${entitlements:+"$ENTITLEMENTS/$entitlements.plist"}
}

# usage: link_library <name> [more libraries]
link_library() {
    local name=$1
    shift
    ios_ld -arch armv7 -platform_version ios 6.0 6.0 -dylib -install_name "/usr/lib/$name.dylib" \
        -o "$OUT/$name.dylib" "$TMP/$name.o" "$@" "$LIBSYSTEM"
    ios_sign "$OUT/$name.dylib"
}

bare_program() {        # <folder> <name>
    compile_bare "$1" "$2"
    link_program "$2" debug
}

program() {             # <folder> <name>
    compile "$1" "$2"
    link_program "$2" ""
}

# ---- services
bare_program system n0ir_clpc
bare_program system n0ir_oscar
program system n0ir_ui
program system n0ir_thermal
program system n0ir_passcoded

compile_bare system n0ir_wifiloader
link_program n0ir_wifiloader n0ir_wifiloader "$IOKIT" "$COREFOUNDATION"
compile_bare system n0ir_keywrap
link_library n0ir_keywrap "$IOKIT"
compile system n0ir_passcode
link_library n0ir_passcode "$COREFOUNDATION"

# ---- jailbreak
program tweaks n0ir_tweakfix
compile tweaks n0ir_tweaks
link_library n0ir_tweaks

# ---- drawing on the GPU
bare_program gpu n0ir_chroot
bare_program gpu n0ir_gltest
"$TOOLS/scripts/build_gpu_compat.sh" "$OUT"
"$TOOLS/scripts/build_gl_redirector.sh" "$OUT"

# ---- camera; it needs hardware division, so armv7s
sed 's/armv7-ios/armv7s-ios/' "$LIBSYSTEM" > "$TMP/libSystem_armv7s.tbd"
ios_clang -target armv7s-apple-ios6.0 -marm -O2 -fno-stack-protector -Wall -Wno-unused-function \
    -c "$IPOD/media/n0ir_h6isp.c" -o "$TMP/n0ir_h6isp.o"
ios_ld -arch armv7s -platform_version ios 6.0 6.0 -dylib \
    -install_name /System/Library/MediaCapture/H6ISP.mediacapture \
    -exported_symbol _H6ISPCaptureDeviceCreate \
    -o "$OUT/H6ISP.mediacapture" "$TMP/n0ir_h6isp.o" "$TMP/libSystem_armv7s.tbd"
ios_sign "$OUT/H6ISP.mediacapture"

# ---- installer
"$TOOLS/scripts/build_installer.sh" "$OUT"

# ---- debug tools
for name in n0ir_poke n0ir_stackshot n0ir_prof n0ir_catest n0ir_ioreg n0ir_battery; do
    bare_program debug $name
done
for name in n0ir_frametrace n0ir_crashlog; do
    compile_bare debug $name
    link_library $name
done
