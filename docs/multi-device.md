# Porting notes

How n0ir went from "iOS 6 on iPod7,1" to a tool where a device, a kernel and a system are separate parts, and what was found on
iPhone6,1, the first new device. For what works today, see its [page](devices/iPhone6,1.md); to add a device, [CONTRIBUTING.md](../CONTRIBUTING.md).

Facts marked **iPhone6,1 port** come from reading [RosemGuy/ios6-iphone5s](https://github.com/RosemGuy/ios6-iphone5s) at its state of
2026-12-25. Nobody has checked them with n0ir yet.

## Goal

1. A new device is a new profile plus its own drivers, not changes all over the code.
2. The iPod7,1 build stays byte for byte the same.
3. n0ir never erases a device whose port is not ready.

Any device in the range below is welcome once somebody can test it: the maintainer, or whoever sends the port. See
[CONTRIBUTING.md](../CONTRIBUTING.md).

Not a goal for now: iOS 7 or later as the system, and other kernels than iOS 10.2.1 (14D27). The profiles leave room for them.

## Range

| | |
|---|---|
| Chip | A7 to A10. iOS 6 is 32-bit; A11 and later cannot run that |
| Kernel | iOS 10, the last one that runs 32-bit programs |
| System | iOS 6.1.4 for iPhone5,1 (10B350) |

## iPhone6,1 next to iPod7,1

The test phone is an A1533, iPhone6,1. It may be erased.

| | iPod7,1 | iPhone6,1 | What it means |
|---|---|---|---|
| Model | iPod7,1, N102AP | iPhone6,1 N51AP | the model the iPhone6,1 port was tested on. iPhone6,2 waits for somebody who has one |
| Chip | A8, 0x7000 | A7, 0x8960 | own bootloader keys and boot ticket (`IM4M7`) |
| Kernel | 14D27 | 14D27 | same source, other addresses |
| System | 10B350 | 10B350 | most edits to iOS 6 are shared |
| Pages | 16 KB | 4 KB kernel; 32-bit programs get 16 KB unless told otherwise | see below |
| Screen | 640x1136 | 640x1136 | nothing to do |
| GPU | GX6450, `AGXGLDriver` | G6430, `AGXGLDriver` | same method, the libraries from its own iOS 10 |
| Wi-Fi | BCM4345 | older driver | `n0ir_wifiloader` with 64-bit sizes, see step 5. The iPhone6,1 port uses Apple's own iOS 10 loader |
| Bluetooth | BCM4345B0 | BCM43342A1 | other firmware and script |
| Camera | `adc-athena`, IMX229 and IMX190 | `adc-athena`, IMX164 or IMX149 and OV9760 or OV9762 | same plug-in, other sensor tables |
| Motion | M8 | M7 | not tested in the iPhone6,1 port |
| Video | software | the A7's own decoder works | software first, hardware later |
| Only on iPhone6,1 | | modem, Touch ID, earpiece, vibration, proximity sensor (works) | last, see below |

### Pages

The boot-args `radar_20804515=0 -use_hwpagesize` give 32-bit programs 4 KB pages on iPhone6,1 (**iPhone6,1 port**). iOS 6 was built for that. So
these are probably not needed there, and some would do damage:

- kernel: `mmap_fourk`, `mprotect_compat`, `ustk_align`, `load_machfile_resid`, `machfile_cs_hdr`, `madvise_inner`
- the realigned plug-ins in `ios6_realign16k.txt`
- 21 edits in the shared cache (libobjc and CoreData trampolines, QuartzCore, JavaScriptCore) and the 3 in `dyld`. With JavaScriptCore's left
  in, apps crashed at random (**iPhone6,1 port**). The cache's header stays aligned to 16 KB: 4 KB pages can map it too.

This is the biggest difference between the two devices, so the page size belongs in the profile from the start.

## Structure

```
n0ir/
  devices/      ipod7_1.py, iphone6_1.py ...    what the hardware is and which parts it uses
  kernel/       patches.py + a list per kernel  which patches apply, and where they must be found
  systems/      ios6_10B350                     edits every device needs
  parts/        wifi, bluetooth, camera, touch, motion, gpu, video ...
```

**Device profile.** Product type, board, chip, keys, ticket, boot-args, page size, firmware files, names in iOS 6's lists (SpringBoard
capabilities, CoreLocation, CoreMotion, VirtualAudio), parts, and a status.

