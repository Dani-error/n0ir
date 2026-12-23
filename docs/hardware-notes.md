# Hardware notes — real-device findings

Observations from bring-up on an actual iPod touch 6G. These are practical
gotchas, not design; they live here so they are not rediscovered the hard way.

## The test device

- iPod touch 6G — `iPod7,1`, board `n102ap`, CPID `0x7000` (Apple A8 / T7000),
  BDID `0x10`.
- Currently installed OS: **iOS 12.5.x** (PongoOS banner reported
  `Booted by: iBoot-4513.270.14`). checkm8 runs regardless of the installed OS;
  the tethered chain supplies its own images, so this does not matter for boot.
- checkm8 works: the device reaches **PongoOS 2.6.2** and n0ir scripts it over
  USB (the `help` command returns the full command list).

## USB: use a direct port for checkm8 / DFU / PongoOS

The single most important practical finding:

- In **normal mode** the iPod enumerates fine through a USB-C hub / multiport
  adapter (it showed up as PID `0x12AA`).
- **After checkm8, PongoOS did _not_ enumerate through the hub at all** — the
  host USB tree showed only the hub chain, no Apple device (VID `0x05AC`), and
  libusb saw nothing. Moving the iPod to a **direct Mac port** fixed it
  immediately (PongoOS then enumerated as `0x05AC:0x4141`).
- Even on a direct connection, the device sometimes needs a **physical
  unplug/replug** to enumerate at a mode transition. On this device it took a
  replug of the USB-A end **twice**: once when the screen went black for DFU,
  and again when it reached PongoOS.

Guidance now in practice:

- Do checkm8 / DFU / PongoOS over a **direct port**, not a hub or 6-in-1 adapter.
- PongoOS lives in RAM and **survives a USB unplug** (the device stays powered),
  so re-seating the cable is safe and does not lose the pwned state.
- If `n0ir pwn` / `n0ir pongo` / `n0ir info` reports no device while the screen
  shows DFU (black) or PongoOS, **replug the cable and retry** before assuming a
  real failure.

## SHSH / APTicket: iOS 8.4 is no longer signed

