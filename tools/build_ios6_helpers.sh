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
_CFBooleanGetTypeID, _CFBooleanGetValue, _CFRelease, _CFDataCreate, _CFDataGetBytePtr, _CFDataGetLength"
xcrun clang "${CFLAGS[@]}" -c n0ir_wifiloader.c -o "$OBJ/wl.o"
"${LD[@]}" -e _main -o "$OUT/n0ir_wifiloader" "$OBJ/wl.o" "$OBJ/IOKit.tbd" "$OBJ/CF.tbd" ios6_libSystem.tbd
codesign -f -s - --entitlements n0ir_wifiloader.ent.plist "$OUT/n0ir_wifiloader"
exe n0ir_poke
exe n0ir_stackshot
exe n0ir_prof
exe n0ir_gltest
exe n0ir_catest
exe n0ir_ioreg
exe n0ir_clpc
exe n0ir_oscar
exe n0ir_battery
# Ordinary C with the SDK's headers.
xcrun --sdk iphoneos clang -target armv7-apple-ios6.0 -marm -Os -fno-stack-protector -D_FORTIFY_SOURCE=0 -Wall -c n0ir_ui.c -o "$OBJ/ui.o"
"${LD[@]}" -e _main -o "$OUT/n0ir_ui" "$OBJ/ui.o" ios6_libSystem.tbd
codesign -f -s - "$OUT/n0ir_ui"
xcrun --sdk iphoneos clang -target armv7-apple-ios6.0 -marm -Os -fno-stack-protector -D_FORTIFY_SOURCE=0 -Wall -c n0ir_thermal.c -o "$OBJ/th.o"
"${LD[@]}" -e _main -o "$OUT/n0ir_thermal" "$OBJ/th.o" ios6_libSystem.tbd
codesign -f -s - "$OUT/n0ir_thermal"
xcrun --sdk iphoneos clang -target armv7-apple-ios6.0 -marm -Os -fno-stack-protector -D_FORTIFY_SOURCE=0 -Wall -c n0ir_passcoded.c -o "$OBJ/pcd.o"
"${LD[@]}" -e _main -o "$OUT/n0ir_passcoded" "$OBJ/pcd.o" ios6_libSystem.tbd
codesign -f -s - "$OUT/n0ir_passcoded"
xcrun --sdk iphoneos clang -target armv7-apple-ios6.0 -marm -Os -fno-stack-protector -D_FORTIFY_SOURCE=0 -Wall -Wno-deprecated-declarations \
    -c n0ir_tweakfix.c -o "$OBJ/tf.o"
"${LD[@]}" -e _main -o "$OUT/n0ir_tweakfix" "$OBJ/tf.o" ios6_libSystem.tbd
codesign -f -s - "$OUT/n0ir_tweakfix"
cc -Os -Wall -Wno-deprecated-declarations -o "$OUT/tweakfix_host" n0ir_tweakfix.c      # for this computer
xcrun --sdk iphoneos clang -target armv7-apple-ios6.0 -marm -Os -fno-stack-protector -D_FORTIFY_SOURCE=0 -Wall -c n0ir_passcode.c -o "$OBJ/pc.o"
"${LD[@]}" -dylib -install_name /usr/lib/n0ir_passcode.dylib -o "$OUT/n0ir_passcode.dylib" "$OBJ/pc.o" "$OBJ/CF.tbd" ios6_libSystem.tbd
codesign -f -s - "$OUT/n0ir_passcode.dylib"
exe n0ir_chroot
dylib n0ir_frametrace
dylib n0ir_crashlog
xcrun --sdk iphoneos clang -target armv7-apple-ios6.0 -marm -Os -fno-stack-protector -D_FORTIFY_SOURCE=0 -Wall -c n0ir_tweaks.c -o "$OBJ/tw.o"
"${LD[@]}" -dylib -install_name /usr/lib/n0ir_tweaks.dylib -o "$OUT/n0ir_tweaks.dylib" "$OBJ/tw.o" ios6_libSystem.tbd
codesign -f -s - "$OUT/n0ir_tweaks.dylib"
xcrun clang "${CFLAGS[@]}" -c n0ir_keywrap.c -o "$OBJ/kw.o"
"${LD[@]}" -dylib -install_name /usr/lib/n0ir_keywrap.dylib -o "$OUT/n0ir_keywrap.dylib" "$OBJ/kw.o" "$OBJ/IOKit.tbd" ios6_libSystem.tbd
codesign -f -s - "$OUT/n0ir_keywrap.dylib"
# The camera plug-in is ordinary C; armv7s because it needs hardware division.
sed 's/armv7-ios/armv7s-ios/' ios6_libSystem.tbd > "$OBJ/sys7s.tbd"
xcrun clang -target armv7s-apple-ios6.0 -marm -O2 -fno-stack-protector -Wall -Wno-unused-function -Wno-incompatible-sysroot \
    -c n0ir_h6isp.c -o "$OBJ/cam.o"
xcrun ld -arch armv7s -platform_version ios 6.0 6.0 -dylib -install_name /System/Library/MediaCapture/H6ISP.mediacapture \
    -exported_symbol _H6ISPCaptureDeviceCreate -o "$OUT/H6ISP.mediacapture" "$OBJ/cam.o" "$OBJ/sys7s.tbd"
codesign -f -s - "$OUT/H6ISP.mediacapture"
ls -l "$OUT"
