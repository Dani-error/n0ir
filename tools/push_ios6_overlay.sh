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

# SpringBoard's SBPlatformController throws 'Unable to load configuration' for an
# unknown hardware model: the iPhone5,1 (N41AP) userland does not ship an N102AP
# (iPod7,1) capability plist, so iOS 6 SpringBoard crash-loops and the console
# never hands off. The iPod touch 6G has the same 640x1136 4" panel as the
# iPhone 5, so N41AP.plist is a correct config -- reuse it as N102AP.plist (the
# same move Skeuse makes for N69AP on the SE).
echo "== SpringBoard N102AP capability plist (reuse iPhone5 N41AP)"
SBA=/mnt1/System/Library/CoreServices/SpringBoard.app
S "[ -f $SBA/N102AP.plist ] || /bin/cat $SBA/N41AP.plist > $SBA/N102AP.plist"

echo "== verify"
S "/bin/ls -l /mnt1/usr/sbin/sshd /mnt1/bin/sh /mnt1/Library/LaunchDaemons /mnt2/root/.ssh $SBA/N102AP.plist"
S "/bin/sync"
S "/sbin/umount /mnt2" || true
S "/sbin/umount /mnt1" || true
echo "done. Re-enter DFU and boot iOS 6:  python3 -m n0ir boot --from work/boot_ios6_hfs"
echo "then:  iproxy 2223 22 &  ssh -i $OV/id_ed25519 -p 2223 root@localhost"
echo
echo "POST-BOOT cache/binary patches (apply once on the booted iOS 6 system with"
echo "tools/n0ir_poke -- it is armv7 and cannot run in this arm64 ramdisk; the booted"
echo "iOS 6 userland is armv7s, so run it there via the overlay SSH key). These are the"
echo "SEP-less / ABI shims that let the userland reach SpringBoard:"
echo "  C=/System/Library/Caches/com.apple.dyld/dyld_shared_cache_armv7s"
echo "  # installd keystore wedge: MKBGetDeviceLockState -> return 0 (device unlocked)"
echo "  n0ir_poke \$C 0x554ac5c 00207047 80b56f46"
echo "  # installd sandbox wedge: sandbox_set_container_path_for_signing_id -> return 0"
echo "  n0ir_poke \$C 0x939b334 00207047 80b56f46"
echo "  # lockdownd hacktivation: force should_hactivate"
echo "  n0ir_poke /usr/libexec/lockdownd 0x1aeae 0122 0246"
echo "(offsets are for iPhone5,1 6.1.4 10B350 armv7s; each call verifies the expected"
echo " original bytes and refuses on mismatch. See docs/stage-userland.md.)"
