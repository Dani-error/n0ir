# Journal

How iOS 6 was brought up on the iPod touch 6G, in the order it happened, wrong turns included. It is a
record, not instructions: commands, options and tools named here may be gone (`n0ir rootfs`, `n0ir ramdisk`,
`--ios6`, `apply`, `build_hfs_flash.py`, the shell launcher). The first attempt used iOS 8.4's kernel; it was
dropped for iOS 10.2.1 because Skeuse's patches fit that one. The result is summed up in
[how-it-works.md](how-it-works.md).

## Staging the iOS 6 userland


The kernel side is done: 17 boot-critical patches + 2 portable feature patches
apply to the 14D27 kernelcache, and the SSH ramdisk boots. Stage 4 is getting a
genuine iOS 6 **armv7** userland onto the iPod6 and booting into it, dual-booted
alongside its stock iOS 12.4.8. This is Skeuse's `prepare_se_rootfs*.sh` +
`patch_dyld_cache*.py` pipeline, re-derived for our device/version.

## Source

iPod5,1 **iOS 6.1.3 (10B329)** — closest device class, pure armv7, 4 K pages.
See [[ios6-rootfs-source]] for the re-fetch recipe (ipsw.me IPSW URL + RootFS
key; ~936 MB IPSW, decrypts to a 907 MB HFS image, armv7 `dyld`/`launchd` and a
233 MB `dyld_shared_cache_armv7`). Scratch is ephemeral, so the rootfs must be
re-fetched when it rotates out — it is **not** currently in scratch.

Skeuse's reference is iPhone5,1 **6.1.4 armv7s** (A9). Ours is **6.1.3 armv7**
(A8). Same major OS, different arch slice and point release — so Skeuse's binary
patches are a *map of what to patch*, not bytes we can copy.

## Phases

**A. Acquire** — re-fetch + VFDecrypt the RootFS DMG. n0ir already does this:
`n0ir rootfs --dmg 048-2630-005.dmg --key <key>` (`decrypt_rootfs` in
`n0ir/rootfs.py`, verified previously). Gates everything below.

**B. Offline-adapt the extracted tree** (the heart of it — all per-version RE):

| step | Skeuse tool | portable? |
|---|---|---|
| dyld_shared_cache: 16 K mapping alignment | `patch_dyld_cache_16k.py` | **done (experimental)** — `n0ir/dsc.py` `align_shared_cache_16k`, computed from our armv7 cache header (Skeuse hardcodes 6.1.4 armv7s values). See note below. |
| dyld_shared_cache: pthread QoS→priority, dispatch drain, IOKit OOL-MIG compat caves | `patch_dyld_cache_16k.py` / `patch_dyld_cache7.py` | **no** — hand-built Thumb-2 caves at fixed armv7s offsets inside libsystem/libdispatch/IOKit; must be located + re-assembled against our armv7 dylibs (REA) |
| `/usr/lib/dyld`: keep PROT_WRITE on 4 K segments sharing a 16 K page | `patch_dyld_4k.py` | **done** — `n0ir/userland.py` `patch_dyld_4k`, re-derived for our 6.1.3 dyld via REA (3 sites, signature-anchored) |
| per-binary fixups (locationd hardware model, cc_fips_test removal, …) | inline in `prepare_se_rootfs*.sh` | **no** — each is an offset in a specific 6.1.4 binary; re-find in ours |

**DSC 16K alignment, as actually found on our cache.** The real iPod5,1 6.1.3
`dyld_shared_cache_armv7` (233 MB, magic `dyld_v1   armv7`) has 3 mappings:
`__TEXT` (0x30000000) and `__DATA` (0x39398000) start 16 K-aligned, but
`__LINKEDIT` starts at `0x3ae15000` — only **4 K-aligned**. Skeuse's SE cache
happened to land `__LINKEDIT` on a 16 K boundary, so a header-only edit sufficed;
ours does not. `align_shared_cache_16k` rounds `__LINKEDIT` **down** to
`0x3ae14000` (shrinking `__DATA` by 4 K, preserving the `addr − fileOffset =
0x30000000` invariant and moving no file bytes), zeros slideInfo (no ASLR on a
tethered boot ⇒ dyld does no rebase writes), and pushes codeSignatureOffset to a
16 K boundary. **Caveat:** that reclassified 4 K page is not pure padding — it
holds 0x571 live `__DATA` bytes that become read-only. With slideInfo zeroed dyld
writes nothing there at load, but if a dylib writes those addresses at runtime it
will fault; the tool warns, and this must be **boot-tested**. If it faults, the
fallback is a full cache rebuild that physically relocates `__DATA`/`__LINKEDIT`
onto 16 K file offsets.

**dyld 4K patch, re-derived (not ported).** dyld on iOS 6 is *not* stripped — it
keeps C++ mangled symbols — so the three sites were located precisely in our
6.1.3 armv7 build with REA rather than copied from Skeuse's 6.1.4 armv7s offsets:
`ImageLoaderMachO::mapSegments` @`0xdbcc` computes the mmap protection as
`fp = r5 | PROT_WRITE` unless `segWriteable()==0` — the gate `cmp r0,#0`
(then `it eq; moveq fp,r5`) becomes `cmp r5,#5`, so write is dropped only for a
pure R|X segment (`r5 == VM_PROT_READ|EXECUTE == 5`); and the two `bl _vm_protect`
calls in `segMakeWritable` @`0xcb7a` and `segProtect` @`0xcc8c` become
`movs r0,#0; nop` (return KERN_SUCCESS without touching the protection). Each is
anchored by a unique byte signature and asserts the original, so it self-checks
that it is editing the 6.1.3 dyld. This is the same intent as Skeuse's
`patch_dyld_4k.py`, at our own offsets.

The 16 K wall is why all this exists: the armv7 cache + dylibs are built for 4 K
pages, and the A8 kernel is 16 K. The kernel patches (`mmap_fourk`,
`commpage_mirror`, `shared_region_map_bypass`, `ustk_align`) handle the *runtime*
side; the cache alignment + the dyld 4 K patch handle the *mapping* side.

**C. On-device layout** — non-destructive dual-boot with stock iOS 12.4.8.

surrealra1n turned out **not** to be a dual-boot for our device: its iPod-touch-6
path is a destructive futurerestore that wipes the device for a fresh iOS 13, and
its `dualboot/fstab` (`/dev/disk0s1s3 / apfs ro`, `/dev/disk0s1s4 /private/var`)
is an unused target-layout artifact. But its `create_fakevar_a12` gives us the
one verified primitive we need, run over the SSH ramdisk as root@127.0.0.1:2222
(password `alpine`):

```
/sbin/newfs_apfs -A -D -o role=r -v <name> /dev/disk0s1
```

`newfs_apfs` **adds** a volume to the existing container `disk0s1` without
reformatting it — so stock iOS 12's `disk0s1s1` (system) / `disk0s1s2` (data) are
untouched. Plan:

1. Over the ramdisk, `newfs_apfs` two new volumes in `disk0s1` → they appear as
   `disk0s1s3` (iOS 6 system) and `disk0s1s4` (iOS 6 data). **Non-destructive**;
   never touch s1/s2.
2. Copy the Phase-B-adapted iOS 6 tree in (asr or cp/rsync over the ramdisk);
   write an `/etc/fstab` matching surrealra1n's (`/` ro on s3, `/private/var` rw
   on s4).
3. **Boot selection is free under n0ir's tethered model** — no bootpicker, no
   boot-nonce, no patched LLB. Stock iOS 12 boots normally when the device is
   *not* tethered (completely untouched). iOS 6 boots **only** when n0ir tethers
   it: gaster → the iOS-6-patched kernelcache with the root pointed at the iOS 6
   system volume. The tether *is* the OS selector. This is why the tethered
   approach is strictly safer here than surrealra1n's restore flow.

The current `RootfsStager.stage()` (destructive `newfs_hfs` on a chosen
partition) is to be replaced by this `newfs_apfs`-add-volume flow.

**On-device probe (done, read-only).** Booted the 10.2.1 SSH ramdisk (`work/rd10`
— note `work/rd8` is the stale 8.4 ramdisk) and confirmed over SSH
(root@localhost:2222, pw `alpine`): kernel is `xnu-3789.42.2 RELEASE_ARM64_T7000
iPod7,1`; the container is `disk0s1` with iOS 12 on `disk0s1s1` (system) +
`disk0s1s2` (data); `newfs_apfs` usage confirms `-A` = add-to-existing-container
(vs `-C` = new container, which would wipe iOS 12). Two ramdisk-capability
blockers surfaced, both fixed by rebuilding the staging ramdisk:

1. **Write permission.** `newfs_apfs -A ... /dev/disk0s1` → `Permission denied`.
   The ramdisk booted with `rd=md0 -v debug=0x2014e wdt=-1
   amfi_get_out_of_my_way=1 cs_enforcement_disable=1` — no restore context, so
   the on-disk APFS container is write-protected. Fix: `STAGING_BOOT_ARGS` in
   `n0ir/ramdisk.py` adds `-restore nand-enable-reformat=1` (matches surrealra1n's
   restore ramdisk); `RamdiskBuilder.build(boot_args=...)` now takes it.
2. **No archiver.** The ramdisk's `/usr/bin/tar` fails (`libiconv.2.dylib` not
   loaded — the known dangling symlink); no `/bin/tar`, no `df`, `asr` is present.
   The SSH payload is injected into the ramdisk at build time, so the fix is to
   ship a working arm64 `libiconv.2.dylib` (from the 10.2.1 shared cache) in that
   payload. Then `tar`-over-SSH (local `tar -cf - | ssh "tar -xf -"`) populates
   the volume; the two adapted files (dyld, aligned cache) are overlaid after.

Nothing was written during the probe — `newfs_apfs` failed closed, so iOS 12 is
untouched.

**Staging ramdisk built (fixes both blockers).** `n0ir ramdisk --staging` builds
a ramdisk whose iBEC boot-args are `STAGING_BOOT_ARGS`. For the archiver, the
real arm64 `libiconv.2.dylib` was extracted from the 10.2.1 shared cache and
added to the SSH payload:

    ipsw extract --dyld --dyld-arch arm64 -o <out> iPodtouch_10.2.1_14D27_Restore.ipsw
    ipsw dyld split <out>/14D27__iPod7,1/dyld_shared_cache_arm64 -o <split>
    # -> <split>/usr/lib/libiconv.2.dylib : arm64, install name /usr/lib/libiconv.2.dylib,
    #    compat 7.0.0 (exactly what the payload's /usr/bin/tar links against),
    #    deps = libSystem.B.dylib only (resolved by the ramdisk's own dyld cache).

