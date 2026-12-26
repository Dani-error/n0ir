# tools

Code that runs on the iPod, except for `host/`. On a Mac with Xcode `n0ir prepare` builds it; to build by hand, run
`tools/build.sh <folder>`. Linux uses ready-built programs, and `n0ir tools` makes them again
([more](../docs/development.md#programs-for-the-ipod)).

| Folder | |
|---|---|
| `system/` | services iOS 6 needs on this iPod |
| `gpu/` | iOS 10's OpenGL ES for iOS 6, and its shader compiler ([notes](../docs/research/gpu.md)) |
| `media/` | camera, video encoder and decoder plug-ins |
| `tweaks/` | loads and converts tweaks; only with the jailbreak |
| `installer/` | the program that installs iOS 6 |
| `debug/` | for use over SSH |
| `host/` | builds gaster, img4, iBoot64Patcher and the tweak converter for the computer, on macOS and Linux |
| `common/` | compiler, linker and signing for the scripts, the symbols of iOS's libraries, entitlements |
| `sdk/` | our own headers, for building without Xcode |

## system

| | |
|---|---|
| `n0ir_ui` | starts backboardd with GPU drawing, or with software drawing if the GPU test fails |
| `n0ir_wifiloader`, `n0ir_oscar` | send the Wi-Fi and motion chips their firmware |
| `n0ir_clpc` | keeps the CPU from staying slow while the screen moves |
| `n0ir_thermal` | reports the battery's temperature; iOS 6 keeps the torch off without it |
| `n0ir_keywrap` | protects saved passwords with a key file (loaded into securityd) |
| `n0ir_passcode`, `n0ir_passcoded` | the passcode lock |
| `passcode_stub` | prints the shared-cache edits that call `n0ir_passcode` |

## debug

| | |
|---|---|
| `n0ir_poke` | read or replace bytes in a file; `-s` flushes to storage |
| `n0ir_stackshot`, `n0ir_prof` | thread stacks of a process, sampling profiler |
| `n0ir_ioreg` | IORegistry entries of a class |
| `n0ir_catest` | off-screen test of QuartzCore's GPU drawing |
| `n0ir_frametrace` | frame counts and saved frames, loaded into backboardd |
| `n0ir_crashlog` | registers and stack on a crash, loaded into SpringBoard |
| `n0ir_battery` | charge, voltage and busiest programs once a minute |
