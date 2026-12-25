# Architecture

n0ir is a Python package that builds and drives, and a few C programs that run on the iPod.

```
n0ir install
  ├─ sources.py    find, download and check the IPSWs and sources; decrypt and mount
  ├─ prepare()     work/ios6_helpers  tools/build_*.sh        our armv7 programs and plug-ins
  │                work/ios6_gpu      tools/a8gpu             iOS 10's GPU stack, moved to iOS 6
  │                work/ios6_adapted  ios6.py                 every file that differs from stock
  │                work/boot          images.py, kernel/      patched boot chain for iOS 6
  │                work/installer     images.py + ramdisk     patched boot chain for the installer
  └─ install()     boot.py ─▶ iPod runs tools/installer ◀─USB─ agent.py
                   gpt.py (partitions), flash.py (the files as a stream)
```

| Module | Does |
|---|---|
| `cli.py`, `console.py`, `errors.py` | commands, menu, all terminal output |
| `install.py` | the steps above; `work/prepared.json` remembers a fingerprint of each step's inputs |
| `sources.py`, `vfdecrypt.py` | the input files and disk images |
| `images.py`, `firmware.py`, `keys.py`, `apticket.py`, `bootlogo.py` | signed-looking, patched images from an IPSW |
| `kernel/` | finds each patch site by its instructions and checks every word it replaces |
| `ios6.py`, `data/` | the iOS 6 recipe; `Live` compares and updates a running iPod |
| `agent.py`, `usbmux.py` | the connection to the installer |
| `gpt.py`, `flash.py` | partition table; the two volumes as tar streams |
| `device.py`, `usb.py`, `dfu.py`, `checkm8.py`, `boot.py`, `pongo.py` | what is on USB, DFU, exploit, sending images |

## The installer

The installer is one arm64 program. It takes the place of the restore program on Apple's own
10.2.1 restore ramdisk, which brings `newfs_hfs`, `fsck_hfs` and USB. It draws the screen and offers
a handful of requests on TCP port 1337 over the cable: read and write blocks, run a program, mount,
unpack a tar, restart. All decisions are made on the Mac, where they can be tested: the tests run
the whole install against a pretend iPod.

A request is a line of tab-separated words and the answer is `ok ...` or `err ...`. The list is at
the top of `tools/installer/installer.c`. It only accepts `disk0`.

## Rules

- **No Apple code in the repository.** Byte edits are stored as an offset, new bytes and a hash of
  the original. A file that does not match is refused.
- **Nothing is guessed on the iPod.** Another model is refused before the first write, the partition
  table is read back, and both volumes are checked at the end.
- **No shell on the iPod.** Stock iOS 6 has none, so everything installed is a program.
- **Files are cut from a stock image**, so permissions and owners are set explicitly (`flash.owner`).