(`ipsw dyld macho --extract` fails on this cache — it assumes chained fixups,
which iOS 10 predates; `split` uses Xcode's dsc_extractor and works.)

**But the dylib can't be signed, so `tar` stays dead.** On-device the staging
ramdisk booted with the restore boot-args confirmed (`kern.bootargs` shows
`-restore nand-enable-reformat=1`), and `tar` then *found* the dylib but dyld
rejected it: `required code signature missing for '/usr/lib/libiconv.2.dylib'`.
Even with amfi off, dyld requires loaded libraries to carry a signature.
`codesign -f -s -` fails on the cache-extracted Mach-O ("main executable failed
strict validation") and the host's `ldid`/`ldid2` are broken (missing
`libplist-2.0.4.dylib`). This is the same libiconv trap that `n0ir_sh` works
around for the shell.

**Fix: `tools/n0ir_untar.c`** — a freshly-compiled static arm64 extractor
(libSystem only, so `codesign -f -s -` signs it cleanly) that reads a tar stream
from stdin and writes the tree, handling the ustar prefix field, GNU
long-name/long-link entries, files, dirs and symlinks (verified byte-identical
against `gtar` on a deep-path tree). Shipped at `bin/untar` in the payload; the
copy is then `gtar -cf - -C <src> . | ssh root@device "untar /mnt/iOS6"`. Built
chain: `work/rd10_staging/` (`n0ir ramdisk --staging`).

**STAGED ON-DEVICE (done).** With the staging ramdisk booted: `newfs_apfs -A`
created `disk0s1s3` (iOS 6 system) + `disk0s1s4` (data) in the existing container
(iOS 12 on s1/s2 untouched). Mounted s3 rw and streamed the tree with
`gtar -cf - | ssh "untar /mnt2"`: **35005 files, 15407 dirs, 39 symlinks, 0
skipped**, then overlaid the adapted dyld (196 KB, 4K-page patch) + aligned cache
(233 MB, 16K) and wrote `/etc/fstab`:

    /dev/disk0s1s3 / apfs ro 0 1
    /dev/disk0s1s4 /private/var apfs rw,nosuid,nodev 0 2

Verified on-device: `launchd`, the full genuine iOS 6 app set (Camera, Maps,
Safari, …), adapted dyld and cache all in place. Volume unmounted cleanly. The
iOS 6 *system* volume is now on NAND; `disk0s1s4` is empty (first-boot populates
`/private/var`). iOS 12 still boots normally when the device is not tethered.

**BOOT #2 BUILT (Phase D).** `n0ir prepare --ios6` now builds the iOS 6 boot
chain: stage-3 kernelcache (all 19 patches), **no ramdisk**, and boot-args
`-v debug=0x2014e wdt=-1 amfi_get_out_of_my_way=1 cs_enforcement_disable=1
rd=disk0s1s3` (`--root` overrides the volume; `ios6_boot_args()` in images.py).
`rd=<dev>` points the kernel at the staged APFS volume instead of a ramdisk; the
amfi/cs relaxations let the old iOS 6 binaries run under the iOS 10 kernel. Built
chain: `work/boot_ios6/` — boot with `n0ir boot --from work/boot_ios6`.

Still to settle on the first boot-test: `disk0s1s4` (/private/var) is empty, so
first-boot may stop in launchd until `/private/var` is seeded — the verbose boot
will show whether the kernel mounts the APFS root and execs iOS 6's launchd (the
big unknowns) before that.

