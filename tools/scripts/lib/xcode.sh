# The functions of toolchain.sh with Xcode.

IOS_AR=ar
IOS_RANLIB=ranlib

ios_clang() {
    xcrun --sdk iphoneos clang -Wno-incompatible-sysroot "$@"
}

ios_ld() {
    xcrun ld "$@"
}

ios_library() {
    echo "$1"
}

ios_program64() {
    local source=$1 output=$2 framework=${3:-}
    xcrun --sdk iphoneos clang -arch arm64 -mios-version-min=10.0 -Os -Wall -Wno-unused-function -Wl,-no_fixup_chains \
        "$source" ${framework:+-framework "$framework"} -o "$output"
}

ios_sign() {
    local file=$1 entitlements=${2:-}
    codesign -f -s - ${entitlements:+--entitlements "$entitlements"} "$file"
}
