#!/usr/bin/env python3
# n0ir - iOS 6 on iPod touch 6G. SPDX-License-Identifier: GPL-2.0-or-later
# Assisted-by: Claude Code
"""Everything GPU drawing needs on the iPod, as one tree for `n0ir prepare`.

usage: build_overlay.py <mounted iOS 10.2.1 (14D27) iPod7,1 root filesystem> <helpers dir> <new output directory>

The helpers directory is the output of tools/build_ios6_helpers.sh. Needs Xcode. The
output holds Apple files: keep it under work/, never commit it.
"""
import os, plistlib, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
CACHES = "System/Library/Caches/com.apple.dyld"
CORE = "System/Library/PrivateFrameworks/AGXCompilerCore.framework"
ARM64 = "private/var/n0ir64"

def put(src, out, rel, mode=0o755):
    dst = os.path.join(out, rel)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copyfile(src, dst)
    os.chmod(dst, mode)

def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    root, helpers, out = map(os.path.abspath, sys.argv[1:])
    need = [f"{root}/{CACHES}/dyld_shared_cache_{a}" for a in ("armv7s", "arm64")]
    need += [f"{root}/usr/lib/dyld", f"{root}/{CORE}/AGXCompilerCore", f"{helpers}/n0ir_chroot"]
    for path in need:
        if not os.path.isfile(path):
            sys.exit(f"missing {path}")
    subprocess.run([sys.executable, os.path.join(HERE, "build_stack.py"), need[0], out], check=True)
    os.makedirs(f"{out}/System/Library/Frameworks/OpenGLES.framework")
    subprocess.run(["bash", os.path.join(HERE, "build_redirector.sh")], check=True,
                   env={**os.environ, "N0IR_GPU_OUT": out})
    # Only backboardd looks in n0irgl (DYLD_FRAMEWORK_PATH); everything else keeps iOS 6's GL.
    os.makedirs(f"{out}/usr/lib/n0irgl")
    shutil.move(f"{out}/System/Library/Frameworks/OpenGLES.framework", f"{out}/usr/lib/n0irgl/OpenGLES.framework")
    subprocess.run(["bash", os.path.join(HERE, "build_shim.sh"), f"{out}/shim"], check=True)
    put(f"{out}/shim/libn0irGPUCompat.dylib", out, "usr/lib/libn0irGPUCompat.dylib")
    put(f"{out}/shim/agx_compilerd", out, f"{ARM64}/usr/libexec/agx_compilerd")
    shutil.rmtree(f"{out}/shim")
    # libGFXShar10 looks for the framework by its identifier to find the GL engine inside it. Without
    # this file there is no error, just no GL context.
    for src, dst in (("Frameworks/OpenGLES.framework", "Frameworks/OpenGLE1.framework"),
                     ("Extensions/AGXGLDriver.bundle", "Extensions/AGXGLDriver.bundle"),
                     ("PrivateFrameworks/IOAccelerator.framework", "PrivateFrameworks/IOAccelerat10.framework")):
        with open(f"{root}/System/Library/{src}/Info.plist", "rb") as f:
            info = plistlib.load(f)
        info["CFBundleExecutable"] = os.path.splitext(os.path.basename(dst))[0]
        with open(f"{out}/System/Library/{dst}/Info.plist", "wb") as f:
            plistlib.dump(info, f)
    # The arm64 side: iOS 10's dyld, shared cache and shader compiler, run in a chroot.
    # The kernel is patched to prefer 32-bit code in a file that holds both, so dyld goes in as arm64 only.
    os.makedirs(f"{out}/{ARM64}/usr/lib", exist_ok=True)
    subprocess.run(["lipo", "-thin", "arm64", f"{root}/usr/lib/dyld", "-output", f"{out}/{ARM64}/usr/lib/dyld"], check=True)
    os.chmod(f"{out}/{ARM64}/usr/lib/dyld", 0o755)
    put(need[1], out, f"{ARM64}/{CACHES}/dyld_shared_cache_arm64", 0o644)
    for name in os.listdir(f"{root}/{CORE}"):
        if name == "AGXCompilerCore" or name.endswith((".tds", ".plist")):
            put(f"{root}/{CORE}/{name}", out, f"{ARM64}/{CORE}/{name}", 0o755 if name == "AGXCompilerCore" else 0o644)
    put(f"{helpers}/n0ir_chroot", out, "usr/libexec/n0ir_chroot")
    plist = "com.n0ir.agxcompilerd.plist"
    put(os.path.join(HERE, plist), out, f"System/Library/LaunchDaemons/{plist}", 0o644)
    print(f"GPU overlay in {out}")

if __name__ == "__main__":
    main()
