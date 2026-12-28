# Working on n0ir

## Layout

| | |
|---|---|
| `n0ir/` | the command-line tool, in Python |
| `n0ir/kernel/` | finds and patches the places in the kernel |
| `n0ir/devices/` | one profile per device: chip, firmware, keys, and its parts |
| `n0ir/parts/` | the hardware iOS 6 needs help with: Wi-Fi, camera, GPU and so on |
| `n0ir/data/` | edits to iOS 6's files, and the jailbreak's package list |
| `tools/` | the programs that run on the device, and the scripts that build them ([list](../tools/README.md)) |
| `vendor/` | sources of other projects, as submodules, and the two packages for SSH |
| `tests/` | need neither Apple's files nor a device |
| `work/` | everything downloaded or built; not in git |

`n0ir install` is `prepare()` and `install()` in `n0ir/install.py`.

`prepare()` runs on the computer only. It fills `work/`. What depends on the model (`ios6_programs`, `ios6_gpu`, `ios6_adapted`, `boot`,
`installer` and `choices.json`) is in a folder named after it, `work/<model>/`; the rest is shared.

| Folder | Made by | Contents |
|---|---|---|
| `tools` | `tools/scripts/build_host.sh` | gaster, img4, iBoot64Patcher and a tweak converter per model, for the computer |
| `ssh_root` | `jailbreak.py` | OpenSSH and bash, with `--ssh` |
| `ios6_helpers` | `devicetools.py` | our programs and plug-ins for every device, built from `tools/device/` |
| `ios6_programs` | `devicetools.py` | those that depend on the model, built with `tools/models/<model>/` |
| `ios6_gpu` | `tools/python/gpu/` | iOS 10's OpenGL ES, changed to load in iOS 6 |
| `ios6_adapted` | `ios6.py`, `parts/` | every file that differs from stock iOS 6 |
| `boot`, `installer` | `images.py`, `devicetree.py`, `kernel/` | the two patched boot chains |
| `jailbreak/debs` | `jailbreak.py` | Cydia's packages |

`prepared.json` holds a fingerprint of each step's inputs, so only what changed is built again. You can delete anything in `work/`
except `ssh/` (the login key of an installed device) and your own files; `n0ir prepare` makes it again.

`install()` boots Apple's 10.2.1 restore ramdisk with our program in place of `restored_external`. That program draws the screen and
carries out simple requests over USB: read and write blocks, mount, unpack a tar. The computer makes all decisions. The requests are listed
at the top of `tools/device/installer/installer.c`.

## Programs for the device

`n0ir prepare` builds everything in `tools/device/` from source, and builds it again when you change something. Edit, run `n0ir prepare`, and
the change is in the next install. `n0ir tools` builds only these programs, without Apple's firmware.

A Mac with Xcode uses that. Linux, and a Mac without Xcode, use ordinary clang; `tools/scripts/lib/toolchain.sh` picks the rest:

| Xcode | Without it |
|---|---|
| iPhone SDK | `tools/sdk`, headers written for n0ir with only what its programs, x264 and FFmpeg use |
| `ld` | Apple's open-source linker for Linux; `tools/scripts/build_linker.sh` downloads and builds it in `work/ld64/` |
| `codesign` | `n0ir/sign.py` |

If a program needs another function, add it to `tools/sdk/darwin.h` and to the `.tbd` symbol list it links with. On a Mac,
`tests/test_sdk.py` compares every struct, constant and type with the real SDK.

Constants there have to be `#define`, as in Apple's headers: FFmpeg checks some with `#if`, which cannot see an `enum`.

A different compiler makes different machine code. The programs built with clang run on the device too. Of its
installer, `n0ir install --test` was tried, not a whole install.

## macOS and Linux

| On macOS | On Linux |
|---|---|
| `hdiutil` mounts Apple's disk images | `hfs.py` copies the files out |
| Xcode builds the programs for the device | clang builds them, with our own headers |
| gaster uses IOKit, img4 CommonCrypto | libusb and OpenSSL |
| the root certificates come from the keychain | from `ca-certificates` |

Both use `sign.py` to sign the GPU libraries and `hfs.py` to put the installer in the ramdisk. `N0IR_PORTABLE=1` takes the Linux way on a
Mac, except for the device's programs if Xcode is there. Everything but those programs, and the images and files that contain them, should
be identical to the normal build.

`tools/python/checksums.py <model> list.txt`, after `n0ir prepare --jailbreak`, prints checksums of all of it. To compare a Mac with
Linux, run the `linux` workflow on GitHub by hand, or put `[full build]` in a commit message. Use the same `--keychain` and `--ssh` choices on both sides.

Linux's usbmuxd hides a device that does not say what it is, so the installer answers its question on port 62078.

## Rules

- No Apple code in the repository. Edits are stored as an offset, the new bytes and a hash of the old ones.
- Never write over bytes that are not the expected ones. A kernel patch finds its place by the surrounding instructions and checks
  every word it replaces.
- Stock iOS 6 has no shell, so everything installed has to be a program.
- Submodules stay on their pinned commit. After changing one, compare the boot images with the ones from before: `gaster` and
  `iBoot64Patcher` decide whether the device starts at all.
- Say what was tested on a device and what was not. See [AI_POLICY.md](../AI_POLICY.md) for AI-assisted work.

## Tests

```bash
python -m unittest
```

`tests/test_install.py` runs a whole install against a simulated device.

## Changing a running iOS 6

This needs a device installed with `--ssh`.

```bash
n0ir prepare            # rebuild after a change; --device before the command names another model
n0ir ios6 check         # compare the device with work/; read-only
n0ir ios6 update        # install what differs
n0ir ios6 debug         # write logs from the next start; --off stops it
n0ir ssh -c "dmesg"
```

A changed shared cache or kernel needs a new start through DFU mode.

When you copy files by hand:

- Write to a new file and rename it. iOS remembers code signatures per file.
- Run `/var/root/n0ir_poke -s` afterwards. Entering DFU mode right after a plain copy has lost changes.
- Do not delete `/var/Keychains/n0ir_keywrap.key`; saved passwords are gone without it.
- Do not use key `0x7d2` of the AES driver. It hangs the device.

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
