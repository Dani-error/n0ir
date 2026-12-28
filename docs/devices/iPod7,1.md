# iPod7,1

iPod touch (6th generation), 2015

| | |
|---|---|
| Model number | A1574 |
| Chip, board | Apple A8 (T7000), N102AP |
| Shipped with | iOS 8.4 |
| Last iOS from Apple | iOS 12 |
| Tested by | the maintainer |

## What works

- Interface drawn by the GPU, touch, buttons, rotation, boot logo
- Wi-Fi, Bluetooth with AirPods and their microphone, speaker, microphone, headphones
- Both cameras, flash, torch, video recording (720p, 30 fps) and playback
- Passcode lock, Setup
- Location over Wi-Fi, with a tweak that adds newer encryption, such as TLS Fix
- Cydia and tweaks

## What does not

- Adding music with Finder. The sync stops before the first song.
- HDR photos, video stabilisation, and video above 720p.
- What does not work [on any device](../../README.md#what-to-expect).

## Install

```bash
n0ir --device iPod7,1 install
```

Then follow [the guide](../install.md). To start iOS 6 later:

```bash
n0ir --device iPod7,1 boot
```

## Going back

Enter DFU mode and restore with Finder on a Mac or iTunes on Windows. That installs iOS 12.
