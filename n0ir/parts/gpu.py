# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
from __future__ import annotations

import os
import shutil
from dataclasses import dataclass

from ..errors import N0irError
from .base import Build, Part

GL_TEST = "usr/libexec/n0ir_gltest"
GPU_NEEDS = (
    "usr/lib/n0irgl/OpenGLES.framework/OpenGLES",
    "usr/lib/libn0irGPUCompat.dylib",
    "System/Library/Frameworks/OpenGLE1.framework/Info.plist",          # without it: no GL context, no message
    "System/Library/Frameworks/OpenGLE1.framework/GLEngin1.bundle/GLEngin1",
    "System/Library/Extensions/AGXGLDriver.bundle/AGXGLDriver",
    "System/Library/LaunchDaemons/com.n0ir.agxcompilerd.plist",
    "private/var/n0ir64/usr/lib/dyld",
    "private/var/n0ir64/usr/libexec/agx_compilerd",
)


@dataclass(frozen=True)
class Gpu(Part):
    """iOS 10's own graphics driver, made ready for iOS 6 by tools/python/gpu. Without it the UI is drawn in software."""

    @property
    def for_tools(self) -> tuple[str, ...]:
        return ("System/Library/Caches/com.apple.dyld", "usr/lib/dyld", *(f"System/Library/{n}" for n in (
            "PrivateFrameworks/AGXCompilerCore.framework", "PrivateFrameworks/IOAccelerator.framework",
            "Frameworks/OpenGLES.framework", "Extensions/AGXGLDriver.bundle")))

    def add(self, b: Build) -> list[str]:
        if not b.gpu:
            return []
        for rel in GPU_NEEDS:
            if not os.path.isfile(os.path.join(b.gpu, rel)):
                raise N0irError(f"{b.gpu} has no /{rel}; make it with tools/python/gpu/build_overlay.py")
        added = []
        for base, _dirs, names in os.walk(b.gpu):
            for n in names:
                src = os.path.join(base, n)
                rel = os.path.relpath(src, b.gpu)
                dst = os.path.join(b.out, rel)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                if os.path.exists(dst):
                    os.remove(dst)
                try:
                    os.link(src, dst)           # the arm64 shared cache alone is 811 MB
                except OSError:
                    shutil.copy2(src, dst)
                added.append(rel)
        return [*sorted(added), b.program(GL_TEST)]
