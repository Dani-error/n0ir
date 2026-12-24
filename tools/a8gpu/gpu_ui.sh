#!/bin/sh
# gpu_ui.sh on|off|status: runs on the iPod. /usr/libexec/n0ir_ui draws with the GPU by default;
# `off` forces software drawing, across reboots, until `on`. Both restart the UI (open apps close).
# By hand, without a UI restart: create or remove ui_software in LOGS, then reboot.
LOGS=/var/mobile/Library/Logs
JOB=/System/Library/LaunchDaemons/com.apple.backboardd.plist
pid() { launchctl list | grep "com.apple.$1\$" | (read a b; echo "$a"); }
gpu() { /var/root/n0ir_stackshot "$(pid backboardd)" 2>/dev/null | grep -q "OpenGLE1.framework"; }
restart() { launchctl unload $JOB 2>&1; sleep 2; launchctl load $JOB 2>&1; }
status() { gpu && echo gpu || echo software; grep "^n0ir_ui" $LOGS/bb.log; echo "backboardd $(pid backboardd) SpringBoard $(pid SpringBoard) compiler $(launchctl list | grep com.n0ir.agxcompilerd)"; }
case "$1" in
on)
    rm -f $LOGS/ui_software $LOGS/ui_starts
    gpu && { echo "already on"; exit 0; }
    restart; sleep 15; A=$(pid backboardd); sleep 12; status
    if ! gpu || [ "$A" != "$(pid backboardd)" ] || grep -q "rendering error" $LOGS/bb.log; then
        echo "not healthy, going back"; cp $LOGS/bb.log /var/root/bb.gpu_failed.log
        : > $LOGS/ui_software; restart; exit 1
    fi;;
off) : > $LOGS/ui_software; gpu || { echo "already off"; exit 0; }; restart; sleep 10; status;;
status) status;;
*) echo "usage: gpu_ui.sh on|off|status"; exit 2;;
esac
