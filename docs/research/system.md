# System

iOS 6.1.4 (10B350) for the iPhone5,1, the last armv7s build with a 640x1136 screen. `n0ir/data/ios6_10B350.json` lists every edited
byte, `n0ir/ios6.py` and `n0ir/parts/` everything that is added, replaced or left out. File offsets below are for `dyld_shared_cache_armv7s`.

## 16 KB pages

**Shared cache.** The third mapping, `__LINKEDIT`, starts on a 4 KB boundary. It is moved up to the next 16 KB boundary, and the
writable mapping before it grows to fill the gap. Moving it down instead makes live data read-only.

**dyld.** Three edits (0xcb76, 0xcc8a, 0xdbc4) keep write access on segments that share a 16 KB page with another one.

**Plug-ins.** 107 libraries outside the cache have `__LINKEDIT` below 0x4000. Loading one ends in SIGBUS, which shows up far away:
SpringBoard froze because it waited for configd, which waited for mDNSResponder, which died on `WiFiD2DPlugin`. `realign_linkedit_16k`
moves the segment. The list is `n0ir/data/ios6_realign16k.txt`.

## iPod7,1 is not in iOS 6's lists

iOS 6 knows no `N102AP`. Several parts look the model up, some by its first letters only.

| Part | Without a fix | Fix |
|---|---|---|
| SpringBoard | exits: "Couldn't determine configuration for N102AP" | `N102AP.plist`, from iPhone5,1's without the phone features |
| USB | the Mac never sees iPod7,1 | `stdMuxPTPEthValIDA` in `USBDeviceConfiguration.plist`, a copy of `standardMuxOnly` |
| `VirtualAudio.plugin` | speaker only | entry `N78` (iPod5,1) becomes `N10` |
| CoreMotion | no gyroscope or device motion | same |
| CoreLocation, `locationd` | no position and no error | same, in both |
| Touch | wrong calibration | `N102.mtprops` from iOS 10, with `DisablePowerForUILock` |

The result matches iPod5,1's own capability file except for `gas-gauge-battery`, kept for the battery percentage.

`PLIsSpringboard()` goes by the process name. Do not rename the SpringBoard binary: the camera then aborts it.

## Firmware for the chips

- **Wi-Fi:** BCM4345 B1, module CORO, vendor u. iOS 6's loader speaks an older protocol; `n0ir_wifiloader` sends iOS 10's
  `C-4345__s-B1` files.
- **Bluetooth:** iOS 6's BlueTool runs scripts named after the product ID in the device tree, and has none for iPod7,1. The firmware is
  cut out of iOS 10's BlueTool ("BCM4345B0 Bacchus USI", 0x39af64, 88139 bytes). A device with a Murata or TDK module would need that
  maker's firmware (`BT_MODULE`).
- **Motion:** the M8 starts empty. Its driver names the file it wants in `AppleOscarFirmware`, and `n0ir_oscar` sends it.

## Camera

`n0ir_h6isp.c` is Skeuse's plug-in for `AppleH6CamIn`, changed for iPod7,1: firmware `adc-athena`, rear sensor IMX229 (0x229, module
0x11, calibration 8521), front IMX190 (0x190, module 0x17, calibration 1421). It tells iOS 6 that they are iPhone5,1's sensors.

- After `StopCamera`, send `0x0104 ReturnAllUnusedBuffers` and wait for every buffer. Otherwise the next session writes a large picture
  into a small buffer, and the kernel panics.
- LED: `0x0603 {channel, level 1..6}` on, `0x0602 {channel}` off.
- iOS 6 decides about automatic flash from each frame's `SNR`: it fires at 15 dB or less, and a missing value counts as 0. The plug-in
  derives one from the brightness.
- Converting NV12 to BGRA one pixel at a time limited video to 17 fps. With NEON it takes 4 ms a frame.

**Torch without a camera.** iOS 6 first caps the light by `OSThermalNotificationCurrentLevel()`, which is -1 until something fills the
thermal table, and the light silently stays off. `n0ir_thermal` fills it. The states 1 to 9 of that table are limits, not levels:
set to 0, they bring up the temperature warning. The LED also needs the sensor powered (`ISP_EnableSensorPower(channel, 1, 1)`).

## Video

iOS 6's H.264 plug-ins need iPhone5,1's video hardware. Both are replaced behind the same interface.

| | Speed on iPod7,1, 720p |
|---|---|
| x264 (ultrafast, baseline, two threads) | 9 ms a frame while the camera runs |
| FFmpeg's decoder | 1.7 ms a frame |

Neither uses the chip's video hardware. Recordings are 720p to leave the processor time for the camera.