Apple stopped signing iOS 8.4 years ago (`signed: false` from the ipsw.me API),
so SHSH2 blobs for it **cannot be fetched** and almost certainly were never
saved for this device. A signed APTicket also **cannot be generated locally**
(it needs Apple's private key). For a checkm8 tethered boot neither is required:
the chain is sent through a **pwned iBoot/iBEC** (patched by `iBoot64Patcher` to
skip signature checks) on a **pwned SecureROM**, so the images can be stitched
against a **generic per-chip IM4M** — any A8 (`0x7000`) ticket works, because the
signature and personalisation are not enforced. This is the standard approach of
Legacy iOS Kit / SSHRD_Script / Skeuse.

n0ir reads the IM4M in pure Python (`n0ir.apticket`, no img4tool) from either a
raw IM4M file or an SHSH blob, and checks its CHIP against the target. Pass
`n0ir prepare --im4m <IM4M>` with, e.g., Legacy iOS Kit's `resources/sshrd/IM4M8`
(confirmed CHIP `0x7000`). **Verified offline:** `prepare` against the real
`iPod7,1_8.4_12H143_Restore.ipsw` + IM4M8 produced a valid IMG4 chain
(iBSS/iBEC/DeviceTree/kernelcache), kernel patches applied. See docs/ios6-bringup.md.

## First tethered boot attempt (iOS 8.4 chain)

Sent the `work/boot8` chain to the device (pwned DFU → ...). Results:

- **Works on hardware:** the pwned SecureROM + the iBoot64Patcher-patched iBSS and
  iBEC + the generic A8 IM4M (IM4M8) are accepted — the iPod ran both iBoots and
  re-enumerated into **Recovery** (iBEC, SRTG `iBoot-1992.0.0.1.19`). DeviceTree
  and the 19 MB patched kernelcache were sent and `bootx` was accepted.
- **Did not boot the kernel:** the device stayed in Recovery with a **blank
  screen** (verbose `-v` boot-args would show a kernel log if XNU had started),
  so iBEC did not hand off. No NAND was written; a Top+Home force-restart returns
  the device to its stock OS.
- Two n0ir bugs this exposed were fixed (commit 840e0fb): pwned-DFU detection
  (gaster writes `PWND:[gaster]`, and the serial parser dropped the field) and a
  too-short wait before the DeviceTree (now waits for Recovery).

**Diagnosis of the no-hand-off (resolved in code):**
1. **Kernelcache packaging — this was the cause.** The stock kernelcache ships
   `complzss`-compressed inside its IM4P; n0ir decompressed it to patch and then
   stitched the *raw uncompressed* 19 MB Mach-O (`img4 -A`). iBoot does not load a
   raw kernelcache, so bootx failed silently. Fixed: n0ir now recompresses the
   patched kernel to a `complzss` IM4P (pyimg4) before stitching — the chain's
   `kernelcache.img4` is back to ~8.8 MB with a `complzss` payload, matching stock.
2. **Not a signature problem.** iBoot64Patcher applies `get_sigcheck_patch()` to
   iBEC (verified in its verbose output), so iBEC was not rejecting the kernel.
3. **Not SEP (for the hand-off).** Skeuse's basic tethered boot
   (`boot_skeuse_6s.sh`) runs "no live SEP" and still boots the kernel. Live SEP
   (PongoOS + Blackbird, `deploy/sep/boot_skeuse_se_sep.sh`) is a separate path
   for full functionality, not a precondition for the kernel to start.

**Expectation for the next attempt:** with the compressed kernelcache, iBEC
should hand off and the kernel should start (verbose log on screen). It may then
panic — the NAND holds iOS 12.5.x, not an 8.4 root fs — so a *ramdisk* boot
(`n0ir ramdisk`, stage 2.1) is the real target for a usable stage-1 boot.

## Second boot attempt (complzss kernelcache) — hand-off works

With the recompressed kernelcache and the pwned-DFU / Recovery-wait fixes, the
whole send went cleanly: checkm8 → pwned DFU (detected) → iBSS → iBEC → (waited
for Recovery) → DeviceTree → kernelcache → bootx. This time the device **left
Recovery** (dropped off the USB bus) and the **display backlight came on** —
i.e. iBEC handed off and the kernel started executing (in Recovery the panel
stays dark). No verbose text rendered and nothing re-enumerated (even after a
replug); the kernel hangs/panics early. This is the expected outcome of booting
with no matching root fs on NAND. Recover with a Top+Home force-restart.

**Next: a ramdisk boot (stage 2.1).** Give the kernel a root to mount instead of
NAND: `n0ir ramdisk --ipsw <8.4 ipsw> --im4m IM4M8 --payload ssh.tar.gz`. The
8.4 restore ramdisk is in the IPSW (`058-15167-139.dmg`, ~18 MB) and an SSH
payload ships with Legacy iOS Kit (`resources/sshrd/ssh.tar.gz`). Booting that
(rd=md0) should reach the SSH ramdisk over USB — the first genuinely usable
on-device boot.

## Fourth attempt (Apple-exact compression) — the kernel BOOTS (verbose)

Breakthrough. Booting `work/rd8_origkc` — identical to the failing chain except
the kernelcache keeps Apple's **byte-exact original complzss** (decrypt in place,
no pyimg4 recompression, unpatched) — produced **verbose boot text on screen**
for the first time. Every prior attempt was a blank, pre-console hang.

Conclusion: n0ir's complzss **recompression** (pyimg4 LZSS) was corrupting the
kernelcache so the kernel died before console init. The earlier call that the
12292-byte size difference was "benign" was wrong — iBoot/kernel did not accept
our re-compressed stream. Apple's original stream boots.

What was ruled out first (each on hardware): the three kernel patches (stock
kernel also hung), the ramdisk, the DeviceTree content (now plaintext + correct
n102 identity), the boot sequence (we do send -c devicetree / -c ramdisk /
-c bootx), and the -v boot-args (verified embedded in iBEC).

After the verbose boot the device showed an Apple logo + progress bar and then
re-enumerated as normal mode (0x12aa, 40-char UDID serial) — i.e. the 8.4 kernel
ran but the ramdisk userland did not fully come up, and the device reset and
booted stock iOS 12.5 from NAND. No NAND was written (rd=md0 is RAM-only).

Next:
- Fix the complzss recompression so the PATCHED kernel boots too: use a faithful
  encoder (n61-patcher / refract use `mkcomplzss`) or reproduce Apple's exact
  format incl. the trailer — not pyimg4's LZSS.
