# Stage 2 plan — mount a real iOS 6 root filesystem

Goal: get the iOS 8.4 arm64 kernel (from stage 1) to **mount a genuine iOS 6.1.x
armv7 root filesystem** and begin executing its binaries. This is the first step
where iOS 6's own code runs on the iPod touch 6G.

**Done** means: the kernel boots with `rd=` pointing at the iOS 6 slice, mounts
it as `/`, runs the iOS 6 `fsck_hfs`/`mount_hfs`, and reaches the attempt to
exec `launchd` (PID 1). Getting launchd and SpringBoard to stay up is stage 3.

This is a plan, not finished work. Nothing below has run on hardware yet.

## The finding that shapes stage 2: 4K pages

The decrypted iOS 8.4 `RELEASE_ARM64_T7000` kernelcache has every segment
aligned to **0x1000 (4K)** — `__TEXT 0x…02002000`, `__DATA 0x…02496000`, which
is not 16K-aligned. So the iOS 8.4 kernel is **4K-paged**.

iOS 6 armv7 userland is also 4K-paged. They match. This removes the single
hardest part of the Skeuse (A9 / iOS 10.2.1) route, whose kernel uses **16K**
pages and therefore needs a large family of 16K-on-4K compatibility patches:

| Skeuse patch (A9, 16K kernel) | Needed on A8 / iOS 8.4 (4K kernel)? |
|---|---|
| dyld_shared_cache 16K re-mapping (`patch_dyld_cache_16k.py`) | **No** — cache is already 4K |
| `/usr/lib/dyld` 4K-on-16K plugin mapping (`patch_dyld_4k.py`) | **No** |
| sub-16KB `mprotect` no-op (patch 5) | **No** |
| 16KB `user_stack` alignment (patch 7) | **No** |
| `<16KB` Mach-O `load_machfile` (patch 8) | **No** |
| mmap "fourk" for sub-16KB segments (patch 17) | **No** |
| `<16KB` Mach-O header code-signing (patch 18) | **No** |
| misphased `MAP_FIXED` file mappings (patch 20) | **No** |

What **does** still apply (ABI, not page size), carried into stage 3:
commpage layout, syscall argument differences, code-signing/AMFI, sandbox
profiles, HID/multitouch, display, pthread/TSD layout.

> Caveat to confirm on device: a 4K kernel strongly implies 4K userland on iOS 8,
> but we verify empirically in stage 3 when the first dylibs map.

## Which iOS 6 userland

Two armv7-family candidates run on the A8 (it executes both armv7 and armv7s at
EL0):

| Source | Arch | Pros | Cons |
|---|---|---|---|
| **iPod touch 5G, iOS 6.1.3 (10B329)** | armv7 | same product family (an iPod); VFDecrypt key in hand; already downloaded | fewer App Store apps are armv7-only; no armv7s tuning |
| iPhone 5, iOS 6.1.4 (10B350) | armv7s | Skeuse's proven base; broadest app compatibility | different device identity; armv7s |

**Recommendation:** bring up on **iPod5,1 6.1.3** first — it is the closest
device class, the rootfs and its VFDecrypt key are already available, and armv7
binaries run on the A8. Once the chain boots, evaluate an armv7s iPhone 5 rootfs
for app breadth. The device identity question (what the OS reports itself as) is
a stage-5 concern, not a boot blocker.

## Work breakdown

### 2.1 SSH ramdisk boot (new n0ir capability) — **built**
To partition the NAND and write files we need a root shell on the device.
Implemented in `n0ir/ramdisk.py` (`n0ir ramdisk` / `n0ir ssh`):

- reuses the stage-1 `Preparer.core_chain` for iBSS/iBEC/DeviceTree/kernel, with
  iBEC booting `rd=md0 -v` and the kernel patched;
- assembles the ramdisk IMG4 (`rdsk`): decrypt the stock Restore ramdisk
  (offline from the published key), `hdiutil` mount, inject a user-supplied SSH
  payload tar, repack, stitch to the APTicket. iOS 8.4 (Darwin 14) needs no
  trustcache;
- `n0ir ssh` tunnels the device's port 22 over usbmux (`iproxy`) and opens a
  root shell.