On iPhone6,1 iOS 6 brings a second H.264 encoder, `H264H4.videoencoder` in the shared cache. It registers when the kernel has an
`AppleVXE380Driver`; the A7's has, the A8's has not. iOS 10's driver lets it open, but its requests have other sizes than the driver takes
(0x490 bytes for a call that takes 4). iOS 6 rates both encoders the same and asks only one, so an edit keeps Apple's from registering.
This comes from reading the code of both; no recording was tried without the edit.

[Sundance](https://github.com/RosemGuy/Sundance) runs iOS 10's own encoder plug-in on that driver: 720p works, 1080p hangs iPhone6,1, cause open.

VideoToolbox rejects every property that is missing from `CopySupportedPropertyDictionary` (-12900), the bitrate included.

## CPU speed

Above 25 fps on screen, `AppleT7000CLPC` stops following the CPU load. It goes by the frame rate and by hints that only newer programs
give, so iOS 6 stays slow exactly while something moves. Encoding one video frame:

| | |
|---|---|
| stock | 49 ms |
| `UIRunningThresholdFPS` at 1000 | 16 ms |
| `QoSWeightTier0` raised | 49 ms |

`n0ir_clpc` sets the first at every start. Measuring over SSH misses the effect, because the screen is still.

## Passcode

The keystore always answers "no passcode". Every program reads the state from `MKBGetDeviceLockState`, so five functions of MobileKeyBag
are replaced in the shared cache (0x554b2dc, 0x554b34c, 0x554df90) and call `n0ir_passcode.dylib`. It asks `n0ir_passcoded`, which keeps a
salted PBKDF2 hash in `/private/var/db/n0ir_passcode`. Nothing is encrypted with it. If the library cannot load, the answer is
"no passcode", so iPod7,1 can never lock itself for good.

## Smaller edits

- **Black screen, a matter of timing.** SpringBoard asks misd, misd resolves `localhost` through mDNSResponder, that waits for wifid,
  and wifid asks misd. The name comes from the FTP proxy's launchd job, which now says `127.0.0.1`.
- **Weather** has the entitlement `container-required`. iOS 10 asks a service iOS 6 does not have and kills the app. The entitlement is
  renamed and its hash in the signature corrected. WebViewService has it too and is left alone, because it shows web pages.
- **lockbot** uses `setreuid(501, 0)` instead of `(501, 501)`. Without that, only the first few connections from a Mac work.
- **installd** takes the processor type from the kernel, which says arm64, and refused every 32-bit app with `IncorrectArchitecture`
  ("MobileInstallation error -1"). It now looks for armv7s and older. An app with a 32-bit and an arm64 part runs the 32-bit one.
- **Push notifications** need a certificate from a real activation, so they do not work. SpringBoard showed "Connect to iTunes to Use Push
  Notifications" to the app in front; some games ask again after every OK, without end. The alert is skipped, as iOS does for background apps.
- **New apps without an icon**: "app registered" can reach SpringBoard before notifyd has passed on that the app list changed. SpringBoard
  then reads its old copy, logs `No path in dictionary` and shows no icon until a respring. The lookup now waits 250 ms first.
- **Deleting an app** froze the screen. After a tap on the X, SpringBoard asks `librariand` whether the app has documents in iCloud and
  waits without a limit on its main thread. No answer comes, so it now goes straight to the usual question.
- **lsd** runs as mobile and saves the apps' identifiers in `/private/var/db/lsd`. An install now sets the owners of Apple's image
  there too; with root as the owner nothing was saved.
- **ReportCrash:** the two calls to `stack_snapshot` report failure instead of ending it.
- **lockdownd** reports iPod7,1 as activated (0x1aeae).
- **SpringBoard's** `ThrottleInterval` is 1 instead of 5. Something starts it before backboardd is ready, backboardd stops it, and
  launchd made it wait 5 s.
- **Left out:** `cc_fips_test`, which fails and stops the boot; `ubd`, which spins without a network; `itdbprep`, `lskdrl` and `nfsconf`,
  which only fail; `obliteration`, which would reformat the data volume; and both software update services.

## Location

`gs-loc.apple.com` still answers, but wants TLS 1.2 with ECDHE, which iOS 6 does not have. A tweak such as TLS Fix adds it. With that,
Wi-Fi positioning found iPod7,1 to within 65 m.

## Storage

iOS 6 needs two HFS+ partitions in place of iOS 12's single APFS container. Entry 0 (`disk0s1`) is the data volume, and entry 1
(`disk0s2`) is the 3 GB system volume, which comes first on the storage. The backup table is written before the main one.

## Known problems

- Seen once each and not explained: a crash in Settings > Keyboard, one in mediaserverd's sound player, one in Photos, one in `kbd`.
- One night with the screen off and Wi-Fi on used 32 of 1073 mAh in 7.5 hours. Battery life in use has not been measured properly.
- HTTPS sites that want ciphers iOS 6 lacks do not open, even with current certificates.