Open questions to resolve **on-device** (Phase C/D, can't be settled offline):
the exact APFS `role` flags for a bootable iOS-6 *system* volume vs its data
volume; how the iOS 10 kernel is told which volume is root (boot-arg `rd=`/root
path vs a DeviceTree/boot-manifest field); and whether 10.2.1 APFS needs a
Preboot entry for a non-stock system volume (APFS *sealing* is post-10, so a
plain volume should mount). Fallback per [[stage4-dualboot-pref]]: if the
add-volume dual-boot proves intractable, a single-volume iOS 6 install is
acceptable — but anything destructive to the iOS 12 volume is confirmed with the
user first.

**D. Boot** — point the boot chain's root at the iOS 6 volume and boot verbose;
iterate on the inevitable early-userland faults (launchd, the cache mapping, the
first dylibs) using the ramdisk shell.

## Honest status

Phase A is a ~936 MB download away. Phase B is real reverse-engineering per
binary (not a mechanical port — Skeuse's bytes are for a different arch slice and
point release), best done with the actual cache/dylibs open in REA. Phase C needs
surrealra1n's dual-boot mechanism pulled and understood. None of B/C/D can be
*validated* without the rootfs in hand and the device in the loop — which is
exactly how Skeuse itself was built, feature by feature, on hardware.

## Shared-cache 16K realignment: round UP, not down (launchd SIGSEGV fix)

Full stage-3 (commpage fixed) booted to a *deterministic* launchd SIGSEGV
(`initproc exited namespace 2 subcode 0xb`), unchanged by any ABI patch -- so the
fault is in userland bring-up, before the ABI patches matter. Root cause found by
studying Skeuse's refs + inspecting our cache:

The iPod5,1 6.1.3 armv7 `dyld_shared_cache_armv7` ends `__DATA`(rw) at
`0x3ae15000` -- a 4 KB, not 16 KB, boundary -- and `__LINKEDIT`(r) starts there.
Our `dsc.py` rounded the `__LINKEDIT` start DOWN to `0x3ae14000`, pulling the last
page of `__DATA` into the read-only `__LINKEDIT` mapping. That page holds 392
live bytes of cache pointer tables, so when launchd's libSystem/dyld writes them
at startup it faults -> the SIGSEGV. (Skeuse's armv7s 6.1.4 cache happened to end
`__DATA` on a 16 KB boundary, so they never hit this.)

Fix (`plan_alignment`): round the boundary UP instead. Grow the previous (`__DATA`
rw) mapping to the next 16 KB boundary to absorb `__LINKEDIT`'s unaligned head,
and give the absorbed bytes the UNION of both protections. Every live `__DATA`
byte stays writable; the <=16 KB of `__LINKEDIT` head that becomes rw is only ever
read by dyld. No file bytes move. Re-adapted cache: map[1] `__DATA` rw ->
`0x3ae18000`, map[2] `__LINKEDIT` r @ `0x3ae18000`; the 0x3ae14000 page is now
writable. Next: re-stage this cache to disk0s1s3 and boot work/boot_ios6_v2.

## Cache fix landed; launchd still SIGSEGVs -> commpage content offset

Pushed the round-up-fixed cache to disk0s1s3 (verified on-device: __DATA rw ends
0x3ae18000, __LINKEDIT r @ 0x3ae18000) and booted work/boot_ios6_v2: SAME launchd
SIGSEGV (namespace 2 subcode 0xb). So the read-only __DATA page was a real bug
(needed for later daemons) but NOT launchd's blocker.

Next suspect, from Skeuse's exact patch (tools/patch_kernelcache_se.py #1):
  map1/map2  0x1297ffe1 -> 0x129fffe1   # MOVN w1,#0xFFFF = base 0xFFFF0000 (16K-aligned)
  hook       0x8b090108 -> B cave       # add x8,x8,x9 (derived commPagePtr)
  cave       [add x8,x8,x9; add x8,x8,#0x1000; b hook+4]   # content +0x1000 -> 0xFFFF1000

Skeuse maps the 16K commpage at 0xFFFF0000 (aligned) and offsets commPagePtr by
+0x1000 so the content lands at 0xFFFF1000, where iOS 6 armv7 reads it. Our
commpage_mirror is now MAP-ONLY: it does the two map edits (content ends up at
0xFFFF0000) but DROPS the +0x1000 hook, because that hook crashed A8 early init
(null-deref in a kext, pre-mountroot). So on our build the commpage CONTENT is at
0xFFFF0000 while iOS 6 reads 0xFFFF1000 -> wrong/zero commpage data -> launchd's
libSystem/dyld faults. This is the leading launchd-SIGSEGV suspect.

The knot: our cave is byte-identical to Skeuse's and the map/hook site has the
same +0x14/+0x28 layout on A8 as on A9, yet the +0x1000 hook crashes A8 early
init while it works on A9. Either the A8 commPagePtr derivation puts +0x1000 out
of the commpage allocation, or our cave placement/branch is subtly off.

Two ways forward:
  (A) Make the A8 commpage put content at 0xFFFF1000 without the crashing hook
      (re-derive the offset against the A8 commpage allocation, or map differently).
  (B) Add a kernel diagnostic that prints launchd's user fault PC/address before
      the initproc-exit panic, to CONFIRM the fault is a commpage read near
      0xFFFF1000 before investing (no serial cable available otherwise).

## Commpage fix booted -> SAME launchd SIGSEGV; patches now match Skeuse

Restored the Skeuse-exact commpage +0x1000 content offset (commit) and booted
work/boot_ios6_v2: SAME deterministic launchd SIGSEGV (ns 2 subcode 0xb, pid 1,
caller low bits ...9c4dc every boot). So the commpage content offset is correct
(kept) but was not the blocker either.

Key reframing: boot_csonly (CS bypass ONLY, zero stage-3 ABI patches) hit the
SAME launchd SIGSEGV. So launchd faults regardless of our kernel ABI patches,
and none of {commpage, cache, mmap_fourk, mprotect, pthread} changes it. The
fault is structural to running the iOS 6 userland, not a missing kernel patch.

Ruled out this session:
  * dyld patch completeness: Skeuse patch_dyld_4k.py has exactly 3 sites
    (mapSegments_keep_rw + 2 vm_protect); ours has the same 3, re-derived for
    6.1.3 armv7. The staged dyld (adapted/usr/lib/dyld) is verified PATCHED 3/3.
  * Skeuse WORKING.md: launchd + all LaunchDaemons run with this exact patch set
    on A9 -> the patch set is sufficient there.

Standout remaining divergence from Skeuse: ROOT FILESYSTEM.
  * Skeuse: HFS+ root (iPhone 5 armv7s, iOS 6.1.4).
  * n0ir:   APFS root on disk0s1s3 (iPod5,1 armv7 6.1.3 userland). iOS 10.2.1's
    APFS is the early preview; dyld's shared-cache / dylib mmap access pattern
    on APFS may return wrong data on the 16K kernel -> launchd SIGSEGV.

Blocked on seeing the actual userland fault address (no serial cable; the panic
prints only the kernel caller, not launchd's user PC/FAR). Two ways forward:
  (A) Kernel diagnostic: at the unhandled EL0 abort -> EXC_BAD_ACCESS delivery,
      panic with FAR + user PC so the panic screen shows exactly where launchd
      faults. Turns guessing into knowing; tells us if it's an mmap/APFS read
      fault (FAR in the cache/dylib range) vs a bad branch (PC=0 / garbage).
  (B) Switch disk0s1s3 to HFS+ to match Skeuse exactly, re-stage, re-boot.
      Eliminates the biggest remaining variable but is a large, semi-destructive
      re-stage (and HFS+ alongside the APFS iOS 12 container needs care).
Recommend (A) first: it is cheap and tells us whether (B) is even the answer.

## Diagnostic attempt: located panic/sleh, blocked pinning the hook (REA wedged)

Goal: capture launchd's userland fault address (no serial cable). Progress via
capstone (REA/Hopper session wedged = cleanup_incomplete, needs an app/MCP
restart to recover the decompiler):
  * panic()           = 0xfffffff0070b6dd0  (confirmed: 0x90798 does
                        `adr x0,<fmt>; bl 0x70b6dd0`).
  * sleh_synchronous  = 0xfffffff007090000  (the vector table at 0x708f000 tail-
                        calls it). EC = ESR_EL1>>26 computed at 0x901d4; FAR_EL1
                        read at 0x901cc. Two EL0 user-abort bookkeeping blocks at
                        0x90204.. and 0x90318.. (AST 0x717e470, mach_absolute_time
                        0x19a518, 0x198f70/0x199050); 0x90798 is a should-not-
                        happen panic.
Not yet pinned: handle_user_abort's `bl exception_triage` (the fault-only
injection point). Without the decompiler this needs more capstone passes.

### Better next diagnostic (no REA, no destructive repartition): run iOS 6 as a child
Boot the STAGE-3 kernel with the SSH ramdisk as root (not disk0s1s3), then from
the shell exec a simple iOS 6 armv7 binary from the mounted disk0s1s3 as a NON-
pid-1 child. Outcome splits the problem cleanly:
  * child runs      -> armv7 userland works; the fault is launchd-SPECIFIC
                       (its plist/service bring-up, a syscall, IOKit), not dyld
                       or the shared cache.
  * child SIGSEGVs  -> the fault is fundamental to armv7 userland (dyld/cache),
                       affecting everything; then add a tiny ptrace/thread_state
                       catcher to read the fault VA without any kernel patch or
                       pid-1 panic.

## HFS single-boot: userland up, console goes quiet after the /var mount (Dec 23)

On hardware (`work/boot_ios6_hfs`, root `disk0s2`, Data `disk0s1`): launchd
starts, fsck_hfs passes on both volumes, `/` mounts read-write (stage-3
`root_mount_rw`) and `/private/var` mounts. The console then logs only
`SandboxViolation: softwareupdated(28) ... deny file-read-data /dev/rdisk0s1`
and stops. **That violation is harmless:** Skeuse's SE logs it too, and pid 28
shows launchd is already spawning daemons. **The Mac never sees the device on
USB.**

The flashed tree (`build_hfs_flash.py` -> `flash_v7s/root.tar`) is the
**stock** iPhone5,1 6.1.4 rootfs plus the patched dyld, the shared cache and
fstab. None of Skeuse's userland fixes are in it. Two gaps explain what we see:

1. **No USB: confirmed cause.** The n102 DeviceTree's `usb-device` node asks
   for `configuration-string = "stdMuxPTPEthValIDA"`, the same string as the
   SE's n69. Stock iOS 6's `USBDeviceConfiguration.plist` has no such key, so
   configd never configures IOUSBDeviceController and D+ stays low. Fix (Skeuse
   `prepare_se_rootfs.sh` 3e): add the key as a copy of `standardMuxOnly`.
   The PTP variant needs ptpd, which can't register on the iOS 10 kernel.
2. **No UI: likely cause, not yet confirmed here.** On the SE the same
   "console stays up after /var, no UI" was the SEP. With no sepOS loaded, every
   AppleKeyStore call hangs in the kernel: securityd, then lockdownd, then
   backboardd, then SpringBoard. Skeuse loads the 10.2.1 SEP from userland
   (`skeuse_seploader`, AppleSEPManager sel 7). For the iPod this needs an
   n102 `sep-firmware` img4 that the SEP ROM accepts. That is open, and it is
   a signing question because the A8 SEP ROM is not checkm8-bypassed.

To see what is actually hung, the next step is a shell on the booted iOS 6:

* `tools/build_ios6_overlay.py` builds `root_overlay.tar`. It holds the
  USB-config fix, plus armv7 OpenSSH 6.7, bash and a few tools from a bootstrap
  root (the SkeuSE image), and its closure is checked against the 6.1.4
  cache. It also builds `var_overlay.tar` with `/var/root/.ssh/authorized_keys`.
  Ed25519 host and client keys are generated into `work/ios6_overlay/` and
  auth is key-only.
* `tools/push_ios6_overlay.sh` pushes both from the staging ramdisk
  (`work/rd10_staging_mhfs`: `mhfs` + `untar`). It is additive and erases
  nothing.

Then boot iOS 6 and use `iproxy 2223 22`, then
`ssh -i work/ios6_overlay/id_ed25519 -p 2223 root@localhost`. If it hangs,
use `ps`-less triage: `launchctl list`, then `kill -ABRT` on
securityd/lockdownd/backboardd. Skeuse found the SEP stall this way.

### Root cause found (crash reports pulled from disk0s1)

The on-disk evidence replaces the guesses above. `/private/var/mobile/Library/Logs/CrashReporter`
held about 100 reports. backboardd, mediaserverd, BTServer, ptpd, atc, itunescloudd
and deleted all die in dyld before `main`:

    Library not loaded: /System/Library/Frameworks/OpenGLES.framework/OpenGLES
    Referenced from: .../QuartzCore (or CoreVideo)    Reason: image not found

The flashed `dyld_shared_cache_armv7s` came through Skeuse's
`patch_dyld_cache_16k.py`. Its Round-10 "GPU M4" sites (0x25d8719, 0x25d872c)
rename the cache's OpenGLES image to `OpenGL6S`, so that dyld loads Skeuse's
Metal-backed A9 OpenGLES from disk. We flashed the patched cache but not that
A9-only on-disk stack, so no OpenGLES exists at all. backboardd never starts,
so there's no UI. ptpd, configd and the USB plugins sit downstream of the same
failure.

Fix: revert the two bytes (`6` -> `E`) to restore the stock OpenGLES image.
Also set backboardd `CA_NO_ACCEL=1`, because iOS 6 has no GL driver for the A8's
GPU and this is Skeuse's software-compositing fallback. Both are applied on
the device and to the flash source cache. The other non-dyld crashes are
secondary. timed hits an NSAssertion in its startup code. mediaremoted is a
null dereference, most likely from the dead mediaserverd.

A boot watcher (`com.n0ir.diag`, see `work/ios6_diag/`) prints `launchctl list`
failures to the console every 15 s and logs to `/var/log/n0ir_diag.log`.

## Keystore stand-in: port blocked on reference + structural divergence (Dec 23)

With the new kernel (IOMFB/IOSurface/MIG/apple0 patches) **iOS 6 enumerates on
USB and SSH works.** The remaining boot blocker is the keychain/Secure Enclave:
- SpringBoard (pid stable) waits on backboardd; backboardd waits inside
  `liblockdown` on lockdownd; lockdownd accepts the socket but never answers
  (`ideviceinfo` times out). No AppleKeyStore activity in dmesg. lockdownd/
  securityd write no crash report (root), so the block is inferred, not proven.

Chosen fix: Skeuse's **SEP-less AppleKeyStore stand-in** (p27). Its cave
(`0xfffffff006e52b00`, 35 words, decoded) hooks `AppleKeyStoreUserClient::`
`externalMethod` where it returns `kIOReturnBadArgument` (`0xe00002c2`) and, with
`w1`=selector and `x2`=`IOExternalMethodArguments*` still live, answers:
sel 0/1/22 -> 0, sel 7 -> scalarOut 4, sel 17 -> scalarOut 3 (no passcode /
unlocked), sel 23 -> bag UUID `"SEaaaa.."`; default falls through to the
original BadArgument return. Struct offsets (0x48 scalarOut, 0x50 scalarOutCnt,
0x58 structOut, 0x60 structOutCnt) are IOKit-ABI-stable, so the cave body ports
unchanged.

**Why the byte-port stalls (two independent problems):**
1. **The SE reference is corrupt at the hook site.** `se_kc/n69u.dec` (and a
   fresh venv re-decompress of `n69u.img4`, `n69u_good.bin`) is 13.7% scattered
   zeros through `__PLK_TEXT_EXEC`, including `0xfffffff006b03fac` (Skeuse's
   ENTRY) and `0x6e52b00` (the cave). Looks like a bad `n69u.img4` copy — our own
   iPod kernel re-decompresses byte-perfect, so the pipeline is fine; only the SE
   file is bad. So Skeuse's exact function can't be read to compute a delta.
2. **Our A8 kext diverges from the SE.** Our kernel ships `AppleSEPKeyStore`
   and never builds `0xe00002c2` via `mov w0,#0x2c2; movk w0,#0xe000` (0
   occurrences, any register) — it is only present as 6 inert data literals,
   none LDR-referenced. So Skeuse's byte-anchor for the hook does not exist in
   our kernel; the hook site must be found structurally in our externalMethod.

**What's pinned in our kernel (lz/stock.bin, == venv decode):**
- class string `"AppleKeyStoreUserClient"` @ `0xfffffff00630dfb4`
- its object vtable start (slot0) @ `0xfffffff006f8b468`; metaclass vtable
  `0x6f897f0`; keystore kext text ~`0x6a44000..0x6a82000`
- vtable slots overriding into kext code: 0,1,7,13,20,43,80,81,85,86,110.
  None of the obvious ones (43/85/86/110) is externalMethod (they are
  getters / metaclass ctors / close). externalMethod not yet pinned.
- a 17-row IOExternalMethodDispatch-shaped table @ `0xfffffff006f8eb18`
  (fns in keystore text) with no ADRP+ADD referrer found — table passed to
  the base externalMethod by another path.

**Next step options (device now has SSH, which helps):** (a) obtain a clean
n69 14D27 kernelcache and port precisely with asserts; (b) pin our
externalMethod by cross-checking the externalMethod vtable slot against a kext
whose externalMethod is known (e.g. IOMFB via its sMethods @ 0x6f76708), then
hook our out-of-range path; (c) observe the live hang over SSH to confirm the
exact selectors before patching.

## Dec 24 — keystore works; narrowed to the IOMFB display takeover

The SEP-less AppleKeyStore stand-in (`applekeystore_sepless`) **works**: after it,
every UI daemon comes up and stays stable over SSH — lockdownd
(com.apple.mobile.lockdown), backboardd, SpringBoard, securityd, keybagd. The
original keystore/SEP blocker is cleared.

Ruled out as the remaining blocker:
- **`SandboxViolation: softwareupdated … /dev/rdisk0s1`** — harmless (Skeuse's SE
  logs it too).
- **HID deadlock** (Skeuse p28 "hang after ALS: open") — both halves are present
  on device: kernel QueueSize fix (`hid_user_access`) and the IOHIDLib dyld-cache
  unlock branch (cache off `0x284850` = `0ad1`, verified on-device).
- **p26** (`iomfb_scanout`: iomfb_pa A1 + lock_surface A2) — ported and applied
  (2-word diff, verified; A8 does use AppleH7DisplayPipe), but it did not change
  the on-screen result.

Remaining blocker: the screen stays on the **kernel verbose console**, i.e.
backboardd never completes the IOMobileFramebuffer takeover. backboardd is
killable (ABRT makes it relaunch, so it is not kernel-wedged), does not crash, and
logs no error (its binary was wrapped so stderr → `/var/mobile/Library/Logs/bb.log`;
only a benign BKTetherController line appears). The crash-report path is dead on
this stripped userland (ABRT / `simulatecrash -r` write no report), so live thread
stacks are not obtainable the easy way.

Next (offline, no DFU): (a) check whether `AppleH7DisplayPipe::start_hardware`
lights/scans out the A8 panel (A8 may need more display-pipe patching than the A9
SE); (b) verify `iomfb_compat`'s swap_end/sel3/sel9 translation against the A8
IOMFB struct layout (it was ported from the A9 SE). Ground truth needs either a
fuller userland with working CrashReporter + stackshot, or a captured kernel
display log (larger ring / serial).

## Dec 24 (pm) — display handoff achieved; blocker moved to activation/LaunchServices

The IOMFB takeover was not a kernel problem. SpringBoard was crash-looping in
`-[SBPlatformController discoverCurrentConfiguration]` with
`Couldn't determine configuration for N102AP` → `NSInternalInconsistencyException:
Unable to load configuration`, because the iPhone5,1 (N41AP) userland ships no
capability plist for the iPod7,1 model `N102AP`. While SpringBoard died on launch
the kernel console kept owning the framebuffer.

**Fix:** copy `N41AP.plist` → `N102AP.plist` in
`/System/Library/CoreServices/SpringBoard.app/`. The iPod touch 6G has the same
640×1136 4" panel as the iPhone 5, so the N41AP config is correct. This is exactly
Skeuse's move for `N69AP` on the SE (prepare_se_rootfs.sh §4). Applied live and
wired into `tools/push_ios6_overlay.sh` (via `cat`, so no dependency on `cp` in the
restore ramdisk).

**Result:** console → Apple logo → a brief flash of glitched colors → black.
SpringBoard now has a stable PID (no crash-loop) and runs well past the config
crash. The colored flash is meaningful: SpringBoard *did* acquire the framebuffer
and push pixels. The garble is a software-render surface-format/stride mismatch on
A8 under `CA_NO_ACCEL` — the same IOMFB surface tuning Skeuse's p26 / surface work
targets — not a crash.

**New blocker (startup, not display):** SpringBoard parks early. `sb.log`:
`*** failed to connect to lockdown...` + `No AppleBaseband service detected`
(the latter is normal on an iPod). A live main-thread stack (captured with the
injected `libn0irself.dylib` dumper) shows it blocked in a synchronous `mach_msg`
from **MobileCoreServices / LaunchServices**, reached via a QuartzCore CA
transaction from SpringBoard `main`. The device is **unactivated**
(`/var/root/Library/Lockdown` is empty).

Next: activation bypass. Skeuse injects `libSkeuSELockdownShim` into lockdownd
(forces `ShouldHactivate`, self-activates) and sets purplebuddy `SetupVersion=3`.
Our `lockdownd` differs from Skeuse's (byte @0x1aeae is `0120`, not their stock
`0246` / hacktivation `0122`), so their 2-byte offset does **not** transfer — the
should_hactivate site must be found in our binary, or port the shim.

### On-device debugging method (no DFU; root FS is writable live over SSH)
`task_for_pid` is gated by AMFI (`_permitUnrestrictedDebugging` → amfid untrusted),
and the `task_for_pid-allow` entitlement gets the tool SIGKILLed; crash reports do
not persist on this stripped userland. Working approach: inject an in-process dylib
via a shell wrapper + `DYLD_INSERT_LIBRARIES` (library validation is off), and dump
`task_threads(mach_task_self_)` from inside the target — no entitlement needed. See
`tools/n0ir_selfstacks.c` (works) and `tools/n0ir_stackshot.c` (task_for_pid
version, AMFI-blocked, kept for reference). Push binaries with `cat` over SSH
(scp/sftp are unavailable on the overlay sshd). Symbolicate offline:
`addr − image_load = file offset`, resolved against the shared cache / main binary.

## Dec 24 (evening) — root cause of the black screen: installd wedged in the Sandbox kext

After the N102AP fix SpringBoard drives the display but parks at a black screen. Full
causal chain, traced with the injected-dylib stack dumper (tools/n0ir_selfstacks.c):

- **SpringBoard** main thread is deterministically blocked in a synchronous
  LaunchServices (MobileCoreServices) `mach_msg` during its first CA transaction —
  not idle, a real nested block. (The recurring `*** failed to connect to lockdown`
  is a non-fatal red herring: lockdownd's own stack is a healthy idle CFRunLoop.)
- It waits on **lsd** (LaunchServices daemon), whose log is stuck at
  `LaunchServices: Seeding database`. lsd's main thread cvwaits on a worker thread
  that is blocked in a `mach_msg` to installd.
- **installd** (pid 33) is **wedged in an uninterruptible kernel wait** — it survives
  `kill -9` (pid never changes) and `launchctl stop`. Its log stops right after
  `__install_sandbox_container_map_block_invoke_0: Set container path for signing id
  com.apple.weather`.

**Exact wedge:** `installd` calls the imported
`sandbox_set_container_path_for_signing_id()` (libsystem_sandbox) right after that log
line (the next thing it would log is `Failed to set container path…`, which never
appears). That function does `__mac_syscall("Sandbox", …)` into the iOS 10.2.1
Sandbox.kext, which hangs uninterruptibly on the iOS 6 request — the same
iOS-6-blob-rejected-by-the-iOS-10-kext class Skeuse stubbed for `sandbox_init*` /
`_sandbox_check`, but a sibling function they did not need to stub. The two apps are
the `container-required` system apps Weather and WebViewService (cf. Skeuse p30).

**Fix (applied live; no DFU to apply, DFU to test):** stub
`sandbox_set_container_path_for_signing_id` in `dyld_shared_cache_armv7s` to
`movs r0,#0; bx lr` (`00 20 70 47`), exactly like Skeuse's sandbox stubs. Located by
parsing libsystem_sandbox's export trie (verified: the parser reproduces Skeuse's
`_sandbox_check` 0x939b1f0, `_sandbox_init` 0x939b1dc, `_sandbox_init_with_parameters`
0x939af04). Our function is at **cache file offset 0x939b334** (runtime 0x3939b334).
Container-required apps won't have their container path registered, so they may not
launch cleanly later, but boot-to-home-screen is unaffected (they aren't launched at
boot). The flash-source `adapted/…/dyld_shared_cache_armv7s` is patched to match.

Applied with **tools/n0ir_poke.c** — a tiny armv7 open/lseek/pwrite byte-patcher with
an expect-guard (the device busybox has no dd/xxd/python). Built like the dumper
(xcrun clang -target armv7-apple-ios6.0 against the extended libSystem_armv7 .tbd),
pushed with cat-over-ssh, at /var/root/n0ir_poke. Command:
`n0ir_poke <cache> 0x939b334 00207047 80b56f46`.

**Also applied (live):** lockdownd hacktivation — `/usr/libexec/lockdownd` @0x1aeae
`02 46` → `01 22` (should_hactivate forced; stock backup `lockdownd.pre_hact`). This
is the activation bypass; it was correct but is *not* the current blocker (the wedge
is before any activation check). A re-flash restores stock lockdownd, so re-apply.

Pending: DFU boot to test — expect installd to complete its reconcile, lsd to finish
seeding, and SpringBoard to present (home screen, or the Setup assistant, since
hacktivated). lsd/installd still carry the stack-dumper wrapper to catch a further
wedge; SpringBoard runs clean.

## Dec 24 (late) — full userland boots to a live SpringBoard; blocker = scanout surface

Status: iOS 6 boots to a fully-running, idle SpringBoard. Every daemon healthy. The
screen is black only because the display scanout surface is wrong (not a boot failure).

### installd unblocked — it was the keystore, not sandbox
installd wedged uninterruptibly right after "Set container path for com.apple.weather".
Injected stack (see tooling below) showed the real wedge:
`installd -> MobileKeyBag MKBGetDeviceLockState -> IOKit externalMethod -> mach_msg`.
Our SEP-less AppleKeyStore kernel stand-in (`applekeystore_sepless`) does not answer
the lock-state selector MKBGetDeviceLockState issues, so the call fell through to the
absent SEP and blocked forever.

Fix (userland cache stub, live-applicable, no kernel rebuild): stub `_MKBGetDeviceLockState`
in `dyld_shared_cache_armv7s` to `movs r0,#0; bx lr` (`00207047`) at cache file offset
`0x554ac5c`. Returns 0 (= device unlocked, correct for a no-passcode device); installd
only *logs* the result (passes it to MOLogWrite), so the value is not load-bearing.
After this: installd sits idle in its CFRunLoop; lsd finishes seeding and exits 0;
com.apple.aggregated comes up. The earlier sandbox stub (`0x939b334`) stays — it moved
the wedge one step forward to this keystore call.

### Verbose console was overdrawing the framebuffer
The kernel console (`-v`) and backboardd both draw through IOMobileFramebuffer; kernel
log writes kept re-grabbing the panel after SpringBoard composited. Removed `-v` by
blanking the baked boot-args in `work/boot_ios6_hfs/iBEC.patched` at `0x37119`
("-v " -> "   ", length-preserving) and re-stitching `iBEC.img4` with
`img4 -i iBEC.patched -o iBEC.img4 -M IM4M -A -T ibec`. Verified: only those 2 bytes
differ from the known-good iBEC. Also removed the `com.n0ir.diag` watcher (printed to
/dev/console every 15s). After a clean boot the console is gone — screen goes black.

### SpringBoard is alive (proof)
Injected `libn0irself.dylib` via the daemon wrapper (DYLD_INSERT_LIBRARIES + N0IR_DUMP_*)
and dumped threads. SpringBoard: 217 images loaded; main thread idle in
`BackBoardServices -> mach_msg` (its normal UIKit/BackBoard event loop) = startup
complete, UI drawn. backboardd up with QuartzCore/IOMobileFramebuffer/IOSurface/
CoreSurface loaded. Backlight on (LCD reacts to pressure). Earlier boots showed garbage
pixels, so scanout hardware + backlight work.

### Remaining blocker: scanout surface plumbing
IOMFB scans out a black/garbage buffer, not the IOSurface backboardd composites
SpringBoard into. Prime suspect: the p26 `iomfb_pa` fixed physical scanout address
(`iomfb_scanout` in n0ir/kernel/patches.py) does not match backboardd's composite
surface on the A8 `AppleH7DisplayPipe`. Next step: trace how AppleH7DisplayPipe picks
its scanout surface and make it use backboardd's composited IOSurface (or steer
backboardd's render target to the p26 address).

## p26 iomfb_pa RE (Dec 24) — what the scanout force actually does

Offline RE of the A8 kernelcache (AppleH7DisplayPipe, __PLK_TEXT_EXEC) nails down
exactly what p26 A1 forces, and why it is A9-tuned:

- The site at VA `0xfffffff006e36844` calls a bool-property getter with the name
  string **`iomfb_pa`** (`__PRELINK_TEXT` cstring `0xfffffff00646425c`). The
  function is confirmed `AppleH7DisplayPipe` by the adjacent log string
  `"DisplayPipe registers accessed with no power fIsMainDisplay %d"`.
- Native logic: `ok = getBool("iomfb_pa", &v); if (ok && v) this->byte[0x9114]=1;`
  (the `ccmp w8,#0,#4,ne` + `b.eq` at `0x6e36850/54`). So `this+0x9114` is the
  **iomfb_pa enable flag**, normally driven by a boot-arg/property that is absent
  on our setup → flag stays 0 → native scanout path.
- p26 A1 NOPs that `b.eq` → the flag is forced to 1 unconditionally. It is a
  real Apple boot-arg feature (physical-address scanout), not a synthetic hack.
- The flag (`this+0x9114`) is read at 3 sites (`0x6e37678`, `0x6e3817c`,
  `0x6e39e34`). The clearest is `0x6e39e34`: `if (flag) call vtable[0xc8](this,0);
  else <skip>` — forcing the flag makes the pipe take an alternate
  physical-scanout virtual path instead of the normal one that renders the boot
  logo. On A9/SE that physical carveout coincided with the composited surface
  (Skeuse WORKING.md: "full-screen 640x1136, no band"); on A8/N102AP the carveout
  address / DART (disp0) mapping differs, so the panel scans wrong/empty memory
  → black. The boot logo proves A8's NATIVE (flag=0) pipe path scans out fine.

First experiment (needs DFU): boot with p26 A1 OFF so the native path runs.
Ready-built image `work/boot_ios6_hfs/kernelcache.img4.pre_p26` has A1 native AND
A2 strict (no lock_surface relax) — a quick but slightly confounded test. A precise
"A2-only" build needs n0ir's img4 extra restored (`pip install 'n0ir[img4]'` +
`lzss`) since this env lacks pyimg4/lzss (kernels were built in an earlier session;
we have only been re-booting the baked kernelcache.img4 via `boot --from`).

