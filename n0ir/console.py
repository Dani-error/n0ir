# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Terminal presentation: the banner, colours, status lines and prompts.

Everything user-facing goes through here so the tool has one voice. Colour is
used only when stdout is a TTY and NO_COLOR is unset; piped output stays plain.
"""
from __future__ import annotations

import contextlib
import os
import re
import shutil
import sys
from dataclasses import dataclass
from select import select as ready
from typing import Callable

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

# The install screen's logo (tools/device/installer/screen.h).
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
    print(f"\n   iOS 6 on 64-bit iOS devices  {GREY}{VERSION}{RESET}\n")


# ---------------------------------------------------------------- status lines
def title(msg: str) -> str:
    return f"{BLUE}==>{RESET} {BOLD}{msg}{RESET}"


def step(msg: str) -> None:
    print(title(msg))


def info(msg: str) -> None:
    print(f"  {msg}")


def ok(msg: str) -> None:
    print(f"  {GREEN}✓{RESET} {msg}")


def warn(msg: str) -> None:
    print(f"  {YELLOW}!{RESET} {msg}")


def error(msg: str) -> None:
    print(f"{RED}✗ {msg}{RESET}", file=sys.stderr)


def row(name: str, value: str, width: int = 10) -> str:
    """A right-aligned label and its value, for device info tables."""
    return f"  {GREY}{name.rjust(width)}{RESET}  {value}"


def field(name: str, value: str) -> None:
    print(row(name, value))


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


# ---------------------------------------------------------------- lists to choose from
@dataclass(frozen=True)
class Choice:
    key: str            # what to press for it
    label: str
    note: str = ""
    value: object = None


@dataclass(frozen=True)
class Screen:
    """A list to choose from, and what stands above it."""
    lines: list[str]
    choices: list[Choice]
    default: int = 0


_KEYS = {"\x1b[A": "up", "\x1bOA": "up", "k": "up", "\x1b[B": "down", "\x1bOB": "down", "j": "down",
         "\r": "enter", "\n": "enter", "\x1b": "leave", "\x03": "leave", "\x04": "leave", "": "leave"}
_TICK = 0.2             # seconds between two looks at `changed`


def _cut(line: str, columns: int) -> str:
    """Cut to the width of the terminal, not counting colours: a wrapped line could not be redrawn."""
    out, left = [], columns - 1
    for part in re.split(r"(\033\[[0-9;]*m)", line):
        if part.startswith("\033"):
            out.append(part)
        else:
            out.append(part[:left])
            left -= len(out[-1])
    return "".join(out)


def _rows(choices: list[Choice], at: int | None = None) -> list[str]:
    wide = max(len(c.label) for c in choices)
    rows = []
    for i, c in enumerate(choices):
        here = i == at
        text = f"  {'›' if here else ' '} {c.key}  {c.label.ljust(wide) if c.note else c.label}"
        rows.append(f"{CYAN + BOLD if here else ''}{text}{RESET if here else ''}" + (f"   {GREY}{c.note}{RESET}" if c.note else ""))
    return rows


def select(draw: Callable[[], Screen], changed: Callable[[], bool] = lambda: False) -> Choice | None:
    """Let the user pick from a list, with the arrow keys or a choice's key. None: they left.

    `draw` makes the screen and is asked again whenever `changed` says so. Without a real terminal the list is printed
    once and the key is typed.
    """
    screen = draw()
    if _can_draw(len(screen.lines) + len(screen.choices) + 2):
        return _pick(draw, changed)
    print("\n".join([*screen.lines, *_rows(screen.choices)]))
    default = screen.choices[screen.default].key
    while True:
        try:
            typed = input(f"  > [{default}] ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return None
        found = next((c for c in screen.choices if c.key == (typed or default)), None)
        if found:
            return found
        warn("Type one of: " + ", ".join(c.key for c in screen.choices))


def _can_draw(lines: int) -> bool:
    if not (sys.stdin.isatty() and sys.stdout.isatty()) or os.environ.get("TERM", "dumb") == "dumb":
        return False
    try:
        import termios  # noqa: F401
    except ImportError:
        return False
    return shutil.get_terminal_size().lines > lines


def _key(fd: int) -> str:
    """One key press. An arrow arrives as three bytes at once, the Escape key as one."""
    text = os.read(fd, 1)
    if text == b"\x1b":
        while len(text) < 3 and ready([fd], [], [], 0.05)[0]:
            text += os.read(fd, 1)
    return text.decode(errors="replace")


def _pick(draw: Callable[[], Screen], changed: Callable[[], bool]) -> Choice | None:
    import termios
    import tty
    fd = sys.stdin.fileno()
    before = termios.tcgetattr(fd)
    hint = f"  {GREY}↑ ↓ to move, Return to choose{RESET}"
    screen = draw()
    at, moved, shown = screen.default, False, 0
    sys.stdout.write("\033[?25l")

    def clear() -> None:
        if shown:
            sys.stdout.write(f"\033[{shown}A\r\033[J")

    try:
        tty.setcbreak(fd)
        while True:
            columns = shutil.get_terminal_size().columns
            text = [_cut(line, columns) for line in (*screen.lines, *_rows(screen.choices, at), "", hint)]
            clear()
            print("\n".join(text), flush=True)
            shown = len(text)
            while not ready([fd], [], [], _TICK)[0]:
                if changed():
                    new = draw()
                    kept = next((i for i, c in enumerate(new.choices) if c.key == screen.choices[at].key), new.default)
                    screen, at = new, kept if moved else new.default        # a list nobody touched may suggest something else
                    break
            else:
                pressed = _key(fd)
                action = _KEYS.get(pressed)
                direct = next((i for i, c in enumerate(screen.choices) if c.key == pressed.lower()), None)
                if direct is not None or action == "enter":
                    clear()
                    return screen.choices[at if direct is None else direct]
                if action == "leave":
                    clear()
                    return None
                if action:
                    at, moved = (at + {"up": -1, "down": 1}[action]) % len(screen.choices), True
    except KeyboardInterrupt:           # Ctrl-C arrives as a signal in this mode
        clear()
        return None
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, before)
        sys.stdout.write("\033[?25h")
        sys.stdout.flush()
