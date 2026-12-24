# n0ir

**A checkm8 / PongoOS boot framework for the iPod touch 6G — built toward
running genuine iOS 6 on it.**

n0ir puts an iPod touch 6G (`iPod7,1`, Apple A8 / `T7000`) into DFU, runs the
checkm8 bootrom exploit, loads PongoOS, and boots patched images over USB —
from a clean command-line tool with a guided mode, the way Apple's own device
tools feel. It is the boot foundation for the real goal: **native iOS 6.1.x**
(Apple's own armv7 userland) hosted on the A8, not a theme or a skin over a
newer iOS.

> **Status:** the boot framework works and is reversible (checkm8 is RAM-only;
> nothing is written to flash). The iOS 6 bring-up on top is an active research
> target — see [docs/ios6-bringup.md](docs/ios6-bringup.md). No part of iOS 6
> boots on the A8 yet.

## Why this device

The iPod touch 6G is the cheapest, most expendable checkm8-able A8 device. A8 is
bootrom-exploitable, so the exploit cannot be patched and every step here is
undone by a normal DFU restore.

## Install

Requires Python 3.9+, and these tools on your system:

| Tool | Purpose | Install |
|---|---|---|
| **gaster** | checkm8 exploit + IMG4 decrypt | build from [0x7ff/gaster](https://github.com/0x7ff/gaster) |
| **irecovery** | send images/commands over USB | `brew install libirecovery` / `apt install libirecovery-common` |
| **libusb** | talk to PongoOS | `brew install libusb` / `apt install libusb-1.0-0` |
| **ideviceinfo** | identify a device in normal (booted iOS) mode | `brew install libimobiledevice` / `apt install libimobiledevice-utils` |
| **img4** *(for bring-up)* | stitch IMG4 files | [xerub/img4lib](https://github.com/xerub/img4lib) |

```bash
pip install -e .
n0ir doctor      # check which tools are present
```

Each tool can also be pointed at explicitly with `N0IR_GASTER`, `N0IR_IRECOVERY`,
`N0IR_IMG4`, or bundled under `vendor/<platform>/`.

## Use

Run with no arguments for the guided menu:

```bash
n0ir
```

Or script it:

```bash
n0ir info                      # detect the device, show mode and identity
n0ir doctor                    # check the toolchain
n0ir dfu                       # guided Home + Power DFU entry
n0ir pwn                       # checkm8: DFU -> pwned DFU
n0ir pongo Pongo.bin           # checkm8 and boot a PongoOS image
n0ir pongo Pongo.bin -c help   # ...and run a PongoOS command

# Build a patched boot chain from a stock IPSW, then boot it (stage 1):
n0ir prepare --ipsw iPod7,1_8.4_12H143_Restore.ipsw --im4m IM4M8 --out work/boot
n0ir prepare --ipsw ...ipsw --dry-run     # just print the plan
n0ir boot --from work/boot                # send the chain and bootx

# Build and boot an SSH ramdisk, then open a root shell (stage 2.1):
n0ir ramdisk --ipsw ...ipsw --im4m IM4M8 --payload ssh.tar.gz --out work/ramdisk
n0ir boot --from work/ramdisk             # boot the ramdisk
n0ir ssh                                  # root shell over USB (iproxy + ssh)

# Scan a decrypted kernelcache for patch sites (stage 2.4 patcher):
n0ir kernel work/kernelcache.raw          # locate AMFI/cs sites, show edits

# Decrypt the iOS 6 root fs offline, then stage it on the device (stage 2.2/2.3):
n0ir rootfs --dmg 048-2630-005.dmg --key <RootFSKey> --out work/rootfs
n0ir rootfs --dmg ...dmg --probe          # read the device partition map (SSH)
n0ir rootfs --dmg ...dmg --key <k> --stage --system-dev /dev/diskXsY --write

# iOS 6 on an iOS 10.2.1 host kernel (full walkthrough: docs/ios6-setup.md):
n0ir prepare --ios6 --quiet --root disk0s2 --ipsw ...10.2.1.ipsw --im4m IM4M8 --out work/boot_ios6_hfs
n0ir ios6 build --rootfs <mounted 6.1.4> --mtprops N102.mtprops
n0ir ios6 check                           # compare a booted iPod (read-only); then: apply
```

`prepare` decrypts the firmware offline from published keys (no device needed to
build), patches iBSS/iBEC, patches the kernelcache in pure Python, and stitches
each image to an **APTicket (IM4M)**. A checkm8 tethered boot does not need a
signed, per-version ticket: gaster's pwned ROM and the patched iBoots skip the
signature, so a **generic per-chip IM4M** boots the device — pass `--im4m` with
an A8 (`0x7000`) IM4M such as Legacy iOS Kit's `resources/sshrd/IM4M8`. (You can
instead pass `--shsh blob.shsh`; its IM4M is used.) A signed ticket cannot be
generated locally, and it is not required. With the optional `img4` extra
installed (`pip install -e '.[img4]'`) decryption runs locally; otherwise it
falls back to on-device decryption via gaster.

## Tests

The Mach-O parser, the arm64 decoders, the kernel patch finders and VFDecrypt
are covered by a firmware-free suite — synthetic Mach-O fixtures carry the exact
instruction patterns, so nothing in `tests/` needs Apple firmware:

```bash
python -m unittest discover -s tests
```

The VFDecrypt crypto tests need `pycryptodome` (`pip install -e '.[test]'`);
they skip cleanly without it.

## How it works

```
DFU  ──gaster pwn──▶  pwned DFU  ──┬── gaster pongo ──▶  PongoOS  (scriptable)
                                   └── irecovery bootx ─▶  patched image chain
```

- **DFU → pwned DFU** via checkm8 (gaster). Reversible, RAM-only.
- **PongoOS** is loaded directly by checkm8 and driven over USB by n0ir's own
  libusb client — upload modules, run commands, hand off to a kernel.
- **Tethered boot** sends a prepared IMG4 chain (iBSS, iBEC, DeviceTree,
  kernelcache) through irecovery. The chain for a full OS is produced by the
  bring-up stage.

See [docs/architecture.md](docs/architecture.md) for the module layout.

## The iOS 6 goal

iOS 6's userland is 32-bit armv7. The A8 CPU runs it natively, but the iPod 6's
lowest signable kernel is iOS 8.4 (arm64). Genuine iOS 6 therefore means
patching that arm64 kernel to **host** a real iOS 6.1.x root filesystem — the
method [Skeuse](https://github.com/KiwiOnGit/Skeuse) proved on the A9, re-done
for the A8. The plan, stage by stage, is in
[docs/ios6-bringup.md](docs/ios6-bringup.md); the evidence behind the direction
is in [docs/research.md](docs/research.md).

## Credits

n0ir stands on the work of the legacy-iOS community: checkm8 (axi0mX),
[gaster](https://github.com/0x7ff/gaster) (0x7ff), [PongoOS](https://github.com/checkra1n/PongoOS),
[Skeuse](https://github.com/KiwiOnGit/Skeuse) (KiwiOnGit) for the host-kernel
method, and [Legacy iOS Kit](https://github.com/LukeZGD/Legacy-iOS-Kit) /
[SSHRD_Script](https://github.com/verygenericname/SSHRD_Script) for the boot
tooling.

## License

GPL-2.0-or-later, consistent with the upstream projects it derives from. See
[LICENSE](LICENSE). This project is not affiliated with Apple. Work on your own
hardware, at your own risk; back up first.