- Then characterise why the ramdisk userland didn't fully come up (kernel started
  verbose, then reset): a later panic, SEP, or the SSH payload's auto-start.

## Fix: faithful complzss recompression (the patched kernel now matches Apple)

Root-caused and fixed the recompression. The bug was in how the kernelcache was
decompressed and recompressed, not in the lzss encoder:

- `_decrypt_local` let pyimg4's `decompress()` APPEND Apple's 12292-byte trailer
  to the Mach-O, so we recompressed 19689476 bytes with `decomp_len=19689476`.
- Apple's layout is: 0x180 header, lzss stream (comp_len), then the trailer —
  with `decomp_len` = the Mach-O size alone (19677184). iBoot/the kernel will not
  boot the bloated form; the byte-exact form boots (verbose), which is how we
  found this.

`n0ir/images.py` now owns the kernel path faithfully (`_prep_kernel` +
`_decrypt_kernel_payload`, with `_split_complzss` / `_build_complzss`):
decrypt → split into clean Mach-O + trailer → (patch) → recompress the clean
Mach-O → re-append the trailer → `decomp_len` = Mach-O size. pyimg4's lzss stream
is Apple-decodable (img4 round-trips it), so the encoder is kept.

Verified offline: the rebuilt PATCHED `work/rd8/kernelcache.img4` decompresses
(via img4, iBoot's decompressor) to exactly 19677184 bytes, is a valid arm64
Mach-O, and carries all three patches (a KernelPatcher re-scan finds nothing to
apply). New tests in `tests/test_complzss.py` guard the layout and the no-bloat
invariant. This is the chain to boot next — it should reach verbose like the
stock-compression test, now WITH amfi/cs_enforcement/root_mount_rw active.

## The patched kernel + ramdisk BOOT — sshd blocked by a 32-bit payload

With the faithful complzss fix, the PATCHED chain (work/rd8) boots fully on
hardware: verbose kernel log, then the ramdisk mounts and its userland comes up.
The device sits in RESTORE MODE running `restored` (confirmed over usbmux:
QueryType → Type=com.apple.mobile.restored, HardwareModel=N102AP). So the
Apple-logo + idle progress bar is OUR ramdisk, not iOS 12 (force-reboot is what
returns to iOS 12 from NAND). This is a successful ramdisk boot.

No root shell yet, and the cause is pinned down: port 22 is refused (sshd not
listening) while restored runs. `rc.boot` runs `/sbin/sshd` BEFORE restored, so
sshd was reached but failed. Mounting the built ramdisk shows why:

- ramdisk's own binaries (restored_external, asr, launchd): **arm64**
- injected SSH payload (sshd, sh, bash, sftp-server): **32-bit ARMv7**

Our kernel is 64-bit (A8/T7000); the 32-bit sshd can't load (no 32-bit dyld /
libSystem on the arm64 ramdisk), so it dies instantly and rc.boot falls through
to restored_external. Every SSH payload in scratch (Legacy iOS Kit sshrd
ssh.tar.gz / ssh_old.tar.gz, jailbreak openssh.tar.gz, sshdeb.tar) is
`iphoneos-arm` (32-bit) — none is arm64. n0ir does not vendor payloads
(user-supplied), and we fed it the wrong-arch one.

Fix: supply an **arm64** SSH ramdisk payload (static arm64 dropbear/sshd + arm64
deps, as checkra1n/palera1n ramdisks use). rc.boot/injection are already correct;
only the payload arch is wrong. A payload-arch check at inject time would catch
this up front (possible n0ir hardening).

## Fifth attempt (arm64 payload — SSH AUTHENTICATES, shell missing libiconv)

With the arm64 payload (sshtars from github.com/verygenericname/sshtars):

- ✅ checkm8 → pwned DFU → full boot chain accepted
- ✅ 8.4 patched kernel boots (verbose text)
- ✅ ramdisk mounts; userland comes up; usbmux confirms
      Type=com.apple.mobile.restored, HardwareModel=N102AP
