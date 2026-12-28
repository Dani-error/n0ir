#!/bin/bash
# Build the programs that depend on the model: the ones its list tools/models/<model>/programs names, with the values in
# its model.h. A new model needs those two files and no change here, unless it has hardware that no other model has.
# `n0ir prepare` and `n0ir tools` run this.
#
# usage: build_model.sh <model, such as iPod7,1> <output folder>
set -euo pipefail
OUT=${2:?usage: build_model.sh <model> <output folder>}
. "$(dirname "$0")/lib/toolchain.sh"
MODEL=$TOOLS/models/$1
[ -f "$MODEL/programs" ] || { echo "no such model: $MODEL" >&2; exit 1; }
OUT=$(full_path "$OUT")
make_tmp
. "$TOOLS/scripts/lib/programs.sh"

build_cpu_speed() {
    bare_program system n0ir_clpc
}

build_wifi() {
    compile_bare system n0ir_wifiloader
    link_program n0ir_wifiloader n0ir_wifiloader "$IOKIT" "$COREFOUNDATION"
}

# For chips whose calibration iOS 10's `bcm -Q` loads.
build_bluetooth_calibration() {
    compile system n0ir_btcal
    link_library n0ir_btcal "$IOKIT" "$COREFOUNDATION"
}

# BTServer is the same on every model, but only the ones that list this get it.
build_bluetooth_audio() {
    compile system n0ir_btaudio
    link_library n0ir_btaudio
}

# For models with a gauge chip in the battery.
build_battery_gauge() {
    compile_bare system n0ir_gauge
    link_program n0ir_gauge n0ir_gauge
}

build_thermal() {
    program system n0ir_thermal
}

# The tweak converter for the device. build_host.sh makes the same one for the computer.
build_tweaks() {
    program tweaks n0ir_tweakfix
}

# iOS 10's GPU libraries on iOS 6; so far for the A8 only.
build_gpu() {
    bare_program gpu n0ir_chroot
    bare_program gpu n0ir_gltest
    "$TOOLS/scripts/build_gpu_compat.sh" "$OUT"
    "$TOOLS/scripts/build_gl_redirector.sh" "$OUT"
}

# With the sensors in the model's camera.h. It needs hardware division, so armv7s.
build_camera() {
    sed 's/armv7-ios/armv7s-ios/' "$LIBSYSTEM" > "$TMP/libSystem_armv7s.tbd"
    ios_clang -target armv7s-apple-ios6.0 -marm -O2 -fno-stack-protector -Wall -Wno-unused-function \
        -I"$MODEL" -c "$DEVICE/media/n0ir_h6isp.c" -o "$TMP/n0ir_h6isp.o"
    ios_ld -arch armv7s -platform_version ios 6.0 6.0 -dylib \
        -install_name /System/Library/MediaCapture/H6ISP.mediacapture \
        -exported_symbol _H6ISPCaptureDeviceCreate \
        -o "$OUT/H6ISP.mediacapture" "$TMP/n0ir_h6isp.o" "$TMP/libSystem_armv7s.tbd"
    ios_sign "$OUT/H6ISP.mediacapture"
}

while read -r name; do
    if [ "$(type -t "build_$name")" != function ]; then
        echo "$MODEL/programs: unknown program $name" >&2
        exit 1
    fi
    "build_$name" < /dev/null
done < "$MODEL/programs"
