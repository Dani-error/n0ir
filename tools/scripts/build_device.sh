#!/bin/bash
# Build the programs that are the same for every device. What depends on the model is in build_model.sh, and the two
# video plug-ins have scripts of their own.
# `n0ir prepare` and `n0ir tools` run this.
#
# usage: build_device.sh <output folder>
set -euo pipefail
OUT=${1:?usage: build_device.sh <output folder>}
. "$(dirname "$0")/lib/toolchain.sh"
OUT=$(full_path "$OUT")
make_tmp

. "$TOOLS/scripts/lib/programs.sh"

# ---- services
bare_program system n0ir_oscar
program system n0ir_ui
program system n0ir_thermal
program system n0ir_passcoded

compile_bare system n0ir_keywrap
link_library n0ir_keywrap "$IOKIT"
compile system n0ir_passcode
link_library n0ir_passcode "$COREFOUNDATION"

# ---- jailbreak
program tweaks n0ir_tweakfix
compile tweaks n0ir_tweaks
link_library n0ir_tweaks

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
