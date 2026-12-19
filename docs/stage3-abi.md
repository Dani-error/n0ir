# Stage 3 — host 32-bit iOS 6 (armv7) userland on the iOS 8.4 arm64 kernel

Goal: make the iOS 8.4 `T7000` arm64 kernel (from stages 1–2) run a **genuine
iOS 6 armv7 userland** — the real iOS 6 `dyld`, `libSystem`, `launchd` and
`SpringBoard`, not a reskin. This is the heart of the project and the hardest
part: the kernel already executes 32-bit code at EL0, so stage 3 is about
closing the *behavioural* ABI gaps between what iOS 6 userland expects and what
the iOS 8.4 kernel provides to a 32-bit process.

Status: **investigation started.** The gaps below are identified against the
real kernel; none of the stage-3 edits are implemented yet, because each one can
only be designed and proven by watching a 32-bit iOS 6 process fault on hardware
(see AI_POLICY.md). The stage-2 patcher (`n0ir/kernel/`) is the vehicle they
will land in.

## What the iOS 8.4 kernel already provides (measured)

All addresses are in the decrypted `kernelcache.release.n102` (xnu-2784.30.7,
`RELEASE_ARM64`, T7000, 4K-paged).

- **32-bit EL0 execution.** The exception path handles traps taken from AArch32
  state — anchor string `"MSR/MRS trap (EC 0x%x) from 32-bit state"`
  @ `0xffffff8002475796`, referenced from the handler at `0xffffff80020d8e38`.
  So an armv7 process *runs*; iOS 8.4 shipped 32-bit apps on this device. There
  is no "32-bit deprecated" exec gate to remove (that arrived with iOS 11).
- **A managed commpage.** Shared-page-slot mapping is asserted
  (`"commpage cpus==0"` @ `0xffffff8002476086`, from the commpage init at
  `0xffffff800203ae54`). The kernel maintains separate 32- and 64-bit commpages.
- **pthread as a kernel extension.** `"pthread kernel extension not loaded
  (function table is NULL)."` @ `0xffffff8002464fa5` (checked at
  `0xffffff80022e47e8`), plus `_pthread_kext_register` @ `0xffffff80025c5e5c`.

## The ABI gaps (iOS 6 armv7 ⇄ iOS 8.4 arm64 32-bit)

### 1. pthread / TSD — the primary surface
iOS 7 moved pthread out of the kernel into the `com.apple.kec.pthread` kext and
reworked thread-local-storage setup. iOS 6's `libSystem`/`libpthread` expect the
**in-kernel** iOS 6 ABI: `bsdthread_register`, `__pthread_set_self`, and the
`thread_set_cthread_self` mach trap set the TSD base (`TPIDRURW` on armv7)
directly. On iOS 8.4 those paths run through the pthread kext, which expects a
different `bsdthread_register` parameter block (pthread-init / thread-start
function pointers, dispatch-queue offsets, TSD offset). This is the most likely
first fault when iOS 6 `dyld`/`libSystem` initialise.

> Note: the iOS 6 side is asserted from the documented iOS 7 pthread-kext split,
> not re-measured here — the iPod5,1 6.1.3 kernelcache in scratch is still
> Img3-wrapped/encrypted (magic `3gmI`), so a plaintext comparison needs its
> kernel key first.

### 2. commpage layout / version
iOS 6 `dyld`/`libSystem` read fixed `_COMM_PAGE_*` offsets (timebase, cache-line
size, the `pfz`/preemption-free zone, and pthread-related fields the kext now
writes). Confirm the 8.4 32-bit commpage layout and version match what iOS 6
reads; a shifted field or a version byte iOS 6 rejects would break early.

### 3. Mach / BSD syscall ABI
Mostly stable from 6 → 8.4, but audit the traps iOS 6 uses that changed or were
added: the pthread traps above, `kdebug`, `__mac_syscall`, and any
`bsdthread_*` variant. A removed/renumbered trap iOS 6 calls would fault.

### 4. code signing / AMFI
Already relaxed by the stage-2 patches (`amfi_get_out_of_my_way`,
`cs_enforcement_disable`) so unsigned iOS 6 binaries load.

## How stage 3 gets built (next, on hardware)

1. Boot the stage-2 SSH ramdisk, stage the iOS 6 rootfs (stage 2.2/2.3).
2. `chroot`/exec a **static** armv7 iOS 6 test binary first (no dyld), then the
   real iOS 6 `dyld` + `libSystem`, under the patched kernel with
   `debug=0x2014e`.
3. Watch for the first fault (exec loader → dyld → libSystem pthread init) over
   the serial/panic log, bisect to the responsible path, and design the minimal
   patch — each located by string/pattern xref and byte-asserted, like the
   stage-2 patches.
4. Land each as a `stage=3` entry in `n0ir/kernel/patches.py`.

The anchors above (pthread-kext check, commpage init, 32-bit trap handler) are
the starting map for that bisection.
