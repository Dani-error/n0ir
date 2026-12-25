# Installing and using n0ir

## Before you start

- About 6 GB of free space (9 GB on Linux), plus 3.3 GB if the firmware still has to be downloaded.
- On a Mac: `brew install libirecovery libusb libusbmuxd libimobiledevice`. On Linux, see [below](#linux). `n0ir doctor` says what is
  missing.
- The submodules in `vendor/`. If you cloned without them, n0ir offers to fetch them. It builds `gaster`, `img4` and
  `iBoot64Patcher` from there; to use another copy, set `N0IR_GASTER`, `N0IR_IMG4` or `N0IR_IBOOT64PATCHER`.
- A backup of the iPod, if you want to keep anything on it.

### Linux

On Debian or Ubuntu:

```bash
sudo apt install git python3-venv clang make xxd libusb-1.0-0-dev libssl-dev usbmuxd irecovery libusbmuxd-tools libimobiledevice-utils openssh-client
```

Other distributions have the same programs under similar names. n0ir reads Apple's disk images itself, and the programs for the iPod
come ready-built in `n0ir/data/ipod_tools.tar.xz`. Only a Mac can [build those](development.md#programs-for-the-ipod).

The files come out the same as on a Mac, but no iPod has been installed from Linux yet. If you try it, please open an issue and say how it
went.

## Installing

```bash
n0ir install
```

1. n0ir asks two questions: whether iOS 6 may save passwords, and whether to add the jailbreak.
2. It collects the files it builds from. It looks in `work/`, the current folder and `~/Downloads`, lists what is missing and asks
   before downloading. Each file must match a known SHA-256.

   | File | Used for |
   |---|---|
   | iOS 10.2.1 for the iPod touch 6G (2.2 GB) | kernel, drivers, GPU code |
   | iOS 6.1.4 for the iPhone 5 (1.0 GB) | the system |
   | `IM4M8` from Legacy iOS Kit | boot ticket |
   | FFmpeg source (only on a Mac with Xcode) | playing video |

3. It builds everything into `work/`. This takes a few minutes the first time.
4. You type `erase` and put the iPod in DFU mode. The iPod shows its progress.
5. You enter DFU mode once more, and iOS 6 starts with its Setup. Choose to set it up as new; restoring a backup is untested.

If something goes wrong halfway, run `n0ir install` again. DFU mode is in read-only memory, so it is always there to start over from.

`n0ir prepare` does only steps 1 to 3. `n0ir install --test` shows the install screen on the iPod and changes nothing.

### Options

| Option | |
|---|---|
| `--keychain`, `--no-keychain` | Let iOS 6 save passwords. Without it, only open Wi-Fi networks work. |
| `--jailbreak`, `--no-jailbreak` | Add Cydia and tweaks. |
| `--ssh`, `--no-ssh` | Add SSH, see [below](#ssh). |
| `--files PATH` | Another place to look for the firmware. |
| `--verbose` | Show the boot console on the iPod. It covers iOS 6's screen, so use it only to look into a boot problem. |
| `--yes`, `--erase` | Do not ask before downloading, or before erasing. |

n0ir remembers the first three. Set `N0IR_HOME` to use another folder than `work/`.

## Starting iOS 6

Enter DFU mode and run `n0ir boot`. This is needed whenever the iPod was off or has restarted.

## Passwords and the passcode

With `--keychain`, saved passwords are protected by a random key in `/var/Keychains/n0ir_keywrap.key` on the iPod. Anyone who can read
the iPod's storage can read them. If the key is deleted, they are lost.

The passcode locks the screen and does nothing else. If you forget it, `n0ir clear-passcode` removes it.

## Jailbreak

```bash
n0ir jailbreak             # add it to an installed iOS 6, keeping your data
n0ir jailbreak --remove    # take it out again, with everything installed through Cydia; needs SSH
```

This adds Cydia, Cydia Substrate and your computer's current root certificates, so that more websites open. The packages come from Saurik's
server and are checked against known hashes. If SSH is on the iPod, this happens while iOS 6 runs; otherwise n0ir asks for DFU mode.
The way through DFU mode has only been tested against a simulated iPod.

Old tweaks are converted for this iPod when they are installed. If one breaks the home screen, start with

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

Enter DFU mode and restore with Finder or iTunes.
