# tools

Code that `n0ir prepare` builds on your computer, on macOS and Linux. `n0ir tools` builds only the part for the device
([more](../docs/development.md#programs-for-the-device)).

| Folder | |
|---|---|
| `device/` | the programs that run on the device, in C; the same source for every model |
| `models/` | one folder per model: its values, and which programs it needs |
| `scripts/` | the shell scripts that build everything; `lib/` is what they share |
| `python/` | changes iOS 10's GPU libraries for iOS 6 (`gpu/`, [notes](../docs/research/gpu.md)), and two small helpers |
| `sdk/` | our own headers, for building without Xcode |

## device

| Folder | |
|---|---|
| `system/` | services iOS 6 needs on this device |
| `gpu/` | what iOS 10's OpenGL ES misses on iOS 6, and its shader compiler |
| `media/` | camera, video encoder and decoder plug-ins |
| `tweaks/` | loads and converts tweaks; only with the jailbreak |
| `installer/` | the program that installs iOS 6 |
| `debug/` | for use over SSH |
| `symbols/`, `entitlements/` | for linking and signing |

`common.h` has what the small programs share. To format C code: `clang-format -i <file>`, with the settings in `.clang-format`.

## models

One folder per product type, such as `models/iPod7,1/`. The programs in `device/` hold no `#ifdef` for a model: what
differs is a value in `model.h`, or in `camera.h` for the camera.

| `model.h` | |
|---|---|
| `PROGRAM_PAGE_SIZE` | page size of 32-bit programs, as `page_size` in the profile: whether old tweaks have to be converted for 16 KB pages |
| `CPU_SPEED_CONTROLLER` | class of the CPU speed driver in this chip's iOS 10 kernel |
| `BATTERY_TEMPERATURE` | where the battery's temperature comes from: `battery_charger.h` or `battery_sensor.h` in `device/system/` |
| `WIFI_FILE_SIZE`, `WIFI_REQUEST_SIZE` | how the Wi-Fi driver wants file sizes, and the bytes of the whole request |

`programs` lists what to build with it, one name per line: `cpu_speed`, `wifi`, `gpu`, `camera`, `thermal`, `battery_gauge`,
`tweaks`, `bluetooth_audio`. Each is a function in `scripts/build_model.sh`. `camera` also needs a `camera.h` with the sensors.
`gpu` needs no values from the model.

To add a model:

1. Copy a folder in `models/`, change the values, and list only `cpu_speed`, `wifi` and `tweaks` at first.
2. Add its profile to `n0ir/devices/`, with the matching parts. `tests/test_portable.py` checks that both agree.
3. `n0ir --device <model> tools` builds its programs, into `work/<model>/ios6_programs/`.

## scripts

| | |
|---|---|
| `build_device.sh` | what is the same for every model; it runs `build_installer.sh` |
| `build_model.sh` | what `models/<model>/programs` lists; for `gpu` it runs `build_gpu_compat.sh` and `build_gl_redirector.sh` |
| `build_video_encoder.sh`, `build_video_decoder.sh` | the video plug-ins, with x264 and FFmpeg |
| `build_host.sh` | gaster, img4, iBoot64Patcher and a tweak converter per model, for the computer |
| `build_linker.sh` | Apple's linker, for computers without Xcode |
| `lib/toolchain.sh` | compiler, linker and signing: `xcode.sh` or `portable.sh` |
| `lib/programs.sh` | how one 32-bit program or library is built |

## device/system

| | |
|---|---|
| `n0ir_ui` | starts backboardd with GPU drawing, or with software drawing if the GPU test fails |
| `n0ir_wifiloader`, `n0ir_oscar` | send the Wi-Fi and motion chips their firmware |
| `n0ir_clpc` | keeps the CPU from staying slow while the screen moves |
| `n0ir_thermal` | reports the battery's temperature; iOS 6 keeps the torch off without it |
| `n0ir_gauge` | reads the battery's gauge chip and tells the charger driver the level, on models that have one |
| `n0ir_keywrap` | protects saved passwords with a key file (loaded into securityd) |
| `n0ir_btaudio` | AAC sound on Bluetooth headphones after a gap, and the hands-free connection of AirPods (loaded into BTServer) |
| `n0ir_passcode`, `n0ir_passcoded` | the passcode lock |
| `passcode_stub.s` | calls `n0ir_passcode` from the shared cache; `python/passcode_stub.py` prints the edits |
| `cover_stub.s` | puts album covers in rows, for GPUs other than iPhone5,1's; `python/cover_stub.py` prints the edit |

## device/debug

| | |
|---|---|
| `n0ir_poke` | read or replace bytes in a file; `-s` flushes to storage |
| `n0ir_stackshot`, `n0ir_prof` | thread stacks of a process, sampling profiler |
| `n0ir_ioreg` | IORegistry entries of a class |
| `n0ir_catest` | off-screen test of QuartzCore's GPU drawing |
| `n0ir_frametrace` | frame counts and saved frames, loaded into backboardd |
| `n0ir_crashlog` | registers and stack on a crash, loaded into SpringBoard |
| `n0ir_battery` | charge, voltage and busiest programs once a minute |
| `n0ir_proximity` | switches the proximity sensor on and prints near and far |
