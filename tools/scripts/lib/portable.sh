# The functions of toolchain.sh without Xcode, for Linux and for a Mac that has only clang.

: "${N0IR_LD:?the linker for iOS is missing; tools/scripts/build_linker.sh builds it}"
: "${N0IR_CLANG:=clang}"
: "${N0IR_PYTHON:=python3}"

IOS_AR=$TOOLS/scripts/lib/ar.sh
IOS_RANLIB=true

ios_clang() {
    "$N0IR_CLANG" -nostdlibinc -isystem "$TOOLS/sdk" "$@"
}

# On Linux build_linker.sh puts the linker's own libraries next to it.
run_ld() {
    LD_LIBRARY_PATH=$(dirname "$N0IR_LD")/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH} "$N0IR_LD" "$@"
}

# This linker cannot read .tbd files. Each becomes a library that has the same symbols and nothing in them.
ios_ld() {
    local argument arguments=() stubs status=0
    stubs=$(mktemp -d)
    for argument in "$@"; do
        if [[ $argument == *.tbd ]]; then
            argument=$(stub_library "$argument" "$stubs") || { rm -rf "$stubs"; return 1; }
        fi
        arguments+=("$argument")
    done
    run_ld "${arguments[@]}" || status=$?
    rm -rf "$stubs"
    return $status
}

# usage: stub_library <file.tbd> <folder>      prints the new library's path
stub_library() {
    local text arch name version library object symbol
    text=$(tr '\n' ' ' < "$1")
    arch=$(sed -E 's/.*targets: \[ *([a-z0-9]+)-ios.*/\1/' <<< "$text")
    name=$(sed -E "s/.*install-name: *'?([^' ]+)'?.*/\1/" <<< "$text")
    version=6.0
    [ "$arch" != arm64 ] || version=10.0

    library=$2/$(basename "$1" .tbd).dylib
    object=$library.exit-asm.o              # the linker lets only an object with this ending link to nothing
    for symbol in $(symbols_of "$text"); do
        echo ".globl $symbol"
        echo ".p2align 2"
        echo "$symbol: .long 0"
    done | "$N0IR_CLANG" -target "$arch-apple-ios$version" -x assembler -c -o "$object" - || return 1
    run_ld -arch "$arch" -platform_version ios $version $version -dylib -install_name "$name" \
        -compatibility_version 1.0.0 -current_version 1.0.0 -o "$library" "$object" >&2 || return 1
    echo "$library"
}

# usage: symbols_of <text of a .tbd file in one line>
symbols_of() {
    grep -oE 'symbols: \[[^]]*\]' <<< "$1" | sed -E 's/symbols: \[//; s/[],]/ /g' | tr -s ' ' '\n' | sort -u
}

ios_library() {
    echo "-filelist $1"                     # ar.sh makes lists, not archives
}

ios_program64() {
    local source=$1 output=$2 framework=${3:-} object status=0
    object=$(mktemp)
    ios_clang -target arm64-apple-ios10.0 -Os -fno-stack-protector -Wall -Wno-unused-function \
        -c "$source" -o "$object" &&
        ios_ld -arch arm64 -platform_version ios 10.0 10.0 -e _main -o "$output" "$object" \
            "$SYMBOLS/libSystem_arm64.tbd" ${framework:+"$SYMBOLS/${framework}_arm64.tbd"} || status=$?
    rm -f "$object"
    return $status
}

ios_sign() {
    PYTHONPATH=$TOOLS/.. "$N0IR_PYTHON" -m n0ir.sign "$@"
}
