# Installing

## What you need

- An iPod touch 6G (`iPod7,1`). Any iOS version; nothing on it is kept.
- A Mac with Xcode, Python 3.9 or later and about 6 GB of free space, plus 3.3 GB if the two
  firmware files have to be downloaded.
- A USB-A to Lightning cable. A USB-C hub or adapter is fine.
- `gaster`, `irecovery`, `img4`, `iBoot64Patcher` and `libusb`. `n0ir doctor` says where to get
  what is missing. n0ir looks for them in `N0IR_<NAME>`, `vendor/<platform>/` and `PATH`.

## `n0ir install`

1. **Files.** n0ir looks in `work/`, the current folder and `~/Downloads`, or where `--files` says,
   and lists what it would have to download. Every file is checked against a known SHA-256.

   | File | For |
   |---|---|
   | iPod touch 6G iOS 10.2.1 IPSW (2.2 GB) | kernel, drivers, firmware, GPU code |
   | iPhone 5 iOS 6.1.4 IPSW (1.0 GB) | the iOS 6 system |
   | `IM4M8` from Legacy iOS Kit | a boot ticket |
   | x264 and FFmpeg 6.1.6 sources | recording and playing video |

2. **Build.** A few minutes the first time. Later runs only redo what changed. `n0ir prepare` does
   these two steps alone, without an iPod.
3. **Your OK.** You type `erase`. Nothing on the iPod has changed until then.
4. **DFU.** n0ir explains the buttons and waits.
5. **Install.** The iPod shows the n0ir screen: new partitions, formatting, copying (about 1.8 GB),
   checking. If the new partitions only show after another start, n0ir asks for DFU a second time
   and carries on.
6. **DFU once more**, and iOS 6 starts.

If it stops halfway, run `n0ir install` again. The iPod cannot be bricked this way: DFU mode is in
read-only memory.

To see the install screen without changing anything on the iPod, use `n0ir install --test`.

## The first start

iOS 6 opens its own Setup: language, country, Wi-Fi, Apple ID and so on. Choose to set the iPod up as new; restoring a backup is not
tested. The activation step does not appear, because this iOS 6 already counts as activated.

## Choices

| Option | |
|---|---|
| `--keychain`, `--no-keychain` | Let iOS 6 save passwords. Asked once, then remembered. The key is the file `/var/Keychains/n0ir_keywrap.key` on the iPod: whoever reads the whole storage can read the passwords, and deleting it loses them |
| `--jailbreak`, `--no-jailbreak` | Add Cydia and tweaks, see below. Asked once, then remembered |
| `--ssh ROOT` | Add SSH, see below |
| `--verbose` | The iPod shows the boot console. It covers iOS 6's screen, so only use it to find a boot problem |
| `--files PATH` | Another place to look for the IPSWs |
| `--yes`, `--erase` | Do not ask before downloading, before erasing |

`N0IR_HOME` moves the working folder away from `work/`.

## SSH

Stock iOS 6 has no shell at all. `--ssh ROOT` copies OpenSSH, bash and a few commands from `ROOT`, an unpacked armv7
Cydia bootstrap. Login is by key only; n0ir makes the key in `work/ssh/`. Then:

```bash
n0ir ssh
```

## Jailbreak

Optional, and off unless you say yes. It adds Cydia, Cydia Substrate (tweaks) and the Mac's current root certificates, so that more
websites open. The packages are Saurik's originals from his server (6 MB), each checked against a known SHA-256.

```bash
n0ir jailbreak             # add it to an installed iOS 6; erases nothing
n0ir jailbreak --remove    # take it out again, with everything installed through Cydia (needs SSH)
```

With SSH on the iPod this happens while iOS 6 runs. Without it, n0ir asks for DFU mode. (The way through DFU has only been tested
against a simulated iPod.)

- Not every tweak works: those for 32-bit iOS 6 can, those that need another iOS or their own kernel tricks cannot.
- Cydia and Substrate cannot be reinstalled or removed one by one; their setup programs do not suit this kernel.
- A package cannot replace n0ir's own files. With `--ssh`, OpenSSH from Cydia therefore does not take over: login stays by key.
- If Cydia ever offers "Reboot Device", the iPod needs DFU and `n0ir boot` afterwards. Respring is fine.
- WinterBoard themes that keep their icons in a folder `IconBundles` also need the package IconBundles from BigBoss. Not every
  theme asks for it.
- Only the BigBoss and Saurik sources are set. Cydia's other old defaults are gone.

## Starting

DFU, then `n0ir boot`. Every time the iPod was off or restarted.

With the jailbreak, `n0ir boot --no-tweaks` loads no tweaks for that one start. Use it when a tweak breaks the home screen:
remove the tweak in Cydia, then start as usual.

## Going back to iOS 12

Enter DFU and restore with Finder or iTunes, like any other iPod.
