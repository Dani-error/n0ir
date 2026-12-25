# n0ir

**Genuine iOS 6 on the iPod touch 6G.**

Not a theme: Apple's own iOS 6.1.4 system, running on the iPod touch 6G (`iPod7,1`, A8), a device
Apple never made it for. n0ir installs it with one command and starts it with another.

```
          ▄▄▄▄▄    ▄▄▄▄▄
         ████████████████
         ▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒
    ▄▄  ▄▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▄  ▄▄
     ▀▀████████████████████▀▀

             ▄█████▄  ██
   ▄▄▄▄▄▄    ██  ▄██  ▄▄  ▄▄ ▄▄
   ██▀▀▀██   ██▄█▀██  ██  ███▀▀
   ██   ██   ██▀  ██  ██  ██
   ██   ██   ▀█████▀  ██  ██
```

## Install

You need a Mac with Xcode, an iPod touch 6G on any iOS version, and a USB-A cable (a USB-C hub or
adapter is fine).

```bash
pip install -e .
n0ir doctor       # says what is still missing on this Mac
n0ir install
```

`n0ir install` finds or downloads the firmware, builds everything, and then guides you into DFU
mode. The iPod shows its progress in its own colour. **It erases the iPod**, and asks before it does.

> **Status:** the installer has set up one real iPod, with and without the jailbreak. It already had iOS 6-style partitions. Converting
> an iPod that still runs iOS 12 has only been tested against a simulated one.

## Start it

iOS 6 on this iPod is *tethered*: every time the iPod was off, it needs the Mac to start.

```bash
n0ir boot         # with the iPod in DFU mode
```

Run `n0ir` alone for a menu. The full walkthrough, including the way back to iOS 12, is in
[docs/installing.md](docs/installing.md).

## What works

| Works | Notes |
|---|---|
| Screen, touch, buttons, rotation | drawn by the A8's GPU |
| Wi-Fi | saving passwords is a choice, see below |
| Bluetooth, sound, microphone, headphones | tested with AirPods Max |
| Both cameras, flash | |
| Video | recorded in 720p at 30 fps, plays back |

| Does not | Why |
|---|---|
| Starting without a computer | checkm8 has to run at every start |
| Hotspot login pages opening by themselves | turned off |
| HDR photos and video stabilisation | not in the camera plug-in |

The passcode is a screen lock only: it does not encrypt the iPod. `n0ir clear-passcode` removes a forgotten one.
Erasing from iOS 6 (Reset > Erase All Content, or Erase Data after ten wrong codes) is switched off, because it would also delete parts n0ir needs; `n0ir install` starts fresh.
Location, calls over FaceTime, iMessage and the App Store are untested. Some Apple services no
longer answer iOS 6 at all; n0ir leaves the system as Apple shipped it and does not imitate them.

Software Update is switched off: iOS 6 would otherwise download iOS 12 by itself and offer to install it over the top.

## Jailbreak (optional)

`n0ir install` asks whether to add Cydia, tweaks and current root certificates. The default is no, and then iOS 6 stays as Apple made
it. `n0ir jailbreak` adds it later and erases nothing. Old tweaks are converted for this iPod when they are installed. If one breaks
the home screen, start with `n0ir boot --no-tweaks` and remove it in Cydia. More in [docs/installing.md](docs/installing.md#jailbreak).

**Saved passwords are less protected than on a stock iPod.** iOS 6 cannot use this iPod's hardware
keys, so it can use a random key that is stored on the iPod. n0ir asks before turning this on;
without it, only open Wi-Fi networks work.

## How it works

An iPod touch 6G cannot run iOS 6's kernel, but its processor still runs iOS 6's 32-bit apps. n0ir
boots Apple's iOS 10.2.1 kernel for this iPod, patched in memory to host the iOS 6 system, the
method [Skeuse](https://github.com/KiwiOnGit/Skeuse) proved on the iPhone SE. checkm8, a flaw in the
iPod's read-only boot code, is what allows a patched kernel to start.

- [docs/how-it-works.md](docs/how-it-works.md): the problems and what solves each of them
- [docs/architecture.md](docs/architecture.md): the code
- [docs/kernel-patches.md](docs/kernel-patches.md): the kernel patches
- [docs/debugging.md](docs/debugging.md): changing a running iOS 6, logs and tools
- [docs/journal.md](docs/journal.md): how it was worked out, dead ends included

## Tests

```bash
python -m unittest
```

They need neither Apple files nor a device.

## Credits

checkm8 (axi0mX), [gaster](https://github.com/0x7ff/gaster) (0x7ff),
[Skeuse](https://github.com/KiwiOnGit/Skeuse) (KiwiOnGit) for the method and many of the patches,
[Legacy iOS Kit](https://github.com/LukeZGD/Legacy-iOS-Kit) for the boot ticket,
[PongoOS](https://github.com/checkra1n/PongoOS), whose look the install screen borrows from, x264 and FFmpeg.

## License

GPL-2.0-or-later, see [LICENSE](LICENSE). n0ir contains no Apple code and is not affiliated with
Apple. Use it on your own iPod and at your own risk.
