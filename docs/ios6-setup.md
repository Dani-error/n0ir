# iOS 6 on the iPod touch 6G: the whole setup

Everything needed to go from stock files to the iOS 6 home screen (buttons, touch and a clean
picture). Nothing here ships Apple code; you supply the firmware.

| Input | Used for |
|---|---|
| iPod7,1 10.2.1 (14D27) IPSW + an A8 IM4M | host kernel and boot chain |
| iPhone5,1 6.1.4 (10B350) root filesystem, decrypted and mounted | userland |
| `N102.mtprops` from an iPod7,1 iOS root (`/usr/share/firmware/multitouch/`) | touch |
| iPod7,1 10.2.1 (14D27) root filesystem, mounted | GPU drawing (optional) |
| `C-4345__s-B1` from the same root (`/usr/share/firmware/wifi/`) | Wi-Fi firmware |
| a bootstrap root with armv7 sshd/bash | SSH overlay (`tools/build_ios6_overlay.py`) |

## 1. Boot chain (Mac only)

```bash
python3 -m n0ir prepare --ios6 --quiet --root disk0s2 --ipsw <10.2.1.ipsw> --im4m <IM4M> --out work/boot_ios6_hfs
```

`--quiet` leaves out `-v`, so the console does not cover the UI.

Add iOS 6's Apple logo, which `n0ir boot` then shows before the kernel starts:

```bash
python3 -m n0ir logo --rootfs <mounted 6.1.4> --to <boot directory>
```

## 2. Changed userland files (Mac only)

```bash
tools/build_ios6_helpers.sh
tools/build_ios6_x264.sh <x264-stable.tar.bz2>                          # to record video; optional
tools/build_ios6_h264dec.sh <ffmpeg-6.1.6.tar.xz> <x264-stable.tar.bz2>  # to play video; optional
python3 tools/a8gpu/build_overlay.py <mounted 10.2.1> work/ios6_helpers work/ios6_gpu
python3 -m n0ir ios6 build --rootfs <mounted 6.1.4> --mtprops N102.mtprops \
    --wifi C-4345__s-B1 --gpu work/ios6_gpu --keychain \
    --bluetooth <mounted 10.2.1>/usr/sbin/BlueTool \
    --camera <mounted 10.2.1> \
    --motion <mounted 10.2.1>/usr/standalone/firmware/oscar
```

Leave out `build_overlay.py` and `--gpu` to draw in software (much slower).

Output goes to `work/ios6_adapted`:

| File | Why |
|---|---|
| shared cache (113 edits), `dyld` (3), `lockdownd` (1) | 16 KB pages, iOS 10 kernel ABI, IOSurface lock size, activation |
| 107 plug-ins (`n0ir/data/ios6_realign16k.txt`) | `__LINKEDIT` moved to a 16 KB boundary; without it they kill the service that loads them (audio, mDNSResponder, ...) |
| `N102AP.plist` | SpringBoard needs a capability file for this model; made from the iPhone 5's, without its phone features, so iOS 6 behaves as on an iPod touch |
| `com.apple.backboardd.plist`, `/usr/libexec/n0ir_ui` | tests the GPU at each start, then runs backboardd with GPU or software drawing |
| GPU overlay | iOS 10 GL stack, arm64 shader compiler (`tools/a8gpu/README.md`) |
| Wi-Fi firmware, `n0ir_wifiloader` and its job, `CaptiveNetworkSupport` off | the iPhone 5 loader cannot load this chip; hotspot login pages no longer open by themselves |
| `n0ir_keywrap.dylib` in `securityd` (`--keychain`, opt-in) | the SEP-less keystore cannot wrap keys, so nothing is saved and protected Wi-Fi cannot be joined. **Weaker than stock:** the random key is a file on the iPod (`/var/Keychains/n0ir_keywrap.key`), so reading the whole disk reveals saved passwords; deleting it loses them |
| `VirtualAudio` plug-in: `N78` entry matches `N102AP` | iOS 6 does not know this model and offers only the speaker: no Bluetooth sound |
| `H264H2.videoencoder` (x264), `H264H2.videodecoder` (libavcodec) | iOS 6's own drive video blocks the A8 does not have. Recordings are 720p |
| `n0ir_clpc` and its `com.n0ir.clpc` job | the kernel keeps the CPU slow while the screen moves, for lack of hints iOS 6 cannot give |
| `Weather`: no `container-required` entitlement | iOS 10's kernel kills it at launch, since iOS 6 has no containermanagerd. It then runs without its sandbox container, like most stock iOS 6 apps |
| `/etc/bluetool/` firmware and scripts (`--bluetooth`) | iOS 6 has no firmware for this Bluetooth chip, so `BTServer` crashed about every 12 s |
| `H6ISP.mediacapture`, `H6ISP/`, `MediaToolbox.framework/N102/` (`--camera`) | iOS 6 has no driver plug-in for the A8 camera chip; also its firmware, sensor calibration and capture settings (no HDR or stabilisation) |
| `n0ir_oscar`, its `com.n0ir.oscar` job and `firmware/oscar/` (`--motion`) | the motion chip starts empty and iOS 6 has nothing that loads its firmware: no rotation, accelerometer or gyroscope. One of the shared cache edits makes CoreMotion treat this model as an iPod touch 5G |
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
`/var/mobile/Library/Logs`; `--off` turns that off; both
apply from the next boot. `/var/root/gpu_ui.sh off` forces software drawing. `/var/root/n0ir_stackshot <pid>`
prints thread stacks. The bring-up history is in `stage-userland.md`.