## Black screen root cause: IOSurfaceLock fails, so software CA draws nothing (Dec 24, measured)

Supersedes the scanout-address theory above and the "software render is an abandoned path" note:
Skeuse WORKING.md lists software QuartzCore (`CA_NO_ACCEL=1`, `CA_ENABLE_OGL=0`) as working.

`tools/n0ir_frametrace.c` in backboardd showed swap begin/layer/end all returning 0 on two 640x1136
BGRA surfaces holding 0/727040 non-black pixels, with `IOSurfaceLock` = `0xe00002c2`. iOS 6 passes a
0x548-byte result; iOS 10 `lock_surface` wants exactly 0x3c8. Same surface, raw selector 2:
0x3c8 -> 0, 0x548 -> 0xe00002c2. p26 A2 relaxes this in the kernel, but the 20:05 boot used
`kernelcache.img4.pre_p26` (no A2), so "both kernels are black, A1/A2 do not matter" was confounded.

Fix: cache `0x4fe4ea8` and `0x4fe4fae`, `4ff4a960` -> `4ff47270` (mov.w r0,#0x548 -> #0x3c8). Valid on
kernels with and without A2. On disk on the device; needs a reboot (running processes keep the old
shared-cache page). Applied in memory it gives a correct Apple logo in the submitted surface.

Not verified: what the panel itself shows, and a boot with the patched cache.

Next blockers, in order:
- SpringBoard main thread waits ~23 s in AudioToolbox InitializeSystemSoundPorts on a hung mediaserverd.
- It then waits in MobileWiFi on wifid.
- With both unloaded (that boot only), SpringBoard finishes launching and starts Setup, Mail and Phone;
  Mail "failed to launch in time" and frames still show the logo. App processes lacked the lock fix.

Injected dylibs must be built `-marm` (see n0ir_frametrace.c). The Thumb-bit loss was seen in two
crashing tracers and is the likely, untested, cause of the libn0irGPUCompat rebuild crashes.

## Dec 24 (night) — boot stall: the keystore stand-in was hooked into AppleOscar

First boot with the patched cache stalled before the first frame. Stacks of the live
daemons show one chain: SpringBoard (BKSDisplayServicesStart) -> backboardd
(lockdown_copy_value) -> lockdownd (SecItemCopyMatching) -> securityd (IOServiceOpen of
AppleKeyStore) -> keybagd, stuck in AppleKeyStore selector 14. wifid waits on the same
driver through MKBDeviceUnlockedSinceBoot.

Cause: see the correction in `skeuse-port.md` (p27). The kernel in `work/boot_ios6_hfs` was
fixed on top of the booted one (two words: AppleOscar restored, real externalMethod hooked);
the previous image is `kernelcache.{img4,im4p}.pre_aksowner`. Booted: the whole chain clears.

Not explained: why some earlier boots got past this point with the wrong hook.

`task_for_pid` works for root on this kernel, so the "AMFI-blocked" note above is wrong.
`tools/n0ir_stackshot.c` crashed because 32-bit `vm_read_overwrite` takes 32-bit arguments.

## Dec 24 (night) — iOS 6 lock screen renders

Two more fixes after the corrected keystore hook:

1. **mediaserverd SIGBUS.** SpringBoard blocked in AudioServicesPlaySystemSound. Of the six HAL
   plug-ins only `NullHALPlugin` crashed in dlopen (3/3): __TEXT, __DATA and __LINKEDIT share one
   16 KB page. Skeuse's `patch_linkedit16k.py` (__LINKEDIT vmaddr 0x3000 -> 0x4000) fixes it (3/3
   load). Installed on the device; stock copy is `NullHALPlugin.stock` beside it.
