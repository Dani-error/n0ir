# Porting the Skeuse / retrora1n patch set to n0ir (iPod7,1, 14D27)

Goal: genuine iOS 6 armv7 userland on an iOS 10.2.1 (14D27) host kernel, A8 /
T7000, matching what Skeuse does on the A9 (iPhone SE, same 14D27 /
`xnu-3789.42.2` / 16 KB pages). Because the SE and iPod7,1 ship the **same xnu
build**, the XNU-core functions are byte-identical except for their base; the
relevant XNU-core delta measured so far is a constant **+0xd180**. We still
anchor every patch by a unique instruction signature in *our* kernel and assert
each original word — never by a hardcoded VA or by the delta — so a wrong build
fails loudly (see `AI_POLICY.md`).

Status legend: **done** (finder in `n0ir/kernel/patches.py`, applies + tested),
**todo** (not yet ported), **cave** (needs the code-cave allocator, not built
yet), **n/a** (not needed for our target).

## Code-cave infrastructure — done

Skeuse's hook-and-cave patches branch to a free region of the kernelcache and
run a few hand-assembled instructions. n0ir now carves caves from the **zero
padding at the tail of `__TEXT_EXEC`** (~0x3a00 bytes on 14D27, RX-mapped),
via `patches.py`: `_cave_region(kc)` locates the padding, `_CAVE_SLOTS` gives
each cave patch a fixed non-colliding offset, `_cave_fill(base, words, note)`
emits edits that assert each slot is zero before writing, and `_b`/`_bl`/
`_bl_target` encode and decode the hook/return branches. Proven end-to-end by
`commpage_mirror`, `mprotect_compat`, `ustk_align` and the two-cave `mmap_fourk`.

For `mmap_fourk` (the largest), the two SE caves are copied **verbatim** and
relocated with the SE's relative layout preserved (fourk at +0x000, misphase at
+0x300), so every internal branch — including cross-cave ones and the two p28
"ext" sub-patches — stays correct untouched. Only the 7 branches that leave the
caves are rewritten against our kernel. This was validated by downloading the
iPhone8,4 (SE, n69u) 14D27 kernelcache, replaying Skeuse's exact patch on it, and
proving our relocated caves are **control-flow equivalent** (128 non-branch words
identical, all 37 branches mapped to the correct our-equivalent target, 0
mismatches). The two kernel-helper call targets were resolved without guessing:
one is exactly the function our own `mmap_fourk_hook` already `bl`s, the other by
a unique signature + masked instruction-compare against the SE binary.

## Core iOS-6 ABI (`patch_kernelcache_se.py`) — the boot-critical set

| patch | what | status |
|---|---|---|
| `shared_region_base_arm` | SHARED_REGION_BASE/SIZE_ARM → 0x30000000/0x10000000 | **done** |
| `posix_spawn_compat` | accept iOS 6's 32-bit posix_spawn descriptor (10 edits) | **done** |
| `csops_bypass` | csops() MAC + CS_VALID bypass for unsigned binaries | **done** |
| `bsdthread_register_legacy` | legacy 6-arg bsdthread_register, tsd_offset=0 | **done** (earlier) |
| `shared_region_map_bypass` (`sr_uid`+`sr_cs`) | shared_region_map_and_slide_np uid + CS-blob bypass | **done** |
| `cs_kill_bypass` (`cs_kill_sig`+`cs_kill_allow`) | vm_fault_enter CS_KILLED/SIGKILL bypass | **done** |
| `load_machfile_resid` | <16 KB Mach-O header resid bypass | **done** |
| `machfile_cs_hdr` (`hdr_cs_valid`+`hdr_cs_tainted`) | NOP the CS_VALID/CS_TAINTED header gates | **done** |
| `pthread_t_offset` | bsdthread_create PTHREAD_T_OFFSET 0x3000→0 (pthread kext; located device-agnostically by the alloc/place pair 0x164 apart) | **done** |
| `commpage_mirror` | 32-bit commpage mirror at 0xFFFF1000 (map1/map2/hook + cave) | **done** (supersedes the 8.4-era `commpage_base_32bit`, which stays `located` on 14D27) |
| `mprotect_compat` | sub-16 KB permission-restricting mprotect no-op | **done** |
| `ustk_align` | 16 KB user_stack alignment in exec_mach_imgact | **done** |
| `mmap_fourk` | 4 KB mmap on a 16 KB kernel (2 caves, ~167 words) | **done** |

## Device / feature patches (`p28`/`p29`/`p30`/`p31_touch`) — selectable

Boot-critical-ish: `exec_fat_imgact` (**done** — force CPU_TYPE_ARM affinity +
exact subtype mask so fat Mach-Os run their armv7 slice; unique 2-word sequence,
Skeuse p28 / also retrora1n). `gettimeofday_compat` (**done** — null the iOS-10
3rd-arg mach_absolute_time out-ptr at both use sites so iOS 6's 2-arg form is
safe; two `ldr [x19,#0x10]` -> `mov #0`, located device-agnostically as the
early-out/copyout pair 0x218 apart, Skeuse p28 #1 / also retrora1n). This clears
the entire no-cave remainder; the only unported boot-critical patch left is the
cave `mmap_fourk`.

Feature (enable-gated in Skeuse, we port as opt-in stage-3): HID / multitouch,
AES, GasGauge, memstat, IOSurface get_info, Wi-Fi multi-SSID scan, AppleSPU /
RTBuddy firmware, `hw_jpeg`, `iosurf_accel` (p28); camera IOSurfaceAccelerator
(p29); Cydia AMFI/sandbox exec (p30); multitouch DisablePowerForUILock (p31).
Most use caves. `arm64ul`, `fence`, `halt`, `vsync`, `absinthed_bb8`, `p34` are
later stability/boot-quieting passes.

## ipodtouch6-ios13 driver hax — n/a

`mthax` / `pmuhax` / `wifihax` / `bluetoothdhax` / `kextport` / `rtbridge` /
`restoredpatcher` graft N102 (A8) drivers into an iOS **13** kernelcache, which
never shipped for iPod6 and so lacks them. Our host is iOS **10.2.1** — the
iPod6's *native* OS — whose kernelcache already contains every N102 driver
(multitouch, Wi-Fi, BT, PMU, camera, display). So the grafting hax do not apply.
The driver work we *do* need is the opposite direction: Skeuse's userland↔driver
ABI shims (IOSurface/IOMobileFramebuffer/HID) so iOS 6 userland can drive the
iOS 10 kexts — tracked in the feature rows above.
