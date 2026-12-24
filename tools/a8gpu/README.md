# A8 GPU bridge — hardware GL compositing for iOS 6 on iPod7,1

iOS 6's QuartzCore needs a working OpenGL ES / GPU path to composite SpringBoard;
there is no true CPU-only composite path on this kernel. The OpenGL ES driver
that ships in the iOS 6 (iPhone5,1) userland is the A6 `IMGSGX543` PowerVR
driver, which cannot drive the iPod touch 6G's A8 (`T7000`, PowerVR GX6450) GPU —
so stock iOS 6 renders garbage, then black.

This bridge ports the **iOS 10.2.1 (14D27) armv7s GPU userland** (the same OS the
host kernel is based on, and which natively drives this A8) back under iOS 6, the
same approach Skeuse uses for the A9 iPhone SE. These tools are adapted from
Skeuse (GPL-2.0; `KiwiOnGit`), retargeted from A9 to A8.

> **Status (honest).** The full rebound GL stack **loads** into iOS 6's render
> server: after flipping the cache + fixing the redirector version, `backboardd`
> and `SpringBoard` are stable with no missing symbols and no load crash. GPU
> **compositing is not yet confirmed** — the screen is still black and no AGX
> activity is visible in `dmesg`, so the GL render path may not be engaging, or
> the composited surface still is not scanned out. Verified on an iPod7,1 over
> SSH; "boots to SpringBoard" is from `launchctl` PIDs + logs, not a lit UI.

## Why A8 differs from A9 (the useful part)

The A8 GL path is **Metal-free**: `OpenGLES → GLEngine → AGXGLDriver →
(AGXCompilerConnection + IOAccelerator) → GPU`. `AGXGLDriver` links
CoreFoundation / IOAccelerator / AGXCompilerConnection, **not** Metal — unlike the
A9, which went GL-on-Metal via `AppleMetalGLRenderer` + a precompiled
`default.metallib`. So `AGXMetalA8` / `Metal` are **not** needed for compositing
and are excluded from the pushed tree.

One hard dependency remains (the "M2" question): runtime GL-shader compilation
goes `AGXCompilerConnection` (armv7s) → XPC → `AGXCompilerService.xpc` (**arm64**)
→ `AGXCompilerCore` (arm64). If iOS 6's CoreAnimation compiles shaders at
runtime, the arm64 compiler bridge is required; if its shader set is fixed /
cacheable, it may not be. Unresolved until the GL path is confirmed engaging.

## Coexistence renaming

Only the sub-libraries that also exist in iOS 6's cache are renamed (same length,
to keep Mach-O load commands valid): `GLEngine→GLEngin1`,
`libGFXShared→libGFXShar10`, `libGLProgrammability→libGLProgrammabilit1`,
`IOAccelerator→IOAccelerat10`. `OpenGLES` itself is **not** renamed in the final
tree — instead the cache's OpenGLES `LC_ID` is flipped so dyld loads our on-disk
OpenGLES redirector (below). `AGXGLDriver` / `AGXCompilerConnection` keep their
names (no iOS 6 collision).

## Pipeline

Inputs (never committed — Apple binaries; see repo `.gitignore` / `AI_POLICY.md`):
- `N0IR_DSC10` — `dyld_shared_cache_armv7s` from the iOS 10.2.1 (14D27) iPod7,1 IPSW
- `N0IR_GPU_OUT` — staging rootfs the rebuilt dylibs land in (`…/se_hardware`)

