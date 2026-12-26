# GPU

iOS 6 has no driver for the A8's GPU (PowerVR GX6450), only the iPhone 5's. n0ir takes the 32-bit OpenGL ES libraries out of iOS
10.2.1's shared cache and loads them into iOS 6's backboardd, which draws the whole interface. A full-screen frame takes about 3 ms.
Drawing in software works too, at 12 to 20 fps in heavy scenes.

The scripts in `tools/python/gpu` come from Skeuse and were changed for the A8. On the A9, OpenGL ES runs on top of Metal. On the A8 it does not:

```
OpenGLES > GLEngine > AGXGLDriver > AGXCompilerConnection, IOAccelerator > kernel
```

## Loading iOS 10's libraries in iOS 6

`build_overlay.py` runs the steps:

| Step | File |
|---|---|
| cut the libraries out of the cache | `extract_a8gpu.py` |
| rebuild their link information, align, rename | `rebuild_a8.py`, `link_se_gpu_compat.py` |
| pack the segments | `compact_gpu_dylib.py` |
| build the replacement for functions iOS 6 lacks | `build_gpu_compat.sh`, `n0ir_gpucompat.c`, `n0ir_gl_rowbytes.c` |
| build a stand-in for `OpenGLES` that points to the new one | `build_gl_redirector.sh` |

- **Names.** Libraries that iOS 6 has too are renamed, always to the same length: `GLEngin1`, `libGFXShar10`, `libGLProgrammabilit1`,
  `IOAccelerat10`, `libGPUSupportMercur1`, `OpenGLE1`. iOS 6's own `libGPUSupportMercury` passes the wrong structure sizes
  (`AGXDevice outputCount mismatch 0x160 0x258`).
- **Address space.** Straight from the cache, a library reserves up to 425 MB, and loading fails with "out of address space". Packing
  takes the set from about 2 GB to 4.4 MB.
- **Commpage.** iOS 10's code reads it at 0xffff4000. It is at 0xffff1000 here, so those reads are edited.
- **Version.** QuartzCore wants OpenGLES with compatibility version 1.0.0. The linker's default of 0.0.0 makes backboardd crash in a loop.
- **`OpenGLE1.framework/Info.plist`** has to exist. `libGFXShar10` finds the engine by its bundle identifier, and without the file there is
  no OpenGL context and no error message.
- **Signing** comes last and only once.

Only backboardd sees the new libraries, through `DYLD_FRAMEWORK_PATH=/usr/lib/n0irgl`. Apps keep iOS 6's.

## Shader compiler

`AGXCompilerConnection` sends shaders to a service that exists only as 64-bit code. Without it even `glCheckFramebufferStatus` fails, with
0x8cdd. iOS 6 cannot start the service, so:

- `n0ir_gpucompat.c` replaces the one XPC call with a request over a Unix socket.
- `agx_compilerd.c`, a 64-bit program, answers it with Apple's `AGXCompilerCore`.
- It runs in a chroot, `/private/var/n0ir64`, which holds iOS 10's 64-bit `dyld`, its shared cache (811 MB) and the compiler. `dyld` has to
  be the 64-bit part only, because the kernel picks the 32-bit one.
- The kernel refuses to map a shared cache for a process in a chroot, or from another volume. `chroot_shared_region` lifts all three
  checks; with only two of them lifted, it still fails with errno 22.
- The reply's field `error` means success when it is 1.

With `n0ir ios6 debug`, the compiler logs to `/var/log/agx_compilerd.log`.

## Pictures with padded rows

iOS 6's QuartzCore describes them with `GL_APPLE_row_bytes`, which iOS 10's engine rejects. They come out sheared: 400 of 472 test
pixels were wrong. `n0ir_gl_rowbytes.c` wraps the upload calls. It also converts xRGB1555.

CoreVideo asks for the row width before it changes it, and puts it back afterwards. iOS 10's engine does not answer, so the next upload read
with whatever was on the stack as its width, and My Talking Tom crashed. The wrapper answers that question (`glGetIntegerv`), too.

## GPU or software

launchd starts `n0ir_ui` in place of backboardd. It runs `n0ir_gltest` and then becomes backboardd, with the new OpenGL ES only if the test
passed. It also picks software after 3 crashes, or after 10 starts within 30 seconds of each other. Resprings do not count: a start is a
crash only if `LatestCrash-backboardd.plist` is newer than the start before. A file `/var/mobile/Library/Logs/ui_software` forces software.

Do not ask launchd about the job from inside `n0ir_ui`. `launch_msg` takes over the job's `LAUNCHD_TRUSTED_FD`, and backboardd can then no
longer start apps.

To test without touching the interface, run `n0ir_gltest 6`; add `t` to log every driver call. `DYLD_PRINT_*` does nothing for backboardd.
