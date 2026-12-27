# Kernel

The host is iOS 10.2.1 (14D27, `xnu-3789.42.2`) for the iPod7,1. It has every driver for this iPod and still runs 32-bit programs.
Skeuse uses the same build on the iPhone SE (A9), so most of its patches carry over: the XNU core is the same code, shifted by a
constant 0xd180. The iPod's kernel extensions sit elsewhere (IOHIDFamily +0x8c000, IOMobileFramebuffer +0x424000, IOSurface
+0x1f9000), and a few differ.

Addresses below are for the iPod's 14D27 kernel. The code never uses them: `n0ir/kernel/patches.py` finds each place by its
instructions and checks every word it replaces. `n0ir kernel <file>` lists what it finds in a decompressed kernel.

## Patches

Mounting and code signing:

| Patch | Effect |
|---|---|
| `amfi_get_out_of_my_way`, `cs_enforcement_disable` | both always on |
| `root_mount_rw` | `/` can be mounted writable |
| `csops_bypass`, `cs_kill_bypass`, `machfile_cs_hdr` | unsigned and changed iOS 6 programs run |
| `sandbox_seatbelt` | the sandbox profile lookup succeeds for iOS 6 programs |
| `amfi_inherit_ipc_ports` | a program keeps its Mach ports across `exec`; Cydia needs it |
| `file_protection_accept` | file protection classes are accepted and ignored |

iOS 6's system interface:

| Patch | Effect |
|---|---|
| `exec_fat_imgact` | picks the 32-bit part of a program that has several |
| `posix_spawn_compat` | accepts the shorter 32-bit descriptor |
| `bsdthread_register_legacy`, `pthread_t_offset` | the old thread setup: 6 arguments, offset 0 instead of 0x3000 |
| `gettimeofday_compat` | ignores the third argument iOS 10 added |
| `commpage_mirror` | commpage at 0xffff1000 instead of 0xffff4000 |
| `shared_region_base_arm`, `shared_region_map_bypass` | shared cache at 0x30000000, without the owner and signature checks |
| `load_machfile_resid`, `mmap_fourk`, `mprotect_compat`, `ustk_align` | 4 KB alignment on a 16 KB kernel |
| `madvise_inner` | see [below](#memory-given-back-in-4-kb-steps) |
| `apple0_exec_path` | removes the `executable_path=` prefix that breaks `mainBundle` |
| `iokit_mig_props_xml` | IOKit property requests in iOS 6's XML form |
| `chroot_shared_region` | a process in a chroot can map a shared cache; needed by the [shader compiler](gpu.md) |

Drivers:

| Patch | Effect |
|---|---|
| `applekeystore_sepless` | answers the keystore requests iOS 6 makes, without the Secure Enclave |
| `hid_user_access`, `hid_event_format` | iOS 6 may open the buttons and sensors, and gets events in its own layout, without the flag that silences the lock sound |
| `iomfb_compat`, `iomfb_scanout` | display requests in iOS 6's sizes |
| `iosurface_smethods`, `iosurface_sendright`, `iosurface_planes`, `iosurface_scaler` | the same for picture buffers |
| `battery_smooth` | the battery level moves by at most 1% a minute, see [below](#battery-level) |
| `apple80211_ios6` | the same for Wi-Fi (17 edits and 138 words of added code) |

Added code goes into the zero padding at the end of `__TEXT_EXEC`, about 0x3a00 bytes.

## 4 KB pages on a 16 KB kernel

The A8's kernel maps memory in 16 KB pages; iOS 6 was built for 4 KB.

- `mmap_fourk` sends 4 KB file mappings through the kernel's own 4 KB pager. This is Skeuse's code moved as a block: 128 words are
  unchanged, and all 37 branches were checked against the SE's kernel.
- The commpage on the A8 is a single 4 KB page. Skeuse maps it at 0xffff0000 and shifts the content by 0x1000. On the A8 that leaves
  0xffff1000 unmapped, and the shift runs into the 64-bit commpage next to it. Mapping it at 0xffff1000 directly works.
- What this means for iOS 6's files is in [system.md](system.md#16-kb-pages).

### Memory given back in 4 KB steps

iOS 6's `malloc` tells the kernel with `madvise` which 4 KB blocks it no longer needs. The kernel rounded each request outward to 16 KB and
marked up to 12 KB of live data as free with it. When memory runs short, marked pages are reused and read as zeros. This is the likely cause
of networkd, fseventsd and configd breaking within one minute; configd hung holding its malloc lock, and apps that asked for the network state
were killed at start. `madvise_inner` rounds inward instead. With it, a test that uses up the memory gets whole pages reclaimed and loses none
of the live blocks next to them.

`munmap` refuses such requests, so `realloc` is safe. `vm_deallocate` also rounds outward; `malloc` was not seen to depend on it.

## Keystore

iOS 6 asks AppleKeyStore for the lock state and to wrap keychain keys. On the A8 those requests go to the Secure Enclave, which has no
firmware loaded here. They never return, and with them hang securityd, lockdownd, backboardd and SpringBoard.

`applekeystore_sepless` is Skeuse's p27, 35 words. It answers selectors 0, 1 and 22 with success, 7 with 4, 17 with 3 (no passcode) and
23 with a fixed keybag ID. Everything else gets `kIOReturnBadArgument`.

The hook goes at the start of `AppleKeyStoreUserClient::externalMethod` (0xfffffff006a69b00, vtable 0xfffffff006f89210, slot 0x538).
A function in AppleOscar, 0xfffffff006a7cbfc, starts with the same ten words. The patch therefore also checks which extension it is in.

Selectors 10 and 11 wrap and unwrap keys. They fail in the kernel, so the keychain cannot store anything unless `n0ir_keywrap` answers
them in securityd. It uses AES-256 key wrap (RFC 3394) under a random key file. Skeuse uses one fixed key for everyone; n0ir does not.

`IOAESAccelerator` from a program: key 0x3e9 works; 0x3e8, 0x7d0 and 0x835 are refused; 0x7d1 is unsupported; **0x7d2 hangs the iPod**.

## Display and picture buffers

- iOS 6 asks for a 0x548-byte answer when it locks an IOSurface, iOS 10 gives 0x3c8 and refuses other sizes. Drawing then fails without
  a message and the screen stays black. Fixed twice: `iomfb_scanout` relaxes the check, and the shared cache asks for 0x3c8.
- `IOSurfaceSendRight` has the same problem. Without `iosurface_sendright` no program can open a picture another one sends, and the
  animation for closing an app is skipped.
- A plane takes 0x1c bytes in iOS 10's list and 0x28 in iOS 6's. `iosurface_planes` converts them for camera and video.
- **Leave `iomfb_pa` alone.** The first half of Skeuse's p26 forces this flag (`AppleH7DisplayPipe`, `this+0x9114`). The display then
  reads from the buffer's physical address. On the iPod, buffers are not contiguous, and everything that moves turns to coloured noise.

## Battery level

The iPod has no gas gauge. `AppleARMPMUCharger` reads the voltage and looks the level up in a table, where 3 mV are 1% around the middle.
A worn battery gives way much more than that: one busy moment took 56 mV and 6%, and plugging in added 128 mV and 10%. The driver has a
limiter for this but skips it without a gauge (`pmu-measured`). `battery_smooth` sends the level through it: at most 1% a minute, only
down on battery and only up with the charger. In the first two minutes after a start the level follows the measurement.

The driver also took its first level from iBoot's `boot-voltage`. After a DFU start that was 65535, which counted as 100%, and the iPod
started at 99% instead of about 60%. The patch makes the driver measure instead.

The level is still a guess from the voltage. A worn battery can switch the iPod off above 0%, because that depends on the voltage itself.

## Boot arguments

`debug=0x2014e` makes a kernel panic wait for a debugger: black screen, still visible on USB, no SSH. Without it, the iPod restarts into
recovery mode. `-v` and iOS 6 draw to the same screen, so the console covers the interface.

## Not in the kernel, or not needed

- iOS 10's `stack_snapshot` (system call 365) is gone; a program that calls it is killed with SIGSYS.
- `setreuid(user, user)` cannot be undone, not even with root as the saved user.
- launchd's `WatchPaths` never fires.
- Code cannot be mapped from `/private/var` (`file-map-executable` is denied by platform policy).
- HFS trims all free space at each mount. Skipping that made no difference to the start.
- The patches of ipodtouch6-ios13 add this iPod's drivers to a kernel that lacks them. 10.2.1 has them all.
