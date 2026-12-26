# n0ir - iOS 6 on the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
from __future__ import annotations

import gzip
import os
import plistlib
from dataclasses import dataclass

from .. import console
from ..errors import N0irError
from .base import Build, Part, digest

CAMERA_PLUGIN = "System/Library/MediaCapture/H6ISP.mediacapture"
CAMERA_DIR = "System/Library/MediaCapture/H6ISP"
MEDIATOOLBOX = "System/Library/Frameworks/MediaToolbox.framework"
CAMERA_PLISTS = ("AVCaptureSession.plist", "CameraRollValidator.plist", "CameraSetup.plist",
                 "MediaValidator.plist", "PassthroughTrimValidator.plist")
VIDEO_PLUGINS = (("System/Library/VideoEncoders/H264H2.videoencoder", "record", "tools/scripts/build_video_encoder.sh"),
                 ("System/Library/VideoDecoders/H264H2.videodecoder", "play", "tools/scripts/build_video_decoder.sh"))


def capture_settings(iphone5: bytes) -> bytes:
    """AVCaptureSession.plist without HDR and stabilisation, which need the iPhone 5's own camera driver.

    Video recordings (the High preset) become 720p: the software encoder manages about 40 frames a second
    at 1080p with nothing else running, which leaves no room for the rest of the camera's work.
    """
    def strip(obj):
        if isinstance(obj, dict):
            return {k: False if k in ("HDR", "hdrSupported", "stabilizationSupported") else strip(v)
                    for k, v in obj.items() if k != "SupportedStabilizationMethod"}
        return [strip(v) for v in obj] if isinstance(obj, list) else obj
    settings = strip(plistlib.loads(iphone5))
    for device in settings.get("AVCaptureDevices", []):
        high, hd = (device.get(f"AVCaptureSessionPreset{n}") for n in ("High", "1280x720"))
        if high and hd:
            high["VideoCompressionProperties"] = hd["VideoCompressionProperties"]
            for part in ("Capture", "Sensor"):
                high["LiveSourceOptions"][part] = hd["LiveSourceOptions"][part]
    return plistlib.dumps(settings, fmt=plistlib.FMT_BINARY)


@dataclass(frozen=True)
class Camera(Part):
    """Our H6ISP plug-in (tools/ipod/media/n0ir_h6isp.c) with the firmware and calibration of the device's own iOS 10."""
    settings: str                                   # folder in MediaToolbox, by board: N102
    firmware: str
    setfiles: tuple[tuple[str, int, int, str], ...]     # inside iOS 10's plug-in: name, offset, size, truncated SHA-256

    @property
    def from_ios10(self) -> tuple[str, ...]:
        return (CAMERA_PLUGIN, self.firmware)

    def add(self, b: Build) -> list[str]:
        done = [b.program(CAMERA_PLUGIN)]
        name = os.path.basename(self.firmware).removesuffix(".gz")
        done.append(b.write(f"{CAMERA_DIR}/{name}", gzip.decompress(b.firmware(self.firmware))))
        apple = b.firmware(CAMERA_PLUGIN)
        for name, off, size, want in self.setfiles:
            data = apple[off:off + size]
            if digest(data) != want:
                raise N0irError(f"{name} not found in {b.ios10}; it must be this device's iOS 10.2.1")
            done.append(b.write(f"{CAMERA_DIR}/{name}", data))
        # Settings are looked up by model: keep the defaults in use today (volume limits are in the
        # same folder) and take only the camera's from the iPhone 5.
        base = os.path.join(b.rootfs, MEDIATOOLBOX, "Default")
        for name in sorted(n for n in os.listdir(base) if n.endswith(".plist")):
            data = b.stock(f"{MEDIATOOLBOX}/{'N41' if name in CAMERA_PLISTS else 'Default'}/{name}")
            done.append(b.write(f"{MEDIATOOLBOX}/{self.settings}/{name}",
                                capture_settings(data) if name == CAMERA_PLISTS[0] else data))
        return done


@dataclass(frozen=True)
class Video(Part):
    """Software H.264 plug-ins, for chips without the video blocks iOS 6's own ones drive."""

    def add(self, b: Build) -> list[str]:
        done = []
        for rel, what, script in VIDEO_PLUGINS:
            if b.has(rel):
                done.append(b.program(rel))
            else:
                path = os.path.join(b.helpers or "", os.path.basename(rel))
                console.warn(f"no {path}: videos will not {what} ({script} builds it)")
        return done
