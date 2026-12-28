# iPhone6,1

iPhone 5s, 2013

| | |
|---|---|
| Model numbers | A1453, A1533. The other iPhone 5s models are `iPhone6,2`, which is not supported |
| Chip, board | Apple A7 (S5L8960), N51AP |
| Shipped with | iOS 7 |
| Last iOS from Apple | iOS 12 |
| Tested by | the maintainer, on one A1533 |

> **No calls, emergency calls included.** The modem does not start. Do not use your only phone.

## What works

- Interface drawn by the GPU, touch, rotation, buttons, ringer switch, vibration
- Wi-Fi, Bluetooth with AirPods and their microphone, speaker, earpiece, microphone, headphones with a cable
- Front camera, video recording (720p) and playback, torch
- Compass, proximity sensor, automatic brightness
- Location over Wi-Fi, tested with the tweak tlsfix
- Finder shows the device and its details
- Battery level, read from the battery's own gauge, and charging
- Deep sleep, waking with the Home button
- The passcode lock, Setup
- Cydia and tweaks, and removing them again

## What does not

- Calls, SMS, mobile data, GPS and Personal Hotspot. The modem needs firmware that Apple signs for each single phone. Its driver is left
  out, because it kept the phone from staying asleep.
- Touch ID. It needs firmware signed for that one phone, too, and its driver is left out for deep sleep as well.
- The rear camera, and with it rear photos, rear video, panoramas and the flash: on the tested unit it gives no picture most of the time.
  The cause is not known.
- Voice Memos records with the phone's own microphone, also with AirPods connected. Only apps that ask for a Bluetooth microphone get it.
- Adding music with Finder. The sync stops before the first song.
- HDR photos, video stabilisation, and video above 720p.
- USB accessories that use the phone as their host, such as a camera adapter. Their controller is the modem's.
- Falling asleep takes at least 30 seconds longer than it should.
- Units with other parts: a TDK or USI radio module has no Bluetooth yet, and an IMX149 or OV9760 camera is not known to n0ir.
- What does not work [on any device](../../README.md#what-to-expect).

## Not confirmed yet

- The microphone and buttons of headphones with a cable, AirPlay
- Bluetooth with anything other than AirPods
- Syncing anything other than music, and iTunes on Windows
- Location without a tweak
- How long the battery lasts with the screen off, and what happens when it reaches 0%

## Starting it

checkm8, the exploit every start needs, often fails on the A7, and the steps after it do not always go through at once either. This
damages nothing: it all happens in memory.

What to expect with each start:

- n0ir makes up to six tries. When gaster stops at `Stage: PATCH`, unplug the cable and plug it back in quickly.
- If the device leaves DFU mode, n0ir shows the buttons again.
- n0ir may ask you to replug the cable once more while it sends the system. On a USB hub, unplug the hub instead.
- If it stops, hold Home and Power until the logo shows, enter DFU mode and run the command again.

The details are in the [porting notes](../multi-device.md#gaster-is-unreliable-on-the-a7-and-this-is-how-n0ir-copes).

## Install

First see whether your unit starts the installer. This changes nothing on it:

```bash
n0ir --device iPhone6,1 install --test
```

Turn off Find My, because the way back asks for the Apple ID otherwise. Then install. `--untested` says that you know it is experimental,
and `--ssh` is worth adding: the jailbreak can only be added later over SSH.

```bash
n0ir --device iPhone6,1 install --untested --ssh
```

Then follow [the guide](../install.md). To start iOS 6 later:

```bash
n0ir --device iPhone6,1 boot
```

## Going back

Enter DFU mode and restore with Finder on a Mac or iTunes on Windows. That installs iOS 12, and the phone can make calls again.
