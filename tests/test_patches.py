# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Tests for the kernel patch finders, on a synthetic kernel carrying the exact
instruction patterns the real finders key on — no Apple firmware required."""
import struct
import unittest
from unittest import mock

from n0ir.errors import N0irError
from n0ir.kernel import KernelPatcher, known, patches
from n0ir.kernel.macho import KernelCache
from tests import _fixtures as fx

TEXT = 0x4000
DATA = 0x40000
AMFI = b"amfi_get_out_of_my_way\0"
CS = b"cs_enforcement_disable\0"
PANIC = b'"mount_common(): mount of %s filesystem failed\0'


def _data_layout():
    amfi_va = DATA
    cs_va = amfi_va + len(AMFI)
    panic_va = cs_va + len(CS)
    return AMFI + CS + PANIC, amfi_va, cs_va, panic_va


def _build():
    """A three-function __TEXT with the AMFI, cs_enforcement and mount_common
    patterns, plus a __DATA holding their anchor strings."""
    blob, amfi_va, cs_va, panic_va = _data_layout()
    w = fx.words

    # Function A — AMFI gate: adr x0,amfi ; 6x nop ; cbnz w8,+0xc ; ret
    a = TEXT
    funcA = w(fx.adr(a, 0, amfi_va),
              fx.NOP, fx.NOP, fx.NOP, fx.NOP, fx.NOP, fx.NOP,
              fx.cbnz_w(8, 0xC),              # a+0x1c  <- patched
              fx.RET)
    amfi_gate = a + 0x1C

    # Function B — cs_enforcement: adr x0,cs ; nops ; cbz w0 (arg) ; nop ; cbz w8 (value) ; ret
    b = a + len(funcA)
    funcB = w(fx.adr(b, 0, cs_va),
              fx.NOP, fx.NOP, fx.NOP, fx.NOP,  # b+0x04..0x10
              fx.cbz_w(0, 0x8),                # b+0x14  arg-present guard (Rt=0)
              fx.NOP,                          # b+0x18
              fx.cbz_w(8, 0x8),                # b+0x1c  value guard (Rt=8) <- NOP'd
              fx.RET)
    cs_gate = b + 0x1C

    # Function C — mount_common's rootfs gate: ldr x8,[x23,#0xd8] ; ldrb w8,[x8,#0x71]
    # <- patched ; tbz w8,#6 ; plus the panic string the finder checks it against.
    c = b + len(funcB)
    funcC = w(fx.adr(c, 8, panic_va), 0xF9406EE8, 0x3941C508, 0x36300048, fx.NOP, fx.NOP, fx.RET)
    mount_gate = c + 0x08

    # Function E — bsdthread_register shim (stage 3): the unique w5/w6/w7 uap
    # marshalling triple the finder keys on (ldr w5,[x1,#0x20]; ldr w6,[x1,#0x28];
    # ldr w7,[x1,#0x30]). The w7 load is rewritten to `mov w7,#0`.
    e = c + len(funcC)
    funcE = w(fx.ldr_w(5, 1, 0x20),
              fx.ldr_w(6, 1, 0x28),
              fx.ldr_w(7, 1, 0x30),   # e+0x08  <- edit (tsd_offset=0)
              fx.RET)
    bsdthread_site = e + 0x08

    # Function F — shared-region base/size (stage 3): the consecutive
    # `mov w27,#0x1a000000 ; mov w26,#0x26000000` the finder rewrites.
    f = e + len(funcE)
    funcF = w(0x52A3401B, 0x52A4C01A, fx.RET)
    sr_sites = (f, f + 4)

    def _poke(span_bytes, pokes, tail=(fx.RET,)):
        """A word array of span_bytes filled with NOP, with pokes {off: word}."""
        arr = [fx.NOP] * (span_bytes // 4)
        for off, word in pokes.items():
            arr[off // 4] = word
        arr += list(tail)
        return w(*arr)

    # Function G — posix_spawn 32-bit compat (stage 3). The finder anchors on the
    # six stride-8 `str x8,[sp,#...]` words; the other edits sit at fixed deltas.
    g = f + len(funcF)
    g_anchor = g + 0x40
    funcG = _poke(0x118, {
        0x00: 0x321C07E2,  # g_anchor-0x40  adp_sz
        0x40: 0xF900A7E8, 0x48: 0xF900ABE8, 0x50: 0xF900AFE8,
        0x58: 0xF900B3E8, 0x60: 0xF900B7E8, 0x68: 0xF900BBE8,
        0x84: 0x321B07E2,  # g_anchor+0x44  attr_sz
        0x110: 0x91018260,  # g_anchor+0xd0  bzero_off
        0x114: 0x321B03E1,  # g_anchor+0xd4  bzero_sz
    })

    # Function H — csops bypass (stage 3): the unique `cbnz w22` anchor and the
    # `cbz w8` CS_VALID check at +0x394.
    h = g + len(funcG)
    funcH = _poke(0x398, {0x00: 0x35003876, 0x394: 0x34000848})
    csops_sites = (h, h + 0x394)

    text = funcA + funcB + funcC + funcE + funcF + funcG + funcH
    img = fx.build_macho([("__TEXT", TEXT, text), ("__DATA", DATA, blob)])
    return img, {"amfi": amfi_gate, "cs": cs_gate, "mount": mount_gate,
                 "bsdthread": bsdthread_site,
                 "sr": sr_sites, "posix_spawn_anchor": g_anchor, "csops": csops_sites}


class TestPatchFinders(unittest.TestCase):
    def setUp(self):
        self.img, self.sites = _build()
        self.kc = KernelCache(self.img)

    def _by_name(self, results):
        return {r.name: r for r in results}

    def test_all_three_resolve_applied(self):
        res = self._by_name(KernelPatcher(self.img).scan())
        for name in ("amfi_get_out_of_my_way", "cs_enforcement_disable", "root_mount_rw"):
            self.assertEqual(res[name].status, "applied", name)

    def test_amfi_edit(self):
        res = self._by_name(KernelPatcher(self.img).scan())
        e = res["amfi_get_out_of_my_way"].edits[0]
        self.assertEqual(e.va, self.sites["amfi"])
        self.assertEqual(e.old, fx.cbnz_w(8, 0xC))
        self.assertEqual(e.new, 0x14000003)        # B +0xc

    def test_cs_edit_nops_value_guard(self):
        res = self._by_name(KernelPatcher(self.img).scan())
        e = res["cs_enforcement_disable"].edits[0]
        self.assertEqual(e.va, self.sites["cs"])
        self.assertEqual(e.new, fx.NOP)

    def test_mount_gate_reads_zero(self):
        res = self._by_name(KernelPatcher(self.img).scan())
        e = res["root_mount_rw"].edits[0]
        self.assertEqual(e.va, self.sites["mount"])
        self.assertEqual((e.old, e.new), (0x3941C508, 0xAA1F03E8))   # ldrb w8,[x8,#0x71] -> mov x8,xzr
        self.assertEqual(res["root_mount_rw"].stage, 3)

    def test_default_apply_changes_two_words_and_is_idempotent(self):
        kp = KernelPatcher(self.img)
        out = kp.apply()
        self.assertEqual(sorted(kp.last_applied), ["amfi_get_out_of_my_way", "cs_enforcement_disable"])
        changed = [i for i in range(0, len(self.img), 4)
                   if self.img[i:i + 4] != out[i:i + 4]]
        self.assertEqual(len(changed), 2)
        self.assertEqual(KernelPatcher(out).apply(), out)

    def test_bsdthread_applied_stage3(self):
        res = self._by_name(KernelPatcher(self.img).scan())
        bt = res["bsdthread_register_legacy"]
        self.assertEqual(bt.status, "applied")
        self.assertEqual(bt.stage, 3)
        self.assertEqual(len(bt.edits), 1)
        e = bt.edits[0]
        self.assertEqual(e.va, self.sites["bsdthread"])
        self.assertEqual(e.old, fx.ldr_w(7, 1, 0x30))   # ldr w7,[x1,#0x30]
        self.assertEqual(e.new, 0x52800007)             # mov w7,#0

    def test_bsdthread_gated_and_applied_stage3(self):
        kp = KernelPatcher(self.img)
        kp.apply()                       # default max_stage=2
        self.assertNotIn("bsdthread_register_legacy", kp.last_applied)
        kp3 = KernelPatcher(self.img)
        out = kp3.apply(max_stage=3)
        self.assertIn("bsdthread_register_legacy", kp3.last_applied)
        off = KernelCache(self.img).va_to_off(self.sites["bsdthread"])
        self.assertEqual(out[off:off + 4], struct.pack("<I", 0x52800007))

    def test_shared_region_base_applied_stage3(self):
        res = self._by_name(KernelPatcher(self.img).scan())
        r = res["shared_region_base_arm"]
        self.assertEqual((r.status, r.stage), ("applied", 3))
        self.assertEqual([e.va for e in r.edits], list(self.sites["sr"]))
        self.assertEqual(r.edits[0].new, 0x52A6001B)   # mov w27,#0x30000000
        self.assertEqual(r.edits[1].new, 0x52A2001A)   # mov w26,#0x10000000

    def test_posix_spawn_compat_ten_edits_stage3(self):
        res = self._by_name(KernelPatcher(self.img).scan())
        r = res["posix_spawn_compat"]
        self.assertEqual((r.status, r.stage), ("applied", 3))
        self.assertEqual(len(r.edits), 10)
        self.assertEqual(r.anchor_va, self.sites["posix_spawn_anchor"])
        # the six stride-8 stores become `str xzr`
        strs = [e for e in r.edits if e.old & 0xFFFFFFE0 == 0xF900A7E0 or
                e.old in (0xF900ABE8, 0xF900AFE8, 0xF900B3E8, 0xF900B7E8, 0xF900BBE8)]
        self.assertEqual(len(strs), 6)
        for e in strs:
            self.assertEqual(e.new & 0x1F, 0x1F)       # Rt = xzr

    def test_csops_bypass_nops_both_checks_stage3(self):
        res = self._by_name(KernelPatcher(self.img).scan())
        r = res["csops_bypass"]
        self.assertEqual((r.status, r.stage), ("applied", 3))
        self.assertEqual([e.va for e in r.edits], list(self.sites["csops"]))
        for e in r.edits:
            self.assertEqual(e.new, fx.NOP)

    def test_new_stage3_gated_out_of_default_apply(self):
        kp = KernelPatcher(self.img)
        kp.apply()   # max_stage=2
        for n in ("shared_region_base_arm", "posix_spawn_compat", "csops_bypass"):
            self.assertNotIn(n, kp.last_applied)

    def test_missing_strings_not_found(self):
        # a kernel with code but none of the anchor strings
        img = fx.build_macho([("__TEXT", TEXT, fx.words(fx.NOP, fx.RET)),
                              ("__DATA", DATA, b"nothing interesting\0")])
        res = self._by_name(KernelPatcher(img).scan())
        for r in res.values():
            self.assertEqual(r.status, "not_found", r.name)
            self.assertEqual(r.edits, [])

    def test_wrong_kernel_apply_is_safe(self):
        # corrupt the AMFI gate so the finder degrades; apply must not touch it
        buf = bytearray(self.img)
        off = KernelCache(self.img).va_to_off(self.sites["amfi"])
        struct.pack_into("<I", buf, off, 0xDEADBEEF)
        kp = KernelPatcher(bytes(buf))
        out = kp.apply()
        self.assertNotIn("amfi_get_out_of_my_way", kp.last_applied)
        # the corrupted word is left exactly as-is
        self.assertEqual(out[off:off + 4], struct.pack("<I", 0xDEADBEEF))


class TestCaveInfra(unittest.TestCase):
    """The __TEXT_EXEC tail-cave allocator and the commpage_mirror patch that
    exercises it (hook -> cave trampoline), on a synthetic exec segment."""

    EXEC = 0x8000
    MAP, HOOK = 0x1297FFE1, 0x8B090108

    def _build(self):
        w = fx.words
        body = w(self.MAP, fx.NOP, fx.NOP, fx.NOP, fx.NOP,   # map1 @ +0x00
                 self.MAP, fx.NOP, fx.NOP, fx.NOP, fx.NOP,   # map2 @ +0x14
                 self.HOOK, fx.RET)                          # hook @ +0x28
        return fx.build_macho([("__TEXT_EXEC", self.EXEC, body + b"\x00" * 0x620)])

    def test_cave_region_finds_tail_padding(self):
        from n0ir.kernel.patches import _cave_region, _b
        kc = KernelCache(self._build())
        start, length = _cave_region(kc)
        self.assertTrue(start % 16 == 0)
        self.assertGreaterEqual(length, 0x40)
        self.assertEqual(kc.u32(start), 0)                   # scratch is zero
        # _b round-trips forward and backward
        self.assertEqual(_b(0x1000, 0x1010), 0x14000004)
        back = _b(0x1010, 0x1000)
        off = back & 0x03FFFFFF
        off -= 0x04000000 if off & 0x02000000 else 0
        self.assertEqual(0x1010 + (off << 2), 0x1000)

    def test_commpage_mirror_map_at_ffff1000(self):
        # A8/n102: map the 32-bit commpage 4K data page AT user base 0xFFFF1000
        # (where iOS 6 armv7 reads it), both map calls, no content hook. 0xFFFF1000
        # is 4K-aligned (the commpage is one 4K page; pmap_enter uses a 4K granule).
        from n0ir.kernel.patches import commpage_mirror
        img = self._build()
        r = commpage_mirror(KernelCache(img))
        self.assertEqual((r.status, r.stage), ("applied", 3))
        self.assertEqual(len(r.edits), 2)                        # two map edits, no cave
        self.assertTrue(all(e.old == self.MAP for e in r.edits))

        out = KernelPatcher(img).apply(max_stage=3)
        okc = KernelCache(out)
        self.assertEqual(okc.u32(self.EXEC), 0x129DFFE1)         # map1 base -> 0xFFFF1000
        self.assertEqual(okc.u32(self.EXEC + 0x14), 0x129DFFE1)  # map2
        self.assertEqual(okc.u32(self.EXEC + 0x28), self.HOOK)   # derived-ptr add untouched
        self.assertEqual(KernelPatcher(out).apply(max_stage=3), out)  # idempotent

    def test_commpage_mirror_gated_out_of_stage2(self):
        kp = KernelPatcher(self._build())
        kp.apply()   # max_stage=2
        self.assertNotIn("commpage_mirror", kp.last_applied)

    def test_cave_region_stable_across_reapply(self):
        # The reserved region must not move once caves are written, or a re-apply
        # would misplace them. Geometry-based start makes it content-independent.
        from n0ir.kernel.patches import _cave_region
        img = self._build()
        before = _cave_region(KernelCache(img))
        out = KernelPatcher(img).apply(max_stage=3)
        self.assertEqual(_cave_region(KernelCache(out)), before)
        self.assertEqual(KernelPatcher(out).apply(max_stage=3), out)   # idempotent


class TestNoCaveRemainder(unittest.TestCase):
    """The layout-independent stage-3 finders that anchor on a unique 3-word
    signature: shared-region bypass, cs_kill bypass, load_machfile, header CS."""

    EXEC = 0x8000

    def _build(self):
        w = fx.words
        body = w(
            0xB9420FE8, 0x34000228, 0xB944B388,   # sr uid   : cbz w8    @ +0x04
            0xB40008C8, 0xD2800014, 0x910323E8,   # sr cs    : mov x20   @ +0x10
            0xB902AB08, 0x37480108, 0x52800014,   # cs_kill  : tbnz w8   @ +0x1c
            0x52800015, 0x340007B6, 0xF90073F5,   # cs_kill  : cbz w22   @ +0x28
            0xF940DBE8, 0x34000108, 0xF940B7E1,   # machfile : cbz w8    @ +0x34
            0x340000A0, 0x3946C3E8, 0x37000068,   # hdr cs   : valid @ +0x3c, tainted @ +0x44
        )
        return fx.build_macho([("__TEXT_EXEC", self.EXEC, body)])

    def _edits(self, name):
        r = {x.name: x for x in KernelPatcher(self._build()).scan()}[name]
        self.assertEqual((r.status, r.stage), ("applied", 3), name)
        return {e.va - self.EXEC: (e.old, e.new) for e in r.edits}

    def test_shared_region_map_bypass(self):
        e = self._edits("shared_region_map_bypass")
        self.assertEqual(e[0x04], (0x34000228, 0x14000011))   # cbz w8 -> b +0x44
        self.assertEqual(e[0x10], (0xD2800014, 0x14000030))   # mov x20 -> b +0xc0

    def test_cs_kill_bypass(self):
        e = self._edits("cs_kill_bypass")
        self.assertEqual(e[0x1C], (0x37480108, 0xD503201F))   # tbnz -> NOP
        self.assertEqual(e[0x28], (0x340007B6, 0x1400003D))   # cbz w22 -> b +0xf4

    def test_load_machfile_resid(self):
        e = self._edits("load_machfile_resid")
        self.assertEqual(e[0x34], (0x34000108, 0x14000008))   # cbz w8 -> b +0x20

    def test_machfile_cs_hdr(self):
        e = self._edits("machfile_cs_hdr")
        self.assertEqual(e[0x3C], (0x340000A0, 0xD503201F))   # CS_VALID -> NOP
        self.assertEqual(e[0x44], (0x37000068, 0xD503201F))   # CS_TAINTED -> NOP

    def test_all_gated_out_of_stage2(self):
        kp = KernelPatcher(self._build())
        kp.apply()
        for n in ("shared_region_map_bypass", "cs_kill_bypass",
                  "load_machfile_resid", "machfile_cs_hdr"):
            self.assertNotIn(n, kp.last_applied)


class TestKextAndFatFinders(unittest.TestCase):
    """pthread_t_offset (a kext pair 0x164 apart) and exec_fat_imgact (a 2-word
    sequence)."""

    EXEC = 0x8000

    def _build(self):
        w = fx.words
        body = (w(0x11400C08)                 # pthread alloc @ +0x000
                + b"\x00" * (0x164 - 4)        # gap so place lands at +0x164
                + w(0x91400F1A)                # pthread place @ +0x164
                + w(0xB9409102, 0x32081FE3))   # exec_fat pair  @ +0x168
        return fx.build_macho([("__TEXT_EXEC", self.EXEC, body)])

    def _edits(self, name):
        r = {x.name: x for x in KernelPatcher(self._build()).scan()}[name]
        self.assertEqual((r.status, r.stage), ("applied", 3), name)
        return {e.va - self.EXEC: (e.old, e.new) for e in r.edits}

    def test_pthread_t_offset(self):
        e = self._edits("pthread_t_offset")
        self.assertEqual(e[0x000], (0x11400C08, 0x11000008))   # alloc +0x3000 -> 0
        self.assertEqual(e[0x164], (0x91400F1A, 0x9100031A))   # place +0x3000 -> 0

    def test_exec_fat_imgact(self):
        e = self._edits("exec_fat_imgact")
        self.assertEqual(e[0x168], (0xB9409102, 0x52800182))   # cpu_type -> CPU_TYPE_ARM
        self.assertEqual(e[0x16C], (0x32081FE3, 0x52800003))   # subtype mask -> exact

    def test_gated_out_of_stage2(self):
        kp = KernelPatcher(self._build())
        kp.apply()
        self.assertNotIn("pthread_t_offset", kp.last_applied)
        self.assertNotIn("exec_fat_imgact", kp.last_applied)


class TestGettimeofday(unittest.TestCase):
    """gettimeofday_compat: an early-out/copyout pair 0x218 apart."""

    EXEC = 0x8000

    def _build(self):
        w = fx.words
        body = (w(0xF9400A68)                  # early-out @ +0x000
                + b"\x00" * (0x218 - 4)         # gap so copyout lands at +0x218
                + w(0xF9400A61))               # copyout @ +0x218
        return fx.build_macho([("__TEXT_EXEC", self.EXEC, body)])

    def test_gettimeofday_compat(self):
        r = {x.name: x for x in KernelPatcher(self._build()).scan()}["gettimeofday_compat"]
        self.assertEqual((r.status, r.stage), ("applied", 3))
        e = {x.va - self.EXEC: (x.old, x.new) for x in r.edits}
        self.assertEqual(e[0x000], (0xF9400A68, 0xD2800008))   # early-out -> mov x8,#0
        self.assertEqual(e[0x218], (0xF9400A61, 0xD2800001))   # copyout   -> mov x1,#0

    def test_gated_out_of_stage2(self):
        kp = KernelPatcher(self._build())
        kp.apply()
        self.assertNotIn("gettimeofday_compat", kp.last_applied)


class TestMmapFourk(unittest.TestCase):
    """The two-cave mmap_fourk patch: hooks into the cave + relocated caves."""

    EXEC = 0x8000

    def _build(self):
        w = fx.words
        body = (w(0xF9004BFC, 0xF94006E8, 0xB94012E9)      # len_hook   @ +0x00
                + w(0x97F65A24, 0xAA0003F9, 0x71000F3F)    # fourk_hook @ +0x0C (bl word)
                + w(0x8A1C014B, 0xB400006B, 0x528002DB)    # phase_check@ +0x18
                + w(0x8A1C016C, 0xEB0C039F, 0x54000AC1)    # fixed_addr @ +0x24
                + w(0x97FE0E5A, 0xA9BD57F6, 0xA9014FF4)    # kfn2 (entry @ +0x34)
                + b"\x00" * 0x700)                          # cave scratch (tail padding)
        return fx.build_macho([("__TEXT_EXEC", self.EXEC, body)])

    def test_mmap_fourk_structure(self):
        from n0ir.kernel.patches import _cave_base, _b, _bl, _bl_target
        img = self._build()
        r = {x.name: x for x in KernelPatcher(img).scan()}["mmap_fourk"]
        self.assertEqual((r.status, r.stage), ("applied", 3))
        kc = KernelCache(img)
        cb = _cave_base(kc, "mmap_fourk")
        misb = cb + 0x300
        lh, fh, ph, fxd = self.EXEC, self.EXEC + 0x0C, self.EXEC + 0x18, self.EXEC + 0x24
        kfn1 = _bl_target(0x97F65A24, fh)
        kfn2 = self.EXEC + 0x34
        by_va = {e.va: e for e in r.edits}
        # 221-word cave + 4 hooks
        self.assertEqual(len(r.edits), 221 + 4)
        # hooks (old word asserted, new branches into the cave)
        self.assertEqual((by_va[lh].old, by_va[lh].new), (0xF9004BFC, _b(lh, cb)))
        self.assertEqual((by_va[fh].old, by_va[fh].new), (0x97F65A24, _bl(fh, cb + 0x20)))
        self.assertEqual((by_va[ph].old, by_va[ph].new), (0x8A1C014B, _b(ph, misb + 0x58)))
        self.assertEqual((by_va[fxd].old, by_va[fxd].new), (0x8A1C016C, 0x9274CF8C))
        # ext sub-patches baked into the fourk cave (internal branches)
        self.assertEqual(by_va[cb + 0x40].new, 0x140000B0)
        self.assertEqual(by_va[cb + 0xDC].new, 0x1400008E)
        # a sample of the rewritten external branches
        self.assertEqual(by_va[cb + 0x00C].new, _b(cb + 0x00C, lh + 4))     # fourk[3]
        self.assertEqual(by_va[cb + 0x110].new, _bl(cb + 0x110, kfn1))      # fourk[68]
        self.assertEqual(by_va[cb + 0x204].new, _bl(cb + 0x204, kfn2))      # fourk[129]
        self.assertEqual(by_va[misb + 0x06C].new, _b(misb + 0x06C, ph + 0x10))  # mis[27]

    def test_gated_out_of_stage2(self):
        kp = KernelPatcher(self._build())
        kp.apply()
        self.assertNotIn("mmap_fourk", kp.last_applied)


class TestFeaturePatches(unittest.TestCase):
    """Portable feature patches: HID user-access (buttons/sensors) + AMFI."""

    EXEC = 0x8000
    ADRP = 0x90000001 | 0x38 >> 2 << 5      # adrp x1, 0x40000 from 0x8000

    def _build(self):
        w = fx.words
        body = (w(self.ADRP, 0x91000021, 0xAA1403E0)        # HID entitlement @ +0x00: its text, in x1
                + b"\x00" * (0xBC - 0x0C)                    # so +0xBC is a valid in-segment target
                + w(0x1A808294, 0xB40000B5, 0xF94002A8)    # HID QueueSize   @ +0xBC
                + w(0x320003F5, 0x17FFFF92, 0xD0004BA8))   # AMFI inherit    @ +0xC8
        return fx.build_macho([("__TEXT_EXEC", self.EXEC, body),
                               ("__DATA", 0x40000, b"com.apple.hid.system.user-access-service\0")])

    def test_madvise_gives_back_whole_pages_only(self):
        w = fx.words
        code = w(0xA9400828, 0xF100011F, 0xFA400844, 0x321F0129, 0x7A471920, 0x540001C0, 0xA9BF7BFD, 0x910003FD)
        kc = KernelCache(fx.build_macho([("__TEXT_EXEC", self.EXEC, code + bytes(0x4000 - len(code)))]))
        r = patches.madvise_inner(kc)
        self.assertEqual((r.status, r.stage), ("applied", 3))
        hook, *cave = r.edits
        self.assertEqual((hook.va, hook.old), (self.EXEC + 0x18, 0xA9BF7BFD))
        self.assertEqual(hook.new, patches._b(hook.va, cave[0].va))
        self.assertEqual([e.new for e in cave[:2]], [0x7100187F, 0x7A481864])          # only behaviours 6 and 8
        self.assertEqual([e.new for e in cave[-2:]], [hook.old, patches._b(cave[-1].va, hook.va + 4)])

    def test_battery_is_measured_at_boot(self):
        code = fx.words(fx.NOP, 0xB40000C0, 0xF9400008, 0xF9406908, 0xD63F0100, 0xB9400002, 0x14000002, 0x52800002,
                        0x320003E1)
        r = patches.battery_boot_voltage(KernelCache(fx.build_macho([("__TEXT_EXEC", self.EXEC, code)])))
        self.assertEqual((r.status, r.stage, len(r.edits)), ("applied", 3, 1))
        edit = r.edits[0]
        self.assertEqual((edit.va, patches._bl_target(edit.new, edit.va)), (self.EXEC + 4, self.EXEC + 0x1C))

    def test_hid_event_options(self):
        # The button's option word goes through the filter behind the serializer, which ends inside its slot.
        w = patches._HID_SER6_CAVE
        at = w.index(0xf9000a88) - 1                            # just before `str x8,[x20,#0x10]`
        self.assertEqual(w[at] >> 26, 0x25)                     # bl
        self.assertEqual(w[at + (w[at] & 0x3ffffff):],
                         [0xf94006c8, 0xb94006c9, 0x71000d3f, 0x54000041, 0x927ff908, 0xd65f03c0])
        self.assertLessEqual(patches._CAVE_SLOTS["hid_event_format"] + 4 * len(w), 0)

    def test_hid_user_access(self):
        from n0ir.kernel.patches import _b
        r = {x.name: x for x in KernelPatcher(self._build()).scan()}["hid_user_access"]
        self.assertEqual((r.status, r.stage), ("applied", 3))
        e = {x.va - self.EXEC: (x.old, x.new) for x in r.edits}
        ent = self.EXEC
        self.assertEqual(e[0x00], (self.ADRP, _b(ent, ent + 0xBC)))   # skip entitlement
        self.assertEqual(e[0xBC], (0x1A808294, 0xD503201F))            # QueueSize -> NOP

    def test_amfi_inherit_ipc_ports(self):
        r = {x.name: x for x in KernelPatcher(self._build()).scan()}["amfi_inherit_ipc_ports"]
        self.assertEqual((r.status, r.stage), ("applied", 3))
        e = {x.va - self.EXEC: (x.old, x.new) for x in r.edits}
        self.assertEqual(e[0xC8], (0x320003F5, 0x52800015))

    def test_gated_out_of_stage2(self):
        kp = KernelPatcher(self._build())
        kp.apply()
        self.assertNotIn("hid_user_access", kp.last_applied)
        self.assertNotIn("amfi_inherit_ipc_ports", kp.last_applied)


class TestKnownKernels(unittest.TestCase):
    """A kernel with a patch missing, moved or unknown must never be built."""

    VERSION = b"Darwin Kernel Version 1: root:xnu-1.2.3~4/RELEASE_ARM64_TEST\0"

    def problems(self, results, **known_kernel):
        kernel = known.Known("test", **known_kernel)
        with mock.patch.dict(known.KERNELS, {"xnu-1.2.3~4/RELEASE_ARM64_TEST": kernel}):
            return known.problems(self.VERSION, results)

    def result(self, status="applied", at=0x10):
        return patches.PatchResult("one", status, "", anchor_va=known.BASE + at)

    def test_in_place(self):
        self.assertEqual(self.problems([self.result()], sites={"one": 0x10}), [])

    def test_missing_moved_or_without_address(self):
        for result, sites in ((self.result("not_found"), {"one": 0x10}), (self.result("located"), {"one": 0x10}),
                              (self.result(at=0x14), {"one": 0x10}), (self.result(), {}), (self.result(), {"one": 0x10, "two": 1})):
            self.assertEqual(len(self.problems([result], sites=sites)), 1)

    def test_unused(self):
        self.assertEqual(self.problems([self.result("not_found")], sites={}, unused=("one",)), [])

    def test_unknown_kernel_is_refused(self):
        img = fx.build_macho([("__TEXT_EXEC", 0x8000, bytes(0x1000))])
        with self.assertRaisesRegex(N0irError, "unknown kernel"):
            KernelPatcher(img).check()

    def test_unused_patches_are_not_applied(self):
        img = _build()[0] + self.VERSION
        with mock.patch.dict(known.KERNELS, {"xnu-1.2.3~4/RELEASE_ARM64_TEST": known.Known("t", {}, ("amfi_get_out_of_my_way",))}):
            kp = KernelPatcher(img)
            kp.apply()
        self.assertNotIn("amfi_get_out_of_my_way", kp.last_applied)
        self.assertIn("cs_enforcement_disable", kp.last_applied)

    def test_every_patch_has_a_decision(self):
        names = {p.__name__ for p in patches.ALL_PATCHES}
        for kernel in known.KERNELS.values():
            self.assertEqual(set(kernel.sites) | set(kernel.unused), names, kernel.name)
            self.assertFalse(set(kernel.sites) & set(kernel.unused), kernel.name)


if __name__ == "__main__":
    unittest.main()
