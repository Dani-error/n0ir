# Staging the iOS 6 userland (stage 4)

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
| dyld_shared_cache: 16 K mapping alignment | `patch_dyld_cache_16k.py` | **algorithm** portable; the 3 mapping addrs/sizes + codeSignatureOffset are computed per-cache, so re-derive from *our* armv7 cache header (Skeuse hardcodes 6.1.4 armv7s values) |
| dyld_shared_cache: pthread QoS→priority, dispatch drain, IOKit OOL-MIG compat caves | `patch_dyld_cache_16k.py` / `patch_dyld_cache7.py` | **no** — hand-built Thumb-2 caves at fixed armv7s offsets inside libsystem/libdispatch/IOKit; must be located + re-assembled against our armv7 dylibs (REA) |
| `/usr/lib/dyld`: keep PROT_WRITE on 4 K segments sharing a 16 K page | `patch_dyld7_4k.py` | mostly — same idea as the kernel `mmap_fourk`, but patches the dyld binary; re-derive offsets |
| per-binary fixups (locationd hardware model, cc_fips_test removal, …) | inline in `prepare_se_rootfs*.sh` | **no** — each is an offset in a specific 6.1.4 binary; re-find in ours |

The 16 K wall is why all this exists: the armv7 cache + dylibs are built for 4 K
pages, and the A8 kernel is 16 K. The kernel patches (`mmap_fourk`,
`commpage_mirror`, `shared_region_map_bypass`, `ustk_align`) handle the *runtime*
side; the cache alignment + the dyld 4 K patch handle the *mapping* side.

**C. On-device layout** — surrealra1n-style non-destructive dual-boot: carve a
second system volume out of the APFS container that holds iOS 12.4.8 and copy the
adapted tree in, rather than reformatting (the current `RootfsStager.stage()`
does a destructive `newfs_hfs` on a chosen partition — to be replaced). Done over
the SSH ramdisk. Needs surrealra1n's exact volume/boot mechanism (its source is
not yet pulled into scratch).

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
