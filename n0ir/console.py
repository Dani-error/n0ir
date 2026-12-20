# n0ir - checkm8/PongoOS boot framework for the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Terminal presentation: the banner, colours, status lines and prompts.

Everything user-facing goes through here so the tool has one voice. Colour is
used only when stdout is a TTY and NO_COLOR is unset; piped output stays plain.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from ._version import __commit_id__, __version__

_commit = __commit_id__[:8] if __commit_id__ else __version__
_repo_root = Path(__file__).resolve().parent.parent
_branch = subprocess.run(
    ["git", "branch", "--show-current"],
    cwd=_repo_root,
    capture_output=True,
    text=True,
    check=False,
).stdout.strip()
VERSION = f"{_commit}/{_branch}" if _branch else _commit

_USE_COLOR = sys.stdout.isatty() and os.environ.get("NO_COLOR") is None


def _c(code: str) -> str:
    return code if _USE_COLOR else ""


RESET = _c("\033[0m")
BOLD = _c("\033[1m")
DIM = _c("\033[2m")
RED = _c("\033[31m")
GREEN = _c("\033[32m")
YELLOW = _c("\033[33m")
BLUE = _c("\033[34m")
CYAN = _c("\033[36m")
GREY = _c("\033[90m")

_BANNER = r"""
                 █████     ███           
               ███░░░███  ░░░            
   ████████   ███   ░░███ ████  ████████ 
  ░░███░░███ ░███    ░███░░███ ░░███░░███
   ░███ ░███ ░███    ░███ ░███  ░███ ░░░ 
   ░███ ░███ ░░███   ███  ░███  ░███     
   ████ █████ ░░░█████░   █████ █████    
  ░░░░ ░░░░░    ░░░░░░   ░░░░░ ░░░░░     
"""


def banner() -> None:
    """Print the ASCII header, Apple-tool style: logo, tagline, version."""
    sys.stdout.write(CYAN + BOLD + _BANNER + RESET)
    print()
    sys.stdout.write(
        f"  {DIM}checkm8 boot framework for the iPod touch 6G"
        f"  ·  toward native iOS 6{RESET}\n"
    )
    sys.stdout.write(f"  {GREY}{VERSION}  ·  iPod7,1 (N102AP, A8/T7000){RESET}\n\n")


# ---------------------------------------------------------------- status lines
def step(msg: str) -> None:
    print(f"{BLUE}==>{RESET} {BOLD}{msg}{RESET}")


def info(msg: str) -> None:
    print(f"  {msg}")


def ok(msg: str) -> None:
    print(f"  {GREEN}✓{RESET} {msg}")


def warn(msg: str) -> None:
    print(f"  {YELLOW}!{RESET} {msg}")


def error(msg: str) -> None:
    print(f"{RED}✗ {msg}{RESET}", file=sys.stderr)


def field(name: str, value: str, width: int = 10) -> None:
    """A right-aligned label and its value, for device info tables."""
    print(f"  {GREY}{name.rjust(width)}{RESET}  {value}")


# ---------------------------------------------------------------- prompts
def ask(prompt: str, default: bool = True) -> bool:
    """Yes/no question. Non-interactive stdin returns the default."""
    if not sys.stdin.isatty():
        return default
    hint = "[Y/n]" if default else "[y/N]"
    try:
        reply = input(f"  {YELLOW}?{RESET} {prompt} {hint} ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print()
        return False
    if not reply:
        return default
    return reply[0] == "y"


def pause(prompt: str = "Press Enter to continue") -> None:
    if sys.stdin.isatty():
        try:
            input(f"  {DIM}{prompt}…{RESET} ")
        except (EOFError, KeyboardInterrupt):
            print()
