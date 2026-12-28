<h1 align="center">n0ir</h1>

<p align="center">
  <b>iOS 6 on 64-bit devices that Apple never released it for.</b><br>
  From macOS or Linux.
</p>

<p align="center">
  <img src="docs/ipod7_1.jpg" height="420" alt="iPod7,1 running iOS 6">
  <img src="docs/installing.jpg" height="420" alt="n0ir installing iOS 6 on iPod7,1 from a Mac">
</p>

<p align="center">
  <a href="#supported-devices">Devices</a> ·
  <a href="#install">Install</a> ·
  <a href="#before-you-install">Before you install</a> ·
  <a href="#documentation">Documentation</a> ·
  <a href="CONTRIBUTING.md">Add a device</a>
</p>

n0ir installs iOS 6.1.4 on devices with a 64-bit chip. It is Apple's own system, running on the device's own iOS 10.2.1 kernel, which n0ir
patches in memory at every start. Wi-Fi, sound, cameras and the GPU get the drivers and plug-ins they need.

- The original iOS 6 apps, drawn by the device's GPU
- A profile for each model: n0ir stops when another one is connected than the one you chose
- Cydia and tweaks, optional
- Apple's latest iOS can be put back with Finder or iTunes
- No Apple code included: n0ir downloads the firmware from Apple and checks every file

## Supported devices

| Device | Chip | Status |
|---|---|---|
| [iPod touch (6th generation)](docs/devices/iPod7,1.md), `iPod7,1` | A8 | Stable |
| [iPhone 5s](docs/devices/iPhone6,1.md), `iPhone6,1` | A7 | Experimental |

**Read your device's page before you install.** It says what works, what does not, and what to watch out for.
[Which model do I have, and what do the statuses mean?](docs/devices/README.md)

## Before you install

On every device:

- **It erases the device.** n0ir names the model and asks first.
- **It is tethered.** Whenever the device was off, it needs the computer and DFU mode to start again.
- **It is an old system with less protection.** Code signing is not enforced, nothing is encrypted, and the passcode is only a screen lock.
  Keep nothing important on it.

## Install

You need a [supported device](#supported-devices) on any iOS version, a USB-A cable (a USB-C hub or adapter is fine) and Python 3.9 or later.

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
n0ir
```

`n0ir` finds the connected device, or lets you choose one:

```
==> iPod7,1  iPod touch (6th generation)
      status  Stable
         USB  connected
       iOS 6  not prepared on this computer yet; the device runs iOS 12.4.8 now

    1  Start iOS 6                  install or prepare first
  › 2  Install iOS 6                erases the device
    3  Add the jailbreak            Cydia and tweaks; erases nothing
    4  Clear a forgotten passcode   erases nothing
    5  Test the install screen      changes nothing
    6  Prepare the files only       no device needed
    d  Choose another device
    q  Quit
```

The menu follows the cable: connect a device, unplug it or enter DFU mode, and it updates by itself. With several devices connected, each
command only talks to the one you chose.

Installing takes two trips through DFU mode, and n0ir shows which buttons to hold.

### Commands

Every entry is also a command:

```bash
n0ir install             # install iOS 6
n0ir boot                # start it, whenever the device was off
n0ir devices             # the supported devices
```

n0ir uses the connected device. To name one, put it first: `n0ir --device <model> boot`. The rest is in [docs/install.md](docs/install.md).

## What to expect

The [device pages](docs/devices/README.md) say what differs. On every device:

- **Wi-Fi login pages** do not open by themselves.
- **Erase All Content and Software Update** are switched off. The first would delete files n0ir needs, the second would download Apple's
  latest iOS.
- **Signing in with an Apple ID** fails, also in FaceTime and iMessage, because iOS 6 is too old for it. It takes the jailbreak and a
  tweak that brings it back; n0ir does not include one.
- **Push notifications** do not arrive. They need a certificate from an activation by Apple.
- **Location** takes a tweak that adds newer encryption, such as TLS Fix.
- **Other Apple services that no longer answer iOS 6** stay that way. n0ir does not imitate them.

## Documentation

| | |
|---|---|
| [Devices](docs/devices/README.md) | a page for each, the statuses, and which model you have |
| [Installing and using it](docs/install.md) | options, starting, jailbreak, SSH, going back, common problems |
| [Contributing](CONTRIBUTING.md) | how to add a device |
| [Working on n0ir](docs/development.md) | layout, building, tests |
| [Porting notes](docs/multi-device.md) | how devices are kept apart, and what was found while porting |
| Research | [kernel](docs/research/kernel.md), [system](docs/research/system.md), [GPU](docs/research/gpu.md), [jailbreak](docs/research/jailbreak.md) |

## Credits

- [Skeuse](https://github.com/KiwiOnGit/Skeuse) by KiwiOnGit did this first, on iPhone8,4. The method, most kernel patches, and
  the base of the GPU, camera, Wi-Fi and video code come from there.
- [RosemGuy](https://github.com/RosemGuy)'s ports to iPhone6,1, ios6-iphone5s and [Sundance](https://github.com/RosemGuy/Sundance), for
  findings about that model
- Dane Bentley (ios6-airpods-fix), for the causes behind Bluetooth sound on iPhone6,1
- checkm8 by axi0mX, and [gaster](https://github.com/verygenericname/gaster) by verygenericname (a fork of 0x7ff's, with the A7 payload)
- [Legacy iOS Kit](https://github.com/LukeZGD/Legacy-iOS-Kit) by LukeZGD, for the boot tickets
- [PongoOS](https://github.com/checkra1n/PongoOS), for the look of the install screen
- [img4lib](https://github.com/xerub/img4lib) by xerub, and iBoot64Patcher by tihmstar, Cryptiiiic and
  [LukeZGD](https://github.com/LukeZGD/iBoot64Patcher), for the boot images
- x264 and FFmpeg, for video

## License

GPL-2.0-or-later, see [LICENSE](LICENSE). n0ir contains no Apple code; it downloads Apple's firmware from Apple. It is not affiliated
with Apple. Use it at your own risk.
