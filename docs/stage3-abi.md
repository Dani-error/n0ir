# Stage 3 — host 32-bit iOS 6 (armv7) userland on the iOS 8.4 arm64 kernel

Goal: make the iOS 8.4 `T7000` arm64 kernel (from stages 1–2) run a **genuine
iOS 6 armv7 userland** — the real iOS 6 `dyld`, `libSystem`, `launchd` and
`SpringBoard`, not a reskin. This is the heart of the project and the hardest
part: the kernel already executes 32-bit code at EL0, so stage 3 is about
closing the *behavioural* ABI gaps between what iOS 6 userland expects and what
the iOS 8.4 kernel provides to a 32-bit process.

Status: **investigation started; both sides now measured.** The gaps below are
identified against the real kernel *and* the real iOS 6 `dyld` — the iPod5,1
6.1.3 rootfs is decrypted (stage 2.3), so `/usr/lib/dyld` (armv7, symbol-rich)
is disassembled directly rather than asserted from history. None of the stage-3
edits are implemented yet: each can only be *proven* by watching a 32-bit iOS 6
process fault on hardware (see AI_POLICY.md). The stage-2 patcher
(`n0ir/kernel/`) is the vehicle they will land in.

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
iOS 7 moved pthread out of the kernel into the `com.apple.kec.pthread` kext.
iOS 6 keeps its pthread/workqueue runtime *in dyld itself* (pre-split): the
decrypted `dyld` exports `___bsdthread_register`, `___bsdthread_create`,
`___workq_open`, `___workq_kernreturn`, `___pthread_set_self` as dyld-local
symbols. Measured from `dyld`:

