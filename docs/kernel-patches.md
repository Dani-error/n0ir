# Kernel patches

How the Skeuse and retrora1n patches were carried over to the iPod touch 6G's 14D27 kernel. `n0ir kernel <file>`
lists what applies to a decompressed kernel. All of it is in use; the sections are in the order it was done.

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
| `commpage_mirror` | 32-bit commpage mirror at 0xFFFF1000 (map1/map2/hook + cave) | **done** |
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

### Feature patches — portability triage (A8 vs Skeuse's A9)

Skeuse's feature patches target the iPhone SE (A9). We diffed every site against
the real SE n69u 14D27 kernelcache to see which code even exists on the iPod6
(A8) kernel. Two classes:

**Portable** (same code present in our kernel at a constant kext delta; ported as
opt-in stage-3, signature-anchored + original-word-asserted):

| patch | what | status |
|---|---|---|
| `hid_user_access` | p28 #3: skip the HID user-access entitlement (iOS 6 backboardd opens buttons) + always allocate the 16 KB event queue (sensors). IOHIDFamily byte-identical at Δ0x8c000 | **done** |
| `amfi_inherit_ipc_ports` | p30 #1: don't strip a cross-exec'd process's Mach ports — Cydia apps run under `/bin/bash` etc. | **done** |

**Portable, not yet ported** (code present; mostly multi-word / caves — worth
doing, best validated once iOS 6 userland boots and each is testable; the HID event
serializer, p28 #4, is now `hid_event_format`): `memstat` (XNU memorystatus
jetsam compat, Δ0xd180), `sysent[365]` enosys, Sandbox `platform_sandbox`
op-table allow bytes (p30 #2 — but the blob differs n69↔n69u, so re-derive on
*our* kernel), IOSurfaceClient `get_info`.

**A8-specific / not mechanically portable** (different silicon than A9 — require
RE against the iPod6's own kexts, and some simply don't exist on A8): display
(`AppleH7DisplayPipe`/IOMFB gamma — A8 uses a different display controller),
camera (`AppleM2ScalerCSCDriver`/IOSurfaceAccelerator — A9 scaler), multitouch
`DisablePowerForUILock` (`AppleMultitouchN1SPI` is the SE's touch controller),
Wi-Fi multi-SSID, `IOAESAccelerator`, `AppleHDQGasGauge`, `AppleSPU`/`RTBuddy`
firmware, `hw_jpeg`. These are the true long tail and belong *after* staging the
iOS 6 userland, so each feature can be tested on the device (which is how Skeuse
developed them). `arm64ul` is replaced by our smaller `chroot_shared_region` (see
tools/a8gpu/README.md). `fence`, `halt`, `vsync`, `absinthed_bb8`, `p34` are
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

## Core se.py #9–#12, #14, #15 — done (Dec 23, found missing on hardware)

The first port's "boot-critical set" left out six entries of
`patch_kernelcache_se.py`. On the iPod that left a dark, live userland: every
daemon ran, SpringBoard and backboardd were up, nothing drew, and USB never
configured. Now ported:

| patch | Skeuse # | anchor |
|---|---|---|
| `iokit_mig_props_xml` | 10 | iokit MIG subsystem table (ids 2800..): entry 2811 → B entry 2878; XML site by its unique `orr/strb/strb/ldr` run |
| `apple0_exec_path` | 14 | the single `"executable_path="` C string |
| `iosurface_smethods` | 9 | IOSurfaceRootUserClient sMethods, found by its 16-row argument-check signature |
| `iomfb_compat` | 11, 12, 15 | IOMobileFramebuffer sMethods (12-row signature); hooks at sel 5 fn+4 and sel 3 fn+0x10 (opening words asserted); vsync target at sel 5 fn+0x1010 (6 words asserted); 3 caves in new `_CAVE_SLOTS` 0x460/0x520/0x550 |

Validated by running the finders on the SE n69u 14D27 kernel and comparing
with Skeuse's own output. All 74 edits match: data and code words byte for
byte, and the relocated cave branches land on the same targets. All 72 words
Skeuse changes in those areas are covered. On the iPod the IOMFB kext delta is
+0x424000 and IOSurface's is +0x1f9000.

The sandbox "seatbelt" edit (`0xfffffff006bbb6c0`, `bl` -> `mov x0,#0`), once made by
hand, now has a finder (`sandbox_seatbelt`). A kernel built from stock by
`n0ir prepare` is byte-identical to the one that boots to the home screen.

## p27 SEP-less AppleKeyStore stand-in — ported & built (Dec 23)

> **Correction (Dec 24): the hook described below was in the wrong driver.**
> `0xfffffff006a7cbfc` belongs to **AppleOscar**, not AppleSEPKeyStore, so the
> keystore was never stubbed. The real `AppleKeyStoreUserClient::externalMethod`
> is `0xfffffff006a69b00` (vtable `0xfffffff006f89210`, slot `0x538`). The patch
> now hooks that and refuses a match outside the kext that owns the class string.
> The cave itself is unchanged.

`applekeystore_sepless` (patches.py, stage 3). Pinned our
`AppleKeyStoreUserClient::externalMethod` at `0xfffffff006a7cbfc` by its unique
10-word prologue signature (`0xa9ba6ffc, 0xa90167fa, 0xa9025ff8, ...` + the
`mov x24,x4 / x20,x3 / x22,x2` arg saves — the first three words match Skeuse's
r21c STOCK for the same method on the SE). Found it offline:
- class string `"AppleKeyStoreUserClient"` @ 0x630dfb4; its object vtable holds
  this fn at vt+0x5b8 (vtable base 0x6f8b468).
- it reads all four `IOExternalMethodArguments` fields (0x48/0x50/0x58/0x60) and
  saves x0..x4 — the externalMethod(this,sel,args,dispatch,target) shape.

Our A8 externalMethod tail-calls the base `IOUserClient::externalMethod` (no
inline `kIOReturnBadArgument` epilogue like the SE's `0x6b03fac`), so the hook is
at the function **entry** (where w1=selector, x2=args are live), not at a return
site. The cave is Skeuse's 35-word P27 verbatim (Round 9, sel-22 included):
fully self-contained, 0 external branches, position-independent, so the words are
identical on n69 and n102. Default path returns BadArgument, so the real dispatch
(every SEP round-trip) is never reached — the SEP-less behaviour.

Cave slot `aks_sepless` @ `_CAVE_SLOTS` 0x570 (35 words -> 0x5fc, within the
0x600 __TEXT_EXEC-tail reserve; B from 0x6a7cbfc reaches it, ~15 MB).

Built into `work/boot_ios6_hfs/kernelcache.img4` on top of the live kernel
(prev saved `kernelcache.{im4p,img4}.pre_aks`): verified = live kernel + exactly
36 words (35 cave + 1 hook), nothing else. **UNBOOTED** — awaiting a device DFU
to test whether lockdownd answers and SpringBoard comes up.
