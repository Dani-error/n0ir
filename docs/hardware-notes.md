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
saved for this device. For a checkm8 tethered boot this is not a blocker: the
boot chain is sent through a **pwned iBoot/iBEC** (patched by `iBoot64Patcher`
to skip signature checks), so the images can be stitched against a **locally
generated APTicket** rather than an Apple-signed one. n0ir's `prepare` currently
requires `--shsh`; adding local APTicket generation (img4tool / a generated
IM4M) is the open item before a hardware boot. See docs/ios6-bringup.md.