2. **Phantom passcode prompt.** The old `MKBGetDeviceLockState` -> 0 cache stub means "passcode
   set, unlocked". With the keystore hook in the right driver the stock function returns 3 (no
   passcode), so the stub was reverted on the device and in the flash source. Needs a reboot;
   **not verified yet**.

Result: lock screen at 640x1136 (`work/first_lock_screen.png`), SpringBoard idle in its run loop,
Phone and Mail running. Open: touch, unlocking, Wi-Fi ("device not found"), BTServer sessions
terminate.

### Buttons and touch (booted: both work, user-confirmed)

The display auto-locked normally (`ApplePinotLCD::_lcdEnable: enable: 0`), but Home did not wake
it and no wake was logged. The likely cause is the unported Skeuse p28 #4: iOS 10 queues HID events
in a layout iOS 6 cannot parse. Now ported as `hid_event_format` (70 words) on top of the
booted kernel; the previous image is `kernelcache.{img4,im4p}.pre_hidfmt`.

For touch, only the iPhone 5 calibration (`N41.mtprops`) was present. Added `N102.mtprops` from the
iPod's iOS 10 firmware, with Skeuse's `DisablePowerForUILock` key (`work/ios6_overlay/`).

### Home screen reached; colour glitches while anything moves (fixed)

The home screen renders (`work/first_home_screen.png`) and touch and buttons work. On the panel, moving
areas show wrong colours and recover when still, while CPU-side captures are always clean. The user's video
shows full-screen horizontal noise, nearly identical from frame to frame, with clean frames mixed in.
Flushing the CPU cache before each swap (`ft_mode` 3 in `tools/n0ir_frametrace.c`) did not help.

Likely cause, from the disassembly: p26 A1 forces `iomfb_pa` (`this+0x9114`). At `0xfffffff006e39e34` that
uses the physical address of the surface's segment 0 plus an offset, and at `0x6e3817c` it sets bit 0x1000
in register 0x1038 (taken to be DART bypass). A surface that is not physically contiguous is then scanned
out as unrelated memory. The Apple logo was seen on the panel with `pre_p26`, which has A1 native.
A1 is removed from `iomfb_scanout` and from `kernelcache.img4` (previous kernel: `.pre_a1off`).
**Booted: the user confirms the glitches are gone.** So p26 A1 must stay off on this iPod.

Speed with software rendering: CPU at ~1120 MHz (full speed), light animation up to ~60 fps, heavy
scenes about 12-20 fps with backboardd at ~110% CPU of the two cores. `ft_mode` is now 0 (no flush).

SpringBoard died twice after launch with no report. `tools/n0ir_crashlog.c` is now injected into it and
appends to `/var/mobile/Library/Logs/sb.crash`.

## Where software rendering spends its time

`n0ir_prof` on backboardd while the UI was in use: 2314 samples, 1594 of them inside
QuartzCore. Share of those 1594 by innermost function (6.1.4 armv7s cache):

| Loop | Function | Share |
|---|---|---|
| Bilinear sampling, ARGB | `0x32de12e8` | 25% |
| Alpha blend (source over) | `0x32de5a6c` | 23% |
| Nearest sampling, ARGB | `0x32de1148` | 10% |
| Bilinear sampling, opaque | `0x32de1b98` | 8% |
| Nearest sampling, opaque | `0x32de19f0` | 6% |
| Everything else | | 28% |

All five are scalar ARM code (ARMv6 SIMD at best), one or two pixels per pass, not
NEON. The names are read from the disassembly; Apple's symbols are stripped.

## Do not rename the SpringBoard binary

`PLIsSpringboard()` in PhotoLibraryServices goes by the process name. Running the
binary as `SpringBoard.real` behind a wrapper script makes it return 0, and
`-[PLCameraPageController stopCameraPreview]` then aborts SpringBoard. To insert a
library, use `EnvironmentVariables` in `com.apple.SpringBoard.plist`.

## Dec 24 (late) — Notification Center hang, app-close animation

**Notification Center froze SpringBoard (fixed live).** SpringBoard waited on configd, configd on
mDNSResponder, and mDNSResponder died with SIGBUS each time it loaded `WiFiD2DPlugin`: the
`NullHALPlugin` problem again. Loading every on-disk 6.1.4 library with dlopen (except kext and
L2TP plug-ins) found 106 that die this way; nearly all have `__LINKEDIT` below 0x4000. All 106 are
realigned and installed (originals: `/var/root/plugins16k_stock.tar`). mDNSResponder then stayed
up and SpringBoard went back to its run loop without a restart. The user confirms Notification
Center works. BTServer now has a pid too. 51 repaired files could not be fully loaded in the
test program (missing host symbols), but none crashes any more.

**The app-close animation was skipped (fixed, user-confirmed).** `IOSurfaceLookupFromMachPort`
returns NULL on our kernel: `IOSurfaceSendRight` wants a 0x3c8-byte reply and iOS 6 asks for 0x548.
A small test on the iPod shows lookup by id working and lookup by port failing, with the kernel
logging `outputCount count mismatch 0x548 0x3c8`. So no process can open a picture another one sends
it, which the closing-app snapshot needs. `iosurface_sendright` (Skeuse p28) relaxes the
size. Booted: the lookup by port works.

## Dec 24 (late) — Wi-Fi

The chip is a BCM4345 B1 (module CORO, vendor u, 3.7). iOS 10's kernel driver finds it but waits for
firmware, and iOS 6's `wifiFirmwareLoader` exits 1 (old protocol, iPhone 5 chip). `n0ir_wifiloader`
(from Skeuse) loads the `C-4345__s-B1` files: `FirmwareLoaded now: 1`, firmware 7.63.44, `en0` created.

wifid still reports no device, because iOS 6's Apple80211 structs are smaller than iOS 10's.
`apple80211_ios6` is Skeuse's conversion (17 edits, 138 cave words); all 17 original words match our
kernel at a constant -0xf000. Installed in `kernelcache.img4` (previous: `.pre_wlan`). Booted: scanning and joining work.

Not ported on purpose: Skeuse saves Wi-Fi passwords by replacing the keychain's hardware encryption
with a fixed key plus a bit flip (`aes_0x835`, `aks_wrap`), so anyone with disk access can read them.

### Wi-Fi boot result: scanning works, joining needs the keychain

The kernel with `apple80211_ios6` booted; the firmware loads by itself and Settings lists networks.
Joining a protected network says "invalid password" at once. The keychain cannot store anything:
`SecItemAdd` returns -25291 for every class tried, because securityd wraps each item key with
AppleKeyStore selectors 10/11 and `applekeystore_sepless` answers those with BadArgument
(0xe00002c2). wifid saves the password first and reads it back to join, which was the cause:
wifid logs "No password for ...".

IOAESAccelerator from user space: the kernel refuses 0x3e8, 0x7d0 and 0x835. 0x3e9 works, 0x7d1 is
unsupported. **Never try 0x7d2: it hung the iPod and forced a restart.** Our 32-bit test did not get
its data back when decrypting, even with a plain custom key, so the request layout still needs checking.

**Chosen fix (user decision): a random key per iPod.** `tools/n0ir_keywrap.c` is inserted into securityd and
answers selectors 10/11 with AES-256 key wrap (RFC 3394) under `/var/Keychains/n0ir_keywrap.key`, made at first
use. Logic tested on the Mac (round trip, tampering, restart, damaged key file); **it works on
the iPod**: `SecItemAdd` returns 0 for AfterFirstUnlock, Always and WhenUnlocked, and the items read back
correctly after securityd restarts. **The user joined a
protected network and loaded a web page in Safari.** It rejoins by itself after a reboot.

If a join says "incorrect password" at once, read wifid's log: set `LoggingEnabled` and
`LoggingFileEnabled` in `com.apple.wifi.plist`, restart wifid, see `/Library/Logs/wifi.log`. "No password
for ..." means the app never saved it. Apps opened before securityd was replaced keep failing that way
until they are closed, so reboot after installing `--keychain`.

## Dec 24 (night) — Bluetooth

`BTServer` died about every 12 s (SpringBoard: `BT_SESSION_TERMINATED`) because the chip never got its
firmware: iOS 6's BlueTool runs `/etc/bluetool/<product-id>.{boot,init,deepsleep}.script` and there were none for
the iPod. As in Skeuse, the firmware is cut out of iOS 10.2.1's BlueTool: "BCM4345B0 Bacchus USI" at 0x39af64,
88139 bytes, matching the Wi-Fi module (vendor `u`). An iPod with a Murata or TDK module needs that maker's build
(`BT_MODULE` in `n0ir/ios6.py`).

With the files installed SpringBoard logs "power is now on" and BTServer kept running. AirPods Max pair and connect
(user-confirmed), and iOS 6 now routes music to them, see below. Skeuse also patches BTServer for two AirPods bugs (`skeuse_btfix.c`); not ported.

**Audio only ever went to the speaker (fixed).** AVSystemController listed one output (Speaker) and none for
recording, even with A2DP connected. The cause:
`VirtualAudio.plugin` picks its routing by the start of `hw.model` (`PlatformExpert::GetProductID`), `N102AP` is
not in the table, and it falls back to "UnknownProduct". Fixed: the iPod touch 5G entry
`N78` is now `N10` (file offset 0x20d3e2), so its rules apply. The AirPods Max show up and are picked,
and a muted file plays, pauses and resumes on `BluetoothA2DPOutput`; recording and ringtones now have a route
too. The user heard the
Harp ringtone twice, clean, with a short silence between. The built-in microphone delivers
a live signal (level meter moving between -74 and -38 dB). Voice Memos and the headphone
jack work too (user-confirmed). Here nothing hung, but a similar change made
mediaserverd hang and SpringBoard restart in Skeuse until codec calls were patched as well
(`tools/patch_standalone_r6.py`).

