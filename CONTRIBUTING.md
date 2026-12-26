# Contributing

Pull requests are welcome, for fixes and for new devices. For AI-assisted work, see [AI_POLICY.md](AI_POLICY.md).

Before you send one:

- Run `python -m unittest`.
- Say what you tested on a real device, which model, and what you did not test.
- No Apple files, and no code from projects with another license without asking.
- Do not change what gets built for the iPod touch 6G by accident. `tools/python/checksums.py` before and after shows it.

## A new device

n0ir works on the iPod touch 6G. Making room for others [has begun](docs/multi-device.md): a device is a profile in `n0ir/devices/` with
a list of parts from `n0ir/parts/`. n0ir cannot choose between devices yet, so open an issue before you write a lot of code.

**What fits:** a device with an A7 to A10 that ran iOS 10. **You need the device itself**, and it has to be one you can erase.

A port grows in small pull requests. Its status decides what n0ir lets people do with it, and each status needs proof:

| Status | What n0ir does | What to send |
|---|---|---|
| `study` | builds files, starts nothing | the profile, and `n0ir kernel` with every patch in its place or a reason why not |
| `ram` | starts from memory, writes nothing | log and photo of the install screen, and that the device still starts its own iOS |
| `install` | installs after a warning | log of a whole install, photo of the home screen, two starts in a row, what works and what does not |
| `daily` | installs like on the iPod | the list in the README's "What works", each point tried, and a second person with the same model |

- The proof is for one model, such as iPhone6,1. Its sibling starts at `study` again.
- Remove serial numbers, the ECID and accounts from logs and photos.
- A maintainer reads the code, builds it, and compares the kernel's patches. Without the device, they cannot repeat your test, so the
  profile says who tested it and when.
- A status can go down again when something breaks and nobody can test it.

A port that erases a device, or sends its identifiers anywhere, has to ask first and say so plainly.