**Kernel list.** The patches a device needs, and for each the addresses found the first time. Building stops when a patch is missing, is
found twice, or moved.

**System edits.** Every entry in `ios6_10B350.json` has a note. Without `"only"` it is for every device; `"only"` names a model or
`pages-16k`.

**Parts.** `build_tree` in `ios6.py` becomes a loop over the profile's parts. Every part says which files it writes, so two parts cannot
write the same one.

**Status.** Decides what n0ir allows:

| Status | n0ir does |
|---|---|
| `study` | builds files, refuses to send them |
| `ram` | starts from memory only; writes nothing to the device |
| `install` | installs, after a warning that names what does not work |
| `daily` | installs like today |

A profile also names who tested it, on which model, and when. Only a tested model gets more than `study`: working on an iPhone6,1 says
nothing about an iPhone6,2.

### Where today's code goes

| Now | Then |
|---|---|
| `targets.py`, `keys.py`, iPod7,1's names in `sources.py` and `install.py` | device profile: done |
| constants and `_add_*` in `ios6.py` | parts, with values from the profile: done |
| `IPHONE_ONLY` and `ipod_capabilities` in `ios6.py` | device profile. iPhone6,1 keeps the phone features: done |
| `ALL_PATCHES` in `kernel/patches.py` | a list per kernel in `kernel/known.py`: done |
| `work/` | `work/<product type>/` for built files. Firmware stays shared, and iPod7,1's older files are moved there: done |
| `ios6_helpers` | shared programs once, plus `ios6_programs` per device: done |
| `gpt`, `hfs`, `agent`, `usbmux`, `dfu`, `checkm8`, `sign`, `jailbreak` | stay; only texts and checks change |

## Steps

Each step ends in something that can be checked. iPod7,1 is tested again after step 1.

### 1. Separate the device: done

Everything about iPod7,1 is in `n0ir/devices/ipod7_1.py`, and its hardware is a list of parts from `n0ir/parts/`. A status below what a
command needs stops it, a kernel of another device is refused, and two parts cannot write the same file.

`tools/python/checksums.py` printed the same total before and after, on a Mac and with `N0IR_PORTABLE=1`, which builds the way Linux does.
After merging main on 2026-12-26 both branches made the same 54,710 entries and boot images.
iPod7,1 started with this version on the same day, from an Intel Mac. Not checked: a build on a real Linux computer.

Left for the first new device, because only a second one shows what is right:

- `ios6_10B350.json`: done on 2026-12-27. Of its edits, 6 are for iPod7,1 and 24 for 16 KB pages; iPhone6,1 gets all others. iPod7,1's
  files did not change. Since then iPhone6,1 has 4 of its own, which put N51 in iOS 6's lists for location, motion and sound.