**iPhone features on an iPod.** MobileGestalt already says `iPod7,1`, "iPod touch", and launchd already picks the
modem-less `CommCenterLite`. "Searching...", Settings > Phone and the FaceTime dialer came only from
`N102AP.plist`, which was a plain copy of the iPhone 5's `N41AP.plist` (telephony, sms, ...). `ipod_capabilities()`
now converts it; the result equals the iPod touch 5G's `N78AP.plist` (6.1.3) except for `gas-gauge-battery`, kept
for the battery percentage. SpringBoard shares the capabilities with every app, so it must restart to apply them.
Applied on the iPod: SpringBoard is stable and hands out "iPod" with no telephony or sms. The user confirmed it
looks like an iPod on screen.

**Weather closed at launch.** `Sandbox: hook..execve() killing com.apple.weather ... failure in upcall to
containermanagerd when a container is required`. Two byte edits rename the entitlement and fix its hash in the
signature; the binary then starts (same idea as Skeuse's re-sign). `WebViewService` has the same entitlement and
is left alone on purpose: it shows web pages, so its sandbox matters, and views that need it will not open.
Yahoo's weather service is gone, so do not expect forecasts without a replacement source (Skeuse: `skeuse_weather.c`).

**Reboot check (25 December 2026).** After a DFU boot everything came back without help: Wi-Fi, GPU drawing, the
iPod identity, Bluetooth with the AirPods Max reconnected and picked as the output, and Weather opens and stays open
(user-confirmed). Still open: the camera (iOS 6 has no plug-in for `AppleH6CamIn`; Skeuse's `h6isp_mediacapture.c`
is the starting point) and a replacement for Yahoo's weather data.

## Cameras (Dec 25)

iOS 10's `AppleH6CamIn` runs in the kernel but iOS 6 has no plug-in for it. `tools/n0ir_h6isp.c` is
Skeuse's plug-in changed for this iPod: firmware `adc-athena`, rear IMX229 (0x229, module 0x11), front
IMX190 (0x190, module 0x17), modes and crops from the preset tables in iOS 10.2.1's own plug-in, and the
calibration Apple's `H6ISPSetfileSelector` picks for these modules (8521 and 1421). It still tells iOS 6
that the sensors are the iPhone 5's (0x149, 0x9760), whose tuning iOS 6 has.

Measured with a stand-alone test program (no reboot, old kernel): rear 1024x768, rear 1280x720, rear full
sensor 3264x2448 shown at 640x480, front 640x480 and 1280x720 all deliver clean frames. The front sensor
is mounted 180 degrees from the rear one, so its picture is turned.

Two kernel patches, both from Skeuse, sites word-for-word as on the SE:
- `iosurface_planes`: iOS 10 lists a surface's planes in 0x1c bytes, iOS 6 reads 0x28, so every
  `IOSurfaceGet...OfPlane` returned nonsense. The plug-in can do without (64-byte header, packed planes).
- `iosurface_scaler`: iOS 6's scaling requests (selectors 4 and 0), used to draw the preview.

The cache edits (Celestial looks for `AppleH6CamIn`, software JPEG) were already in the recipe.

The camera kernel boots, and preview and photos work on both cameras (user-confirmed Dec 25).

**Flash.** The plug-in ignored `FlashMode`. It now lights the LED with the ISP commands Apple's plug-in uses
(`0x0603 {channel, level 1..6}` on, `0x0602 {channel}` off), waits 12 frames, takes the photo and turns it off.
On is user-confirmed. Auto always fired: iOS 6 decides that itself, from the `SNR` in each frame's metadata
(smoothed, fires at 15 dB or less; a missing value counts as 0). We now report one derived from picture
brightness, since the ISP's auto-exposure stops at 33 ms and 8x gain and a picture only stays dim when light is short.

**Panic when switching video to photo quickly (fixed).** On stop, the ISP kept the buffers it had not filled
yet, and the next session filled them: an 8 MP picture into a 1080p buffer (`FlowIC00: AXIError` in `dmesg`, frames
arriving for slots with `sid=0`). Apple sends `0x0104 ReturnAllUnusedBuffers` after `StopCamera` and waits for
every buffer; the plug-in now does too, and closes the ISP if any stays out. 48 fast switches in one process pass.
Empty frames (all-zero chroma, solid green) are no longer shown.

The normal boot-args include `debug=0x2014e`, with which a panicked kernel waits for a debugger: black screen,
USB still enumerated, no SSH. Without it the iPod restarts into recovery instead, but no panic text was found afterwards.
`h6isp.log` loses its last seconds in a panic; stream it over SSH to see them.

**Video recording (works, Dec 25).** iOS 6's `H264H2.videoencoder` looks for a kernel driver the A8 does not have
(it has `AppleAVEDriver`), so recordings were 0 bytes. `tools/n0ir_h264enc.c` replaces it with x264 (ultrafast, baseline,
two sliced threads) behind Skeuse's VideoToolbox plug-in interface; `tools/build_ios6_x264.sh` builds it. The first
user recording is a valid 720p H.264 + AAC file, but at 17 fps.
- Speed: x264 alone does 78 fps at 720p and 40 fps at 1080p, so `capture_settings` makes recordings 720p.
- VideoToolbox refuses any property missing from `CopySupportedPropertyDictionary` (-12900), the bitrate included.
- The 17 fps came with a one-pixel-at-a-time NV12 to BGRA conversion in `H6ISP.mediacapture`. With NEON it takes 4 ms a
  frame and the encoder 9 ms with the camera running.

**Video playback.** `VTDecompressionSessionCreate` returned -12906 for H.264: the stock decoder needs `AppleVXD375` and
the A8 has `AppleVXD393`. `tools/n0ir_h264dec.c` is Skeuse's decoder plug-in on FFmpeg's libavcodec, built by
`tools/build_ios6_h264dec.sh`. On the iPod it decodes 160 of 160 test pictures with exact colours, 1.7 ms each at 720p.
In Photos the log shows clips playing, 599 of 600 frames, 13 ms each.

**Slow CPU while the screen moves (fixed, Dec 25).** Recordings ran at 15 fps: 49 ms a frame in x264 against 12 ms with the
camera closed, with nothing else using the CPU. Above 25 fps on screen the kernel's speed controller, `AppleT7000CLPC`,
stops following the CPU load and goes by frame rate and quality-of-service hints, which iOS 6 does not give. Changing its properties during one
recording: stock 49 ms, `UIRunningThresholdFPS` at 1000 fps 16 ms (30 fps in the file), `QoSWeightTier0` raised 49 ms,
stock again 50 ms. The `com.n0ir.clpc` job now sets the first with `n0ir_clpc` at boot, as root (`n0ir_ui` runs as mobile). It lasts until reboot; the effect on battery life is not measured.

Recording, playback, quick mode and camera switches and Auto flash are user-confirmed (Dec 25, before a reboot).

After a DFU reboot with the normal boot images (Dec 25): GPU drawing, the CPU speed setting, Wi-Fi, Bluetooth and the video
plug-ins came back by themselves; the first recording took 16 ms a frame and played back; no new crash logs.

### Motion sensors and boot logo (Dec 25)

- **Motion chip:** the M8 ("Oscar", on uart8) starts empty at every boot. The driver publishes `AppleOscarFirmware` with the
  name of the file it wants (`coremotion-oscar2-iphone7.image`), and iOS 10's `oscard` sends it (user client type 0, method 0,
  the whole file). iOS 6 has no such program; `n0ir_oscar` does the same and stays running for later restarts.
  Seen live: `Oscar2 started`, an MPU6700, accelerometer and gyroscope events in iOS 6's HID system, z = -0.995 g lying flat.
- **CoreMotion** picks its settings by the first letters of the model and knows no `N102`: no gyroscope, no device motion, no
  data. One shared cache edit turns its `N78` entry into `N10`; a test program then got all three, with correct gravity.
  CoreLocation and `locationd` have the same table and are left alone.
- **Boot logo:** a tethered boot skips the step that draws it. `n0ir logo` packs iOS 6's own picture for iBEC and `n0ir boot`
  sends it with `setpicture 0x1`, placed where backboardd draws the same picture (1, -70 from the centre).

The logo and rotation are user-confirmed (Dec 25). On that first boot the loader did not run (launchd: exit 13): the DFU reset
had come before iOS 6 wrote its run permission to storage. `n0ir ios6 apply` now ends with `n0ir_poke -s` (sync and
F_FULLFSYNC), and `check` reports programs without run permission. After the next DFU reboot the
chip started by itself and the screen rotated (user-confirmed).

### Battery log

`tools/n0ir_battery.c` writes charge (mAh), voltage, screen state, CPU use and the busiest programs to
`/var/mobile/Library/Logs/battery.log` every minute; the header explains the columns. It is a measuring tool, not part of
`n0ir ios6 build`: copy it to `/usr/libexec` with a `com.n0ir.battery` job (RunAtLoad, KeepAlive), and delete both afterwards.

## One-command install (Dec 25)

Before this, setting up an iPod took a dozen commands and two overlays. `n0ir install` does all of it; the
iOS 8.4 code and tools are gone. Building everything from the IPSWs and comparing it with the files on the
working iPod turned up what the recipe had been missing:

- `n0ir_ui` was a shell script, but stock iOS 6 has no shell: a fresh install would have stayed black. Now C.
- `DisablePowerForUILock` in `N102.mtprops` had been added by hand.
- the chroot's `dyld` has to be arm64 only; the kernel is patched to prefer 32-bit code.
- five stock files had been moved away by hand (`REMOVED`), and the USB configuration came from an overlay.
- `installd` and `lsd` on that iPod are wrappers left from debugging; a new install keeps Apple's.

The kernel, iBSS, device tree and logo built this way are byte-identical to the ones in use. All 53,579 files and
folders of an install were streamed once and read back in order. 

First run on the iPod (Dec 25): the installer started, read the colour and storage, formatted both volumes, copied
everything, and iOS 6 booted. The iPod already had iOS 6-style partitions, so **converting an iPod that still has
iOS 12's APFS layout, and rescanning the new partitions without a restart, are untested.**

That fresh system drew in software: the GL test got no context and no error. `libGFXShar10` finds the GL engine with
`CFBundleGetBundleWithIdentifier("com.apple.opengles")`, and `build_overlay.py` had left out the `Info.plist` of
`OpenGLE1.framework`; the old iPod had a copy put there by hand. The comparison had listed it as an extra file, and it
was overlooked. The overlay now writes it (and the driver's and `IOAccelerat10`'s), and `GPU_NEEDS` makes the build
stop when a GPU file is missing. With the file in place the test passes on the iPod, shaders included.
After restarting backboardd, `bb.log` says "GPU drawing" and SpringBoard stays up. The fresh install is user-confirmed (Dec 25).

### Passcode (Dec 25)

A passcode could not be set: Settings -> `profiled` (`MKBKeyBagChangeSystemSecret`) -> `keybagd` -> AppleKeyStore, which
`applekeystore_sepless` replaces and which always answers "no passcode". There is no system keybag either. Every program learns the
state from `MKBGetDeviceLockState`, so five functions of MobileKeyBag are enough: get state, lock, unlock, change, and the
note with the keyboard type. `tools/passcode_stub.s` replaces them in the shared cache with a jump into `n0ir_passcode.dylib`,
which asks `n0ir_passcoded` (root). That keeps a salted PBKDF2 hash in `/private/var/db/n0ir_passcode` and
publishes the state under a notify name only root can change (checked on the iPod: setting it as mobile has no effect).

**It is a screen lock. It encrypts nothing**, and short codes can be guessed from a copy of the file. If the library cannot
load, the answer is "no passcode", never a lock nobody can open. `n0ir clear-passcode` empties the file, over SSH or from DFU.
Shared-cache edits need a restart: before one, the running system kept the old code.
**Confirmed by the user on the lock screen** after a DFU boot.

