# iOS 6 on the iPod touch 6G: the whole setup

Everything needed to go from stock files to the iOS 6 home screen (buttons, touch and a clean
picture). Nothing here ships Apple code; you supply the firmware.

| Input | Used for |
|---|---|
| iPod7,1 10.2.1 (14D27) IPSW + an A8 IM4M | host kernel and boot chain |
| iPhone5,1 6.1.4 (10B350) root filesystem, decrypted and mounted | userland |
| `N102.mtprops` from an iPod7,1 iOS root (`/usr/share/firmware/multitouch/`) | touch |
| a bootstrap root with armv7 sshd/bash | SSH overlay (`tools/build_ios6_overlay.py`) |

## 1. Boot chain (Mac only)

```bash
python3 -m n0ir prepare --ios6 --quiet --root disk0s2 --ipsw <10.2.1.ipsw> --im4m <IM4M> --out work/boot_ios6_hfs
```

`--quiet` leaves out `-v`, so the console does not cover the UI.

## 2. Changed userland files (Mac only)

```bash
python3 -m n0ir ios6 build --rootfs <mounted 6.1.4> --mtprops N102.mtprops
tools/build_ios6_helpers.sh
```

Output goes to `work/ios6_adapted`:

| File | Why |
|---|---|
| shared cache (112 edits), `dyld` (3), `lockdownd` (1) | 16 KB pages, iOS 10 kernel ABI, IOSurface lock size, activation |
| `NullHALPlugin` | `__LINKEDIT` moved to a 16 KB boundary; without it `mediaserverd` crash-loops and stalls SpringBoard |
| `N102AP.plist` | SpringBoard needs a capability file for this model |
| `com.apple.backboardd.plist` | software rendering |
| `N102.mtprops` | touch controller settings |
| `fstab`, `com.apple.purplebuddy.plist` | disk layout, skip Setup |

The byte edits live in `n0ir/data/ios6_10B350.json` as offset, new bytes and a hash of the
original. A file that does not match is refused.

## 3a. iPod already running iOS 6

```bash
python3 -m n0ir ios6 check     # read-only
python3 -m n0ir ios6 apply     # installs what differs, then reboot
```

`apply` keeps the first version of each replaced file as `<file>.stock`.

## 3b. Fresh flash (erases the iPod)

`python3 tools/build_hfs_flash.py <mounted 6.1.4> work/ios6_adapted <out>` writes `root.tar` and
`data.tar` for `disk0s2` and `disk0s1`. Extract them from the staging ramdisk, then run
`tools/push_ios6_overlay.sh`. The tars match the flashed layout, but flashing from these exact
tars has not been repeated on hardware.

## 4. Boot

DFU, then `python3 -m n0ir boot --from work/boot_ios6_hfs`. The boot is tethered.

## Debugging

`n0ir ios6 debug` makes backboardd log to `bb.log` and SpringBoard to `sb.log` / `sb.crash` in
`/var/mobile/Library/Logs`; `--off` restores the stock binaries. `/var/root/n0ir_stackshot <pid>`
prints thread stacks. The bring-up history is in `stage-userland.md`.
