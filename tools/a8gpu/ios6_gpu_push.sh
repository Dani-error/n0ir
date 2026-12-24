#!/bin/bash
# n0ir A8 GPU bridge — Phase 3 push.
#
# Run this while iOS 6 is booted on the device over SSH (iproxy 2223->22); edits
# to disk0s2 persist to the next boot, and the cache flip + backboardd env take
# effect on the next boot. Pushes the rebound iOS 10 GL stack, flips the iOS 6
# shared-cache OpenGLES LC_ID -> OpenGL6S so dyld loads our on-disk OpenGLES, and
# sets backboardd's GPU env. Keeps .pre_gpu backups so it is fully revertible.
#
# Prereqs on host:
#   - TREE below built as an UNCOMPRESSED tar (the device /bin/tar has no gzip):
#       ( cd "$N0IR_GPU_OUT" && tar cf /path/a8gpu_tree.tar . )
#   - the OpenGLES redirector already staged into the tree (see build_redirector.sh),
#     stamped compatibility_version 1.0.0 (QuartzCore requires OpenGLES >= 1.0.0;
#     a 0.0.0 redirector makes backboardd crash-loop in dyld).
# Prereqs on device: /var/root/n0ir_poke (expect-guarded byte poke).
#
# CACHE-FLIP OFFSETS are cache-specific. These are for the iPod7,1 6.1.4 (10B350)
# adapted armv7s cache this project flashes. Recompute for any other cache with
# find_opengles_lcid.py (prints the OpenGLES LC_ID path string's two 'E' offsets).
set -e
K=${N0IR_SSH_KEY:-work/ios6_overlay/id_ed25519}
TREE=${N0IR_GPU_TAR:-work/a8gpu/a8gpu_tree.tar}
CACHE=/System/Library/Caches/com.apple.dyld/dyld_shared_cache_armv7s
OFF1=${N0IR_OGLES_OFF1:-0x25d8719}   # first  'E' of /…/OpenGLES.framework/OpenGLES
OFF2=${N0IR_OGLES_OFF2:-0x25d872c}   # second 'E' (19 bytes after OFF1)

iproxy 2223 22 >/dev/null 2>&1 & IP=$!; sleep 2
trap 'kill $IP 2>/dev/null' EXIT
S(){ timeout 90 ssh -i "$K" -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR -p 2223 root@localhost "$@" 2>&1; }
PUT(){ timeout 150 ssh -i "$K" -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR -p 2223 root@localhost "/bin/cat > $1"; }

echo "[1] push + unpack GL tree to / (uncompressed tar; device /bin/tar has no gzip)"
PUT /tmp/a8gpu_tree.tar < "$TREE"
S 'cd / && /bin/tar xf /tmp/a8gpu_tree.tar 2>/dev/null; echo unpacked'
# No chown on device (busybox lacks it); fix exec perms on the pushed Mach-Os.
S '/bin/chmod 755 \
   /System/Library/Frameworks/OpenGLES.framework/OpenGLES \
   /System/Library/Frameworks/OpenGLE1.framework/OpenGLE1 \
   /System/Library/Frameworks/OpenGLE1.framework/GLEngin1.bundle/GLEngin1 \
   /System/Library/Frameworks/OpenGLE1.framework/libGFXShar10.dylib \
   /System/Library/Frameworks/OpenGLE1.framework/libGLProgrammabilit1.dylib \
   /System/Library/Extensions/AGXGLDriver.bundle/AGXGLDriver \
   /System/Library/PrivateFrameworks/AGXCompilerConnection.framework/AGXCompilerConnection \
   /System/Library/PrivateFrameworks/IOAccelerat10.framework/IOAccelerat10 \
   /usr/lib/libn0irGPUCompat.dylib && echo perms-ok'

echo "[2] backup + flip cache OpenGLES LC_ID -> OpenGL6S (E->6, expect-guarded)"
S "[ -f ${CACHE}.pre_gpu ] && echo 'backup exists' || { /bin/cp ${CACHE} ${CACHE}.pre_gpu && echo backed-up; }"
S "/var/root/n0ir_poke ${CACHE} ${OFF1} 36 45 && /var/root/n0ir_poke ${CACHE} ${OFF2} 36 45 && echo cache-flipped"

echo "[3] backboardd GPU env (backup kept)."
echo "    Set on com.apple.backboardd.plist's EnvironmentVariables (device has no plutil;"
echo "    pull the plist, edit host-side, push back):"
echo "       CA_NO_ACCEL=0  CA_ENABLE_OGL=1  CA_ENABLE_TILING=0  CA_DISABLE_DETACHED=1"
S '/bin/cp /System/Library/LaunchDaemons/com.apple.backboardd.plist \
         /System/Library/LaunchDaemons/com.apple.backboardd.plist.pre_gpu 2>/dev/null; echo bb-backed-up'

echo "[done] GL tree + cache flip applied. Set the backboardd env, then tethered-reboot to test."
echo "       Revert: n0ir_poke ${CACHE} ${OFF1} 45 36 ; ${OFF2} 45 36 ; restore the two .pre_gpu files."
