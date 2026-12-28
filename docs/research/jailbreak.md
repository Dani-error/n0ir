# Jailbreak

The patched kernel already runs unsigned code. The jailbreak adds Cydia 1.1.30, Cydia Substrate 0.9.6301 and the 30 packages they need, all
from Saurik's server, with their hashes in `n0ir/data/jailbreak.txt`.

The packages are unpacked on the computer and entered in dpkg's database as installed. None of their setup programs run: they would move folders
to `/var/stash`, where this kernel maps no code, and put Substrate into launchd. What gets replaced is kept in
`/var/root/n0ir_jailbreak/old.tar`. After removal, 53,614 entries were compared, and only folder dates differed.

## Loading tweaks

| Where | How |
|---|---|
| SpringBoard | `DYLD_INSERT_LIBRARIES` in its launchd job |
| Apps | `BKGuardMallocAlways` in `com.apple.backboardd` makes backboardd insert `/usr/lib/libgmalloc.dylib`. iOS 6 does not have that file, so ours is there |
| Services | `/etc/launchd.conf` |

The inserted library is `n0ir_tweaks`. It loads Substrate only if a tweak's filter names the program or a framework it has loaded, and only
if the kernel was not started with `n0ir_no_tweaks=1`. Substrate is never inserted directly: if a tweak then removed it, dyld would kill
every program that asks for it. For the same reason, removing the jailbreak clears `launchd.conf` before it deletes the library.

`launchctl` reads `launchd.conf` first and empties `/tmp` afterwards. The `setenv` in it makes launchd create `/var/tmp/launchd/sock`, once,
so the cleanup deleted it. `launchctl load` then failed until the next start (`Socket is not connected`, but exit code 0), and services from
packages such as OpenSSH did not come up. `n0ir_tweakfix --keep-socket` moves the folder to `/var/db` in between.

The variable is removed from services without tweaks, because the 64-bit shader compiler cannot start with a 32-bit library.

Icons are drawn once by `lsd` and kept in `Library/Caches/com.apple.IconsCache`. When tweaks were on at the last start and are off now, or the
other way round, `n0ir_tweaks` deletes them so that they are drawn again.

## Crashes that did not end SpringBoard

Substrate's handler in SpringBoard notes the crash for safe mode and raises the signal again. It relies on `SA_RESETHAND` (flags `0x44`) to
have removed the handler. The kernel ignores that flag for `SIGILL` and `SIGTRAP`, so the handler ran forever and opened its marker file each
time without closing it. All 256 files SpringBoard may open were used up: Activator could not save, icons were missing, and a screenshot ended
in an exception. `n0ir_tweaks` now removes the handler before it runs.

| Test program with Substrate's flags, iPhone6,1 | Before | Now |
|---|---|---|
| `SIGSEGV` | ends | ends |
| `SIGILL` | handler runs again and again | ends |
| `SIGTRAP` | handler runs again and again | ends |

Open: the fault behind it, seen once on 2026-12-28, 4 s after SpringBoard started, in libxpc while it kept a connection for an incoming
message (`0x393a0624`). No crash log was saved: iOS 6 stops at a fixed number of them, and that was reached.

## Apps that start through a script

Some apps are a bash script that ends in `exec` of the real program. backboardd holds each app's task name and takes its death for the app's end. On iOS 6
`exec` keeps the task, on iOS 10's kernel it makes a new one, so the app was closed at once, without a crash log. In backboardd, `n0ir_tweaks`
replaces `task_name_for_pid`: it returns a port that dies when the process exits.

iOS 6 also closes an app that goes to the background while it has a file outside its container locked (`dead10cc`). Cydia (`metadata.cb0`)
does, so it starts again when reopened. This looks like iOS 6's own rule and was left alone; it was not compared with a stock iOS 6 device.

## Converting old tweaks

Tweaks from 2013 have 4 KB segments, which end in SIGBUS here. `n0ir_tweakfix` moves `__LINKEDIT` to a 16 KB boundary and recomputes the
page hashes in the signature. It runs as a service and waits on the folders with `kqueue`.

This step and the edit of Substrate's loader are only for 16 KB pages (iPod7,1). On iPhone6,1, with 4 KB pages, both are left out.

It also changes:

- **Substrate's loader**, which refuses such tweaks. It now checks only `__LINKEDIT`, so an unconverted tweak is skipped.
- **Programs with a 32-bit and an arm64 part.** The kernel picks arm64 and kills them. The arm64 part is relabelled.
- **Programs without a signature**, which the kernel kills (SBSettings). They get an ad hoc one. Libraries load without.
- **Libraries made for iOS 7 and later** (Cephei). Their Objective-C lists are in `__DATA_CONST`, but iOS 6 reads only `__DATA`, so their first
  message is an "unrecognized selector". In SpringBoard that is a crash at every start. The segment is renamed. They may still use
  things iOS 6 does not have.
- **Substrate's hooks.** To change a code page, Substrate writes a library to disk, loads it and deletes it. At a start, dozens of services
  do that at once, and a file on `/` took up to 900 ms. The routine (armv7, 0x12760, 114 bytes) is replaced with one that uses `vm_remap`.
  30 hooks went from 105 to 2.5 ms, and SpringBoard is up 11 s after the kernel instead of about 30.

A package's `preinst` runs before the conversion, so one with an arm64 part is still killed. None is known.

## dpkg

- Every file n0ir made or changed has a **diversion**. A package's own copy goes to `<name>.cydia`. dpkg compares paths as written, so `/etc`
  and `/private/etc` are both listed.
- `n0ir/data/dpkg_guard.sh` stands in front of dpkg. It refuses to install or remove `cydia` and `mobilesubstrate`, and runs the conversion
  between unpacking and setup.
- `uname -p` says "unknown" on the A8, and Cydia then registers no iOS version. A script answers "arm".
- Cydia asks for a reboot when `/etc/notify.conf` changes. On a tethered device that ends in recovery mode, so the path is edited to one that does
  not exist. A package that asks for a reboot itself still gets it.
- `/.cydia_no_stash` is Cydia's own switch against moving folders.

## Certificates

iOS 6's list is from 2013. The computer's current roots are added to `/var/Keychains/TrustStore.sqlite3`. cydia.saurik.com, github.com and
www.apple.com then open; expired and self-signed test sites are still refused.

## Tested

RocketBootstrap, AppList, libhide, SBUtils, WeeLoader, IconSupport, libstatusbar, Flipswitch, Activator, Action Menu, WinterBoard, IconBundles,
TLS Fix, AppStoreFix, MapsX and WeatherX load together. Confirmed by using them: Activator, Action Menu, WinterBoard, IconBundles, AppStoreFix,
MapsX and WeatherX.

Not tested: adding the jailbreak through DFU mode on a real device, and packages that bring their own launch daemons with `--no-tweaks` (the
option does not stop those).