- ✅ **port 22 open; dropbear completes SSH handshake (ECDSA)**
- ✅ **authentication SUCCEEDS with root/alpine**
- ❌ `/bin/sh` fails to load:
      `dyld: Library not loaded: /usr/lib/libiconv.2.dylib`
      `Referenced from: /bin/sh`
      `Reason: image not found`

So login reaches the shell exec — only the shell's dynamic library resolution
fails. Root cause: sshtars ships `/usr/lib/libiconv.dylib` as a symlink to
`libiconv.2.dylib` BUT NO `libiconv.2.dylib` file. On its usual target (iOS
15-16 restore ramdisks) the target resolves via the dyld_shared_cache. The iOS
8.4 restore ramdisk has an empty `/System/Library/Caches/com.apple.dyld/`, so
the symlink dangles and nothing links against libiconv (sshtars' /bin/sh and
/bin/bash both do; the stock 8.4 /bin/sh does too). This is a payload-vs-ramdisk
compatibility gap; n0ir's boot chain is complete.

Next: supply an **arm64 libiconv.2.dylib** compatible with iOS 8.4. The 8.4
IPSW's main OS DMG (which n0ir can VFDecrypt via `n0ir rootfs`) carries the
right one — extract it and ship it in the payload.

## libiconv.2.dylib found, but A8 16KB-page alignment blocks the mmap

