# n0ir tools

Small auxiliary sources that aren't part of the Python package.

## `n0ir_sh.c` — minimal arm64 shell for the SSH ramdisk

A tiny (~50KB) replacement `/bin/sh` for stage-2.1 SSH ramdisks on A8. The
"full" arm64 SSH payloads in circulation (e.g. SSHRD_Script's `sshtars`) ship a
`/bin/sh` that links against `libiconv.2.dylib`; the libiconv target either
doesn't exist (symlink dangles without a dyld_shared_cache) or, when supplied
from `dsc_extractor`, is 8KB-aligned and fails to mmap on A8's 16KB pages. This
shell depends only on `/usr/lib/libSystem.B.dylib` (which ships on the stock
restore ramdisk) and is 16KB-page-aligned.

Grammar is intentionally minimal but covers everything `n0ir rootfs --probe` /
`--stage` need: `-c "cmdline"`, simple exec, `;`, `&&`, `||`, pipelines, input
and output redirects (`<`, `>`, `>>`, `2>`), `cd` and `exit` builtins. Not
supported: quoting beyond simple double-quotes, variable expansion, globbing,
backticks, heredocs.

### Build

```
xcrun -sdk iphoneos clang -arch arm64 -mios-version-min=8.0 \
  -Os -Wl,-no_adhoc_codesign -o n0ir_sh n0ir_sh.c
codesign -f -s - n0ir_sh                # ad-hoc, needed for iOS exec
```

Then drop at `./bin/sh` in the ramdisk SSH-payload tar.

## `n0ir_untar.c` — minimal tar-stream extractor for staging

Stage-4 staging copies the ~865 MB iOS 6 root tree onto the new APFS volume over
the ssh exec channel. The payload's `/usr/bin/tar` is dynamic and needs
`libiconv.2.dylib`; the cache-extracted dylib can't be ad-hoc signed cleanly
(`codesign` strict-validation fails on it, the host `ldid` is broken), so dyld
rejects it. Same libiconv trap as the shell — so, same fix: a freshly-compiled
static binary (libSystem only) that signs cleanly. `n0ir_untar` reads a tar
archive from stdin and extracts it under a destination dir, handling the ustar
prefix field and GNU long-name/long-link entries (deep iOS framework paths),
regular files, directories and symlinks.

```
xcrun -sdk iphoneos clang -arch arm64 -mios-version-min=8.0 \
  -Os -Wl,-no_adhoc_codesign -o n0ir_untar n0ir_untar.c
codesign -f -s - n0ir_untar             # ad-hoc, needed for iOS exec
```

Drop at `./bin/untar` in the payload tar, then stream onto the device:

```
gtar -cf - -C <src> . | ssh root@device "untar /mnt/iOS6"
```

## iOS 6 userland tools

| File | Purpose |
|---|---|
| `build_ios6_helpers.sh` | builds the armv7 helpers below into `work/ios6_helpers` |
| `n0ir_poke.c` | read (`-r`) or checked in-place write of file bytes |
| `n0ir_stackshot.c` | thread stacks of a running process |
| `n0ir_prof.c` | sampling profiler: stacks of running threads only |
| `n0ir_gltest.c` | off-screen test of the A8 GPU stack, in its own process |
| `n0ir_catest.c` | off-screen test of QuartzCore's own GPU renderer: IOSurface target, blending, padded and 16-bit images, speed |
| `n0ir_ioreg.c` | print IORegistry entries of a class |
| `n0ir_chroot.c` | run a program with another root (arm64 helpers) |
| `n0ir_frametrace.c` | injected into backboardd: swap counts and saved frames |
| `n0ir_crashlog.c` | injected into SpringBoard: registers and stack on a crash |
| `n0ir_wifiloader.c` | loads the BCM4345 Wi-Fi firmware at boot (from Skeuse) |
| `n0ir_keywrap.c` | inserted into securityd: wraps keychain keys with a random key kept on the iPod (opt-in) |
| `build_ios6_overlay.py`, `push_ios6_overlay.sh` | USB and SSH overlay for a new flash |
| `build_hfs_flash.py` | flash image from the stock tree and `n0ir ios6 build` output |

See `docs/ios6-setup.md` for the order to run them in.
