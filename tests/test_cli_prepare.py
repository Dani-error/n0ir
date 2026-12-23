# n0ir - checkm8/PongoOS boot framework for the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The `prepare` CLI maps --ios6 / --patch-kernel to the right kernel patch
stage, so the stage-3 iOS 6 kernel is actually buildable. Heavy pieces
(Firmware, target resolve, Preparer) are mocked — this pins the wiring only."""
import argparse
import unittest
from unittest import mock

from n0ir import cli


def _args(**over):
    base = dict(ipsw="x.ipsw", im4m=None, shsh=None, allow_chip_mismatch=False,
                out="o", boot_args="-v", patch_kernel=False, ios6=False,
                root="disk0s1s3", kernel_patches=None,
                boot=False, dry_run=True)
    base.update(over)
    return argparse.Namespace(**base)


class TestPrepareStageWiring(unittest.TestCase):
    def _run(self, args):
        with mock.patch.object(cli.firmware, "Firmware"), \
             mock.patch.object(cli, "_resolve_target"), \
             mock.patch.object(cli, "_ticket", return_value=""), \
             mock.patch.object(cli.images, "Preparer") as Prep:
            cli.cmd_prepare(args)
        return Prep.return_value.build.call_args

    def test_plain_is_stage2_unpatched(self):
        _, kw = self._run(_args())
        self.assertFalse(kw["patch_kernel"])
        self.assertEqual(kw["kernel_max_stage"], 2)

    def test_patch_kernel_is_stage2(self):
        _, kw = self._run(_args(patch_kernel=True))
        self.assertTrue(kw["patch_kernel"])
        self.assertEqual(kw["kernel_max_stage"], 2)

    def test_ios6_is_stage3_and_implies_patch(self):
        _, kw = self._run(_args(ios6=True))
        self.assertTrue(kw["patch_kernel"])          # --ios6 implies patching
        self.assertEqual(kw["kernel_max_stage"], 3)

    def test_ios6_with_patch_kernel_still_stage3(self):
        _, kw = self._run(_args(ios6=True, patch_kernel=True))
        self.assertTrue(kw["patch_kernel"])
        self.assertEqual(kw["kernel_max_stage"], 3)


if __name__ == "__main__":
    unittest.main()
