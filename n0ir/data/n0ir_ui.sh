#!/bin/sh
# n0ir_ui: launchd runs this as the backboardd job. It proves the A8 GPU can draw, sets the
# drawing mode, then becomes backboardd (exec keeps the pid, so the job's ports still work).
# Software drawing is used when the GL stack is missing, its test fails or takes over 20 s, the
# job was started more than 3 times within a minute of each other, or ui_software exists.
BB=${N0IR_BACKBOARDD:-/usr/libexec/backboardd}
TEST=${N0IR_GLTEST:-/var/root/n0ir_gltest}
L=${N0IR_LOGS:-/var/mobile/Library/Logs}
exec >"$L/bb.log" 2>&1

now=$(date +%s); last=0; n=0
[ -r "$L/ui_starts" ] && read last n < "$L/ui_starts"
case "$last$n" in ''|*[!0-9]*) last=0; n=0;; esac
if [ $((now - last)) -ge 0 ] && [ $((now - last)) -lt 60 ]; then n=$((n + 1)); else n=1; fi
echo "$now $n" > "$L/ui_starts"

why=
if [ -e "$L/ui_software" ]; then why="ui_software is set"
elif [ "$n" -gt 3 ]; then why="started $n times in a row"
elif [ ! -x "$TEST" ] || [ ! -e /usr/lib/n0irgl/OpenGLES.framework/OpenGLES ]; then why="no GL stack"
else
    why="GPU test failed"; end=$((now + 20))       # the shader compiler may still be starting
    while [ "$(date +%s)" -lt $end ]; do
        : > "$L/ui_gltest"; "$TEST" 6 > "$L/ui_gltest" 2>&1 & p=$!
        while kill -0 $p 2>/dev/null && [ "$(date +%s)" -lt $end ]; do sleep 1; done
        kill -9 $p 2>/dev/null
        grep -q "^  ff8000ff" "$L/ui_gltest" && { why=; break; }
        sleep 1
    done
fi
if [ -z "$why" ]; then
    echo "n0ir_ui: GPU drawing"
    export CA_NO_ACCEL=0 CA_ENABLE_OGL=1 CA_ENABLE_TILING=0 CA_DISABLE_DETACHED=1
    export DYLD_FRAMEWORK_PATH=/usr/lib/n0irgl
else
    echo "n0ir_ui: software drawing ($why)"
    export CA_NO_ACCEL=1 CA_ENABLE_OGL=0
fi
# Let the CPU speed follow the load while the screen moves too (tools/n0ir_clpc.c).
C=${N0IR_CLPC:-/usr/libexec/n0ir_clpc}
[ -x "$C" ] && "$C" UIRunningThresholdFPS 65536000
# `n0ir ios6 debug` creates ui_trace: log every frame handed to the display.
T=/usr/lib/n0ir_frametrace.dylib            # a missing library would stop backboardd from starting
[ -e "$L/ui_trace" ] && [ -f $T ] && export DYLD_INSERT_LIBRARIES=$T
exec "$BB" "$@"
