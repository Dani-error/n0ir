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

> **Status (honest).** Proven off screen, after a normal boot: `n0ir_gltest 6` draws
> with shaders, and `n0ir_catest` runs iOS 6's own QuartzCore renderer on the GPU into
> an IOSurface with exact pixels, at about 3 ms per full-screen frame. The compiler
> starts at boot. `gpu_ui.sh on` then switched the live UI: backboardd stayed up, 359 swaps went
> through without an error, and the captured lock screen is clean. The user confirmed the
> physical screen: smooth, no glitches. GPU drawing is now the default (`n0ir_ui`); that
> default is installed but its first boot is still to be checked.

## Why A8 differs from A9 (the useful part)

The A8 GL path is **Metal-free**: `OpenGLES → GLEngine → AGXGLDriver →
(AGXCompilerConnection + IOAccelerator) → GPU`. `AGXGLDriver` links
CoreFoundation / IOAccelerator / AGXCompilerConnection, **not** Metal — unlike the
A9, which went GL-on-Metal via `AppleMetalGLRenderer` + a precompiled
`default.metallib`. So `AGXMetalA8` / `Metal` are **not** needed for compositing
and are excluded from the pushed tree.

### The shader compiler ("M2": yes, it is required)

`AGXCompilerConnection` (armv7s) sends `{architecture, state, bitcode}` over XPC to
`AGXCompilerService.xpc`, which only exists as **arm64**. Even
`glCheckFramebufferStatus` needs it: without it the answer is always `0x8cdd`.
iOS 6 cannot start that service, so:

- `n0ir_gpucompat.c` replaces the one XPC send call with a Unix socket request;
- `agx_compilerd.c` (arm64) answers it with Apple's own `AGXCompilerCore`;
- the daemon runs under `tools/n0ir_chroot.c` in `/private/var/n0ir64`, which holds
  iOS 10.2.1's arm64 `dyld`, `dyld_shared_cache_arm64` (811 MB) and
  `AGXCompilerCore.framework`. arm64 code runs fine next to iOS 6 on this kernel,
  but the kernel refuses to map a shared cache for a chrooted process (checked twice:
  at the entry of the call and again per file) or from another volume. The
  `chroot_shared_region` patch lifts all three; two edits alone still give errno 22. Of Skeuse's
  four `arm64ul` sites, the commpage and dylinker ones are not needed here; the AMFI
  one looks covered by `amfi_get_out_of_my_way`.
- `com.n0ir.agxcompilerd.plist` starts it at boot (`/System/Library/LaunchDaemons`,
  owned by root; `n0ir_chroot` goes in `/usr/libexec`). Log: `/var/log/agx_compilerd.log`.
- The reply's XPC key `error` is really a success flag: 1 means it compiled.

### Texture uploads (`n0ir_gl_rowbytes.c`)

iOS 6 QuartzCore gives bitmap strides through `GL_APPLE_row_bytes`, which iOS 10's
GLEngine rejects, so images with padded rows come out sheared (400 of 472 test pixels
wrong before, 0 after). The shim wraps the upload calls, and also converts xRGB1555.

### Switching the UI (`gpu_ui.sh on|off|status`, runs on the iPod)

launchd starts `/usr/libexec/n0ir_ui` (`n0ir/data/n0ir_ui.sh`) as the backboardd job. It runs
`n0ir_gltest 6` first and becomes backboardd with GPU drawing only if that passes; otherwise,
or after more than 3 quick restarts, it uses software. `gpu_ui.sh off` forces software.
`DYLD_FRAMEWORK_PATH=/usr/lib/n0irgl`, a folder that holds only our OpenGLES redirector,
gives one process the new GL, so the shared cache does not need the `OpenGLES` → `OpenGL6S`
edit described under "Device wiring".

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
python3 tools/a8gpu/build_stack.py <dyld_shared_cache_armv7s> <new out dir>  # extract, bind, rebuild, pack, sign
tools/a8gpu/build_shim.sh <out dir>      # libn0irGPUCompat.dylib + agx_compilerd
bash tools/a8gpu/build_redirector.sh     # OpenGLES redirector (re-exports OpenGLE1)
```

Test without touching the UI: `n0ir_gltest 6` (add `t` to log every IOKit call).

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

- **Address space.** Straight from the cache each library reserves up to 425 MB, so
  `dlopen` fails with "out of address space" and no context is created.
  `compact_gpu_dylib.py` packs them (about 2 GB down to 4.4 MB).
- **Use iOS 10's GPUSupport.** With iOS 6's own `libGPUSupportMercury` the driver
  passes the wrong struct sizes (`AGXDevice outputCount mismatch 0x160 0x258`). Ours
  is renamed `libGPUSupportMercur1`.
- **Commpage.** iOS 10 code reads it at `0xffff4000`; our kernel maps `0xffff1000`.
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
| `compact_gpu_dylib.py`  | Skeuse, A8-adapted | pack segments to save address space |
| `build_stack.py`        | n0ir | runs the whole library build |
| `build_shim.sh`         | n0ir | builds the shim and the compiler daemon |
| `agx_compilerd.c`       | n0ir | arm64 shader compiler daemon |
| `n0ir_gpucompat.c`      | Skeuse (GPL-2.0), A8-adapted | `libn0irGPUCompat.dylib` shim source |
| `n0ir_gl_rowbytes.c`   | Skeuse (GPL-2.0), adapted | texture upload fix, part of the shim |
| `build_overlay.py`      | n0ir | everything above as one tree for `n0ir ios6 build --gpu` |
| `gpu_ui.sh`             | n0ir | force software drawing, or go back to the GPU |
| `build_redirector.sh`   | n0ir | OpenGLES→OpenGLE1 redirector (compat 1.0.0) |
| `find_opengles_lcid.py` | n0ir | compute the cache LC_ID flip offsets |
| `ios6_gpu_push.sh`      | n0ir | device push: tree + cache flip + env, revertible |
