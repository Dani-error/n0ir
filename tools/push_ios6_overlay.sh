#!/bin/bash
# Push the iOS 6 debug overlay (tools/build_ios6_overlay.py) onto the flashed
# single-boot layout from the staging SSH ramdisk.
#
#   1. iPod in DFU, then:  python3 -m n0ir boot --from work/rd10_staging_mhfs
#   2. once the ramdisk is up:  tools/push_ios6_overlay.sh [work/ios6_overlay]
#
# Mounts disk0s2 (iOS 6 root) at /mnt1 and disk0s1 (Data -> /private/var) at
# /mnt2 with the ramdisk's mhfs stub, extracts root_overlay.tar / var_overlay.tar
# with the static untar, syncs and unmounts. Nothing is erased; the overlay only
# adds files (plus the patched USBDeviceConfiguration.plist).
set -euo pipefail
OV=${1:-work/ios6_overlay}
PORT=${PORT:-2222}
for f in root_overlay.tar var_overlay.tar; do
    [ -f "$OV/$f" ] || { echo "missing $OV/$f (run tools/build_ios6_overlay.py)"; exit 1; }
done

iproxy "$PORT" 22 >/dev/null 2>&1 &
IPID=$!
trap 'kill $IPID 2>/dev/null' EXIT
sleep 2

# The restore ramdisk's dropbear is password-only ('alpine', see n0ir/ramdisk.py).
S() {
    sshpass -p alpine ssh -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null \
        -o HostKeyAlgorithms=+ssh-rsa -o PreferredAuthentications=password \
        -o PubkeyAuthentication=no -o LogLevel=ERROR -p "$PORT" root@localhost "$@"
}

# The root volume is non-journaled HFS+. iOS 6 mounts it rw, and a boot that is
# cut off (forced reboot into DFU) leaves it dirty. XNU then refuses an rw mount
# with EINVAL (seen on hardware). Repair first, as iOS 6's own boot does.
echo "== fsck"
S "/sbin/fsck_hfs -fy /dev/rdisk0s2"
S "/sbin/fsck_hfs -fy /dev/rdisk0s1"

echo "== mounting"
S "mhfs /dev/disk0s2 /mnt1"
S "mhfs /dev/disk0s1 /mnt2"
S "/bin/ls /mnt1/System/Library/AppleUSBDevice /mnt2/root"

echo "== root overlay -> /mnt1"
S "untar /mnt1" < "$OV/root_overlay.tar"
echo "== var overlay -> /mnt2"
S "untar /mnt2" < "$OV/var_overlay.tar"

echo "== verify"
S "/bin/ls -l /mnt1/usr/sbin/sshd /mnt1/bin/sh /mnt1/Library/LaunchDaemons /mnt2/root/.ssh"
S "/bin/sync"
S "/sbin/umount /mnt2" || true
S "/sbin/umount /mnt1" || true
echo "done. Re-enter DFU and boot iOS 6:  python3 -m n0ir boot --from work/boot_ios6_hfs"
echo "then:  iproxy 2223 22 &  ssh -i $OV/id_ed25519 -p 2223 root@localhost"
