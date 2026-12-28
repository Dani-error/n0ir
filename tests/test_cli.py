# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Choosing a device, the menu, and that every device has its page."""
import contextlib
import io
import os
import pty
import tempfile
import threading
import time
import unittest
from dataclasses import replace
from unittest import mock

from n0ir import cli, console, devices, install, sources
from n0ir.device import Device, Mode
from n0ir.devices import IPHONE6_1, IPOD7_1
from n0ir.errors import N0irError

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PHONE = Device(Mode.DFU, target=IPHONE6_1)
PHONE_IOS6 = Device(Mode.NORMAL, target=IPHONE6_1, product_type="iPhone6,1", version="6.1.4")


def read(name: str) -> str:
    with open(os.path.join(ROOT, name), encoding="utf-8") as f:
        return f.read()


class Home(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = folder.name
        self.out = io.StringIO()
        for patch in (mock.patch.dict(os.environ, {"N0IR_HOME": self.dir}), contextlib.redirect_stdout(self.out),
                      mock.patch.object(install, "DEVICE", None)):
            patch.__enter__()
            self.addCleanup(patch.__exit__, None, None, None)

    def connect(self, *found: Device, tty: bool = False):
        for patch in (mock.patch.object(cli.device, "detect_all", return_value=list(found)),
                      mock.patch.object(cli.device.usb, "present", return_value=[]),
                      mock.patch.object(cli.sys, "stdin", mock.Mock())):
            patch.__enter__()
            self.addCleanup(patch.__exit__, None, None, None)
        cli.sys.stdin.isatty.return_value = tty

    def choose(self, *argv: str):
        return cli.choose_device(cli.build_parser().parse_args(argv))


    def answer(self, *picks):
        """Each pick gets the choices of the screen that is shown, and returns one of them."""
        picks = iter(picks)
        self.screens = []

        def select(draw, changed=None):
            self.screens.append(draw())
            return next(picks)(self.screens[-1].choices)

        patch = mock.patch.object(console, "select", side_effect=select)
        self.addCleanup(patch.stop)
        return patch.start()


class TestChoosing(Home):
    def test_the_option_wins_then_the_connected_one(self):
        self.connect(PHONE)
        self.assertIs(self.choose("--device", "iPod7,1", "boot"), IPOD7_1)
        self.assertIs(self.choose("boot"), IPHONE6_1)

    def test_two_connected_devices_are_never_guessed(self):
        self.connect(PHONE, Device(Mode.DFU, target=IPOD7_1))
        cli._use(IPHONE6_1)
        with self.assertRaisesRegex(N0irError, "More than one"):
            self.choose("boot")

    def test_nothing_is_guessed(self):
        self.connect()
        for command in ("boot", "install", "prepare"):
            with self.assertRaisesRegex(N0irError, "iPod7,1, iPhone6,1"):
                self.choose(command)
        self.assertRaises(N0irError, install.path, "boot")

    def test_the_last_one_is_used_but_never_for_an_install(self):
        self.connect()
        cli._use(IPHONE6_1)
        self.assertIs(self.choose("boot"), IPHONE6_1)
        self.assertRaises(N0irError, self.choose, "install")

    def test_an_install_asks_when_it_can(self):
        self.connect(tty=True)
        cli._use(IPHONE6_1)
        self.answer(lambda c: c[self.screens[-1].default], lambda c: None)
        self.assertIs(self.choose("install"), IPHONE6_1)
        self.assertRaises(N0irError, self.choose, "install")

    def test_an_unknown_device_is_named(self):
        self.connect(Device(Mode.NORMAL, product_type="iPhone9,1"), tty=True)
        self.answer(lambda c: None)
        self.assertRaises(N0irError, self.choose, "boot")
        self.assertIn("iPhone9,1 is connected, but not supported", "".join(self.screens[0].lines))


class TestMenu(Home):
    def test_every_entry_is_a_command(self):
        for d in devices.ALL:
            for _, _, argv in cli.menu(d):
                self.assertTrue(cli.build_parser().parse_args(["--device", d.product_type, *argv]).func)

    def test_it_runs_for_the_connected_device_until_it_is_left(self):
        self.connect(PHONE, tty=True)
        self.answer(lambda c: c[1], lambda c: c[-1])
        with mock.patch.object(cli, "run") as ran:
            self.assertEqual(cli.interactive(), 0)
        ran.assert_called_once_with(["--device", "iPhone6,1", "install", "--untested"])

    def test_another_device_can_be_chosen(self):
        self.connect(PHONE, tty=True)
        self.answer(lambda c: c[-2], lambda c: c[0], lambda c: None)
        cli.interactive()
        self.assertIs(install.DEVICE, IPOD7_1)
        self.assertIn("connected: iPhone6,1", self.screens[-1].choices[-2].note)

    def test_another_connected_device_is_a_stop(self):
        screen = cli.device_screen(IPHONE6_1, [Device(Mode.NORMAL, target=IPOD7_1, product_type="iPod7,1", version="6.1.4")])
        self.assertIn("but iPod7,1 is", "\n".join(screen.lines))
        self.assertEqual(screen.choices[0].note, "stop: iPod7,1 is connected")
        self.assertEqual(screen.choices[screen.default].label, "Choose another device")

    def test_ios6_that_runs_is_not_offered_to_be_started(self):
        for found, state, wanted in (([PHONE_IOS6], "running", "Quit"), ([], "not prepared", "Install iOS 6"),
                                     ([replace(PHONE_IOS6, version="10.3.3")], "runs iOS 10.3.3 now", "Install iOS 6")):
            screen = cli.device_screen(IPHONE6_1, found)
            self.assertIn(state, "\n".join(screen.lines))
            self.assertEqual(screen.choices[screen.default].label, wanted)
        self.assertEqual(cli.device_screen(IPHONE6_1, [PHONE_IOS6]).choices[0].note, "already running")


class TestSelect(unittest.TestCase):
    CHOICES = [console.Choice("1", "one", "a note"), console.Choice("2", "two"), console.Choice("q", "Quit")]

    def press(self, keys: bytes, draw=None, changed=lambda: False, after: float = 0.1):
        """In a real pseudo-terminal, as a person would."""
        draw = draw or (lambda: console.Screen(["above"], self.CHOICES))
        ours, theirs = pty.openpty()
        self.ours = ours
        self.addCleanup(os.close, ours)
        with os.fdopen(theirs, "r+b", buffering=0) as raw, mock.patch.object(console.sys, "stdin", mock.Mock(fileno=raw.fileno)), \
                contextlib.redirect_stdout(io.StringIO()):
            import termios
            before = termios.tcgetattr(raw)
            typing = threading.Timer(after, os.write, (ours, keys))      # what is typed before the list shows is dropped
            typing.start()
            self.addCleanup(typing.join)
            got = console._pick(draw, changed)
            changed = termios.ICANON | termios.ECHO
            self.assertEqual(termios.tcgetattr(raw)[3] & changed, before[3] & changed, "the terminal is as it was")
        return got and got.key

    def test_keys(self):
        for keys, expected in ((b"\n", "1"), (b"\x1b[B\n", "2"), (b"\x1b[A\n", "q"), (b"j\x1b[B\x1b[B\n", "1"), (b"2", "2"),
                               (b"Q", "q"), (b"\x1b", None), (b"x\n", "1")):
            self.assertEqual(self.press(keys), expected, keys)

    def test_the_list_follows_a_change(self):
        for before, expected in ((b"", "2"), (b"\x1b[A", "q")):          # untouched it takes the new suggestion, else it stays
            screens = [console.Screen([], self.CHOICES, 0), console.Screen([], self.CHOICES, 1)]
            told = iter([True])
            end = time.monotonic() + 0.4
            draw = mock.Mock(side_effect=lambda: screens[min(draw.call_count, 2) - 1])
            changed = lambda: time.monotonic() > end and next(told, False)      # noqa: E731
            later = threading.Timer(1.2, lambda: os.write(self.ours, b"\n"))
            later.start()
            self.assertEqual(self.press(before, draw, changed), expected)
            later.join()
            self.assertEqual(draw.call_count, 2)

    def test_a_narrow_terminal_never_wraps(self):
        row = console._cut("\033[1m" + "x" * 50 + "\033[0m" + "y" * 50, 40)
        self.assertEqual(row, "\033[1m" + "x" * 39 + "\033[0m")

    def test_typed_without_a_real_terminal(self):
        def draw():
            return console.Screen(["above"], self.CHOICES)

        with contextlib.redirect_stdout(io.StringIO()), mock.patch.object(console, "_can_draw", return_value=False):
            for typed, expected in ((["", ], "1"), (["9", "2"], "2")):
                with mock.patch("builtins.input", side_effect=typed):
                    self.assertEqual(console.select(draw).key, expected)
            with mock.patch("builtins.input", side_effect=EOFError):
                self.assertIsNone(console.select(draw))


class TestFolders(Home):
    def test_old_files_move_to_their_own_folder_once(self):
        for name in ("boot", "installer", "ios6_adapted", "ios6_helpers", "ssh"):
            os.makedirs(os.path.join(self.dir, name))
        with open(os.path.join(self.dir, "boot/kernelcache.img4"), "w") as f:
            f.write("kernel")
        memory = sources.Memory(os.path.join(self.dir, "prepared.json"))
        for step in ("boot", "tree", "helpers", "iPhone6,1 boot"):
            memory.set(step, "sum of " + step)
        self.assertTrue(cli._ready(IPOD7_1))
        self.assertFalse(cli._ready(IPHONE6_1))
        self.assertTrue(install.separate())
        self.assertFalse(install.separate())
        self.assertTrue(cli._ready(IPOD7_1))
        self.assertEqual(sorted(os.listdir(self.dir)), ["iPod7,1", "ios6_helpers", "prepared.json", "ssh"])
        self.assertEqual(sources.Memory(memory.path).data, {
            "iPod7,1 boot": "sum of boot", "iPod7,1 tree": "sum of tree", "helpers": "sum of helpers",
            "iPhone6,1 boot": "sum of iPhone6,1 boot"})

    def test_a_newer_folder_is_never_replaced(self):
        for name in ("boot", "iPod7,1/boot"):
            os.makedirs(os.path.join(self.dir, name))
        self.assertFalse(install.separate())
        self.assertTrue(os.path.isdir(os.path.join(self.dir, "boot")))


class TestTexts(Home):
    def test_every_device_has_a_page_and_the_readme_its_status(self):
        rows = {d.product_type: next(r for r in read("README.md").splitlines() if r.startswith("|") and install.page(d) in r)
                for d in devices.ALL}
        for d in devices.ALL:
            self.assertIn(cli.STATUS[d.status], rows[d.product_type])
            self.assertIn(d.product_type, read(install.page(d)))

    def test_an_install_names_the_device_and_its_page(self):
        self.connect()
        install.use(IPHONE6_1)
        self.assertRaises(N0irError, install.confirm, True)         # experimental: --erase is not enough
        for text in ("erases the iPhone6,1", "experimental", install.page(IPHONE6_1)):
            self.assertIn(text, self.out.getvalue())


if __name__ == "__main__":
    unittest.main()