```sh
export N0IR_DSC10=work/dsc10/dyld_shared_cache_armv7s
export N0IR_GPU_OUT=work/a8gpu/se_hardware

# 1. extract raw armv7s GL-stack Mach-Os from the iOS 10 cache
python3 -I tools/a8gpu/extract_a8gpu.py

# 2. reconstruct LC_DYLD_INFO (rebase/bind/export), 4KB-align, rename-to-coexist,
#    and rebind iOS 10 symbols onto the compat shim. Emits UNSIGNED dylibs.
python3 -I tools/a8gpu/rebuild_a8.py            # the GL sub-dylibs + AGX/IOAccel
python3 -I tools/a8gpu/rebuild_a8.py --gles10   # (target subset switch; see file)

# 3. add the compat LC_LOAD_DYLIB + rebind the named symbols (run LAST — it is what
#    inserts the compat ordinal the rebuild's rebind refers to), then codesign ONCE.
#    (link_se_gpu_compat.patch_binary is invoked from the rebuild driver.)

# 4. build the compat shim libn0irGPUCompat.dylib (22 iOS-10 symbols + 4 A8 extras
#    + an aligned _CFRuntimeCreateInstance override IOAccelerator needs):
xcrun clang -arch armv7s -dynamiclib -mios-version-min=6.0 \
    -install_name /usr/lib/libn0irGPUCompat.dylib \
    -o "$N0IR_GPU_OUT/usr/lib/libn0irGPUCompat.dylib" tools/a8gpu/n0ir_gpucompat.c
codesign -f -s - "$N0IR_GPU_OUT/usr/lib/libn0irGPUCompat.dylib"

# 5. build the OpenGLES redirector (re-exports OpenGLE1; compat_version 1.0.0)
bash tools/a8gpu/build_redirector.sh

# 6. pack an UNCOMPRESSED tar (device /bin/tar has no gzip) and push:
( cd "$N0IR_GPU_OUT" && tar cf work/a8gpu/a8gpu_tree.tar . )
N0IR_GPU_TAR=work/a8gpu/a8gpu_tree.tar bash tools/a8gpu/ios6_gpu_push.sh
# then set backboardd env + tethered-reboot (see below).
```

## Device wiring (`ios6_gpu_push.sh`)

1. Untar the GL tree to `/` on disk0s2 (persists to next boot), fix exec perms.
2. **Flip the cache OpenGLES `LC_ID` → `OpenGL6S`** so dyld loads our on-disk
   OpenGLES redirector instead of the cached OpenGLES. The redirector
   (`build_redirector.sh`) re-exports `OpenGLE1`, forwarding QuartzCore's
   "from OpenGLES" imports into the renamed stack. Offsets are cache-specific;
   for this project's iPod7,1 6.1.4 adapted cache they are `0x25d8719` /
   `0x25d872c` (both `0x45 'E'` → `0x36 '6'`, 19 bytes apart). Recompute for any
   other cache with `find_opengles_lcid.py`.
3. Set `com.apple.backboardd.plist` `EnvironmentVariables`:
   `CA_NO_ACCEL=0 CA_ENABLE_OGL=1 CA_ENABLE_TILING=0 CA_DISABLE_DETACHED=1`
   (`CA_DISABLE_DETACHED` stops striped garbage from detached CAEAGLLayer
   surfaces under the p26 `iomfb_pa` scanout patch). Device has no `plutil`, so
   pull the plist, edit host-side, push it back.

Everything is backed up to `.pre_gpu` (cache + backboardd plist) and is
revertible (flip `6→E`, restore the plists).

## Gotchas already paid for

- **Redirector version.** QuartzCore requires OpenGLES compat ≥ 1.0.0; an `ld`
  redirector defaults to 0.0.0 and makes backboardd crash-loop in dyld
  (`Incompatible library version … OpenGLES provides 0.0.0`). Stamp
  `-compatibility_version 1.0.0 -current_version 1.0.0`.
- **No gzip on device.** `/bin/tar` cannot exec `gzip`; push an uncompressed tar.
- **Rebind order.** `patch_binary` (adds the compat `LC_LOAD_DYLIB`) must run
  *after* `rebuild_a8.py`, and codesigning must happen exactly once at the very
  end (patch_binary appends past any existing signature superblob).
- **DYLD_PRINT_\* is useless here** — iOS dyld ignores it for platform binaries
  like `backboardd.real`. Instrument the compat shim to observe load/GL activity.

## Files

| file | origin | role |
|------|--------|------|
| `extract_a8gpu.py`      | Skeuse (GPL-2.0), A8-adapted | raw armv7s Mach-O extraction from the iOS 10 cache |
| `rebuild_a8.py`         | Skeuse (GPL-2.0), A8-adapted | rebuild LC_DYLD_INFO, align, rename, rebind |
| `link_se_gpu_compat.py` | Skeuse (GPL-2.0), A8-adapted | bind-stream rewrite + compat LC_LOAD_DYLIB |
| `n0ir_gpucompat.c`      | Skeuse (GPL-2.0), A8-adapted | `libn0irGPUCompat.dylib` shim source |
| `build_redirector.sh`   | n0ir | OpenGLES→OpenGLE1 redirector (compat 1.0.0) |
| `find_opengles_lcid.py` | n0ir | compute the cache LC_ID flip offsets |
| `ios6_gpu_push.sh`      | n0ir | device push: tree + cache flip + env, revertible |
