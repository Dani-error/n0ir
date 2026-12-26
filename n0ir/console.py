# n0ir - iOS 6 on the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Terminal presentation: the banner, colours, status lines and prompts.

Everything user-facing goes through here so the tool has one voice. Colour is
used only when stdout is a TTY and NO_COLOR is unset; piped output stays plain.
"""
from __future__ import annotations

import contextlib
import os
import sys

try:
    from ._version import __version__
except ImportError:                 # a plain checkout, never installed
    __version__ = "dev"

VERSION = __version__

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

# The install screen's logo (tools/ipod/installer/screen.h).
LOGO = """\
.......XXXXX....XXXXX.......
......XXXXXXXXXXXXXXXX......
......XXXXXXXXXXXXXXXX......
......XXXXXXXXXXXXXXXX......
......oooooooooooooooo......
......oooooooooooooooo......
.XX..XXXXXXXXXXXXXXXXXX..XX.
..XXXXXXXXXXXXXXXXXXXXXXXX..
....XXXXXXXXXXXXXXXXXXXX....
............................
............................
...........XXXXX...XX.......
..........XXXXXXX..XX.......
..........XX...XX...........
XXXXXX....XX..XXX..XX..XX.XX
XXXXXXX...XX.XXXX..XX..XXXXX
XX...XX...XXXX.XX..XX..XXX..
XX...XX...XXX..XX..XX..XX...
XX...XX...XX...XX..XX..XX...
XX...XX...XXXXXXX..XX..XX...
XX...XX....XXXXX...XX..XX...
""".splitlines()


def logo_lines() -> list[str]:
    """Two pixels per character, one above the other."""
    rows = [""] + [r.replace(".", " ") for r in LOGO]
    rows = [r.ljust(len(LOGO[0])) for r in rows + [""] * (len(rows) % 2)]
    out = []
    for top, low in zip(rows[::2], rows[1::2]):
        out.append("".join("\u2592" if "o" in pair else " \u2580\u2584\u2588"[(pair[0] == "X") + 2 * (pair[1] == "X")]
                           for pair in zip(top, low)).rstrip())
    return out


def banner() -> None:
    print()
    for line in logo_lines():
        print(f"   {CYAN}{line}{RESET}")
    print(f"\n   iOS 6 on the iPod touch 6G  {GREY}{VERSION}{RESET}\n")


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


# ---------------------------------------------------------------- progress
_shown = None


def progress(label: str, fraction: float) -> None:
    """A bar that redraws itself in place; when piped, one line every quarter."""
    global _shown
    pc = max(0, min(100, int(fraction * 100)))
    if (label, pc) == _shown:
        return
    if _USE_COLOR:
        print(f"\r  {label}  {CYAN}{chr(0x2588) * (pc // 4)}{GREY}{chr(0x2591) * (25 - pc // 4)}{RESET} {pc:3d}%",
              end="", flush=True)
    elif pc % 25 == 0:
        print(f"  {label}: {pc}%", flush=True)
    _shown = (label, pc)


def progress_end() -> None:
    global _shown
    if _shown and _USE_COLOR:
        print()
    _shown = None


@contextlib.contextmanager
def progress_bar(label: str, total: int):
    """Gives a function that wraps a file and shows how much was written to it."""
    class Counted:
        done = 0

        def __init__(self, out):
            self.out = out

        def write(self, data) -> int:
            self.out.write(data)
            self.done += len(data)
            progress(label, self.done / total if total else 1)
            return len(data)
    try:
        yield Counted
    finally:
        progress_end()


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
