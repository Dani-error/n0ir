#!/bin/sh
# gpu_ui.sh on|off|status: runs on the iPod. Switches backboardd between GPU and software drawing until
# the next boot: the installed launchd job is never edited, so a reboot always comes back in software.
# Both directions restart the UI (open apps close). `on` goes back to software by itself if backboardd
# keeps restarting or Core Animation reports rendering errors.
# Needs: com.apple.backboardd.gpu.plist next to this script (make_gpu_plist.py), the GL stack,
# com.n0ir.agxcompilerd running, and /usr/lib/n0irgl/OpenGLES.framework -> the redirector.
STOCK=/System/Library/LaunchDaemons/com.apple.backboardd.plist
GPU=/var/root/com.apple.backboardd.gpu.plist
LOG=/var/mobile/Library/Logs/bb.log
pid() { launchctl list | grep "com.apple.$1\$" | (read a b; echo "$a"); }
gpu() { /var/root/n0ir_stackshot "$(pid backboardd)" 2>/dev/null | grep -q "OpenGLE1.framework"; }
swap() { launchctl unload "$1" 2>&1; sleep 2; launchctl load "$2" 2>&1; }
off() { swap $GPU $STOCK; echo "software drawing"; }
case "$1" in
on)
    gpu && { echo "already on"; exit 0; }
    [ -s $GPU ] || { echo "missing $GPU"; exit 1; }
    [ -e /usr/lib/n0irgl/OpenGLES.framework/OpenGLES ] || { echo "missing /usr/lib/n0irgl"; exit 1; }
    /var/root/n0ir_gltest 6 | grep -q "^  ff8000ff" || { echo "GPU test failed, nothing changed"; exit 1; }
    swap $STOCK $GPU; sleep 12; A=$(pid backboardd); sleep 12; B=$(pid backboardd); S=$(pid SpringBoard)
    echo "backboardd $A then $B, SpringBoard $S"
    if [ -z "$A" ] || [ "$A" = "-" ] || [ "$A" != "$B" ] || [ -z "$S" ] || [ "$S" = "-" ] || ! gpu || grep -q "rendering error" $LOG; then
        echo "not healthy, going back"; cp $LOG /var/root/bb.gpu_failed.log; off; exit 1
    fi
    echo "GPU drawing (until reboot)";;
off) gpu || { echo "already off"; exit 0; }; off;;
status) gpu && echo gpu || echo software; echo "backboardd $(pid backboardd) SpringBoard $(pid SpringBoard) compiler $(launchctl list | grep com.n0ir.agxcompilerd)";;
*) echo "usage: gpu_ui.sh on|off|status"; exit 2;;
esac
