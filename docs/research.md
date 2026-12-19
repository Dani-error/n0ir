# Research: running iOS 6 on the iPod touch 6G

This is the evidence behind n0ir's direction. Every claim here is checked
against primary sources (Apple's firmware, decrypted boot images, the bootrom
exploit tooling), not forum lore.

## The device

| Fact | Value | Source |
|---|---|---|
| Model | iPod touch 6G, `iPod7,1` | Apple |
| Board | `N102AP` | BuildManifest, firmware keys |
| SoC | Apple A8, `T7000`, CPID `0x7000` | gaster / PongoOS A8 driver |
| Kernel arch | arm64 (ARMv8.0-A) | decrypted kernelcache banner |
| Last OS | iOS 12.5.8 | Apple |
| checkm8 | **applies** | `PongoOS/src/drivers/plat/t7000.c` ("Apple A8 (T7000)"), gaster CPID `0x7000` |

The A8 is a bootrom-exploitable device, so the DFU → pwned DFU → PongoOS path is
reliable and fully reversible (checkm8 is RAM-only; a DFU restore recovers any
mistake).

## Firmware facts (verified by decryption)

Fetched from Apple's own CDN via ipsw.me; decrypted with the public firmware
keys (theapplewiki / Legacy iOS Kit). All verified locally:

| Firmware | Build | Kernel banner | iBoot |
|---|---|---|---|
| iOS 8.4 | `12H143` | `xnu-2784.30.7 RELEASE_ARM64_T7000` | `iBoot-2261.30.37` |
| iOS 8.4.1 | `12H321` | (same family) | `iBoot-2261.30.37` |

**iOS 8.4 is the lowest version that was ever built for `iPod7,1`.** There is no
iOS 6 or 7 for this device — it launched on 8.4. That single fact shapes the
whole project (see below).

## Why "real iOS 6" is hard here (and what the route is)

iOS 6's userland is **32-bit (armv7/armv7s)**. To run it you need a kernel that
can host 32-bit processes. On the iPod 6:

- The A8 CPU **can** execute AArch32 at EL0 (like every A7–A10), so iOS 6's
  armv7 binaries can run natively on the silicon.
- But the iPod 6 never shipped a 32-bit-userland OS, and its lowest signable
  kernel (iOS 8.4, arm64) expects iOS-8-era userland, 4K pages, and the iOS 8
  commpage/syscall/dyld layout.

So genuine iOS 6 on this device is the **Skeuse route**: take a signable arm64
kernel for the A8 and patch it to host a real iOS 6.1.x armv7 root filesystem —
commpage, syscall ABI, code-signing, HID, display, sandbox, and dyld
shared-cache compatibility, one patch at a time. This is exactly how
[Skeuse](https://github.com/KiwiOnGit/Skeuse) runs iOS 6.1.4 on the A9 iPhone SE
and 6s, except:

- Skeuse's host kernel is **iOS 10.2.1**, which Apple built for A9 but **not for
  A8**. The iPod 6 has no 10.2.1; its lowest arm64 kernel is **iOS 8.4**.
- Therefore the A8 bring-up is a *new* kernel-patch set against the iOS 8.4
  `T7000` kernel, not a port of Skeuse's iOS 10 patches.

This is real iOS 6 — Apple's own armv7 userland binaries, booting on the A8 —
not a theme or a compatibility skin over a newer iOS. See
[ios6-bringup.md](ios6-bringup.md) for the staged plan.

### The iOS 8.4 kernel is 4K-paged (measured)

The decrypted iOS 8.4 `RELEASE_ARM64_T7000` kernelcache has all segments aligned
to 0x1000 — `__TEXT 0x…02002000`, `__DATA 0x…02496000` (not 16K-aligned). So the
host kernel uses **4K pages**, the same as iOS 6 armv7. This is a major
advantage over the A9/iOS-10.2.1 route (16K pages), which must carry a large set
of 16K-on-4K dyld/mmap/alignment patches that this route does not need. See
[stage2-plan.md](stage2-plan.md) for the table of what that eliminates.

## What n0ir reuses

| Piece | From | Why |
|---|---|---|
| checkm8 exploit | gaster (0x7ff) | reference A8 implementation; reversible |
| PongoOS | checkra1n/PongoOS | has the `T7000` platform driver; scriptable pre-boot kernel |
| Tethered boot shape | Legacy iOS Kit / SSHRD_Script | the irecovery `bootx` chain for A8 |
| Host-kernel method | Skeuse (A9) | the patch categories an arm64 kernel needs to host iOS 6 |
| USB/pongo client design | iphone5s-original | clean libusb-based PongoOS driving |

## Sources

- iPod7,1 firmware list and signing status — [ipsw.me / Apple TSS](https://ipsw.me/device/iPod7,1)
- A8 / checkm8 applicability — PongoOS `t7000.c`, gaster CPID handling
- iOS 6 on A9 (method reference) — [Skeuse](https://github.com/KiwiOnGit/Skeuse), [Skeuse Manager](https://github.com/KiwiOnGit/SkeuseManager)
- Tethered boot tooling — [Legacy iOS Kit](https://github.com/LukeZGD/Legacy-iOS-Kit), [SSHRD_Script](https://github.com/verygenericname/SSHRD_Script)
