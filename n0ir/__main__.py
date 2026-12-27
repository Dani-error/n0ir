# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Enables ``python -m n0ir``."""
from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