Verified by dry run end-to-end (18-step plan, offline decryption of the real
iBSS/iBEC/ramdisk). **Not yet booted on hardware.** Two real dependencies
remain: an SSH payload tar (e.g. from Legacy iOS Kit / SSHRD_Script — not
vendored), and the kernel patcher (2.4) to produce the AMFI/signature patch the
modified ramdisk needs. The Linux path (no `hdiutil`) defers ramdisk assembly to
Legacy iOS Kit, then `n0ir boot --from`.

### 2.2 Storage layout — `n0ir rootfs --probe/--stage` **built**
Over SSH on the ramdisk, lay iOS 6 onto a target slice. `n0ir rootfs --probe`
reads the device's partition map (non-destructive) so the operator picks the
exact node; `--stage --system-dev <node>` formats it HFS+ and copies the tree.
Nothing destructive runs without `--write`, and partition nodes are read from
the device, never guessed. Backing up the stock partition map first is on the
operator; a dedicated-slice layout (keep stock `disk0s1`/`disk0s2`, add an
iOS 6 slice) is the intended end state but needs on-device GPT work to verify.

### 2.3 Prepare the iOS 6 root filesystem — VFDecrypt **built**
Offline, before touching the device (`n0ir/rootfs.py`):

- VFDecrypt the iOS 6 rootfs DMG (`048-2630-005.dmg`, encrcdsa v2) with its
  published RootFS key. n0ir does this in-process (pycryptodome), like the IMG4
  components — 512-byte AES-128-CBC chunks, per-chunk IV = HMAC-SHA1(chunk no).
  The iPod5,1 6.1.3 key is user-supplied (`--key`), since n0ir vendors no
  firmware; the key is public (theapplewiki / ipsw.me), kept out of the tree.
- mount it read-only on the Mac (`hdiutil`); stage onto the device over SSH.

**Done (offline, verified).** The real IPSW was downloaded (md5
`837a97b62bfa…`, matches ipsw.me), `048-2630-005.dmg` extracted, and
`n0ir rootfs --dmg … --key …` decrypted the full 907 MB image in ~20 s. It
mounts (`Apple_HFSX`) and is genuine **iPhone OS 6.1.3 / 10B329**. Arch checks:

- `/usr/lib/dyld` → Mach-O dynamic linker **armv7** (`lipo -archs`: armv7)
- `/sbin/launchd`, `/bin/launchctl` → **armv7**
- system dylibs (libSystem, libobjc, libsystem_*) are not standalone files;
  they live in `…/com.apple.dyld/dyld_shared_cache_armv7` (233 MB, "version 1
  armv7") — a single pure-armv7 cache (no armv7s on this A5 device).

Two consequences for stage 3:

- The 16KB-page alignment wall that blocked the arm64 ramdisk SSH payload does
  **not** apply here: iOS 6 armv7 is 4K-paged, and the 8.4 kernel runs 32-bit
  processes 4K-paged too, so the cache and dylibs map without the A8 fixups.
- Hosting iOS 6 userland therefore means getting its 4K armv7 `dyld` +
  `dyld_shared_cache_armv7` to load under the patched 8.4 kernel — the ABI
  gaps in `docs/stage3-abi.md` (pthread/TSD, commpage), not a page-size fight.

The decrypted tree + the key live in scratch (`ios6_ipsw/`), never the repo.
`/etc/fstab` for the new slice layout is a staging detail; the on-device write
path (asr vs newfs_hfs+tar) still needs a live ramdisk boot to settle.

The staged tree is written onto the target slice over SSH by `--stage`.

### 2.4 First kernel patches (mount path) — patcher **built**
A minimal patch set, far smaller than Skeuse's, because the page-size family is
gone. The patcher (`n0ir/kernel/`) is a pure-Python arm64 Mach-O patcher that
finds sites by string cross-reference (ADRP/ADD/LDR/ADR resolution), not fixed
offsets, verifies the original word before writing, and is idempotent. Run
`n0ir kernel <decrypted-kernelcache>` to scan sites.

Validated against the real iOS 8.4 `T7000` kernelcache (4K-paged, xnu-2784):

- **AMFI `amfi_get_out_of_my_way`** — *implemented*. The boot-arg gate at the
  `PE_parse_boot_argn` site is forced so AMFI always takes the relaxed path when
  the arg is present (n0ir passes it in the ramdisk boot-args). The exact edit
  (one `CBNZ`→`B`) is derived from the instructions at the site and asserts the
  original word `0x35000068`.
- **`cs_enforcement_disable`** — *implemented*. The same boot-arg pattern; the
  value-guard `CBZ w8`→`NOP` keeps the flag set whenever the arg is present
  (asserts the original word `0x34000128`). The 'arg present' `CBZ w0` guard is
  left intact, since without the arg the parsed local is uninitialised.
- **root remount read-write** — *implemented* (`root_mount_rw`). iOS 8.4's
  guard lives in `mount_common()` (located via its panic string): an MNT_UPDATE
  mount runs an auth gauntlet (a global check, vnode authorisation, sandbox)
  before the block that applies the new flags and clears MNT_RDONLY. The `CBZ`
  shortcut right after the MNT_UPDATE test is forced unconditional, so
  `mount -u -w /` reaches the apply block directly. The apply block is pinned by
  its MNT_RDONLY-clearing `AND`, so the finder can't latch onto a wrong `CBZ`
  (asserts the original word `0xb40068c8`).
- **first 32-bit `exec`** — not yet located. fsck_hfs/mount_hfs crosses into the
  ABI patches (commpage, pthread/TSD, syscall args) — the **stage 2 → 3
  boundary**.

Locating and asserting a site is verified here; whether a patched kernel *boots*
as intended is proven on hardware (see AI_POLICY.md), not claimed from the scan.

### 2.5 n0ir code for stage 2
- `n0ir/ramdisk.py` — build/boot the SSH ramdisk (extends `images.Preparer`).
- `n0ir/rootfs.py` — VFDecrypt, mount, stage, push over SSH.
- `n0ir/kernel/` — the arm64 kernelcache patcher. **Built**: `macho.py`
  (Mach-O parse, va/off, verified write), `arm64.py` (ADRP/ADD/LDR/ADR string
  xref), `patches.py` (patch registry), `__init__.py` (`KernelPatcher`). It
  patches in-process and writes a full patched kernelcache (no external
  `Kernel64Patcher`); `images._prep_kernel(patch=True)` stitches it with
  `img4 -T rkrn`.
- `n0ir/rootfs.py` — VFDecrypt (offline), mount, probe, stage over SSH. **Built**
  (device staging needs the ramdisk + hardware to verify).
- CLI: `n0ir kernel <kc>` (scan) **built**; `n0ir ramdisk` built;
  `prepare --patch-kernel` wired to the real patcher.

## Risks and unknowns

- **Kernel offsets are per-build.** All patch sites must be found in the iOS 8.4
  `T7000` kernel specifically; Skeuse's offsets are for iOS 10.2.1 and do not
  transfer. The patcher finds sites by instruction pattern, not fixed address.
- **SEP / keybag.** Stage 2 only mounts a plain HFS+ slice; data-protection and
  SEP matching are deferred (stage 5). The stock OS and SEP are untouched.
- **8.4 may lack some structure iOS 6 expects** that iOS 10 happened to have.
  Found empirically as binaries start to run (stage 3).
- **Storage write is the only irreversible step.** Mitigated by: ramdisk-only
  changes, partition-map backup and read-back, leaving stock slices intact. A
  full DFU restore always recovers the device.

## Verification

1. SSH ramdisk: `ssh root@localhost` over `iproxy` returns a shell; `diskutil`/
   `gpt` shows the stock map.
2. New slice created and visible; stock slices unchanged (compare before/after).
3. iOS 6 rootfs written; `ls /mnt/ios6root` over SSH matches the staged tree.
4. Boot with `rd=` at the new slice: serial/`-v` log shows the iOS 6 rootfs
   mounted as `/` and the first `exec`. Capture the log as evidence.

"Mounted and reached exec launchd" closes stage 2. The result is recorded here
with the boot log, per AI_POLICY.md (hardware claims need hardware evidence).