**Erasing is switched off.** "Erase Data" (ten wrong codes) and Reset -> Erase All Content both ask `mobile_obliterator`, which
reformats Data. `n0ir64` (the GPU compiler) is there, so the interface would fall back to software drawing.
Its launchd job is in `REMOVED`. Read from the program, not tried: what the interface shows when the request fails is unknown.
`n0ir install` is the way to erase.

### Battery (Dec 25)

One night unplugged with the screen off, Wi-Fi on: 1073 -> 1041 mAh in 7.5 hours, about 4 mA (3% of the charge). It sleeps properly.
In use, 13 awake minutes at the set brightness took about 60 mAh, so very roughly 4 hours of screen time. That is too
short to trust: the gauge jumps by tens of mAh between minutes.

### Crashes in normal use (Dec 25)

About eight hours after the fresh install, one each, none reproduced or fixed:

- `Preferences`, Settings -> Keyboard: `userWordSortDescriptors` -> `managedObjectModel`, a message to a freed object.
- `mediaserverd`: its system-sound player used a freed sound; the restarted one aborted once within a second, then stayed up.
- `MobileSlideShow` (Photos): a trap in libobjc while a dispatch worker thread emptied its autorelease pool.

Report registers are shifted by two (`r0`/`r1` hold the flavor and count), so `r2` in a report is really `r0`.

### Tweaks: Substrate on this kernel (Dec 25)

Tried by hand, then removed again; nothing of it is in the recipe yet. Packages from `cache.saurik.com` (`apt.saurik.com`
redirects there), md5 as in its `Packages` list: `mobilesubstrate` 0.9.6301, kept in `work/jailbreak/`.

- **Hooks work**, with Saurik's own files: `MSHookMessageEx`, and `MSHookFunction` on a program's own code and on the shared
  cache. A hooked cache function stays private to its process.
- `MSHookFunction` needs `TMPDIR` outside `/private/var`: it writes `cy-XXXXXX.dylib` there and loads it, and iOS 10's platform
  policy denies `file-map-executable` on that partition. **It fails silently** (the hook just does nothing). A sandboxed app's
  `TMPDIR` is on that partition, so function hooks in apps will probably need a kernel patch; not tried.
- **Old tweaks need converting.** With 4 KB segments, `dlopen` dies with SIGBUS; `realign_linkedit_16k` cures it.
- **The loader refuses them anyway** ("recompile with -Wl,-segalign"): it wants each segment's address to be a multiple of
  `getpagesize()`. In 0.9.6301's armv6 `SubstrateLoader.dylib`, 0x2934 `00f06cee` -> `01200003` makes that 4 KB. After this
  edit an unconverted tweak crashes its host. (Replaced by a better edit, see "Converting tweaks" below.)
- Confirmed on the home screen by the user, both the 16 KB build and the converted 4 KB one: a tick after every app name.
- After a SpringBoard crash Substrate starts once without tweaks (safe mode), then loads them again.
- A tweak that uses Foundation without linking it aborts at launch: inserted libraries run before Foundation is set up.

Tested only with our own small tweak: no real third-party one, none of the armv6-only kind, no launchd injection
(`cynject`); SpringBoard was started with `DYLD_INSERT_LIBRARIES` from a temporary copy of its job.

### Converting tweaks (Dec 25)

`n0ir_tweakfix` (C, runs on the iPod) does it after every install. `build_tree(tweaks=True)` adds it with its launchd job;
nothing passes that yet, so an install without the jailbreak is unchanged.

- It moves `__LINKEDIT` in every 32-bit slice of a dylib or bundle and redoes the page hashes in the signature, so nothing
  has to be signed again. Incomplete files are left alone; a file is replaced by rename.
- Substrate's loader is edited to check only `__LINKEDIT` ("L" at the third letter of the segment name) instead of every
  segment. **A tweak that is not converted yet is skipped and cannot crash the home screen.** An unknown Substrate
  version is left as it is, and then refuses old tweaks.
- **launchd's `WatchPaths` never fires on this kernel**, so the tool stays running and waits on the folders with `kqueue`.
- Tried on the iPod: Substrate unpacked -> loader converted by itself; an old tweak loaded at once -> skipped; seconds later ->
  loaded, hooks work.
- **WinterBoard 0.9.3918**, the user's own download (md5 as in Saurik's list; armv6, `__DATA` at 0x13000), converted by itself and
  loaded in SpringBoard with a test theme. The user saw the themed Calculator icon in the folder preview, but not inside the
  opened folder: the icon in `com.apple.IconsCache` was the original. WinterBoard also wants to be in `lsd` and `backboardd`
  (its filter), and here only SpringBoard had Substrate; probably the reason, not checked.

For the Cydia step: WinterBoard needs `/User` -> `/var/mobile`; its settings bundle is in `/System/Library/PreferenceBundles`, which
the tool does not watch (take the file lists from dpkg); `TMPDIR` for `MSHookFunction`, see above.

### Cydia (Dec 25)

`n0ir jailbreak` adds it to a running iOS 6 and `n0ir jailbreak --remove` takes it out (n0ir/jailbreak.py, n0ir/roots.py). Cydia 1.1.30, Substrate 0.9.6301 and 30 packages they need, all from Saurik's repo, SHA-256 in
`n0ir/data/jailbreak.txt`. They are unpacked on the Mac and entered in dpkg's database; no setup program runs on the iPod.

- **Removal is exact.** 53,614 entries compared before and after (names, sizes, owners, modes, dates; not logs, caches and
  `/var/mobile`): only folder dates differ. What gets replaced is kept in `/var/root/n0ir_jailbreak/old.tar`.
- **No stashing.** Cydia moves folders to `/var/stash`; this kernel maps no code from there and mounts it nosuid. `/.cydia_no_stash`
  is Cydia's own switch. Without it Cydia "prepares the filesystem" and resprings at every launch (looked like a SpringBoard
  crash, but left no report). `move.sh`, which packages call too, is replaced through a dpkg diversion.
- **A 32-bit + arm64 program is killed** (the kernel picks arm64). Cydia, `cydo` and `cynject` are such programs. The converter
  relabels the arm64 part. Not covered: a package's own setup program of that kind, run by dpkg before the converter sees it.
- `uname -p` says "unknown" on the A8, and Cydia then registers no `firmware` package. A small script answers "arm".
- **Substrate in every app without touching launchd.** Its own setup injects into launchd (PID 1); not used. SpringBoard gets
  `DYLD_INSERT_LIBRARIES` from its job. Apps: backboardd has a debugging switch, `BKGuardMallocAlways` in
  `com.apple.backboardd`, that inserts `/usr/lib/libgmalloc.dylib` into every app. iOS 6 has no such file, so ours is there.
- That file (`tools/n0ir_tweaks.c`) loads Substrate if present. **Never insert Substrate directly:** if the library is missing,
  dyld kills everything it is inserted into, so removing Substrate in Cydia would have left no app and no home screen.
- `mobilesubstrate` is on hold in dpkg, because its setup program must not run.
- Function hooks work in SpringBoard with `/n0t` as Substrate's folder. In the apps tried (Mail, Safari, Cydia) too.
- **Certificates:** iOS 6's list is from 2013, and cydia.saurik.com needs DigiCert Global Root G2. The Mac's own list (158) goes
  into `/var/Keychains/TrustStore.sqlite3`. Before/after: cydia.saurik.com, github.com and www.apple.com went from "certificate
  invalid" to 200; expired and self-signed test sites are still refused. letsencrypt.org and wikipedia.org still fail with an SSL
  error, not a certificate one; probably ciphers iOS 6 lacks.
- Cydia's other default repos (ModMyi, ZodTTD, ultrasn0w) are gone, so only BigBoss and Saurik are set.

Not tried yet: installing a package in Cydia's own screens, a DFU boot with the jailbreak, WinterBoard's settings.

### Starting without tweaks (Dec 25)

`n0ir boot --no-tweaks` sends a second iBEC, made from the prepared one, with `n0ir_no_tweaks=1` added to its boot-args. Every
program can read `kern.bootargs`, sandboxed apps too, and `n0ir_tweaks.dylib` then does not load Substrate. Nothing on the iPod is
changed, so the next `n0ir boot` has tweaks again. Tested with a test tweak for all of UIKit: after a DFU boot with the option it
loaded nowhere (SpringBoard, Mail, App Store, Safari, Cydia running). Also the first DFU boot with the jailbreak installed. What it
does not switch off: launch daemons a package brings along.

**DFU wait that never ended:** `detect()` made and closed a libusb context every half second, and `libusb_exit` hung for good as the
iPod entered DFU (stack: `darwin_exit` -> `pthread_cond_wait`). Now there is one context per process, never closed.

A USB-C hub is fine for checkm8 and the whole boot (all boots here went through one). The old advice against hubs came from PongoOS.

### Protecting n0ir's files from packages (Dec 25)

- **dpkg diversions** for every file n0ir made or changed in iOS 6 (280): a package's own copy goes to `<name>.cydia`, and
  removing the package deletes only that. dpkg compares paths as written, so `/etc/x` and `/private/etc/x` are both listed.
  Left out: files below `/var/mobile` (the user's settings) and the shell tools of `--ssh`, which are the packages' own files.
- **A guard in front of dpkg** (`n0ir/data/dpkg_guard.sh`, itself diverted; the real one is `dpkg.cydia`). It refuses to install or
  remove `cydia` and `mobilesubstrate`: their setup programs would stash `/Applications` and inject into launchd. It also
  converts between unpacking and configuring, as root, so a 32-bit + arm64 setup program (postinst) runs instead of being killed.
  This replaces the hook in apt's settings. A `preinst` of that kind is still killed; none is known.
- Tested on the iPod with the real `cydia` and `mobilesubstrate` packages (refused) and with one that brings its own sshd, libcrypto,
  sshd_config and libgmalloc and has a mixed postinst: installed, removed and installed again, n0ir's files unchanged. Removing
  the jailbreak with it installed: no system file differs from before. Not tried: the same from inside Cydia.
- With `--ssh`, OpenSSH from Cydia therefore does not replace n0ir's: login stays by key only.

**iOS updates itself:** on Wi-Fi, iOS 6 downloaded iOS 12.5.8 (16H88, 2 GB) and has it "suspended", ready to install
(`/var/MobileSoftwareUpdate`, `Library/Assets/com_apple_MobileAsset_SoftwareUpdate`). Not blocked yet. What installing it would do
to this setup is unknown; do not try. Since the same day blocked: `softwareupdateservicesd` and `mobile.softwareupdated` are in
`ios6.REMOVED`. Settings > Software Update opens without a crash. `mobileassetd` stays, dictionaries and voices need it.

### The jailbreak in the installer (Dec 25)

`n0ir install` asks (default no, remembered); `--jailbreak`/`--no-jailbreak` answer. A fresh install gets it in the same copy as iOS 6
(`jailbreak.offline`), including the record `--remove` needs. Compared with the iPod where it was added over SSH: the same 1,094 new and
27 replaced entries. `n0ir jailbreak` works over SSH, or through the installer from DFU, which can now read a file back (`cat`) so that
settings are added to and not replaced. The fresh install was then done on the iPod, see below; adding it from DFU is tested with a pretend iPod only.

Cydia report with `dead10cc`: iOS closes an app that goes to the background holding a system file. Opening another app by force while
Cydia loads does that; not a fault of the jailbreak.

**Cydia's "Reboot Device"** left the iPod off after installing WinterBoard: it is tethered, so a real reboot ends in recovery mode.
Cydia hashes `/etc/notify.conf` before and after (0x37c98-0x37d38, armv6) and sets its finish action to 4, reboot, when it changed. When
it cannot open the file it goes on, so the build changes that path in Cydia to one that does not exist. The package's own request
(WinterBoard: respring) then counts. A package that itself says `finish:reboot` still gets the reboot button.

### Fresh install with the jailbreak (Dec 25)

`n0ir install --erase` on the iPod: 54,415 + 266 files, both volumes check out, iOS 6 started with Cydia, GPU drawing, no update services,
`dpkg --verify` clean but for a file iOS writes. WinterBoard installed from Cydia afterwards: the interface restarted, no reboot. So
installing inside Cydia works. A normal DFU boot with tweaks works, too (checked before the erase).

Found by it: `n0ir ios6 check` and everything else that flushes failed over SSH with exit 127, because a fresh install has no
`/var/root/n0ir_poke`. `Live` now copies the helpers over when they are missing.

**Laggy after resprings.** `n0ir_ui` fell back to software drawing when backboardd started more than 3 times within a minute of each
other. It counted resprings as crashes, so trying WinterBoard themes switched the GPU off ("started 5 times in a row"). A start now counts
as a crash only when `CrashReporter/LatestCrash-backboardd.plist` is newer than the start before; 3 of those switch to software. ReportCrash
itself can crash (SIGSYS, seen with WinterBoard), so 10 starts within 30 s of each other do, too.

Do not ask launchd for `LastExitStatus` instead. `launch_msg` takes over the job's `LAUNCHD_TRUSTED_FD`, and backboardd then cannot start any
app ("Unable to create job ... Operation not permitted"). From a child process it learns nothing. With a dup of the descriptor the iPod
stopped answering during the test (SSH and lockdownd both dead, no panic log; cause not proven), and `n0ir_ui` came back without its
execute bit. Flush after installing files by hand.

User-confirmed: still smooth after changing WinterBoard themes.

**WinterBoard did not change icons.** iOS 6 draws icons in the service `lsd` and keeps them in `Library/Caches/com.apple.IconsCache`; tweaks
were only loaded into SpringBoard and apps. `/etc/launchd.conf` (`setenv DYLD_INSERT_LIBRARIES`, read by launchctl at start) now gives
`n0ir_tweaks` to every service. It loads Substrate only where a tweak's filter names the program (or Foundation, CoreFoundation, CFNetwork,
security), and otherwise removes the variable, so that nothing started from there inherits it: the 64-bit shader compiler could not start with
a 32-bit library. securityd keeps its own variable (n0ir_keywrap) and gets no tweaks. Checked by comparing cached icons with the theme's.
`n0ir jailbreak --remove` takes the variable back before it deletes the library, or no service could start any more.

