# Plan: more than one device

Steps 1 to 3 are done. This is a plan for changing n0ir from "iOS 6 on the iPod touch 6G" into a tool where a device, a kernel
and a system are separate parts. The first new device is the iPhone 5s.

Facts marked **5s port** come from reading [RosemGuy/ios6-iphone5s](https://github.com/RosemGuy/ios6-iphone5s) at its state of
2026-12-25. Nobody has checked them with n0ir yet.

## Goal

1. A new device is a new profile plus its own drivers, not changes all over the code.
2. The iPod touch 6G build stays byte for byte the same.
3. n0ir never erases a device whose port is not ready.

Any device in the range below is welcome once somebody can test it: the maintainer, or whoever sends the port. See
[CONTRIBUTING.md](../CONTRIBUTING.md).

Not a goal for now: iOS 7 or later as the system, and other kernels than iOS 10.2.1 (14D27). The profiles leave room for them.

## Range

| | |
|---|---|
| Chip | A7 to A10. iOS 6 is 32-bit; A11 and later cannot run that |
| Kernel | iOS 10, the last one that runs 32-bit programs |
| System | iOS 6.1.4 for the iPhone 5 (10B350) |

## The iPhone 5s next to the iPod

The test phone is an A1533, iPhone6,1. It may be erased.

| | iPod touch 6G | iPhone 5s | What it means |
|---|---|---|---|
| Model | iPod7,1, N102AP | iPhone6,1 N51AP | the model the 5s port was tested on. iPhone6,2 waits for somebody who has one |
| Chip | A8, 0x7000 | A7, 0x8960 | own bootloader keys and boot ticket (`IM4M7`) |
| Kernel | 14D27 | 14D27 | same source, other addresses |
| System | 10B350 | 10B350 | most edits to iOS 6 are shared |
| Pages | 16 KB | 4 KB kernel; 32-bit programs get 16 KB unless told otherwise | see below |
| Screen | 640x1136 | 640x1136 | nothing to do |
| GPU | GX6450, `AGXGLDriver` | G6430, `AGXGLDriver` | same method, other library set |
| Wi-Fi | BCM4345 | older driver | 5s port: Apple's own iOS 10 loader works |
| Bluetooth | BCM4345B0 | BCM43342A1 | other firmware and script |
| Camera | `adc-athena`, IMX229 and IMX190 | `adc-athena`, IMX164 or IMX149 and OV9760 or OV9762 | same plug-in, other sensor tables |
| Motion | M8 | M7 | not tested in the 5s port |
| Video | software | the A7's own decoder works | software first, hardware later |
| Only on the 5s | | modem, Touch ID, earpiece, vibration, proximity sensor | last, see below |

### Pages

The boot-args `radar_20804515=0 -use_hwpagesize` give 32-bit programs 4 KB pages on the 5s (**5s port**). iOS 6 was built for that. So
these are probably not needed there, and some would do damage:

- kernel: `mmap_fourk`, `mprotect_compat`, `ustk_align`, `load_machfile_resid`, `machfile_cs_hdr`, `madvise_inner`
- the realigned plug-ins in `ios6_realign16k.txt`
- the 16 KB edits in the shared cache (libobjc and CoreData trampolines, QuartzCore, JavaScriptCore). With JavaScriptCore's left in, apps
  crashed at random.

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

**System edits.** Every entry in `ios6_10B350.json` gets one label: `all`, `pages-16k` or `device`. Entries without a note have to be
understood first.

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
| `targets.py`, `keys.py`, the iPod's names in `sources.py` and `install.py` | device profile: done |
| constants and `_add_*` in `ios6.py` | parts, with values from the profile: done |
| `IPHONE_ONLY` and `ipod_capabilities` in `ios6.py` | iPod profile. The 5s keeps the iPhone's capabilities: done |
| `ALL_PATCHES` in `kernel/patches.py` | a list per kernel in `kernel/known.py`: done |
| `work/` | `work/<product type>/` for built files. Firmware stays shared, and an existing iPod `work/` keeps working |
| `ios6_helpers` | shared programs once, plus one folder per device |
| `gpt`, `hfs`, `agent`, `usbmux`, `dfu`, `checkm8`, `sign`, `jailbreak` | stay; only texts and checks change |

## Steps

Each step ends in something that can be checked. The iPod is tested again after step 1.

### 1. Separate the iPod: done

Everything about the iPod is in `n0ir/devices/ipod7_1.py`, and its hardware is a list of parts from `n0ir/parts/`. A status below what a
command needs stops it, a kernel of another device is refused, and two parts cannot write the same file.

`tools/python/checksums.py` printed the same total before and after, on a Mac and with `N0IR_PORTABLE=1`, which builds the way Linux does.
After merging main on 2026-12-26 both branches made the same 54,710 entries and boot images.
The iPod started with this version on the same day, from an Intel Mac. Not checked: a build on a real Linux computer.

Left for the first new device, because only a second one shows what is right:

- `ios6_10B350.json`: the 6 edits for the iPod's model have `"only": "iPod7,1"`. The others still have to be split into those for every
  device and those for 16 KB pages. Until then `load_edits` gives them to every device.
- choosing the device (`DEVICE` in `install.py` is the iPod), its own boot-args, and `work/<product type>/`
- building the iPod programs per device

### 2. Make the kernel patches strict: done

`n0ir/kernel/known.py` lists every kernel with the address of each patch, and the patches it must not get. `n0ir prepare` refuses a kernel
that is unknown or has a patch missing or moved. `n0ir kernel <file>` shows the comparison. The iPod's kernel did not change.

### 3. Look at the 5s kernel: done

Checked on 2026-12-26 with the kernel from Apple's iOS 10.2.1 for the iPhone6,1. Nothing was started with it.

| Of 35 patches | |
|---|---|
| 32 | found at once, with the same instructions as on the iPod |
| 2 | found after a fix: `hid_user_access` and `amfi_inherit_ipc_ports` looked for a distance that is different in every kernel |
| 1 | not found: `mmap_fourk`, which only a 16 KB kernel needs |

- The 6 patches for 16 KB pages stay off, so the 5s gets 29.
- All 82 branches in the added code end in real code. No added code carries an address of the iPod's kernel.
- The commpage patch is at the address the 5s port changes by hand (0x70cb73c). The keystore patch enters the function the 5s port changes
  from its outer end, through the table the driver is called by.
- Both boot-args for 4 KB pages exist in this kernel.

What this does not show: whether the patched kernel starts. The camera, GPU and Wi-Fi drivers were not looked at.

### 4. Start the 5s from memory

Status `ram`. First n0ir's installer, which reads the storage and shows the screen without writing. Then iOS 6's kernel start with the
text console.

Done when `n0ir install --test` passes on the phone, and the phone still starts its own iOS afterwards.

### 5. First install

Status `install`. **Erases the phone.** Software drawing, as it needs no driver.

Order: starts to the home screen, USB, touch, sound, Wi-Fi. The storage driver allows writing only with the boot-arg
`nand-enable-reformat` (**5s port**, with an iOS 12 ramdisk). n0ir's installer already sets it for the iPod.

Done when the phone starts twice in a row and connects to Wi-Fi.

### 6. The rest of the hardware

One at a time, each with its own test: GPU, Bluetooth, camera and flash, motion, location, video, vibration, proximity sensor.

### 7. Jailbreak

Mostly shared. `n0ir_tweakfix` changes old tweaks for 16 KB pages, which would be wrong on the 5s, so it has to follow the page size.

### Later, or never

- **Calls and mobile data.** The modem needs firmware that Apple signs for that one phone, which sends its identifiers to Apple. The 5s
  port has it registered on a network; calls, SMS and data are untested there.
- **Touch ID.** Needs Secure Enclave firmware signed for that one phone. A refused one makes it panic.

Neither starts without the owner's explicit yes. Until then the 5s behaves like an iPod touch with an earpiece, and says so before
installing.

## Rules for the phone

- Nothing is written before step 5, and step 5 asks first.
- The phone must be one that can be erased. iOS 12 can be put back with Finder, or iTunes on Windows.
- It must not be the only phone for calls: calls will not work.
- No passwords or accounts that matter. As on the iPod, saved passwords are not protected by the hardware.

## Using the 5s port's code

It is GPL-2.0, based on Skeuse like n0ir. n0ir's own files say "2.0 or later". A file taken from it keeps its license and the author's
name, and that changes the terms of the whole program. So: prefer its findings, credit them, and write our own code. Ask the author before
taking whole files.

Its patches are moved over from the SE's kernel as blocks. n0ir searches instead, so the two can check each other.

## iPod touch 7

Nobody here has one, so this waits for somebody who does. Written down because it was asked.

It has the iPhone 7's A10, which can run 32-bit programs, but iOS 10 never existed for it: it came with iOS 12. An iPhone 7's iOS 10 kernel
might start on it, because the chip's own drivers are the same. What stands in the way:

- iOS 10 drivers read a device tree. The iPod's own is from iOS 12 and may describe parts in ways they do not understand. The iPhone's
  describes parts the iPod does not have.
- No iOS 10 firmware exists for its touch controller, Wi-Fi and Bluetooth, unless the iPhone 7 uses the same parts.
- The A10 checks in hardware that kernel code does not change after the start. n0ir changes it before, so this should not matter.

A first check would only compare the two device trees, and needs no device.
