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

**Open suspects for the no-hand-off**, in rough priority:
1. **SEP mismatch** — the live SEP is the stock 12.5.x one; an 8.4 XNU may not
   come up against it. Skeuse treats SEP as a separate step (`boot_skeuse_se_sep.sh`).
2. **Kernelcache packaging** — we send a decrypted+patched *uncompressed* Mach-O
   wrapped with `img4 -A`; confirm iBEC is happy with that vs. a compressed krnl.
3. Getting iBEC's **serial console** (`irecovery -s`) to read the real bootx
   error — the non-interactive read returned nothing; needs a better capture.