With the arm64 libiconv.2.dylib extracted from the 8.4 rootfs (decrypted via
n0ir's VFDecrypt with the public RootFS key) and shipped in the payload, dyld
now finds the file but its loader fails:

  dyld: Library not loaded: /usr/lib/libiconv.2.dylib
    Reason: no suitable image found. Did find:
      /usr/lib/libiconv.2.dylib: mmap() error 22 at address=0x104E02000,
      size=0x00002000 segment=__DATA in Segment::map() mapping /usr/lib/libiconv.2.dylib

Root cause: iOS on A8 uses 16KB pages, so every LC_SEGMENT_64 vmaddr+fileoff must
be 16KB-aligned. Apple's `dsc_extractor.bundle` output lays this dylib with
`__DATA` vmaddr `0x1976ea000` (8KB-aligned, NOT 16KB-aligned); dyld refuses to
mmap. Verified with `otool -l`:

  __TEXT     vmaddr=0x192a10000 fileoff=0x0      16K-aligned=True
  __DATA     vmaddr=0x1976ea000 fileoff=0xf4000  16K-aligned=False (8K only)
  __LINKEDIT vmaddr=0x197978000 fileoff=0xf6000  16K-aligned=False

Simply shifting `__DATA` to a 16K vmaddr breaks every `adrp/add` → `__got`/`__data`
reference in `__TEXT` (PIC dylib; those deltas are hard-coded at link time). A
clean fix is to ship the *whole* arm64 `dyld_shared_cache_arm64` (489 MB,
16K-aligned by construction) so dyld maps libiconv (and everything else) from
the cache. The ramdisk would need to grow (~700 MB) and the device would need
enough free RAM (iPod7,1 has 1 GB), but it's the lowest-risk path.

Alternatives for later:
- A `dyld-shared-cache-extractor` that lays out standalone dylibs on 16K pages
- A statically-linked arm64 shell that only depends on libSystem.B.dylib (ships
  on the stock ramdisk), bypassing libiconv entirely

## Realignment — stages 1 and 2.1 are closed on hardware

Reread the project docs (README, ios6-bringup.md, stage2-plan.md, stage3-abi.md)
and matched the tonight's hardware results against the plan:

- **Stage 1 (boot patched 8.4 kernel):** verified. Verbose kernel log on the
  iPod7,1 with the 3 patches embedded (amfi_get_out_of_my_way,
  cs_enforcement_disable, root_mount_rw). The complzss fix (commit ba5e844)
  closes the last stage-1 item the plan called out.
- **Stage 2.1 (SSH ramdisk boot):** verified. Ramdisk mounts; restored runs
  (confirmed over usbmux: Type=com.apple.mobile.restored, HardwareModel=N102AP);
  dropbear listens on 22, completes an ECDSA SSH handshake, and authenticates
  with root/alpine. The only unfinished piece is remote command exec through
  SSH — dyld rejects /bin/sh on A8 because sshtars' `/bin/sh` (and any dylib
  extracted with Apple's dsc_extractor on 8.4) is 8KB-aligned where A8 needs
  16KB. This is a stage-2.1 refinement, not a stage-2.1 blocker.

Rolled `work/rd8` back to the 58 MB sshtars+libiconv build (the one that boots
and auths). The 489 MB `dyld_shared_cache_arm64` experiment panicked the kernel
(ramdisk over iBoot's A8 size ceiling); abandoned, artifacts cleaned.

**Plan-next (stage 2.2):** `n0ir rootfs --probe` to read the device's partition
map in the running ramdisk. That path currently uses SSH too, so the libiconv
issue blocks it as well — but the fix is bounded (statically-linked tools / a
shell that only depends on libSystem.B.dylib, which does ship on the restore
ramdisk), and `restored` is an alternative channel if SSH isn't practical.

## Stage 2.1 fully closed: root shell on the real device

Wrote a minimal arm64 shell (`tools/n0ir_sh.c`, libSystem-only, 16KB-aligned,
~50KB) and swapped it in as `/bin/sh` on the ramdisk. Over SSH we now get:

```
# /usr/bin/uname -a
Darwin localhost 14.0.0 Darwin Kernel Version 14.0.0: Wed Jun 24 00:50:03 PDT 2015;
root:xnu-2784.30.7~30/RELEASE_ARM64_T7000 iPod7,1
# /usr/bin/id
uid=0(root) gid=0(wheel) groups=0,1,2,3,4,5,8,9,20,29,80
```

That is the patched iOS 8.4 arm64 kernel running on the iPod7,1, as root,
serving a tethered SSH shell over USB — stages 1 and 2.1 of the plan, verified.

Available on-ramdisk tools (relevant to stage 2):
- `/sbin/newfs_hfs`, `/sbin/mount_hfs`, `/sbin/fsck_hfs`, `/sbin/mount`,
  `/sbin/umount`, `/sbin/apfs_deletefs` — HFS+/partition filesystem ops
- `/usr/sbin/asr` — Apple Software Restore (entitled; usage prints)
- `/usr/sbin/ioreg`, `/usr/sbin/nvram`, `/usr/sbin/sysctl` — info / config
- `/bin/launchctl`, `/bin/dd`, `/bin/cp`, `/bin/ls`, `/bin/chmod`, `/bin/chown`

Plan-level findings for stage 2.2:

- Raw `/dev/disk0` access from sshtars tools (fdisk, gptfdisk, hfs_resize) is
  refused: `"Operation not permitted"`. iOS requires an entitlement for direct
  block-device access. ASR has it; sshtars binaries don't. A ramdisk repack
  with entitlements injected into fdisk is feasible but larger-scope.
- Many sshtars utilities (grep, bash, etc.) still hit the libiconv/16KB wall
  even when `/bin/sh` is fixed. They're not needed for stage 2.2/2.3, but the
  payload could be slimmed to just the entitled restore tools + n0ir_sh.
- `mount -u -w /` fails with EBUSY on `/dev/md0` — expected for a RAM-backed
  root; root_mount_rw targets the kernel auth gauntlet, not the md0 busy hold.
  Not a stage-2 blocker since staging writes a different slice via asr.

Next per the plan (stage 2.2/2.3):
- Rework `n0ir rootfs --probe` to use `ioreg -c IOMedia -k Content` instead of
  `diskutil`/`/proc/partitions` (neither exists on an 8.4 restore ramdisk).
- For writes, drive `asr restore --source <decrypted-dmg> --target <node>`
  from the host side, via SSH on this ramdisk.

## Boot #2 attempt (iOS 6 userland) — early kernel panic during root mount

First boot of `work/boot_ios6` (stage-3 kernel, `rd=disk0s1s3`, no ramdisk):
verbose init ran through IOKit and the NAND/storage stack (ASPStorage
GetNANDGeometry: 7012500 LBAs × 4096 B/LBA, preferred buffer 131072) and then
panicked:

    panic(cpu 1 caller 0xfffffff00f596a0c): Kernel data abort.
    pc 0xfffffff00f043c20  far 0x0  esr 0x96000005  (DFSC=0x5, L1 translation fault)
    Darwin 16.3.0 xnu-3789.42.2 RELEASE_ARM64_T7000 iPod7,1

Forensics (slide 0x8400000, validated: the caller's return address lands exactly
after a `bl`):
- fault unslid pc = 0xfffffff006c43c20, in **__PLK_TEXT_EXEC (an unpatched
  kext)** — a two-level jump-table dispatch; the faulting load is
  `ldrsw x8,[x24,w8,sxtw #2]` with **x24 (table base) = NULL** → far=0.
- caller unslid = 0xfffffff007196a0c, in the **main kernel** (__TEXT_EXEC).
- The fault and every backtrace frame are at NONE of the 19 stage-3 patch edit
  sites — the crash is in unpatched kext code, reached from the main kernel.

Key disambiguation: the rd10 staging ramdisk boots fine through this exact NAND
init to a root shell, so the storage driver + our kernel are healthy at stage-2.
The panic is therefore caused by what differs in boot #2 — **either the stage-3
patches or the real-disk root mount of disk0s1s3** (a null struct ptr in the
mount/APFS path is consistent with our newfs_apfs volume lacking the role/setup
the iOS 10 root mount expects). Isolation build: `work/boot_s2root` (stage-2 +
rd=disk0s1s3, no ramdisk). If it panics identically → root-mount is the cause
(fix the APFS volume: System role, etc.); if it gets past → a stage-3 patch is
the cause (bisect / gate on 32-bit).

### Isolation result: stage-2 mounts root + execs launchd (root mount WORKS)

Booted `work/boot_s2root` (stage-2 kernel, rd=disk0s1s3). It went MUCH further:

    apfs_vfsop_mountroot:663: apfs: mountroot called!
    apfs_vfsop_mount:714: vol-uuid: 954AF7DC-077F-4C93-890F-06D0EFFC2E66
        block count 7012409 (unencrypted; flags 0x1)
    panic(cpu 0 caller ...): initproc exited CS_KILLED
        -- exit reason namespace 3 subcode 0x2   (Panicked task pid 1: launchd)

So **the staged disk0s1s3 mounts as root and the kernel execs iOS 6's launchd** --
the whole dual-boot staging pipeline is validated end-to-end. launchd is then
CS_KILLED, which is *expected* on stage-2 (the CS-bypass patches are stage-3).
This proves the earlier stage-3 crash was a **stage-3 patch**, not the root mount.

Bisection: `n0ir prepare --kernel-patches <csv>` restricts the patch set. Built
`work/boot_csonly` = the CS/exec-bypass subset only (amfi_get_out_of_my_way,
cs_enforcement_disable, cs_kill_bypass, machfile_cs_hdr, load_machfile_resid,
csops_bypass, exec_fat_imgact, amfi_inherit_ipc_ports) -- NO broad ABI patches
(commpage/pthread/mmap/mprotect/shared_region/...). If it boots past the early
kext panic and launchd survives CS_KILLED -> the early-panic culprit is in the
ABI group, and the CS patches work. Then re-add ABI patches to bisect.

### Bisection: CS-bypass-only boots past CS_KILLED → launchd SIGSEGVs

Booted `work/boot_csonly` (CS/exec-bypass patches only, no broad ABI patches):
- the early kext data-abort is GONE (so a broad ABI patch caused it), and
- CS_KILLED is GONE (the CS-bypass patches work) -- launchd now passes signing.
New panic: `initproc exited -- exit reason namespace 2 subcode 0xb` =
OS_REASON_SIGNAL / signal 11 = **SIGSEGV**. So launchd runs but segfaults,
because without the ABI patches (commpage, mmap-4K, pthread) the armv7 launchd
hits missing ABI.

Conclusion: the broad ABI patches are BOTH needed by launchd AND harmful to the
arm64 kernel's own early init -> they must be **gated on 32-bit processes** (as
Skeuse/retrora1n do). The userland-triggered ones (bsdthread_register_legacy,
shared_region_*, posix_spawn_compat, ustk_align, gettimeofday_compat) only fire
from userland and should be safe unconditionally; the kernel-global ones
(commpage_mirror, commpage_base_32bit, pthread_t_offset, mmap_fourk,
mprotect_compat) run during the kernel's own init and are the early-panic
suspects. Built `work/boot_safe` = CS + userland-ABI (14 patches), excluding
those 5, to confirm the safe base and the must-gate set.

### commpage_mirror is the early-panic culprit (kernel pointer, not user)

safe-base (CS + userland-ABI, 14 patches) also SIGSEGVs at launchd -- no early
panic -- so the early kext data-abort comes from one of the 5 excluded
kernel-global patches. Of those, only **commpage_mirror** executes before
mountroot: mprotect_compat/mmap_fourk/pthread_t_offset are userland syscall
hooks (user_mprotect / mmap / bsdthread_create) that cannot run until launchd
exists, which is after mountroot. The early panic is pre-mountroot -> it must be
commpage_mirror. (commpage_base_32bit has edits=[] on 14D27, not applied.)

Disassembly of the 14D27 commpage init at the hook confirms why:

    ldr  x8,[x21,#0x80] ; sub x8,x23,x8 ; ldr x9,[x22,#0x88] ; add x8,x8,x9  <-HOOK
    str  x8,[x23,#0xad8] ; str x8,[x28,#0xad0] ; strh w20,[x8,#0x1e]  (kernel WRITES)

x8 is the **kernel-side** address the commpage contents are written through --
independent of the user-base constant (0xFFFF4000) that map1/map2 pass to the
mappers. Relocating the user base to 0xFFFF1000 does NOT move this kernel
pointer, so the cave's `add x8,x8,#0x1000` shifts a live kernel write pointer by
4K and corrupts commpage-adjacent memory, panicking during early init. (The
patch's own comment is self-inconsistent: "re-apply the 0x4000->0x1000 delta" is
-0x3000, not +0x1000.) On Skeuse's A9 the derived pointer must be user-relative;
on A8/n102 it is kernel-relative.

Fix candidate: keep map1/map2 (relocate the *user* commpage to 0xFFFF1000) and
DROP the derived-pointer hook. Gated behind N0IR_COMMPAGE_MAP_ONLY=1 for the
test; built work/boot_maponly = safe-base + map-only commpage_mirror.

### Confirmed: map-only commpage clears the early panic

Booted work/boot_maponly (safe-base + map-only commpage_mirror): the early kext
data-abort is GONE, launchd reaches the same SIGSEGV (namespace 2 subcode 0xb).
So the +0x1000 derived-pointer hook WAS the pre-mountroot panic. Made map-only
the permanent behavior for commpage_mirror (relocate the user base 0xFFFF4000 ->
0xFFFF1000, leave the kernel-side derived pointer untouched; the kernel writes
the same backing page, so iOS 6 reads correct commpage data at 0xFFFF1000).

Built work/boot_ios6_v2 = FULL stage-3 (all 19 patches, commpage fixed) --
mprotect_compat/mmap_fourk/pthread_t_offset are now included and are userland-
triggered, so they cannot re-introduce the early panic. This is the real
integration test of iOS 6 launchd bring-up.

### Full stage-3 boots cleanly to launchd; launchd SIGSEGVs deterministically

Booted work/boot_ios6_v2 (all 19 stage-3 patches, commpage map-only): NO early
panic. Same `initproc exited namespace 2 subcode 0xb` (SIGSEGV, pid 1 launchd) as
the CS-only and safe builds -- adding mmap_fourk/mprotect_compat/pthread_t_offset
did NOT change the outcome. The panic caller's low bits (...9c4dc) are identical
every boot (only the KASLR slide varies), so launchd faults *deterministically*
at a fixed point.

Reading of the state:
* Kernel side is healthy through mountroot + exec of launchd.
* launchd/dyld faults at the same early spot no matter which ABI patches are
  present -> the fault is BEFORE those patches are exercised. The frontier is now
  USERLAND bring-up, not the kernel patch set.

Prime suspects (userland), to isolate next:
1. the 16K-realigned shared cache (n0ir/dsc.py) -- if dyld maps it and the
   internal layout/slide is off, it faults immediately. Test: boot with the cache
   removed/renamed on disk0s1s3 so dyld falls back to individual dylibs; if it
   gets further, the cache adaptation is the problem.
2. our 4K-page-patched dyld overlay -- compare against Skeuse/retrora1n's exact
   dyld handling for the device.
3. the commpage read offset -- confirm iOS 6 libSystem reads the commpage at
   0xFFFF1000 (now relocated there) and not a sub-offset we got wrong.
Note: the userland fault PC is not visible (the panic only reports "initproc
exited SIGSEGV"); getting that address (corpse/boot-arg) would sharpen this.
