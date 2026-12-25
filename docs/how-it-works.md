# How it works

An iPod touch 6G starts at iOS 8.4. iOS 6 is 32-bit code for the iPhone 5 and older; the A8 still
runs 32-bit apps, but not iOS 6's kernel. So the kernel is iOS 10.2.1's own for this iPod, with
every driver it needs, and everything above it is iOS 6.1.4 (iPhone5,1, 10B350). iOS 10.2.1 was
picked because Skeuse uses the same kernel build on the iPhone SE.

Below is what stood between the two. Details and evidence are in [journal.md](journal.md).

## Kernel

| Problem | Solution |
|---|---|
| The boot chain only accepts Apple's signature | checkm8, then iBSS, iBEC and the kernel patched in memory, at every start |
| iOS 6 calls an older kernel interface: threads, commpage, spawn, shared cache address | patches in `n0ir/kernel`, see [kernel-patches.md](kernel-patches.md) |
| Memory pages are 16 KB instead of 4 KB | 4 KB mappings emulated in the kernel; shared cache and 107 plug-ins realigned |
| iOS 6's keystore needs hardware the A8 handles differently | a small stand-in in the kernel; key wrapping with a random key file (optional) |
| Camera, HID, display and Wi-Fi drivers expect iOS 10's messages | patches that translate or accept the iOS 6 form |

## System

| Part | Problem | Solution |
|---|---|---|
| Screen | drawing calls passed a structure of iOS 6's size and failed: black screen | the size corrected in the shared cache |
| GPU | iOS 6 has no A8 driver, and the shader compiler is 64-bit | iOS 10's GL stack inside iOS 6, and the compiler as a separate arm64 program (`tools/a8gpu`) |
| GPU start | a broken GPU stack would mean no screen at all | `n0ir_ui` tests it at each start and falls back to software drawing |
| Speed | the kernel waits for hints only newer apps give and keeps the CPU slow while the screen moves | `n0ir_clpc` turns that mode off |
| Start of the screen | Wi-Fi, name lookup and hotspot services can wait for each other in a circle, and the home screen waits for the last one | The hotspot service's FTP proxy listens on `127.0.0.1`, which needs no lookup |
| Location | The location service has a list of models, and one it does not know gets no Wi-Fi positioning | Its iPod touch entry matches this iPod. Apple's server is alive but wants newer encryption than iOS 6 has, which a tweak such as TLS Fix adds |
| Torch | iOS 6 keeps the light off until something reports the temperature, and flashlight apps never start the camera | `n0ir_thermal` reports the battery's temperature; the camera plug-in powers the sensor, which feeds the LED, and lights it on its own |
| Protected files | the data volume is not encrypted, so the kernel refuses the protection classes apps ask for | the request is accepted; nothing is encrypted |
| USB | iOS 6 has no settings for this model, so USB never starts | an entry copied from the plain one |
| Wi-Fi, Bluetooth, touch, motion | iOS 6 lacks these chips' firmware | taken from iOS 10.2.1, loaded by our or Apple's loader |
| Sound | unknown model, so only the speaker is offered | the iPod touch 5G entry made to match |
| Cameras | no driver plug-in for the A8's camera chip | `n0ir_h6isp.c`, after Skeuse |
| Video | the iPhone 5's video chip is not there | x264 and FFmpeg's decoder as iOS 6 plug-ins |
| Identity | iPhone 5 files make it act like a phone without a SIM | its capability file without the phone features |
| Weather | iOS 10's kernel requires a container service iOS 6 lacks and kills it | one entitlement removed; it runs without its sandbox container |
| Five stock files | they fail on this kernel or spin without a network | left out (`REMOVED` in `n0ir/ios6.py`) |

## What gets weaker

- Code signing is not enforced; the kernel has to run modified files.
- Saved passwords, if enabled, are protected by a key in a file, not by hardware.
- Weather runs without its sandbox container.