- **`bsdthread_register`** (`___bsdthread_register` @ `0x2fe1be3c`) issues BSD
  syscall **366** (`mov r12,#256; orr r12,#110` → 366; `svc #0x80`) in the
  classic **6-argument form**: `r0`=threadstart, `r1`=wqthread, `r2`=pthsize,
  `r3`=pthread_init_data, then `[sp]`=targetconc and a 64-bit
  dispatchqueue_offset in `r5:r6` (`ldm`'d off the stack). This is the *legacy*
  shape — arg4 is a plain value, not a pointer to a versioned
  `pthread_registration` struct (that's the iOS 7+ kext form).
- **TSD set** (`___pthread_set_self` @ `0x2fe15ee4`) is a single machine trap:
  `mov r3,#2; mov r12,#0x80000000; svc #0x80` — the ARM cthread-self / TSD-base
  path (`TPIDRURW`), not a kext call.

**Measured on the 8.4 side — the gap is real, and fixed.** The 8.4
`bsdthread_register` BSD shim (the function that loads `pthread_functions` at
`[0x2536a08]` and calls its `bsdthread_register` slot, `@ 0xffffff800237681c`)
marshals **seven** uap fields into `x1..w7` before the call:

```
0xffffff8002376848  ldr w5, [x1, #0x20]   ; targetconc / pthread_init_data
0xffffff800237684c  ldr w6, [x1, #0x28]   ; dispatchqueue_offset
0xffffff8002376850  ldr w7, [x1, #0x30]   ; tsd_offset  <-- the 7th arg
...
0xffffff8002376860  blr x10               ; pthread_functions->bsdthread_register
```

iOS 6 issues the **6-arg** form (syscall 366 with no 7th arg; it sets TSD up
itself via the `0x80000000` mach trap above), so `uap->tsd_offset` (uap+0x30) is
never written — stack garbage — and the kernel would place TSD at a bogus
offset. Skeuse hit exactly this on A9/iOS 10.2.1 and fixed it by forcing the
7th arg to zero (`tools/patch_kernelcache_p28.py` #2:
`ldr w7,[x9,#0x30]` → `mov w7,#0`).

**Implemented** as `bsdthread_register_legacy` (`n0ir/kernel/patches.py`):
rewrites `ldr w7,[x1,#0x30]` (`0xB9403027`) → `mov w7,#0` (`0x52800007`) at
`0xffffff8002376850`, `stage=3`. The finder anchors on the unique
`w5/w6/w7`-from-uap marshalling triple (a bare `ldr w7,[x1,#0x30]` occurs
elsewhere in the kernel, so the triple — not that word — is the key) and
byte-asserts the original. This stage-3 kernel hosts only iOS 6, so forcing
`tsd_offset=0` for every caller is correct. Semantic proof (iOS 6 threads up
cleanly) still waits on hardware.

> Related, not yet done: Skeuse also patches `_bsdthread_create`'s
> `PTHREAD_T_OFFSET` (`0x3000 → 0`) so the `pthread_t` sits at the top of a
> kernel-allocated stack, where iOS 6 thread teardown expects it
> (`patch_kernelcache_se.py` #19). That one is in the pthread **kext**, not this
> BSD shim; finding its A8/8.4 site is the next pthread candidate.

> The real startup `bsdthread_register` is issued by libSystem's initializer
> (in `dyld_shared_cache_armv7`), not by dyld's own copy — but both use this
> identical syscall ABI, so dyld is the authoritative on-disk reference.

### 2. commpage layout / base — a strong first-fault candidate
Measured: iOS 6 `dyld` loads the **absolute** commpage address `0xFFFF1020`
from its literal pools — seven copies at `0x16592…0x1663a` (file offsets), each
an `ldr rN,[pc,#…]` feeding a commpage read. `0xFFFF1020` is
`_COMM_PAGE_CPU_CAPABILITIES` (`base + 0x20`), the field `dyld` reads at startup
to pick its `bcopy`/`memcpy` variant. So iOS 6's 32-bit commpage base is
**`0xFFFF1000`**. The field offset `+0x20` is the standard ARM
`cpu_capabilities.h` layout (`VERSION` is the `uint16` at `+0x1e`,
`CPU_CAPABILITIES` the `uint32` at `+0x20`).

> **Correction.** An earlier draft of this section claimed `dyld`'s
> `___commpage_gettimeofday` read the time fields at `0xFFFF1040…0xFFFF1064`.
> That was a misread: those `movt rN,#0xffff` sites in `dyld` are followed by
> `add rN, pc` — they are **negative PC-relative displacements**
> (`setContext`, `__GLOBAL__I_a`'s `__cxa_atexit` setup), not commpage reads.
> `dyld`'s only true absolute commpage read is `CPU_CAPABILITIES` at `+0x20`
> (the literal above). The time fields live in libSystem (in the shared cache),
> not dyld. The base conclusion (`0xFFFF1000`) is unchanged and now rests on the
> `0xFFFF1020` constant, not the misread.

**Measured — the bases do not match (leading first-fault).** The 8.4 commpage
init (the function ending at the `"commpage cpus==0"` panic `0xffffff8002476086`)
maps two commpages through one helper (`bl 0xffffff80020c96bc`): the 64-bit one
first, then the 32-bit one with its user base in `x1`:

```
0xffffff800203ada4  mov  x1, #0xffff0000
0xffffff800203ada8  movk x1, #0x4000      ; x1 = 0xFFFF4000  (32-bit commpage base)
0xffffff800203adc0  bl   0xffffff80020c96bc ; map it
```

So **iOS 8.4 maps the 32-bit ARM commpage at `0xFFFF4000`** — and a full static
sweep of the kernel finds *no* mapping at `0xFFFF1000`. **iOS 6 reads the
commpage at `0xFFFF1000`** (measured above). That is a hard **12 KB base
mismatch**: iOS 6's `CPU_CAPABILITIES` read at `0xFFFF1020` (and every other
commpage reader in libSystem — time, spinlocks, the `memcpy`/`bcopy` selector,
pthread fields) dereferences into `0xFFFF10xx`, which is unmapped under the 8.4
kernel → fault, very early and pervasive. This is the strongest first-fault
candidate found.

**Field offsets match — the base-only patch is sound.** The populate tail that
maps the 32-bit commpage then writes its fields through the kernel alias
pointer `x8`:

```
0xffffff800203adf4  mov  w9, #3
0xffffff800203adf8  strh w9, [x8, #0x1e]    ; _COMM_PAGE_VERSION = 3  at base+0x1e
```

`VERSION` (`uint16`) at `+0x1e`, immediately below `CPU_CAPABILITIES` at `+0x20`
— the **identical** standard `cpu_capabilities.h` layout iOS 6 reads. The
commpage struct is a single ABI contract (kernel and userland agree on the whole
layout, not field-by-field), and the one field each side pins — 8.4's `VERSION`
`+0x1e`, iOS 6's `CPU_CAPABILITIES` `+0x20` — are adjacent and standard. So only
the **base** differs; patching `0xFFFF4000 → 0xFFFF1000` relocates every field
consistently, with no per-field fix-up. (Not independently re-measured: the time
fields' offsets on both sides — they live in the kernel's timestamp updater and
libSystem; the shared ABI makes them follow, but the final proof is iOS 6
running.)

The fix is small and byte-assertable: our only 32-bit userland *is* iOS 6
(the ramdisk/userland that runs the 8.4 kernel's own 32-bit ABI is arm64), so
patch the base constant `0xFFFF4000 → 0xFFFF1000`. The commpage init builds the
base into x1 twice:

```
0x203ada4  movz x1, #0xffff, lsl #16   ; 0xD2BFFFE1
0x203ada8  movk x1, #0x4000            ; 0xF2880001  -> site 1
...
0x203adcc  movz x1, #0xffff, lsl #16   ; 0xD2BFFFE1
0x203add0  movk x1, #0x4000            ; 0xF2880001  -> site 2
```

Rewriting each `movk x1,#0x4000` (`0xF2880001`) to `movk x1,#0x1000`
(`0xF2820001`) at `0x203ada8`/`0x203add0` relocates the 32-bit commpage to
`0xFFFF1000`.

**Implemented** as `commpage_base_32bit` in `n0ir/kernel/patches.py` — anchored
on the `"commpage cpus==0"` panic-string xref, both sites byte-asserted
(`0xF2880001`), `stage=3`. It is gated out of the default `apply()`
(`max_stage=2`, the known-good stage-2 ramdisk boot) and lands only under
`apply(max_stage=3)`. Synthetic-fixture tests cover it
(`tests/test_patches.py`), like the stage-2 finders.

**Field offsets checked (above): they match the standard layout** — 8.4 writes
`VERSION` at `+0x1e`, iOS 6 reads `CPU_CAPABILITIES` at `+0x20`, the same ABI —
so the base-only patch relocates every field consistently; no per-field fix-up,
and the "relocate fields / dual-map" fallback is not needed. The one thing the
static work cannot settle is whether moving the base alone is *semantically*
sufficient (the time fields were not independently re-measured, and a commpage
reader could depend on something beyond the base); that is confirmed only when
iOS 6 userland can be exec'd under the patched kernel (below).

### 3. Mach / BSD syscall ABI
Mostly stable from 6 → 8.4, but audit the traps iOS 6 uses that changed or were
added: the pthread traps above, `kdebug`, `__mac_syscall`, and any
`bsdthread_*` variant. A removed/renumbered trap iOS 6 calls would fault.

### 4. code signing / AMFI
Already relaxed by the stage-2 patches (`amfi_get_out_of_my_way`,
`cs_enforcement_disable`) so unsigned iOS 6 binaries load.

## How stage 3 gets built

A stage-3 kernel is produced by the normal boot-chain builder, now that the
patcher can be driven past stage 2:

```
n0ir prepare --ios6 --ipsw <8.4 IPSW> --im4m <IM4M8> --out <dir>
```

`--ios6` implies `--patch-kernel` and sets the patcher to `max_stage=3`, so the
chain carries the stage-2 relaxations **and** the stage-3 iOS 6 ABI patches
(`commpage_base_32bit` today). A plain `--patch-kernel` build stays `max_stage=2`
— the known-good SSH-ramdisk kernel is never changed by an unproven stage-3
edit. Verified end-to-end against the real 8.4 kernelcache: `--ios6` reports
`applied (stage<=3): …, commpage_base_32bit`, the default reports only the three
stage-2 patches. (CLI wiring covered by `tests/test_cli_prepare.py`.)

### Proving / extending it on hardware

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
the starting map for that bisection. The first `stage=3` patch
(`commpage_base_32bit`) is already landed from static analysis; the hardware
bisection above is what proves it sufficient (or sends it back for the
field-offset relocation).