- building our programs per device: done on 2026-12-27, see [tools/models](../tools/README.md#models)

### 2. Make the kernel patches strict: done

`n0ir/kernel/known.py` lists every kernel with the address of each patch, and the patches it must not get. `n0ir prepare` refuses a kernel
that is unknown or has a patch missing or moved. `n0ir kernel <file>` shows the comparison. iPod7,1's kernel did not change.

### 3. Look at the iPhone6,1 kernel: done

Checked on 2026-12-26 with the kernel from Apple's iOS 10.2.1 for the iPhone6,1. Nothing was started with it.

| Of 35 patches | |
|---|---|
| 32 | found at once, with the same instructions as on iPod7,1 |
| 2 | found after a fix: `hid_user_access` and `amfi_inherit_ipc_ports` looked for a distance that is different in every kernel |
| 1 | not found: `mmap_fourk`, which only a 16 KB kernel needs |

- The 6 patches for 16 KB pages stay off, so iPhone6,1 gets 29.
- All 82 branches in the added code end in real code. No added code carries an address of iPod7,1's kernel.
- The commpage patch is at the address the iPhone6,1 port changes by hand (0x70cb73c). The keystore patch enters the function the iPhone6,1 port changes
  from its outer end, through the table the driver is called by.
- Both boot-args for 4 KB pages exist in this kernel.

What this does not show: whether the patched kernel starts. The camera, GPU and Wi-Fi drivers were not looked at.

### 4. Start iPhone6,1 from memory: done

Status `ram`. On 2026-12-27 the whole chain ran on the A1533: `gaster` pwn, iBSS → iBEC → device tree → ramdisk → kernel over
irecovery, n0ir's installer came up, drew its screen on the display (640x1136) and read the storage (16.0 GB, one APFS container),
and the phone started its own iOS again afterwards (nothing is written in `--test`). The kernel start with the text console was not
reached in this step; it waits for step 5.

That start used 2 of the 29 kernel patches: the installer needs no more. The other 27 are for iOS 6. This starts the same installer,
from memory and without writing, on the kernel with all 29:

```bash
n0ir --device iPhone6,1 install --test --full-kernel
```

It passes when the installer answers over USB, draws its screen and reads the storage. It does not show that iOS 6 programs run. Its files
are in `work/iPhone6,1/installer_full_kernel/`; everything except the kernel is the same as in the first test. Passed on the A1533 on
2026-12-27: connected, screen 640x1136, storage read.

Run it with `n0ir --device iPhone6,1 install --test`. iPhone6,1 has its own folder,
`work/iPhone6,1/`. The kernel is started without `-restore` and `nand-enable-reformat`, so the storage is read but never written.
n0ir stops when the model in DFU is not the chosen one. The published keys open iPhone6,1's iBSS and iBEC, iBoot64Patcher patches
both, all 29 kernel patches apply, and the ramdisk holds n0ir's installer.

#### gaster is unreliable on the A7, and this is how n0ir copes

The A7 was the hard part of this step. Two separate places are flaky, and both took real debugging:

**1. The pwn (gaster / checkm8).** The submodule was `0x7ff/gaster`, whose pinned commit has **no `payload_A7.S`** — on the A7 it ran a
payload never written for that chip, so the exploit mostly failed or left the phone half-pwned. Switching the submodule to
[`verygenericname/gaster`](https://github.com/verygenericname/gaster) (a fork of 0x7ff's that adds `payload_A7.S`, commit `d4b9842`)
fixed it; it builds through the same `make macos` target as before, as a universal arm64 + x86_64 binary. Even with the right payload,
checkm8 on the A7 is a probabilistic bootrom heap groom: it does not always take on the first try. n0ir gives a `replug` device 6 gaster
tries instead of 3, shows gaster's own output, and re-explains DFU mode if a failed try restarts the phone. What helped most by hand on a
Mac: unplug and replug quickly when gaster reaches `Stage: PATCH`.

**2. The iBSS/iBEC hand-off.** The A7 does not reliably take each image the first time. The order below is the one that worked by hand;
n0ir reads what irecovery prints after each `-f` and chooses the next step from it. It stops, changing nothing, at any outcome not listed.

| Step | irecovery | n0ir |
|---|---|---|
| 1. iBSS | 100%, or prints nothing | go on |
| 2. iBEC | 100% | done, skip to the device tree |
| | stuck (no progress for 3 s, n0ir stops it) or silent | step 3 |
| | cannot connect | step 6 |
| 3. iBEC again | stuck or silent | step 4 |
| | 100% | done |
| 4. iBSS again | 100% | go on |
| 5. iBEC | cannot connect | step 6 |
| | 100% | done |
| 6. Replug | the phone, or the hub it is on; n0ir waits for it to come back | step 7 |
| 7. iBEC | 100% | done |

Then the device tree (`-c devicetree`), the ramdisk (`-c ramdisk`), the kernel and `-c bootx`; each upload has to reach 100%.

**3. Timing.** n0ir waits `PACE` (3 seconds) before every image and command. This is not cosmetic: with no gap, the image after a silent
iBEC goes out before the A7 is ready and irecovery prints nothing, which stops the boot. 5 seconds also worked but was slower; raise
`PACE` in `n0ir/boot.py` if 3 trips on your phone. `gaster reset` is not sent on iPhone6,1 — it was not part of the order that worked.

The 4 KB-page boot-args (`radar_20804515=0 -use_hwpagesize`) are the other difference from iPod7,1: iOS 6 was built for 4 KB pages,
which these give 32-bit programs on the A7. iPod7,1 adds none, and its build stays byte-for-byte the same.

### 5. First install

Status `install`. **Erases the phone.** Software drawing, as it needs no driver.

Done on 2026-12-27. `n0ir --device iPhone6,1 prepare` builds the files. The status stays `ram` until an install is proven, so the
first one needs `--untested`, which asks before it erases, also with `--erase`:

```bash
n0ir --device iPhone6,1 install --untested --keychain --ssh
```

With SSH, `n0ir --device iPhone6,1 ssh` can look into a start that does not reach the home screen. The jailbreak is step 7.

| Part | On iPhone6,1 |
|---|---|
| Capabilities | `N51AP.plist`, from iPhone5,1's list (N41AP) with the phone features |
| USB | `stdMuxPTPEthValIDA`, as on iPod7,1 |
| Touch | `N51.mtprops` from its iOS 10. The lock commands of iOS 6 (report 0x70) leave the chip dead, so an edit in MultitouchSupport switches its power instead |
| Sound | the iPhone5,2 (N42) entry becomes N51 |
| Location, motion | the iPod5,1 (N78) entries become N51: Wi-Fi positioning, no GPS |
| Wi-Fi | firmware `43342a0`, sent by `n0ir_wifiloader`: the older driver has the same methods, with 64-bit file sizes |
| CPU speed | `n0ir_clpc` sets the same property on `AppleS5L8960XCLPC` |
| Compass | iOS 6's `CompassPlugIn` is left out: it is for another chip and makes backboardd crash (**iPhone6,1 port**) |
| Battery | `n0ir_gauge` reads its gauge, see [below](#battery-gauge); the kernel patch `battery_boot_voltage` stays off |

The request sizes of the Wi-Fi loader were read from Apple's own loader and agree with the driver's method table (0x30 bytes in, 0x58 out).
To check: whether the phone asks for an address after it first joins a network. It did not in the iPhone6,1 port.

Order: starts to the home screen, USB, touch, sound, Wi-Fi. The storage driver allows writing only with the boot-arg
`nand-enable-reformat` (**iPhone6,1 port**, with an iOS 12 ramdisk). n0ir's installer already sets it for iPod7,1.

**2026-12-27, first install:** iOS 6 starts to the home screen with software drawing. Wi-Fi, vibration, the ringer switch, the volume
buttons and automatic brightness work. Touch stopped at the first lock. BTServer crashed about every 12 seconds: the
profile had no Bluetooth part then.

Done when the phone starts twice in a row and connects to Wi-Fi.

### 6. The rest of the hardware

**GPU, 2026-12-27.** `tools/python/gpu` and the programs for iPod7,1 work on iPhone6,1's iOS 10 without a change, also with 4 KB pages. Off screen,
`n0ir_gltest 6` passes every step ("Apple A7 GPU") and `n0ir_catest` draws iOS 6's layers with all pixels right.
The interface is smooth and clean after a restart, the second start in a row.

**Bluetooth, 2026-12-27.** "BCM43342A1 Chardonnay Murata" out of its own iOS 10's BlueTool (0xf082a, 68645 bytes), with the scripts for
iPod7,1. The first version of the file lacked its first 14 commands. The chip accepted the rest without an error and went on with its ROM code:
AirPods were heard at -86 dBm, connections timed out (0x04) and were lost after 7 s (0x08). With the whole file the chip reports build 2393
(HCI Read Verbose Config, 0xfc79; the ROM reports 0). iOS 10 also loads the factory calibration of the radio (`bcm -Q`), which iOS 6's BlueTool
cannot: `n0ir_btcal` sends it, and the chip accepts both parts. Confirmed with the whole file: AirPods. Phones with a TDK or USI module need
that maker's firmware; `ModuleInfo` of AppleBCMWLANCore says which it is (`V=m` is Murata).

**Motion, 2026-12-27.** The M7 starts with `CoreMotionOscarFirmware.image` out of its own iOS 10; the driver names no file, so `n0ir_oscar`
sends the default one. Rotation works, checked by the owner on 2026-12-28.

**Compass, 2026-12-27.** locationd, CoreLocation and CoreMotion hold one feature mask per board. The iPod5,1 entry (0xa3d2) has no compass:
bit 5 is the compass, bit 6 the gyroscope, bit 3 the GPS. The three edits set bit 5 only, so nothing asks the modem. Confirmed: the Compass app.

**Bluetooth audio, 2026-12-28.** `n0ir_btaudio` in BTServer: AAC packet times count samples, not bytes, and `AT+IPHONEACCEV` needs no
return character. Causes found by Dane Bentley (ios6-airpods-fix) and [Skeuse](https://github.com/KiwiOnGit/Skeuse). Confirmed with
AirPods: two songs in a row, a pause, staying connected.

**Bluetooth microphone, 2026-12-28.** BTServer picks the services it offers, and the code for call sound, by a model number that it looks up
from the device tree's product-id. Models it does not know get neither hands-free nor call sound, so the AirPods' own microphone was never
used. One byte (the number to start from, 29) makes them count as iPhone5,1 (5). Confirmed: a recording through AirPods, played back.
iPod7,1 is not in the list either and counts as iPod5,1 (9). Confirmed there, too.

**Both models, 2026-12-28.** iPod7,1 now has `n0ir_btaudio` and `n0ir_btcal` as well: iOS 10's start script for its chip also runs `bcm -Q`,
and the chip accepts both parts of the calibration.

**Camera service crash, 2026-12-28.** mediaserverd crashed in the camera plug-in's own thread (`isp_runloop_thread_fn`). CoreMedia frees
an object through slot 0x10 of its class table (`FigBaseObjectFinalize`); slot 0x0c, invalidate, is called only for the camera that
`FigDisposeVideoCaptureDevice` has registered. The plug-in had its cleanup in 0x0c and nothing in 0x10, so a camera that was only released
left its thread running on freed memory. A test program that releases a camera and reuses the memory crashed at once with the old plug-in
and passed six rounds with the new one on iPhone6,1. The plug-in is the same for every model. The owner checked it on
both: cameras, video and the torch work with it, without a new crash report. The rear camera of iPhone6,1 stays open, see above.

**Music from Finder, 2026-12-28.** Before Finder adds a song, it shakes hands with `fairplayd`, Apple's copy protection. iOS 6 starts that
service on iPhone5,1 only (`LimitLoadToHardware`), so the Mac logged "Failed to initialize grappa, err=-42551" and atc answered
`SyncFailed`, error 4. n0ir now takes the limit out of the job on every model. The first song arrived, the next two did not: with
`fairplayd` running from the start, the sync module `AirFair` also starts and asks the Mac for the rights to protected purchases. The Mac
refuses ("failed to create AirFair response (-42001)") and cancels the whole sync, although Finder lists the songs. During the first sync
`fairplayd` had been started by hand after the sync service, and no such request was made. n0ir now leaves the folder `AirFair.syncBundle`
out (`REMOVED` in `ios6.py`). Removing only the program inside it is not enough: `atc` stops with "Client plugins could not be loaded,
fatal error" if one module does not load. Why the Mac refuses is open; the device ID in the request's source is the right one. Confirmed
on iPhone6,1: songs were removed and added over two syncs, and the Mac only noted "failed to read AirFair request file". iPod7,1 works the
same way.

**Music crashed when Cover Flow closed, 2026-12-28.** For a song without a cover, iOS 6 turns a file into a picture buffer with
`IOSurfaceWrapClientImage`. That is request 8 in iOS 6 and 6 in iOS 10, and `IOSurfaceWrapClientMemory` is 9 and 7. These two were missing
among the renumbered requests, so the placeholder cover was empty and UIKit crashed on it (`CFGetTypeID` of nothing). With both edits
Apple's own code loads all four placeholders on iPhone6,1. After a restart Music no longer crashes on iPhone6,1.

**Covers showed as coloured noise, 2026-12-28.** iOS 6 keeps the two largest cover sizes in the pixel order of iPhone5,1's GPU (Morton
order: the bits of x and y take turns) and hands them over unchanged. Other GPUs read them row by row. `cover_stub.s` replaces that part
of MediaPlayer's `imageFromAlbumArtData:artworkInfo:`: it puts the pixels in rows and goes on as for ordinary pictures. In a test program
on iPhone6,1 all pixels of Apple's placeholder came out right. Confirmed in Music on iPhone6,1.

**Cameras, 2026-12-27.** The driver reports IMX164 (rear, module 0x18) and OV9762 (front, module 0x20) on the test unit. Modes and calibration
are in `tools/models/iPhone6,1/camera.h`. Units can also have IMX149 (rear) or OV9760 (front); see 2026-12-29 below.
On the test unit the rear sensor's data link is unreliable: the ISP reports "MIPI error" for a while, then none, with the same settings.
Without errors every start gave 30 frames in 2 s; with errors 0 to 30, and a stop can time out, after which the sensor may be missing for a
while. Ruled out: sensor mode, pixel format, link frequency, CPU load, screen brightness. The owner reports that the
camera works on iOS 12. The device tree's `sensor-type` (0x11, as in Sundance) made no difference.
Neither did the ISP's fast clock (method 34 of AppleH6CamIn), which Apple's plug-in always switches on for the A7; ours now does so, too.
In a failing phase the sensor still answers with its ID, but all 6 sensor modes, 4 link frequencies and both raw formats give 0 frames, while the
front camera gives 30 to 48 in 2 s before and after. The start order matches Apple's plug-in. The cause is open.
Also without effect in that phase: shaking the phone, Apple's frame-rate limits (0x208, 0x20a), its choice of link frequency (method 25), 3 s
without sensor power, both sensors powered at once. The driver's log (flags 0xa40) shows the same clock and power steps for both sensors.
After one more restart the rear camera gave 0 frames in 16 starts from the first one on, with Camera never opened; the front gave 16. On
2026-12-28, with the modem hidden, it is still the same: 0 frames in 10 starts, and 14 in each of the 20 starts of the front camera. The
rear camera of Sundance works on iPhone6,1 with the same firmware and calibration files, so our plug-in was compared with Apple's: iOS
10's own 64-bit `H6ISP.mediacapture`, run on the phone in the chroot of the shader compiler, gives the same. Rear: 0 frames in 12 starts
over 4 formats, all error counters 0, "Frame done timeout" from the ISP. Front: 61 to 90 frames in 3 s in between. So the plug-in is not
the cause. With the same kernel the camera gave pictures at times, so the unit's camera is the likely one; not proven.

**The rear camera fails under iOS 12 too, 2026-12-29.** The unit was erased and restored to iOS 12.5.8. The rear camera stayed black at
first, then worked: 12 photos without a fault, and shaking the phone hard changed nothing. Later the live picture was real in about a
fifth of the frame and even purple in the rest, which is how the ISP draws missing sensor data. Five seconds after that screenshot the
driver's `ISP_deInit` ended with a timeout (`0xE00002D6`) and the camera was switched on again. `Frame done timeout! frameCount = -1`, the
message known from iOS 10's kernel, was logged once as well. n0ir was not on the phone, so the fault is most likely in the camera, its
connector or its supply. Which one was not tested; another camera module would show it.

**Other sensors and a restart, 2026-12-29.** iOS 10.2.1's plug-in knows two rear sensors for iPhone6,1, IMX164 and IMX149, and two front
ones, OV9762 and OV9760. `camera.h` now has the modes, crops and calibration files of all four, chosen by the sensor the driver reports. IMX149
and OV9760 were not tried on a device. Under iOS 12 the tested unit's rear camera started to work when Camera stayed open for a while. So
the plug-in now watches a camera that is on: after 3 s without a picture it turns the ISP off and on and starts the camera again, for as long
as Camera is open. On iPhone6,1 the restart ran about 20 times in the first minute and a half. Sometimes the ISP no longer answered, and
after the next power-on it stayed off. The plug-in then closes the driver and tries again at once. The media service did not crash. After the 21st
restart the rear camera sent pictures: a steady live picture, focus, and a clean 3264x2448 photo. About 1,300 pictures later most of the
live picture turned pink, as under iOS 12, and then none came. The second restart after that brought the camera back. So the restart helps
this unit, but does not remove its fault. On iPod7,1, with the same code, the cameras,
a photo with flash and a video work, and the restart was never needed.

**AirPlay, 2026-12-29.** iPhone6,1 finds the receivers and connects to them, but playback stops at once. The log of iOS 6's own AirPlay
plug-in shows the reason: it asks for a pairing of its time (`/pair-setup`). A Mac with a current macOS answers `403 Forbidden`, an Apple TV
(3rd generation) with software 8.4.4 answers `470 Connection Authorization Required`. n0ir leaves AirPlay as it is. Older receivers were not
tried, and the log of iPod7,1 was not read.

The front camera works: live picture, photos and their direction, checked by the owner on 2026-12-28. It needs no turning, unlike the one
of iPod7,1. To check, once the rear camera gives pictures: its photos and the flash.

**Video, 2026-12-27.** Software, the same two plug-ins as on iPod7,1, and recordings are 720p. The A7's encoder driver has the name that iOS 6's
own `H264H4.videoencoder` looks for, so an edit keeps that one from registering ([more](research/system.md#video)). Recording with the front camera and playback
work, checked by the owner on 2026-12-28.

**Battery temperature, 2026-12-27.** The charger driver has no `Temperature`, so `n0ir_thermal` reads the sensor "PMU tbat" through backboardd.
The torch works, checked by the owner on 2026-12-28.

**Proximity sensor, 2026-12-28.** Works without any change. `n0ir_proximity` switched it on as a call does: the screen went dark at every
cover, and the recording has four near/far pairs. Uncovered, it stayed quiet for 65 s.
The first try showed "near" for 0.1 s, cause not known. A real call is not possible yet.

**Location, 2026-12-28.** Works, checked by the owner, with the tweaks MapsX and tlsfix installed; not tried without them. The position
comes from Wi-Fi networks: GPS is behind the modem.

### 7. Jailbreak

Installed over SSH on 2026-12-28: Cydia opens, a tweak works, no service crashed. Tweaks load after a restart too. Activator failed
once after one: `docs/research/jailbreak.md`, "Crashes that did not end SpringBoard". Removed with
`n0ir jailbreak --remove` the same day, with 10 more packages from Cydia on it: none of the 1094 added files is left, and all 25 replaced
ones are the originals again.
`n0ir_tweakfix` is now built per model, with `PROGRAM_PAGE_SIZE` from `model.h`.

| | iPod7,1 | iPhone6,1 |
|---|---|---|
| Move `__LINKEDIT` to a 16 KB boundary | yes | no: iOS 6's libraries fit 4 KB pages |
| Substrate's check of the segments | narrowed to `__LINKEDIT` | Substrate's own: it asks `getpagesize()`, which reads the page size of the running program |
| Substrate's hooks in memory, `/n0t`, 64-bit parts, missing signatures, `__DATA_CONST` | yes | yes: they come from the kernel's code and iOS 6, not from the page size |

Both kernels have the same code for memory, apart from the 16 KB patches. All kernel patches the jailbreak needs are among iPhone6,1's 29.

While the status is below `install`, `n0ir jailbreak` works only over SSH: the prepared installer cannot write.

### Battery gauge

2026-12-28. The gauge (TI bq27541 family) hangs on HDQ, and its driver `AppleHDQGasGaugeControl` only answers questions. On iOS 10 a
plug-in of backboardd asks and passes the level to `AppleARMPMUCharger`. iOS 6's plug-in for it does not do that here, so the level stayed
at the 100% the charger driver assumed at start (`CapacityEstimated`). `n0ir_gauge` does it now, every 20 seconds.

- Selector 8 of the gauge driver reads one register. It needs the entitlement `com.apple.gasgauge.user-access-device`.
- The charger driver takes the values as properties. With `CurrentCapacity` but without `TimeRemaining` it ignores them all and still
  returns success.
- Once it got a level, it no longer guesses: without the service the last one stays.
- `n0ir_gauge` without `-s` prints the values. The tested battery: 1289 of 1550 mAh after 1643 cycles.
- Seen on 2026-12-28 with sleep switched off: 98% to 91% in the first hour at about 63 mA, 1% after 17.5 hours, then rising on the charger.
- Not checked: what happens at 0%. `AtCriticalLevel` is not passed on.

### Deep sleep

The Touch ID sensor's driver hangs the kernel on the way to sleep, most likely because it waits for the Secure Enclave, which does not
run. The modem, which has no firmware, ends every sleep after less than a second. `hidden` in `n0ir/devices/iphone6_1.py` keeps the
drivers of both from loading.

How it was found, on 2026-12-28. Unplugged and locked, iPhone6,1 hung twice, was not on USB afterwards and needed a forced restart. The
log of the second time ends seconds after nothing prevented system sleep any more. With `SleepDisabled` set on `IOPMrootDomain` it wakes,
but never sleeps.

Read in the code and ruled out. The tested phone's LLB is iBoot-4513.270.14, the version in iOS 12.5.8:

- The hand-over to that LLB. Marker, wake signal, memory regions and locks are the same as in iOS 10.2.1's iBSS.
- ApplePMGR's wait for the Secure Enclave. N51AP's device tree has no `function-sep_sleep_prep`.

Started once without `debug=0x2014e`, so that a panic restarts the phone: it stayed black, and went to recovery mode when the cable was
plugged in. The storage controller then reported that no panic log was ever written (`PANICLOG not yet written`; the area is `disk3`, and
reading it needs the entitlement `com.apple.private.security.disk-device-access`).

After a normal start the phone hung within about 3 minutes of being locked and unplugged. Holding Power alone for 5 seconds did not
start it, so it had not switched off.

It hangs before it sleeps. A kernel without the "SUSP" mark (the copy at `0xfffffff007184df4`) cannot be resumed by the LLB, so Home should
start the phone from scratch. It stayed black. The first try, without `swd_panic=0`, ended in recovery mode by itself: the kernel's
sleep/wake watchdog panics when a change takes longer than 180 seconds (`swd_timeout`).

With entries hidden in the device tree, so that their drivers do not load:

| Hidden | Result |
|---|---|
| Modem and `usb-ehci0` | Hangs |
| Also Wi-Fi and `usb-ehci1` | Hangs |
| Also the Touch ID sensor, battery gauge, light sensor, video encoder and modem audio | Slept for 4 minutes and woke with Home |
| Only the Touch ID sensor | Slept 9 times in 6 minutes, 0.8 seconds each; the kernel gives `baseband` as the reason |
| The Touch ID sensor, modem and `usb-ehci0`: `n0ir boot` | Slept for 2 minutes 39 seconds and woke with Home |

**One night, 2026-12-28 to 29.** Unplugged and locked from about 23:50 to 9:54, no restart and no new crash report. The kernel's clock,
which stops in sleep, ran for 22 minutes of those 10 hours (`gIOLastWakeAbsTime`), so the phone slept 96% of the time. A charger prevents
idle sleep, so it was on battery for all but those 22 minutes at most. The gauge's raw level was 97 before, while charging, and 97 after,
at 4237 mV and -24 mA. It could have reached 100 before it was unplugged, so the night took 3 points at most.

**Late sleep, fixed 2026-12-29.** Two programs left a kernel message unanswered at each sleep, and the kernel waits up to 30 seconds for
an answer (`PM notification timeout`):

- `UserEventAgent`. Its plug-in `AppleHDQGasGauge` asks for sleep messages, cannot open the gauge and ends without taking the request
  back. The plug-in's thread no longer starts; `n0ir_gauge` reads the gauge.
- `powerd`. iOS 10's kernel sends it a last call (`0xe0024410`) before an idle sleep, which iOS 6 does not know. `powerd` now answers
  every sleep message. iPod7,1 had this timeout too.

Afterwards both slept without a timeout and woke with Home: iPhone6,1 62 seconds after it was locked, iPod7,1 after 75 seconds. What the
remaining minute is made of was not looked at.

### Later, or never

- **Calls and mobile data.** The modem needs firmware that Apple signs for that one phone, which sends its identifiers to Apple. iPhone6,1
  port has it registered on a network; calls, SMS and data are untested there.
- **Touch ID.** Needs Secure Enclave firmware signed for that one phone. A refused one makes it panic. [Sundance][sundance] has it working
  on iPhone6,1 ("few tries so far"): Apple still signs iOS 10.3.3 (14G60) for it. The request holds the phone's ECID and the SEP nonce of
  that start, so the firmware has to be fetched and restored within one start. After that `seputil` loads it at every start, once the home
  screen is up. It also needs a way through our AppleKeyStore stub, iOS 10's `biometrickitd`, and tweaks for unlocking and Settings.

Neither starts without the owner's explicit yes. Until then iPhone6,1 behaves like iPod7,1 with an earpiece, and says so before
installing.

## Rules for the phone

- Nothing is written before step 5, and step 5 asks first.
- The phone must be one that can be erased. iOS 12 can be put back with Finder, or iTunes on Windows.
- It must not be the only phone for calls: calls will not work.
- No passwords or accounts that matter. As on iPod7,1, saved passwords are not protected by the hardware.

## Using the iPhone6,1 port's code

It is GPL-2.0, based on Skeuse like n0ir. n0ir's own files say "2.0 or later". A file taken from it keeps its license and the author's
name, and that changes the terms of the whole program. So: prefer its findings, credit them, and write our own code. Ask the author before
taking whole files.

Its patches are moved over from the SE's kernel as blocks. n0ir searches instead, so the two can check each other.

## iPod touch 7

Nobody here has one, so this waits for somebody who does. Written down because it was asked.

It has the iPhone 7's A10, which can run 32-bit programs, but iOS 10 never existed for it: it came with iOS 12. An iPhone 7's iOS 10 kernel
might start on it, because the chip's own drivers are the same. What stands in the way:

- iOS 10 drivers read a device tree. iPod7,1's own is from iOS 12 and may describe parts in ways they do not understand. iPhone6,1's
  describes parts iPod7,1 does not have.
- No iOS 10 firmware exists for its touch controller, Wi-Fi and Bluetooth, unless the iPhone 7 uses the same parts.
- The A10 checks in hardware that kernel code does not change after the start. n0ir changes it before, so this should not matter.

A first check would only compare the two device trees, and needs no device.

[sundance]: https://github.com/RosemGuy/Sundance
