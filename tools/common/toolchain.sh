# Compiling, linking and signing for the iPod; the build scripts read this with `source`.
#
# On a Mac this is Xcode. Elsewhere, or with N0IR_PORTABLE=1, it is any clang with our own headers (sdk/), Apple's open-source linker
# (host/build_ld.sh; N0IR_LD says where it is) and n0ir/sign.py.
TOOLS_ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
if [ "$(uname)" = Darwin ] && [ -z "${N0IR_PORTABLE:-}" ]; then
    ios_clang() { xcrun --sdk iphoneos clang -Wno-incompatible-sysroot "$@"; }
    ios_ld() { xcrun ld "$@"; }
    ios_library() { echo "$1"; }            # what to give the linker for a static library
    IOS_AR=ar IOS_RANLIB=ranlib
    ios_program64() {       # <source> <output file> [framework]
        xcrun --sdk iphoneos clang -arch arm64 -mios-version-min=10.0 -Os -Wall -Wno-unused-function -Wl,-no_fixup_chains \
            "$1" ${3:+-framework "$3"} -o "$2"
    }
    ios_sign() { codesign -f -s - ${2:+--entitlements "$2"} "$1"; }
else
    : "${N0IR_LD:?the linker for iOS is missing; tools/host/build_ld.sh builds it}"
    ios_clang() { "${N0IR_CLANG:-clang}" -nostdlibinc -isystem "$TOOLS_ROOT/sdk" "$@"; }
    # On Linux build_ld.sh puts the libraries of the linker next to it.
    run_ld() { LD_LIBRARY_PATH=$(dirname "$N0IR_LD")/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH} "$N0IR_LD" "$@"; }
    ios_ld() {      # the linker does not read .tbd files, so each becomes a library with the same symbols and nothing in them
        local a args=() tmp code=0
        tmp=$(mktemp -d)
        for a in "$@"; do
            [ "${a%.tbd}" = "$a" ] || { a=$(stub "$a" "$tmp") || { rm -rf "$tmp"; return 1; }; }
            args+=("$a")
        done
        run_ld "${args[@]}" || code=$?
        rm -rf "$tmp"
        return $code
    }
    ios_library() { echo "-filelist $1"; }
    IOS_AR=$TOOLS_ROOT/common/ar.sh IOS_RANLIB=true
    ios_program64() {
        local obj code=0
        obj=$(mktemp)
        ios_clang -target arm64-apple-ios10.0 -Os -fno-stack-protector -Wall -Wno-unused-function -c "$1" -o "$obj" &&
        ios_ld -arch arm64 -platform_version ios 10.0 10.0 -e _main -o "$2" "$obj" "$TOOLS_ROOT/common/libSystem_arm64.tbd" \
            ${3:+"$TOOLS_ROOT/common/$3_arm64.tbd"} || code=$?
        rm -f "$obj"
        return $code
    }
    stub() {        # <file.tbd> <folder>: prints the library's path
        local text arch name out obj s
        text=$(tr '\n' ' ' < "$1")
        arch=$(sed -E 's/.*targets: \[ *([a-z0-9]+)-ios.*/\1/' <<< "$text")
        name=$(sed -E "s/.*install-name: *'?([^' ]+)'?.*/\1/" <<< "$text")
        out=$2/$(basename "$1" .tbd).dylib
        obj=$out.exit-asm.o             # the linker lets only an object of this name link to nothing
        {
            for s in $(grep -oE 'symbols: \[[^]]*\]' <<< "$text" | sed -E 's/symbols: \[//; s/[],]/ /g' | tr -s ' ' '\n' | sort -u); do
                printf '.globl %s\n.p2align 2\n%s: .long 0\n' "$s" "$s"
            done
        } | "${N0IR_CLANG:-clang}" -target "$arch-apple-ios$([ "$arch" = arm64 ] && echo 10.0 || echo 6.0)" -x assembler -c -o "$obj" - &&
        run_ld -arch "$arch" -platform_version ios $([ "$arch" = arm64 ] && echo 10.0 10.0 || echo 6.0 6.0) -dylib -install_name "$name" \
            -compatibility_version 1.0.0 -current_version 1.0.0 -o "$out" "$obj" >&2 && echo "$out"
    }
    ios_sign() { PYTHONPATH=$TOOLS_ROOT/.. "${N0IR_PYTHON:-python3}" -m n0ir.sign "$@"; }
fi
edit() {        # <sed expression> <file>; `sed -i` is not the same everywhere
    sed -E "$1" "$2" > "$2.new" && mv "$2.new" "$2"
}
