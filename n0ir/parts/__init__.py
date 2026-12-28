# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The pieces of hardware iOS 6 needs help with. A device's profile (n0ir/devices) lists the ones it has.

A part is a small class whose fields hold what differs between devices, and whose `add` writes files into the adapted tree.
"""
from .base import Build, Part
from .bluetooth import Bluetooth, BluetoothAudio
from .camera import Camera, Video
from .gpu import Gpu
from .motion import Motion
from .power import BatteryGauge, CpuSpeed, Thermal
from .system import Capabilities, Touch, Usb
from .wifi import Wifi

__all__ = ["BatteryGauge", "Bluetooth", "BluetoothAudio", "Build", "Camera", "Capabilities", "CpuSpeed", "Gpu", "Motion", "Part",
           "Thermal", "Touch", "Usb", "Video", "Wifi"]
