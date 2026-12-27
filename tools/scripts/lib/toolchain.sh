# Compiling, linking and signing for the device. The build scripts read this file with `source`.
#
# On a Mac this is Xcode. Elsewhere, or with N0IR_PORTABLE=1, it is:
#   any clang (N0IR_CLANG) with our own headers in tools/sdk,
#   Apple's open-source linker (N0IR_LD, made by build_linker.sh),
#   and n0ir/sign.py (run with N0IR_PYTHON).
#
# Both ways offer the same functions:
#   ios_clang <arguments>                       the compiler, with iOS headers
#   ios_ld <arguments>                          the linker
#   ios_sign <file> [entitlements]              an ad-hoc signature
#   ios_program64 <source> <output> [framework] compile and link one arm64 program
#   ios_library <file>                          the linker's arguments for a static library made with IOS_AR

TOOLS=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
DEVICE=$TOOLS/device
SYMBOLS=$DEVICE/symbols
ENTITLEMENTS=$DEVICE/entitlements

if [ "$(uname)" = Darwin ] && [ -z "${N0IR_PORTABLE:-}" ]; then
    . "$TOOLS/scripts/lib/xcode.sh"
else
    . "$TOOLS/scripts/lib/portable.sh"
fi

# Set TMP to a new folder that goes away when the script ends.
make_tmp() {
    TMP=$(mktemp -d)
    trap 'rm -rf "$TMP"' EXIT
}

# Create a folder if needed and print its full path.
full_path() {
    mkdir -p "$1"
    (cd "$1" && pwd)
}

# Write a .tbd file: which symbols a library on the device has. Without symbols it only gives the library's name.
# usage: write_tbd <file> <architecture> <install name> [symbols, separated by commas]
write_tbd() {
    {
        echo "--- !tapi-tbd"
        echo "tbd-version: 4"
        echo "targets: [ $2-ios ]"
        echo "install-name: '$3'"
        if [ -n "${4:-}" ]; then
            echo "exports:"
            echo "  - targets: [ $2-ios ]"
            echo "    symbols: [ $4 ]"
        fi
        echo "..."
    } > "$1"
}

# Edit a file in place; `sed -i` is not the same everywhere.
# usage: edit <sed expression> <file>
edit() {
    sed -E "$1" "$2" > "$2.new"
    mv "$2.new" "$2"
}