Theme "Flat For iOS": its lock screen looks wrong because of its own images (screenshot matches them; keypad 639x536 for 640x432, knob
142x94 for 120x94). "Black and White" has its icons in `IconBundles`, which WinterBoard 0.9.3919 does not read; the package
com.codethemed.iconbundles does, but the theme does not depend on it.

## Ten tweaks at once, and two gaps they showed (Dec 25)

RocketBootstrap, AppList, libhide, SBUtils, WeeLoader, IconSupport, libstatusbar, Flipswitch, Activator and Action Menu install,
convert and load. `activator listeners` answers 182 actions and `switch list` 13 switches.

- **`twitterd` crashed once a second.** Its Core Data store asks for a file protection class; HFS's `cp_vnode_setclass` answers
  ENOTSUP (45) on our unencrypted volume, so SQLite returns CANTOPEN and `twitterd` aborts. Any app with a protected database
  would fail alike. New kernel patch `file_protection_accept`: one word, ENOTSUP -> 0.
- **Activator's flashlight said "on" and stayed dark.** `setTorchMode:` without a session makes Celestial set TorchLevel on a
  stream that never starts. It first caps the level by `OSThermalNotificationCurrentLevel()`, which is -1 until the thermal table
  is marked ready (state 11), so the level became 0 without an error. `n0ir_thermal` publishes the battery's temperature, and
  `H6ISP.mediacapture` now powers the ISP for the LED alone.
- **Mistake on the way:** the states 1 to 9 are thresholds, not levels. Published as 0, they made SpringBoard show the
  temperature warning (level 0 >= limit 0), and could have made it close busy apps. They are 100 now, 10 for "no light".

**Black screen after a boot (2026-12-25).** The first DFU boot with the ten tweaks left the backlight on and the screen black.
Stack samples showed a circle: SpringBoard's main thread asks `com.apple.MobileInternetSharing` (misd) for its state; misd
enables `com.apple.ftp-proxy-embedded` at its start, and ServiceManagement resolves that job's `localhost` through
mDNSResponder; mDNSResponder waits for wifid; wifid asks misd. Restarting wifid released it on the spot. It is a matter of
timing: four forced restarts of the three did not reproduce it, so it could have hit any boot. With mDNSResponder stopped, `getaddrinfo("localhost")`
hangs and `getaddrinfo("127.0.0.1")` answers, so n0ir now writes the address into that job.

**The light again.** After the same boot every thermal state but the first read 16, the "ready" one too (it must be 11), so the
torch level was 0 again. What wrote 16 is not known. `n0ir_thermal` now reads its states back and starts afresh if they are
wrong; breaking the marker by hand was repaired within seconds. Turned on through Flipswitch, the camera chip accepts LEDOn at 100 %. It
stayed dark all the same (user), while the light in a video worked: iOS 10's plug-in calls `ISP_EnableSensorPower(ch, 1, 1)` before
`EnableTorch` when no stream runs, and `(ch, 0, 0)` after `DisableTorch`. Ours does now.

User-confirmed: the light works in video and from Activator.

DFU boot with all of it (13:29): home screen up and idle, GPU drawing, no new crash, tweaks loaded. The thermal job had
restarted itself once (pid 194, its neighbours are 16 to 21) and the table was valid, so the bad values are probably there at every boot.

**Location and MapsX (2026-12-25).** Two gaps:
- `n0ir_tweaks` gave a service tweaks only if a filter named the program or one of four frameworks. MapsX filters on GeoServices, so `geod`,
  which fetches the tiles, ran without it. It now compares the filters with every framework that the program has loaded.
- `locationd` logs "unknown hardware N102AP" and "unknown hardware type 0" and starts no provider: a request got neither a position nor an
  error. `CLPlatformInfo::getSystemHardware()` compares `hw.model` with prefixes, in locationd and again in CoreLocation; N78 is now
  N10 in both. With only locationd edited a request failed with kCLErrorDomain 0; with both, a position accurate to 65 m came at once.
  gs-loc.apple.com is alive and wants TLS 1.2 with ECDHE, so TLS Fix (installed by the user) has to be loaded in locationd, too.
WeeLoader itself works: `/Library/WeeLoader/Plugins` is empty, so only the stock widgets show. User-confirmed: Action Menu, Activator, AppStoreFix.
User-confirmed: Maps (MapsX) and Weather, with the position, work.

DFU boot with the wider tweak loading (13:46): home screen up, GPU drawing, position found, light table valid, tweaks in locationd, wifid, timed
and apsd without a crash. Open:
- SpringBoard was already running when backboardd came up, so backboardd stopped it and started it again: about 6 s of the boot. Not seen in the
  boot before; what asks for SpringBoard so early is not known.
- `kbd` crashed once at 13:45:51, before the reboot, in libobjc on its main thread (Substrate, Activator and WinterBoard loaded). Not repeated.
- `ReportCrash.SimulateCrash` still dies with SIGSYS in `syscall()`, twice in this boot.

### Mac connections, crash reports, disk name (Dec 25)

- **lockbot** starts the services a computer asks for. It switches to `mobile` with `setreuid(501, 501)` and back to root; the
  iOS 10 kernel does not give root back after that, so only the first few connections worked and `installation_proxy` never
  answered. It now uses `setreuid(501, 0)`, which keeps the way back. `ideviceinstaller list --system` answers.
- **ReportCrash** died with SIGSYS: `stack_snapshot` (system call 365) is gone from the iOS 10 kernel. Its two calls now report
  failure, which it handles. A simulated report is saved and the service ends with status 0.
- **Disk name:** the system volume is called `n0ir_Root` (new installs: `newfs_hfs -v`; the live one: `setattrlist`).

### Slow start: tweak hooks stood in line for the disk (Dec 25)

A start with the jailbreak took 25 to 37 s until the home screen's program ran, with a black screen after the logo. Measured with a
recorder that logged CPU load, CPU speed and the time to create and delete one file, four times a second:

- For about 17 s the CPU was idle (7 %) at full speed while every program crawled. One small file took 5 ms on `/var` and
  300 to 640 ms on `/`.
- **Cause:** a recorder that lists who waits for the disk showed nearly every service writing 100 to 250 KB each 0.4 s, in pieces of
  about 10 KB at 5 to 7 ms. That is `CydiaSubstrate`: it puts each changed page of code in place by writing a library, loading it and
  deleting it. TLS Fix hooks in almost every service, so dozens of them did that at once in `/n0t`.
- First try, half right: Substrate has a version check (`kern.osrelease` below 15) that avoids the file for the jump-back code.
  The hooked function itself always goes through a file (0x12d88 -> 0x12760). The next start was no faster.
- **Fix:** `n0ir_tweakfix` replaces the start of the file routine (armv7 part, 0x12760, 114 bytes) by one that uses `vm_remap`, which
  Substrate already imports. It swaps the page in one step, as the file did. 30 hooks: 105 ms before, 2.5 ms after.
- **Measured in a start:** a file on `/` takes 2 to 40 ms throughout, instead of 100 to 900 ms; SpringBoard is up for good 17 s after the
  kernel instead of about 30 s.
- **The rest of the black screen:** a service asks for SpringBoard while `n0ir_ui` still tests the GPU, so launchd starts it too early.
  `backboardd` stops it ("Found running system app") and may start it only 5.5 s later: `ThrottleInterval` 5 in its job. Now 1.
  Measured: the gap is 1 s, and SpringBoard is up for good 11 s after the kernel (17 s before this, about 30 s before both).
  User-confirmed: the start looks good.
- Not the cause: HFS also trims all free space at every mount while it holds the bitmap lock. A kernel patch that skips that
  changed nothing and was taken out again.
- `n0ir_tweaks` also remembers which bundles are loaded. Substrate asks for every one a filter names, and CoreFoundation looks
  at all images on disk again for each that is missing.

### Themed icons stayed with `n0ir boot --no-tweaks` (Dec 25)

`--no-tweaks` works on the iPod (user-confirmed), but the icons kept WinterBoard's theme: `lsd` draws them once and iOS keeps them in
`Library/Caches/com.apple.IconsCache`. `n0ir_tweaks` now notes in `Caches/com.n0ir.tweaks` whether the last start had tweaks. The first of
`lsd` and SpringBoard to start with another setting throws the drawn icons away. Removing the jailbreak does the same.
Checked with tweaks off: 23 of 26 cached files were drawn anew. The next normal start drew the same 23 anew, with the theme on.

### The first start opens Setup (Dec 25)

`n0ir` used to install `com.apple.purplebuddy.plist` with everything marked as done, so a new iOS 6 went straight to the home screen.
Without that file SpringBoard opens Setup.app by itself. Tried on the iPod by moving the file away: language, country, location services,
Wi-Fi and the rest, then the home screen, and Setup wrote the file itself. User-confirmed; signing in with an Apple ID was skipped. Activation does not come up,
because `lockdownd` already reports "Activated". Setup can also go on without Wi-Fi, according to its texts; not tried.
The iPod had a Wi-Fi network and an account from before; for a start right after an install see the next section.

### Second full install (Dec 25)

Erased and installed with the current `n0ir`, jailbreak and keychain included. The first start draws with the GPU, reports "Activated"
and opens Setup by itself, about 10 s after SpringBoard. No crash reports. User-confirmed: Setup to the end, and Cydia.
- The installer still showed `SkeuSE_Root`. That is the name in the partition table, not the volume's (`n0ir_Root`), and the table is kept when
  the layout already fits. Now it is also written when only a name differs, without letting a failure there stop the install.
  Not tried on the iPod: it shows at the next install. This iPod's table has never been written by `n0ir`.
