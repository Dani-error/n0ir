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
