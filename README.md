# n0ir

iOS 6 on the iPod touch 6G (`iPod7,1`).

<p align="center">
  <img src="docs/ipod7_1.jpg" height="420" alt="iPod7,1 running iOS 6">
  <img src="docs/installing.jpg" height="420" alt="n0ir installing iOS 6 from a Mac">
</p>

Apple shipped this device (`iPod7,1`, A8) with iOS 8.4. n0ir puts iOS 6.1.4 on it: Apple's own system from iPhone5,1
firmware, running on the device's iOS 10.2.1 kernel, which is patched in memory at every start.

It is **tethered**. Whenever the device has been off, it needs a computer to start again.

## Install

n0ir runs on macOS and Linux. You need an iPod touch 6G (`iPod7,1`) on any iOS version, a USB-A cable (a USB-C hub or adapter is fine) and Python 3.9
or later.

**macOS**, with Xcode and [Homebrew](https://brew.sh):

```bash
brew install libirecovery libusb libusbmuxd libimobiledevice
```

**Linux**, on Debian or Ubuntu ([where to put it, and what was tested](docs/install.md#linux)):

```bash
sudo apt install git python3-venv clang make cmake xxd libusb-1.0-0-dev libssl-dev usbmuxd irecovery libusbmuxd-tools libimobiledevice-utils openssh-client
```

Then, on both:

```bash
git clone --recurse-submodules https://github.com/Dani-error/n0ir.git
cd n0ir
python3 -m venv .venv && source .venv/bin/activate
pip install --upgrade pip
pip install -e .
n0ir doctor      # lists the tools that are still missing
n0ir install
```

**This erases the device.** n0ir asks before it does. Installing takes two trips through DFU mode, and n0ir shows which buttons to hold.

To start iOS 6 later, open a terminal in the `n0ir` folder and run this. It tells you when to enter DFU mode.

```bash
source .venv/bin/activate
n0ir boot
```

`n0ir` without a command opens a menu. The details, common problems and the way back to iOS 12 are in
[docs/install.md](docs/install.md).

## What works

- GPU-drawn interface, touch, buttons, rotation, boot logo
- Wi-Fi, Bluetooth, speaker, microphone, headphones
- Both cameras, flash, torch, video recording (720p, 30 fps) and playback
- Passcode lock, Setup
- Location, with a tweak that adds newer encryption, such as TLS Fix
- Cydia and tweaks, if you want them ([jailbreak](docs/install.md#jailbreak))

What does not:

- **Starting without a computer.**
- **HDR photos and video stabilisation.** The camera plug-in does not have them.
- **Wi-Fi login pages** do not open by themselves.
- **Erase All Content and Software Update** are switched off. The first would delete files n0ir needs, the second would download iOS 12.
- **Signing in with an Apple ID**, also in FaceTime and iMessage. It fails, because iOS 6 is too old for it. It takes the jailbreak and a
  tweak that brings it back; n0ir does not include one.
- **Other Apple services that no longer answer iOS 6.** n0ir does not imitate them.

## Security

This is an old system with its protections reduced. Do not keep anything important on it.

- Code signing is not enforced, and nothing on the device is encrypted.
- The passcode is only a screen lock.
- Saved passwords are optional. Their key is a file on the device.

## Documentation

- [Installing and using it](docs/install.md)
- [Working on n0ir](docs/development.md)
- Research notes: [kernel](docs/research/kernel.md), [system](docs/research/system.md), [GPU](docs/research/gpu.md),
  [jailbreak](docs/research/jailbreak.md)

## Credits

- [Skeuse](https://github.com/KiwiOnGit/Skeuse) by KiwiOnGit did this first, on iPhone8,4. The method, most kernel patches, and
  the base of the GPU, camera, Wi-Fi and video code come from there.
- checkm8 by axi0mX, and [gaster](https://github.com/verygenericname/gaster) by verygenericname (a fork of 0x7ff's, with the A7 payload)
- [Legacy iOS Kit](https://github.com/LukeZGD/Legacy-iOS-Kit) by LukeZGD, for the boot ticket
- [PongoOS](https://github.com/checkra1n/PongoOS), for the look of the install screen
- [img4lib](https://github.com/xerub/img4lib) by xerub, and iBoot64Patcher by tihmstar, Cryptiiiic and
  [LukeZGD](https://github.com/LukeZGD/iBoot64Patcher), for the boot images
- x264 and FFmpeg, for video

## License

GPL-2.0-or-later, see [LICENSE](LICENSE). n0ir contains no Apple code; it downloads Apple's firmware from Apple. It is not affiliated
with Apple. Use it at your own risk.
