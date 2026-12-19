# iOS 6 bring-up on the A8 (the hard target)

The goal is **genuine iOS 6.1.x**: Apple's own armv7 userland binaries, booting
on the iPod touch 6G. Not a theme, not a skin over a newer iOS, not an emulator
— the real root filesystem, running on the A8.

This document is the staged plan and a living record. The boot framework
(checkm8 → PongoOS → tethered `bootx`) is done; this is what rides on top.

## The core problem

iOS 6 userland is 32-bit (armv7/armv7s) and expects a 32-bit XNU: its own
commpage address, syscall ABI, 4K pages, dyld shared cache layout, and
code-signing rules. The iPod 6's lowest signable kernel is **iOS 8.4**
(`xnu-2784.30.7 RELEASE_ARM64_T7000`), a 64-bit kernel built for iOS 8 userland.

The A8 CPU runs AArch32 at EL0, so the armv7 binaries *can* execute. The work is
making a signable arm64 kernel **host** them — the method
[Skeuse](https://github.com/KiwiOnGit/Skeuse) proved on the A9 with iOS 10.2.1,
redone here against the iOS 8.4 A8 kernel (Skeuse's iOS 10 patches do not apply:
the A8 has no iOS 10, and the 8.4 kernel differs throughout).

## Why iOS 8.4, not iOS 10

Skeuse hosts iOS 6 on iOS 10.2.1 because that is the lowest arm64 kernel Apple
shipped **for the A9**. Apple never shipped iOS 10 — or any arm64 kernel below
iOS 8.4 — for the A8 iPod. So the host kernel here is iOS 8.4. That is an
advantage in one way (closer in time to iOS 6, simpler userland expectations)
and a cost in another (every patch is new; no existing A8 patch set exists).

## Stages

Each stage is independently testable on real hardware and leaves the previous
one intact. "Done" means verified on the device, not just built.

### 0. Framework — **done**
checkm8, PongoOS, tethered boot, device detection, the CLI. A signed image
boots through `n0ir boot`; PongoOS is scriptable through the client.

### 1. Boot a stock image, tethered — **in progress**
Prepare and `bootx` the stock iOS 8.4 kernelcache/DeviceTree for `iPod7,1` via
checkm8, to prove the full chain end-to-end on the device. Output: `BootImages`
the framework already knows how to send.

Built (`n0ir prepare` / `n0ir/images.py`): BuildManifest parsing, component
extraction, and the four-image pipeline (decrypt → iBoot64Patcher → img4
stitch). Decryption runs **offline** from the published iPod7,1 keys
(`n0ir/keys.py`) — verified byte-for-byte against the stock iOS 8.4 iBSS, iBEC,
DeviceTree and kernelcache. The patch and stitch steps are driven through
`iBoot64Patcher` and `img4`; `--dry-run` prints the exact plan without them.

Remaining to close stage 1: an APTicket (SHSH) for the iPod, the patch/stitch
tools installed, and a real `n0ir prepare --boot` run **on the device** — the
honest proof the chain boots.

### 2. Mount an iOS 6 root filesystem — **planned**
Lay down a real iOS 6.1.x armv7 root filesystem on a dedicated partition
(leaving the stock OS untouched, as Skeuse does), and get the iOS 8.4 kernel to
mount it. First patches: root device / `rd=`, filesystem mount, boot-args.

Full plan: [stage2-plan.md](stage2-plan.md). Key finding: the iOS 8.4 T7000
kernel is **4K-paged** (segments 4K-aligned), matching iOS 6 armv7 — so the
entire 16K-page-on-4K patch family that dominates Skeuse's A9 work is **not
needed** here. New n0ir pieces: SSH-ramdisk boot, rootfs staging (VFDecrypt),
and the arm64 kernel patcher.

### 3. Make the arm64 kernel host armv7 userland
The heart of the project — investigation started; see **docs/stage3-abi.md**.
Patch the iOS 8.4 `T7000` kernel for the iOS 6 ABI, one category at a time (the
Skeuse patch families, re-derived for this kernel):

- pthread / TSD: iOS 6 expects in-kernel pthread; iOS 8.4 routes through the
  `com.apple.kec.pthread` kext — the primary gap (measured, see stage3-abi.md);
- commpage layout / version (32-bit `_COMM_PAGE_*` fields iOS 6 reads);
- syscall argument shims where iOS 8 and iOS 6 differ;
- code-signing / AMFI relaxation — **done** in stage 2 (`amfi_get_out_of_my_way`,
  `cs_enforcement_disable`);
- sandbox profile compatibility;
- HID / multitouch, display (IOMobileFramebuffer), and power.

32-bit EL0 execution and a managed commpage already exist in the 8.4 kernel
(measured), so there is no exec gate to remove. Each ABI patch is designed and
proven by watching an iOS 6 process fault on hardware, then landed as a
`stage=3` entry in `n0ir/kernel/patches.py`.

Target milestone: `launchd` (PID 1) and then SpringBoard.

### 4. Hardware
Touch, display scaling, backlight, buttons, sensors, battery, audio — the A8's
real drivers answered for iOS 6, in the Skeuse manner.

### 5. Services and polish
Only once the above boots: activation, networking, and the modern-service
shims. Out of scope until SpringBoard is up.

## What the framework hands this work

`n0ir.boot.BootImages` is the seam. Stages 1–3 produce patched, stitched IMG4
files; the framework sends them and runs `bootx`. PongoOS (`n0ir.pongo.Pongo`)
is where a kernel-patch module is installed before boot, exactly as the A9 tools
do it. Nothing in the framework needs to change as the bring-up advances — it
only gains better images to boot.

## Honest status

Stage 0 is real and testable today. Stages 1–5 are a research project of the
same order as Skeuse's A9 work, and no part of iOS 6 boots on the A8 yet. This
file will track each stage as it is verified on hardware, with evidence.
