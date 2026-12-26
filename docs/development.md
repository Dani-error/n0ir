# Working on n0ir

## Layout

| | |
|---|---|
| `n0ir/` | the command-line tool, in Python |
| `n0ir/kernel/` | finds and patches the places in the kernel |
| `n0ir/data/` | edits to iOS 6's files, and the jailbreak's package list |
| `tools/` | C code that runs on the iPod, and its build scripts ([list](../tools/README.md)) |
| `vendor/` | sources of other projects, as submodules, and the two packages for SSH |
| `tests/` | need neither Apple's files nor an iPod |
| `work/` | everything downloaded or built; not in git |

`n0ir install` is `prepare()` and `install()` in `n0ir/install.py`.

`prepare()` runs on the computer only. It fills `work/`:

| Folder | Made by | Contents |
|---|---|---|
| `tools` | `tools/host/build.sh` | gaster, img4, iBoot64Patcher and the tweak converter, for the computer |
| `ssh_root` | `jailbreak.py` | OpenSSH and bash, with `--ssh` |
| `ios6_helpers` | `ipodtools.py` | our programs and plug-ins, built from `tools/` or unpacked |
| `ios6_gpu` | `tools/gpu/` | iOS 10's OpenGL ES, changed to load in iOS 6 |
| `ios6_adapted` | `ios6.py` | every file that differs from stock iOS 6 |
| `boot`, `installer` | `images.py`, `kernel/` | the two patched boot chains |
| `jailbreak/debs` | `jailbreak.py` | Cydia's packages |

`prepared.json` holds a fingerprint of each step's inputs, so only what changed is built again. You can delete anything in `work/`
except `ssh/` (the login key of an installed iPod) and your own files; `n0ir prepare` makes it again.

`install()` boots Apple's 10.2.1 restore ramdisk with our program in place of `restored_external`. That program draws the screen and
carries out simple requests over USB: read and write blocks, mount, unpack a tar. The computer makes all decisions. The requests are listed
at the top of `tools/installer/installer.c`.

## Programs for the iPod

A Mac with Xcode builds everything in `tools/` from source, and builds it again when you change something. Edit, run `n0ir prepare`, and
the change is in the next install.

Linux, and a Mac without Xcode, use the same programs from `n0ir/data/ipod_tools.tar.xz`. After a change in `tools/` or
`vendor/x264`, make that file again and commit it with the change:

```bash
n0ir tools
```

The file holds fingerprints of the sources. If they do not match, n0ir refuses to use it and `tests/test_portable.py` fails.

### Without Xcode

`n0ir tools` also builds everything except the two video plug-ins with ordinary clang. Those two stay as they are in the archive, and
changing them needs a Mac. `tools/common/toolchain.sh` picks what replaces Xcode:

| Xcode | Without it |
|---|---|
| iPhone SDK | `tools/sdk`, headers written for n0ir with only what its programs use |
| `ld` | Apple's open-source linker for Linux; `tools/host/build_ld.sh` downloads and builds it in `work/ld64/` (needs `cmake`) |
| `codesign` | `n0ir/sign.py` |

If a program needs another function, add it to `tools/sdk/darwin.h` and to the symbol lists in `tools/common/`. On a Mac,
`tests/test_sdk.py` compares every struct, constant and type with the real SDK.

A different compiler makes different machine code. The programs in the repository come from Xcode. Those built without it have not run
on an iPod yet.

## macOS and Linux

| On macOS | On Linux |
|---|---|
| `hdiutil` mounts Apple's disk images | `hfs.py` copies the files out |
| Xcode builds the programs for the iPod | they come ready-built; `n0ir tools` can build most of them |
| gaster uses IOKit, img4 CommonCrypto | libusb and OpenSSL |
| the root certificates come from the keychain | from `ca-certificates` |

Both use `sign.py` to sign the GPU libraries and `hfs.py` to put the installer in the ramdisk. `N0IR_PORTABLE=1` takes the Linux way on a
Mac. Everything it makes should be identical to the normal build.

`tools/host/checksums.py list.txt`, after `n0ir prepare --jailbreak`, prints checksums of all of it. To compare a Mac with Linux, run the
`linux` workflow on GitHub by hand, or put `[full build]` in a commit message. Use the same `--keychain` and `--ssh` choices on both sides.

Linux's usbmuxd hides an iPod that does not say what it is, so the installer answers its question on port 62078.

## Rules

- No Apple code in the repository. Edits are stored as an offset, the new bytes and a hash of the old ones.
- Never write over bytes that are not the expected ones. A kernel patch finds its place by the surrounding instructions and checks
  every word it replaces.
- Stock iOS 6 has no shell, so everything installed has to be a program.
- Submodules stay on their pinned commit. After changing one, compare the boot images with the ones from before: `gaster` and
  `iBoot64Patcher` decide whether the iPod starts at all.
- Say what was tested on an iPod and what was not. See [AI_POLICY.md](../AI_POLICY.md) for AI-assisted work.

## Tests

```bash
python -m unittest
```

`tests/test_install.py` runs a whole install against a simulated iPod.

## Changing a running iOS 6

This needs an iPod installed with `--ssh`.

```bash
n0ir prepare            # rebuild after a change
n0ir ios6 check         # compare the iPod with work/; read-only
n0ir ios6 update        # install what differs
n0ir ios6 debug         # write logs from the next start; --off stops it
n0ir ssh -c "dmesg"
```

A changed shared cache or kernel needs a new start through DFU mode.

When you copy files by hand:

- Write to a new file and rename it. iOS remembers code signatures per file.
- Run `/var/root/n0ir_poke -s` afterwards. Entering DFU mode right after a plain copy has lost changes.
- Do not delete `/var/Keychains/n0ir_keywrap.key`; saved passwords are gone without it.
- Do not use key `0x7d2` of the AES driver. It hangs the iPod.

A normal install writes no logs of its own. `n0ir ios6 debug` turns them on from the next start, and `--off` turns them off and deletes
them. n0ir's programs log only to files that exist, so for a single one it is enough to create the file, writable for everyone.

| In `/var/mobile/Library/Logs` | |
|---|---|
| `bb.log` | backboardd, and the GPU test if it failed |
| `sb.log`, `sb.crash` | SpringBoard |
| `h6isp.log`, `h264enc.log`, `h264dec.log` | camera and video |

| In `/var/log` | |
|---|---|
| `n0ir_wifiloader.log`, `n0ir_oscar.log` | firmware for Wi-Fi and the motion chip |
| `agx_compilerd.log` | shader compiler |
| `n0ir_tweakfix.log` | tweak conversion |

`ui_starts` is not a log. n0ir_ui counts crashes in it, and its second line says whether the GPU or software draws.

`idevicesyslog` on the computer shows the system log.
