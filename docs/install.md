# Installing and using n0ir

## Before you start

n0ir runs on macOS and Linux, with the same commands. On both you need:

- A [supported device](../README.md#supported-devices), and a backup of it if you want to keep anything on it. Read its page first: it says what does not
  work and what to watch out for.
- A USB-A cable. A USB-C hub or adapter is fine.
- Python 3.9 or later.
- Free space: about 6 GB on macOS and 9 GB on Linux, plus 3.3 GB if the firmware still has to be downloaded.

### macOS

Install Xcode and [Homebrew](https://brew.sh), then:

```bash
brew install libirecovery libusb libusbmuxd libimobiledevice
```

### Linux

On Debian or Ubuntu:

```bash
sudo apt install git python3-venv clang make cmake xxd libusb-1.0-0-dev libssl-dev usbmuxd irecovery libusbmuxd-tools libimobiledevice-utils openssh-client
```

Package names for other distributions are not known. The first `n0ir install` also asks to download and build the linker for iOS programs,
which no distribution packages.

- **Use a PC that runs Linux directly.** WSL and virtual machines are untested. They put a virtual layer in front of USB, and checkm8
  needs exact timing.
- **Keep n0ir on a Linux file system**, such as ext4. NTFS, exFAT and FAT do not work, and neither does `/mnt/c` in WSL. n0ir needs Linux
  file permissions, symlinks and names that differ only in case, and stops if the drive does not keep them.
- **Over SSH, run n0ir as root.** Ubuntu lets whoever is logged in at the PC itself use the device in DFU mode, but not over SSH.
- **A live session forgets everything at power-off**, including the files `n0ir boot` needs. Its disk is also in memory, so space runs
  out quickly.

Tested on Ubuntu 26.10 on an x86_64 PC: a complete install with the jailbreak, and starting iOS 6, both as root. As a normal user,
setting n0ir up and finding a running device were tested, but not DFU mode.

### Getting n0ir

The same on both:

```bash
git clone --recurse-submodules https://github.com/Dani-error/n0ir.git
cd n0ir
python3 -m venv .venv && source .venv/bin/activate
pip install --upgrade pip
pip install -e .
n0ir doctor
```

`n0ir doctor` lists what is missing and how to install it. `gaster`, `img4` and `iBoot64Patcher` are "not built yet" at this point; n0ir
builds them from `vendor/`. To use another copy, set `N0IR_GASTER`, `N0IR_IMG4` or `N0IR_IBOOT64PATCHER`.

In a new terminal, go to the `n0ir` folder and run `source .venv/bin/activate` before using `n0ir`.

## Installing

```bash
n0ir install
```

1. n0ir asks two questions: whether iOS 6 may save passwords, and whether to add the jailbreak.
2. It collects the files it builds from. It looks in `work/`, the current folder and `~/Downloads`, lists what is missing and asks
   before downloading. Each file must match a known SHA-256.

   | File | Used for |
   |---|---|
   | iOS 10.2.1 for your device (2.2 to 2.3 GB) | kernel, drivers, GPU code |
   | iOS 6.1.4 for iPhone5,1 (1.0 GB) | the system |
   | `IM4M` and the number of the chip, from Legacy iOS Kit, such as `IM4M8` for an A8 | boot ticket |
   | FFmpeg source (macOS only) | playing video |

3. It builds everything into `work/`. This takes a few minutes the first time, and longer on Linux.
4. You type `erase` and put the device in DFU mode. The device shows its progress.
5. You enter DFU mode once more, and iOS 6 starts with its Setup. Choose to set it up as new; restoring a backup is untested.

If something goes wrong halfway, run `n0ir install` again. DFU mode is in read-only memory, so it is always there to start over from.

`n0ir prepare` does only steps 1 to 3. `n0ir install --test` shows the install screen on the device and changes nothing.

### Options

| Option | |
|---|---|
| `--keychain`, `--no-keychain` | Let iOS 6 save passwords. Without it, only open Wi-Fi networks work. |
| `--jailbreak`, `--no-jailbreak` | Add Cydia and tweaks. |
| `--ssh`, `--no-ssh` | Add SSH, see [below](#ssh). |
| `--files PATH` | Another place to look for the firmware. |
| `--untested` | Needed for a device that is still [experimental](devices/README.md#what-the-statuses-mean). |
| `--verbose` | Show the boot console on the device. It covers iOS 6's screen, so use it only to look into a boot problem. |
| `--yes`, `--erase` | Do not ask before downloading, or before erasing. |

n0ir remembers the first three for each device.

To use another folder than `work/`, for example on a larger disk, set `N0IR_HOME`. Every later `n0ir` command needs it too:

```bash
export N0IR_HOME=/path/to/folder
```

## Starting iOS 6

```bash
n0ir boot
```

This is needed whenever the device was off or has restarted. n0ir shows how to enter DFU mode and waits for it. Some
devices need several tries; the [device's page](devices/README.md) says so.

`n0ir boot` uses the files in `work/`, so keep that folder. If they are gone, `n0ir prepare` makes them again and erases
nothing on the device. Only the SSH key in `work/ssh/` cannot be made again.

## Passwords and the passcode

With `--keychain`, saved passwords are protected by a random key in `/var/Keychains/n0ir_keywrap.key` on the device. Anyone who can read
the device's storage can read them. If the key is deleted, they are lost.

The passcode locks the screen and does nothing else. If you forget it, `n0ir clear-passcode` removes it.

## Jailbreak

```bash
n0ir jailbreak             # add it to an installed iOS 6, keeping your data
n0ir jailbreak --remove    # take it out again, with everything installed through Cydia; needs SSH
```

This adds Cydia, Cydia Substrate and your computer's current root certificates, so that more websites open. The packages come from Saurik's
server and are checked against known hashes. If SSH is on the device, this happens while iOS 6 runs; otherwise n0ir asks for DFU mode.
The way through DFU mode has only been tested against a simulated device, and is not available
on an experimental one.

Old tweaks are converted for this device when they are installed. If one breaks the home screen, start with

```bash
n0ir boot --no-tweaks
```

and remove it in Cydia. The next normal start loads tweaks again.

Good to know:

- Tweaks that need a newer iOS, or that patch the kernel, do not work.
- Cydia and Substrate themselves cannot be reinstalled or removed in Cydia.
- Packages cannot replace n0ir's files. OpenSSH from Cydia therefore changes nothing if you installed with `--ssh`.
- If Cydia offers "Reboot Device", you need DFU mode and `n0ir boot` afterwards. A respring is fine.
- Some WinterBoard themes keep their icons in a folder called `IconBundles`. They also need the IconBundles package from BigBoss.

## SSH

Stock iOS 6 has no shell. `--ssh` adds OpenSSH, bash and a few commands from Cydia's packages. Login works with a key only, which n0ir
creates in `work/ssh/`.

```bash
n0ir ssh
```

## Going back to iOS 12

Enter DFU mode and restore with Finder on a Mac or iTunes on Windows. n0ir cannot do this itself, so from Linux you need another computer
for it.

## Common problems

| Problem | What to do |
|---|---|
| `n0ir: command not found` | Run `source .venv/bin/activate` in the `n0ir` folder. |
| `n0ir doctor` says a tool is missing | Run the command it shows. |
| "The sources of some tools are missing" | Answer yes, or run `git submodule update --init --recursive`. |
| "vendor/ has no ..." | You have a ZIP download. Use `git clone` as [above](#getting-n0ir). |
| "of free space needed" | Free some space, or set `N0IR_HOME` to a folder on another disk. |
| "That is recovery mode" | Start again from step 1 and let go of Power a little sooner. |
| "the device went to recovery mode" | A checkm8 try failed; nothing on the device changed. Follow the buttons on the screen, and checkm8 starts again by itself. |
| "checkm8 got stuck" | Nothing, n0ir tries again by itself. If the device has left DFU mode, it shows the buttons again. |
| "which device?" | Connect the device, or name it: `n0ir --device <model> boot`. |
| "STOP: ... is connected, not ..." | Another model than the chosen one is connected, and nothing was started. Connect the right one, or choose the other with `--device`. |
| "The connected device ... is not supported" | See [which model you have](devices/README.md#which-one-do-i-have). |
| "checkm8 did not take" | Unplug the cable, plug it in again, re-enter DFU mode and run the command again. |

Only on Linux:

| Problem | What to do |
|---|---|
| checkm8 gets stuck every time | You may not have access to the device's USB. Log in at the PC itself, or run it as root: `sudo .venv/bin/n0ir boot`. |
| "the installer did not start on the device" | `usbmuxd` has to be running. Ubuntu starts it when a device is plugged in; `pgrep usbmuxd` prints a number if it runs. Then try again. |
| "cannot read this computer's root certificates" | `sudo apt install ca-certificates`. Only the jailbreak needs it. |
