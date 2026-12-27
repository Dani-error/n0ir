# Building the 32-bit programs for iOS 6. build_device.sh and build_model.sh read this file with `source`.
#
# Needs toolchain.sh, and OUT and TMP. With MODEL (a folder in tools/models), programs can include its model.h.

# The SDK has no 32-bit libSystem. This lists only symbols that iOS 6 has.
LIBSYSTEM=$SYMBOLS/libSystem.tbd
IOKIT=$TMP/IOKit.tbd
COREFOUNDATION=$TMP/CoreFoundation.tbd

write_tbd "$IOKIT" armv7 /System/Library/Frameworks/IOKit.framework/Versions/A/IOKit \
    "_kIOMasterPortDefault, _IOServiceMatching, _IOServiceNameMatching, _IOServiceGetMatchingService, _IOServiceOpen, _IOServiceClose, \
     _IOObjectRelease, _IOConnectCallScalarMethod, _IOConnectCallStructMethod, _IOConnectCallMethod, \
     _IORegistryEntryCreateCFProperty"
write_tbd "$COREFOUNDATION" armv7 /System/Library/Frameworks/CoreFoundation.framework/CoreFoundation \
    "_CFStringCreateWithCString, _CFStringGetCString, _CFArrayGetCount, _CFArrayGetValueAtIndex, \
     _CFDictionaryGetValue, _CFGetTypeID, _CFStringGetTypeID, _CFArrayGetTypeID, _CFBooleanGetTypeID, _CFBooleanGetValue, _CFRelease, \
     _CFDataCreate, _CFDataGetBytePtr, _CFDataGetLength, _CFDataGetTypeID"

# -marm in both: the linker drops the Thumb bit of constructors, and the program that loads the library would crash.

# Compile C that relies on nothing the compiler adds by itself.
# usage: compile_bare <folder> <name>
compile_bare() {
    ios_clang -target armv7-apple-ios6.0 -marm -Os -ffreestanding -fno-builtin -fno-stack-protector \
        -D_FORTIFY_SOURCE=0 -w ${MODEL:+-I"$MODEL"} -c "$DEVICE/$1/$2.c" -o "$TMP/$2.o"
}

# Compile ordinary C.
# usage: compile <folder> <name>
compile() {
    ios_clang -target armv7-apple-ios6.0 -marm -Os -fno-stack-protector -D_FORTIFY_SOURCE=0 \
        -Wall -Wno-deprecated-declarations ${MODEL:+-I"$MODEL"} -c "$DEVICE/$1/$2.c" -o "$TMP/$2.o"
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
