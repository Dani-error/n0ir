# n0ir - checkm8/PongoOS boot framework for the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Host-side parsers for `n0ir rootfs --probe`.

The ramdisk's grep/awk are libiconv-broken on A8, so probe() pulls raw
`/bin/ls /dev` and `ioreg` output back and parses it here. These guard that
parsing. The `/dev` fixture is the *actual* listing captured from the booted
iPod7,1 restore ramdisk (iOS 8.4, 12H143).
"""
from n0ir.rootfs import _parse_dev_disks, _parse_ioreg_media, _human_size

# Real `/bin/ls -1 /dev` output from the booted ramdisk (trimmed to the
# interesting nodes; order as the device printed it).
REAL_DEV_LS = """\
aes_0
bpf0
bpf1
console
cu.debug-console
disk0
disk0s1
disk1
disk2
disk3
fsevents
io8log
klog
md0
null
ptmx
ptyp0
random
rdisk0
rdisk0s1
sep
tty
urandom
zero
"""


def test_parse_dev_disks_picks_only_block_nodes():
    nodes = _parse_dev_disks(REAL_DEV_LS)
    # disk* only; md0 (RAM disk), rdisk* (raw char devs), and everything else
    # are excluded. Natural order.
    assert nodes == ["disk0", "disk0s1", "disk1", "disk2", "disk3"]


def test_parse_dev_disks_natural_order_and_dedupe():
    text = "disk10\ndisk2\ndisk0s1\ndisk0\ndisk0\n"
    assert _parse_dev_disks(text) == ["disk0", "disk0s1", "disk2", "disk10"]


def test_parse_dev_disks_empty():
    assert _parse_dev_disks("") == []
    assert _parse_dev_disks("null\nrandom\nmd0\nrdisk0\n") == []


# Representative `ioreg -lw0 -rc IOMedia` block. Properties appear in an order
# that is NOT BSD-Name-first, to prove the per-node grouping is order-robust.
IOREG_SAMPLE = """\
+-o IOService  <class IOService>
+-o IOMedia  <class IOMedia, id 0x100>
    {
      "Removable" = No
      "Size" = 16008609792
      "Whole" = Yes
      "BSD Name" = "disk0"
      "Content" = ""
      "Leaf" = No
    }
    +-o IOMedia  <class IOMedia, id 0x101>
        {
          "Size" = 1048576000
          "BSD Name" = "disk0s1"
          "Whole" = No
          "Content" = "0x1 Apple_HFS"
          "Leaf" = Yes
        }
    +-o IOMedia  <class IOMedia, id 0x102>
        {
          "BSD Name" = "disk0s2"
          "Size" = 14000000000
          "Content" = "Apple_HFS"
          "Whole" = No
        }
+-o IOService  <class IOPlatformExpertDevice>
"""


def test_parse_ioreg_media_order_independent():
    media = _parse_ioreg_media(IOREG_SAMPLE)
    assert media["disk0"]["size"] == 16008609792
    assert media["disk0"]["whole"] is True
    assert media["disk0"].get("content") in (None,)  # empty Content dropped
    assert media["disk0s1"]["size"] == 1048576000
    assert media["disk0s1"]["content"] == "0x1 Apple_HFS"
    assert media["disk0s1"]["whole"] is False
    assert media["disk0s2"]["size"] == 14000000000
    assert media["disk0s2"]["content"] == "Apple_HFS"


def test_parse_ioreg_media_lenient_on_garbage():
    # Never raises, even on unrelated or truncated output.
    assert _parse_ioreg_media("") == {}
    assert _parse_ioreg_media("totally unrelated\nioreg output\n") == {}


# The real on-device ioreg wraps values in ANSI colour escapes and the whole-disk
# node is "class IOMedia," while the BSD client is "class IOMediaBSDClient" (which
# must NOT be treated as a media node). Captured from the booted iPod7,1 ramdisk.
IOREG_REAL = (
    '+-o Apple NAND Media  <class IOMedia, id 0x1000002d9, registered>\n'
    '  | {\n'
    '  |   "Content" = \x1b[0;31m"GUID_partition_scheme"\n\x1b[0;0m'
    '  |   "Whole" = \x1b[0;31mYes\n\x1b[0;0m'
    '  |   "BSD Name" = \x1b[0;31m"disk0"\n\x1b[0;0m'
    '  |   "Size" = \x1b[0;31m32000000000\n\x1b[0;0m'
    '  | }\n'
    '  +-o IOMediaBSDClient  <class IOMediaBSDClient, id 0x1000002da>\n'
    '  |   {\n'
    '  |     "IOClass" = \x1b[0;31m"IOMediaBSDClient"\n\x1b[0;0m'
    '  |   }\n'
    '    +-o Container@1  <class IOMedia, id 0x1000002ee>\n'
    '      | {\n'
    '      |   "Content" = \x1b[0;31m"7C3457EF-0000-11AA-AA11-00306543ECAC"\n\x1b[0;0m'
    '      |   "BSD Name" = \x1b[0;31m"disk0s1"\n\x1b[0;0m'
    '      |   "Size" = \x1b[0;31m32000000000\n\x1b[0;0m'
    '      | }\n'
)


def test_parse_ioreg_media_real_ansi_format():
    media = _parse_ioreg_media(IOREG_REAL)
    # ANSI escapes stripped, sizes parsed, BSDClient node ignored.
    assert media["disk0"]["size"] == 32000000000
    assert media["disk0"]["content"] == "GUID_partition_scheme"
    assert media["disk0s1"]["size"] == 32000000000
    assert media["disk0s1"]["content"] == "7C3457EF-0000-11AA-AA11-00306543ECAC"
    assert "IOMediaBSDClient" not in media


def test_human_size():
    assert _human_size(0) == "0B"
    assert _human_size(512) == "512B"
    assert _human_size(1024) == "1KB"
    assert _human_size(1048576) == "1MB"
    assert _human_size(1500 * 1024 * 1024) == "1.5GB"
    assert _human_size(16008609792) == "14.9GB"
