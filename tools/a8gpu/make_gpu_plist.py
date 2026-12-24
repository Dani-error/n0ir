#!/usr/bin/env python3
"""make_gpu_plist.py <backboardd.plist> <out>: the same launchd job with GPU drawing on.

DYLD_FRAMEWORK_PATH makes only backboardd load the ported GL stack; apps and the shared cache stay as they are.
"""
import plistlib
import sys

with open(sys.argv[1], "rb") as f:
    job = plistlib.load(f)
job.setdefault("EnvironmentVariables", {}).update({
    "CA_NO_ACCEL": "0", "CA_ENABLE_OGL": "1", "CA_ENABLE_TILING": "0", "CA_DISABLE_DETACHED": "1",
    "DYLD_FRAMEWORK_PATH": "/usr/lib/n0irgl"})
with open(sys.argv[2], "wb") as f:
    plistlib.dump(job, f)
