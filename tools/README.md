# tools

Code that `n0ir prepare` builds on your computer, on macOS and Linux. `n0ir tools` builds only the part for the iPod
([more](../docs/development.md#programs-for-the-ipod)).

| Folder | |
|---|---|
| `ipod/` | the programs that run on the iPod, in C |
| `scripts/` | the shell scripts that build everything; `lib/` is what they share |
| `python/` | changes iOS 10's GPU libraries for iOS 6 (`gpu/`, [notes](../docs/research/gpu.md)), and two small helpers |
| `sdk/` | our own headers, for building without Xcode |

## ipod

| Folder | |
|---|---|
| `system/` | services iOS 6 needs on this iPod |
| `gpu/` | what iOS 10's OpenGL ES misses on iOS 6, and its shader compiler |
| `media/` | camera, video encoder and decoder plug-ins |
| `tweaks/` | loads and converts tweaks; only with the jailbreak |
| `installer/` | the program that installs iOS 6 |
| `debug/` | for use over SSH |
| `symbols/`, `entitlements/` | for linking and signing |

`common.h` has what the small programs share. To format C code: `clang-format -i <file>`, with the settings in `.clang-format`.

## scripts

| | |
|---|---|
| `build_ipod.sh` | everything in `ipod/` except the video plug-ins; it runs the next three |
| `build_gpu_compat.sh`, `build_gl_redirector.sh`, `build_installer.sh` | two GPU libraries and the shader compiler, and the installer |
| `build_video_encoder.sh`, `build_video_decoder.sh` | the video plug-ins, with x264 and FFmpeg |
| `build_host.sh` | gaster, img4, iBoot64Patcher and the tweak converter, for the computer |
| `build_linker.sh` | Apple's linker, for computers without Xcode |
| `lib/toolchain.sh` | compiler, linker and signing: `xcode.sh` or `portable.sh` |

## ipod/system

| | |
|---|---|
| `n0ir_ui` | starts backboardd with GPU drawing, or with software drawing if the GPU test fails |
| `n0ir_wifiloader`, `n0ir_oscar` | send the Wi-Fi and motion chips their firmware |
| `n0ir_clpc` | keeps the CPU from staying slow while the screen moves |
| `n0ir_thermal` | reports the battery's temperature; iOS 6 keeps the torch off without it |
| `n0ir_keywrap` | protects saved passwords with a key file (loaded into securityd) |
| `n0ir_passcode`, `n0ir_passcoded` | the passcode lock |
| `passcode_stub.s` | calls `n0ir_passcode` from the shared cache; `python/passcode_stub.py` prints the edits |

## ipod/debug

| | |
|---|---|
| `n0ir_poke` | read or replace bytes in a file; `-s` flushes to storage |
| `n0ir_stackshot`, `n0ir_prof` | thread stacks of a process, sampling profiler |
| `n0ir_ioreg` | IORegistry entries of a class |
| `n0ir_catest` | off-screen test of QuartzCore's GPU drawing |
| `n0ir_frametrace` | frame counts and saved frames, loaded into backboardd |
| `n0ir_crashlog` | registers and stack on a crash, loaded into SpringBoard |
| `n0ir_battery` | charge, voltage and busiest programs once a minute |
