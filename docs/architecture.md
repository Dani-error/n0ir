# Architecture

n0ir is a small Python package with a clear seam between **the boot framework**
(done, reversible, device-agnostic within A8) and **the iOS 6 bring-up** (the
research target that sits on top).

## Layers

```
            ┌──────────────────────────────────────────────┐
  CLI       │  cli.py — banner, guided menu, subcommands    │
            └──────────────────────────────────────────────┘
            ┌──────────────────────────────────────────────┐
  boot      │  boot.py — send_pongo(), boot_images()        │
  pipeline  │  checkm8.py — gaster pwn, retries             │
            └──────────────────────────────────────────────┘
            ┌───────────────┬───────────────┬──────────────┐
  device    │  dfu.py       │  device.py    │  pongo.py     │
  I/O       │  (wizard)     │  (detect)     │  (USB client) │
            └───────────────┴───────────────┴──────────────┘
            ┌───────────────┬───────────────┬──────────────┐
  platform  │  usb.py       │  toolchain.py │  targets.py   │
            │  (libusb)     │  (gaster…)    │  (iPod7,1)    │
            └───────────────┴───────────────┴──────────────┘
```

## Module responsibilities

| Module | Responsibility |
|---|---|
| `console.py` | All terminal output: banner, colours, prompts. One voice. |
| `errors.py` | `N0irError` and friends; the CLI prints these without a traceback. |
| `usb.py` | Minimal ctypes libusb binding: enumerate Apple devices, control/bulk I/O. No third-party dependency. |
| `toolchain.py` | Find external tools (`gaster`, `irecovery`, `img4`) via env → vendor → PATH. |
| `targets.py` | Device + firmware facts for `iPod7,1` (extensible to other A8/A8X boards). |
| `device.py` | Detect mode (DFU/Recovery/PongoOS/normal) and parse identity from the USB serial. |
| `dfu.py` | The guided Home+Power DFU wizard; `require_dfu()`. |
| `checkm8.py` | Drive gaster to reach pwned DFU, with retries and model checks. |
| `pongo.py` | Speak the PongoOS USB protocol: upload modules, run commands, read output. |
| `boot.py` | `send_pongo()` (foundation) and `boot_images()` (tethered IMG4 chain). |
| `cli.py` | argparse + interactive menu. |

## Design choices

- **Drive proven tools, don't reimplement.** checkm8 and the IMG4 stack are
  reference-implemented elsewhere and carry the A8 heap/keybag specifics. n0ir
  orchestrates them; the one thing it speaks natively is the PongoOS protocol,
  because scripting it is the whole point of the pre-boot stage.
- **No hard dependencies.** The core CLI imports only the standard library;
  libusb is loaded at runtime and IMG4 helpers are an optional extra. The tool
  runs on a fresh machine and tells you precisely what to install.
- **Everything is reversible.** checkm8 is RAM-only; nothing here writes to the
  device's flash. A plain DFU restore always recovers the iPod.
- **One seam for the hard part.** `boot.BootImages` is the interface the iOS 6
  bring-up produces: a set of patched, stitched IMG4 files. The framework knows
  how to send them; preparing them is the research work in
  [ios6-bringup.md](ios6-bringup.md).

## Extending to other A8 devices

Add a `Target` to `targets.py` with the board's CPID/BDID and firmware. The
exploit, PongoOS and boot paths are shared; only firmware and board specifics
differ. The iOS 6 kernel patches, however, are per-kernel and do not carry over
for free.
