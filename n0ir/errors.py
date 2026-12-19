# n0ir - checkm8/PongoOS boot framework for the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Exception types shared across the package.

The CLI catches N0irError at the top level and prints its message without a
traceback: these are expected, user-actionable conditions (wrong device, a
missing tool, a dropped exploit), not bugs.
"""
from __future__ import annotations


class N0irError(Exception):
    """A condition the user can act on; printed as a clean error, no traceback."""


class ToolMissing(N0irError):
    """A required external tool (gaster, irecovery, libusb) was not found."""


class DeviceError(N0irError):
    """The connected device is missing, in the wrong mode, or the wrong model."""


class ExploitError(N0irError):
    """checkm8 did not take, or PongoOS did not come up."""


class USBError(N0irError):
    """A USB transfer or permission problem."""
