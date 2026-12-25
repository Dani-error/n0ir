#!/bin/bash
# Build the programs, libraries and the camera plug-in that n0ir puts on the iPod.
# Usage: tools/build.sh <out dir>      (needs Xcode; `n0ir prepare` runs it)
#
# The SDK has no 32-bit libSystem, so everything links against common/libSystem.tbd, which lists only symbols iOS 6 has.
# -marm: the linker drops the Thumb bit of constructors, and the host process would die in ours.
set -euo pipefail
OUT=${1:?usage: tools/build.sh <out dir>}
mkdir -p "$OUT"
OUT=$(cd "$OUT" && pwd)
cd "$(dirname "$0")"
OBJ=$(mktemp -d)
trap 'rm -rf "$OBJ"' EXIT
SYS=common/libSystem.tbd
LD=(xcrun ld -arch armv7 -platform_version ios 6.0 6.0)

bare() {        # <source>: declares what it uses itself, no SDK headers
    xcrun clang -target armv7-apple-ios6.0 -marm -Os -ffreestanding -fno-builtin -fno-stack-protector -w \
        -c "$1.c" -o "$OBJ/$(basename "$1").o"
}
hosted() {      # <source>: ordinary C with the SDK's headers
    xcrun --sdk iphoneos clang -target armv7-apple-ios6.0 -marm -Os -fno-stack-protector -D_FORTIFY_SOURCE=0 -Wall \
        -Wno-deprecated-declarations -c "$1.c" -o "$OBJ/$(basename "$1").o"
}
program() {     # <name> [entitlements] [more libraries]
    local name=$1 ent=${2:-}
    shift; [ $# -eq 0 ] || shift
    "${LD[@]}" -e _main -o "$OUT/$name" "$OBJ/$name.o" "$@" $SYS
    codesign -f -s - ${ent:+--entitlements "$ent"} "$OUT/$name"
}
library() {     # <name> [more libraries]
    local name=$1
    shift
    "${LD[@]}" -dylib -install_name "/usr/lib/$name.dylib" -o "$OUT/$name.dylib" "$OBJ/$name.o" "$@" $SYS
    codesign -f -s - "$OUT/$name.dylib"
}
framework() {   # <file> <install name> <symbols>
    printf -- "--- !tapi-tbd\ntbd-version: 4\ntargets: [ armv7-ios ]\ninstall-name: '%s'\nexports:\n  - targets: [ armv7-ios ]\n    symbols: [ %s ]\n...\n" "$2" "$3" > "$OBJ/$1.tbd"
}
framework IOKit /System/Library/Frameworks/IOKit.framework/Versions/A/IOKit "_kIOMasterPortDefault, _IOServiceMatching, \
_IOServiceGetMatchingService, _IOServiceOpen, _IOServiceClose, _IOObjectRelease, _IOConnectCallScalarMethod, \
_IOConnectCallStructMethod, _IOConnectCallMethod, _IORegistryEntryCreateCFProperty"
framework CF /System/Library/Frameworks/CoreFoundation.framework/CoreFoundation "_CFStringCreateWithCString, _CFStringGetCString, \
_CFArrayGetCount, _CFArrayGetValueAtIndex, _CFDictionaryGetValue, _CFGetTypeID, _CFStringGetTypeID, _CFArrayGetTypeID, \
_CFBooleanGetTypeID, _CFBooleanGetValue, _CFRelease, _CFDataCreate, _CFDataGetBytePtr, _CFDataGetLength"

for f in system/n0ir_{clpc,oscar} gpu/n0ir_{chroot,gltest} debug/n0ir_{poke,stackshot,prof,catest,ioreg,battery}; do
    bare $f
    program "$(basename $f)" common/program.ent.plist
done
for f in system/n0ir_{ui,thermal,passcoded} tweaks/n0ir_tweakfix; do
    hosted $f
    program "$(basename $f)"
done
bare system/n0ir_wifiloader
program n0ir_wifiloader system/n0ir_wifiloader.ent.plist "$OBJ/IOKit.tbd" "$OBJ/CF.tbd"
for f in debug/n0ir_{frametrace,crashlog}; do
    bare $f
    library "$(basename $f)"
done
bare system/n0ir_keywrap
library n0ir_keywrap "$OBJ/IOKit.tbd"
hosted system/n0ir_passcode
library n0ir_passcode "$OBJ/CF.tbd"
hosted tweaks/n0ir_tweaks
library n0ir_tweaks

# The converter also runs here, on the jailbreak's packages.
cc -Os -Wall -Wno-deprecated-declarations -o "$OUT/tweakfix_host" tweaks/n0ir_tweakfix.c

# The camera plug-in needs hardware division: armv7s.
sed 's/armv7-ios/armv7s-ios/' $SYS > "$OBJ/sys7s.tbd"
xcrun clang -target armv7s-apple-ios6.0 -marm -O2 -fno-stack-protector -Wall -Wno-unused-function -Wno-incompatible-sysroot \
    -c media/n0ir_h6isp.c -o "$OBJ/cam.o"
xcrun ld -arch armv7s -platform_version ios 6.0 6.0 -dylib -install_name /System/Library/MediaCapture/H6ISP.mediacapture \
    -exported_symbol _H6ISPCaptureDeviceCreate -o "$OUT/H6ISP.mediacapture" "$OBJ/cam.o" "$OBJ/sys7s.tbd"
codesign -f -s - "$OUT/H6ISP.mediacapture"
