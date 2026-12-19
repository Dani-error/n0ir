# n0ir - checkm8/PongoOS boot framework for the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""n0ir: a checkm8/PongoOS boot framework for the iPod touch 6G, built toward
running genuine iOS 6 (armv7 userland) on its A8 host kernel.

Public surface is the CLI (`n0ir.cli.main`); the modules — device, dfu,
checkm8, pongo, boot — are also usable as a library.
"""
from .console import VERSION

__all__ = ["VERSION"]
