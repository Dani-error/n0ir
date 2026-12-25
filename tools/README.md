# n0ir tools

C programs that run on the iPod and the scripts that build them. `n0ir prepare` builds all of them;
nothing here has to be run by hand. Needs Xcode.

| Folder or script | Builds |
|---|---|
| `installer/` | the program that installs iOS 6 (arm64, runs on Apple's restore ramdisk). `preview.c` draws its screens on the Mac |
| `a8gpu/` | the A8 GPU stack for iOS 6, see its [README](a8gpu/README.md) |
| `build_ios6_helpers.sh` | everything in the two tables below |
| `build_ios6_x264.sh`, `build_ios6_h264dec.sh` | the video encoder and decoder plug-ins |

## Installed on the iPod

| File | Purpose |
|---|---|
| `n0ir_ui.c` | started instead of backboardd: tests the GPU, then starts backboardd with GPU or software drawing |
| `n0ir_gltest.c` | that GPU test |
| `n0ir_chroot.c` | runs the 64-bit shader compiler in its own root |
| `n0ir_wifiloader.c` | loads the Wi-Fi firmware at boot (from Skeuse) |
| `n0ir_oscar.c` | loads the motion chip's firmware at boot |
| `n0ir_clpc.c` | keeps the CPU fast while the screen moves |
| `n0ir_h6isp.c` | camera plug-in (after Skeuse) |
| `n0ir_h264enc.c`, `n0ir_h264dec.c` | video plug-ins on x264 and FFmpeg |
| `n0ir_keywrap.c` | in securityd: protects saved passwords with a random key kept on the iPod (opt-in) |

## For debugging

| File | Purpose |
|---|---|
| `n0ir_poke.c` | read (`-r`) or checked in-place write of file bytes; `-s` flushes to storage |
| `n0ir_stackshot.c`, `n0ir_prof.c` | thread stacks of a process; sampling profiler |
| `n0ir_ioreg.c` | print IORegistry entries of a class |
| `n0ir_catest.c` | off-screen test of QuartzCore's GPU renderer |
| `n0ir_frametrace.c` | in backboardd: swap counts and saved frames |
| `n0ir_crashlog.c` | in SpringBoard: registers and stack on a crash |
| `n0ir_battery.c` | a battery line every minute |
