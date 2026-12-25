# Installing

## What you need

- An iPod touch 6G (`iPod7,1`). Any iOS version; nothing on it is kept.
- A Mac with Xcode, Python 3.9 or later and about 6 GB of free space, plus 3.3 GB if the two
  firmware files have to be downloaded.
- A cable straight into the Mac. checkm8 fails through most hubs.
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

## Choices

| Option | |
|---|---|
| `--keychain`, `--no-keychain` | Let iOS 6 save passwords. Asked once, then remembered. The key is the file `/var/Keychains/n0ir_keywrap.key` on the iPod: whoever reads the whole storage can read the passwords, and deleting it loses them |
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

## Starting

DFU, then `n0ir boot`. Every time the iPod was off or restarted.

With the jailbreak, `n0ir boot --no-tweaks` loads no tweaks for that one start. Use it when a tweak breaks the home screen:
remove the tweak in Cydia, then start as usual.

## Going back to iOS 12

Enter DFU and restore with Finder or iTunes, like any other iPod.
