"""Replay station selection and retry in the compiled Linux ARMv7 module."""
import errno
import os
import struct
import unittest

from test_wifi_resume import link_driver


@unittest.skipUnless(os.getenv("WIFI_ARM_MODULE"), "requires private ARM r8723bs.ko and Unicorn")
class WifiJoinTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base, cls.code, cls.sym, traps = link_driver()
        traps += ["rtw_ps_deny", "rtw_ps_deny_cancel", "_rtw_pwr_wakeup",
                  "rtw_hal_set_hwreg", "rtw_enqueue_cmd", "rtw_joinbss_cmd", "rtw_sitesurvey_cmd"]
        cls.stubs = {cls.sym[name]: name for name in traps}

    def replay(self, fault=None, ssid=b"mid4x10", pinned=False, wpa2=False):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
        from unicorn.arm_const import UC_ARM_REG_R0 as R0, UC_ARM_REG_R1 as R1, UC_ARM_REG_R2 as R2
        from unicorn.arm_const import UC_ARM_REG_SP as SP, UC_ARM_REG_LR as LR, UC_ARM_REG_PC as PC

        cpu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        cpu.mem_map(self.base, 0x100000)
        cpu.mem_write(self.base, self.code)
        cpu.mem_map(0x800000, 0x10000)
        cpu.mem_map(0x10000, 0x90000)
        adapter, net, phy, req, heap, first, second, third, done = range(0x10000, 0xa0000, 0x10000)

        def put(addr, value):
            cpu.mem_write(addr, struct.pack("<I", value & 0xffffffff))

        # Linux 7.3.9 ARMv7 board layout. Seed the real scanned_queue with
        # a stronger unrelated network and two matching station candidates.
        mlme = adapter + 24
        head = mlme + 60
        put(net + 0x680, adapter)
        put(mlme + 36, adapter)
        put(mlme + 4, 8)
        cpu.mem_write(adapter + 15309, b"\x01")
        put(req + 16, req + 512)
        put(req + 20, len(ssid))
        cpu.mem_write(req + 512, ssid)
        ring = [head, first, second, third]
        for i, entry in enumerate(ring):
            put(entry, ring[(i + 1) % len(ring)])
            put(entry + 4, ring[i - 1])
            if entry != head:
                name = b"unrelated" if entry == first else ssid
                cpu.mem_write(entry + 32, bytes([2, 0, 0, 0, 0, i]))
                cpu.mem_write(entry + 40, struct.pack("<I32s", len(name), name))
                put(entry + 80, (-10, -70, -35)[i - 1])
        if pinned:
            put(req + 8, second + 32)

        if wpa2:
            # Standard WPA2-PSK/CCMP capabilities, no keys. The stronger
            # matching candidate is open, only the weaker one is protected.
            rsn = bytes.fromhex("30 14 0100 000fac04 0100 000fac04 0100 000fac02 0000")
            cpu.mem_write(req + 640, rsn)
            put(req + 28, req + 640)
            put(req + 32, len(rsn))
            put(req + 36, 1)
            put(req + 44, 2)
            put(req + 48, 0x000fac04)
            put(req + 52, 1)
            put(req + 56, 0x000fac04)
            put(req + 76, 1)
            put(req + 80, 0x000fac02)
            put(second + 76, 1)

        held, events = [], []
        allocations = 0

        def hook(cpu, address, size, data):
            nonlocal allocations
            name = self.stubs.get(address)
            if not name:
                return
            a, b, c = (cpu.reg_read(reg) for reg in (R0, R1, R2))
            result = 0
            if name == "_raw_spin_lock_bh":
                self.assertNotIn(a, held)
                held.append(a)
            elif name == "_raw_spin_unlock_bh":
                self.assertEqual(held.pop(), a)
            elif name == "memset":
                cpu.mem_write(a, bytes([b]) * c)
                result = a
            elif name == "memcpy":
                cpu.mem_write(a, bytes(cpu.mem_read(b, c)))
                result = a
            elif name == "kmemdup_noprof":
                result = heap + 4096
                cpu.mem_write(result, bytes(cpu.mem_read(a, b)))
            elif name == "bcmp":
                result = int(cpu.mem_read(a, c) != cpu.mem_read(b, c))
            elif name == "__kmalloc_cache_noprof":
                allocations += 1
                if fault != f"alloc{allocations}":
                    result = heap + 256 * allocations
            elif name in ("rtw_ps_deny", "rtw_ps_deny_cancel"):
                events.append(name)
            elif name == "_rtw_pwr_wakeup":
                result = int(fault != "wake")
            elif name == "rtw_enqueue_cmd":
                events.append("auth")
                result = int(fault != "auth")
                if fault == "race":
                    put(mlme + 4, 0x88)
            elif name == "rtw_joinbss_cmd":
                self.assertEqual(held, [mlme, head + 8])
                events.append(b)
                result = int(fault != "join")
            elif name == "rtw_sitesurvey_cmd":
                events.append("survey")
            elif name == "mod_timer":
                events.append("timer")
            elif name not in ("kfree", "rtw_hal_set_hwreg"):
                self.fail(name)
            cpu.reg_write(R0, result)
            cpu.reg_write(PC, cpu.reg_read(LR))

        def connect():
            cpu.reg_write(SP, 0x9ff00)
            cpu.reg_write(R0, phy)
            cpu.reg_write(R1, net)
            cpu.reg_write(R2, req)
            cpu.reg_write(LR, done)
            cpu.emu_start(self.sym["cfg80211_rtw_connect"], done, count=20000)
            self.assertEqual(cpu.reg_read(PC), done)
            self.assertFalse(held)
            self.assertEqual(cpu.mem_read(mlme + 40, 1), b"\0")
            return cpu.reg_read(R0)

        cpu.hook_add(UC_HOOK_CODE, hook)
        if fault:
            block = adapter + 15532 + 37
            if fault == "blocked":
                cpu.mem_write(block, b"\1")
            if fault == "group":
                put(req + 48, 0xffffffff)
            error = {"blocked": errno.EBUSY, "wake": errno.EPERM, "group": 524}.get(fault, errno.EIO)
            self.assertEqual(connect(), (-error) & 0xffffffff)
            expected = []
            if fault in ("auth", "race", "join"):
                expected.append("auth")
            if fault == "join":
                expected.extend([third, "survey"])
            if fault != "blocked":
                expected = ["rtw_ps_deny", *expected, "rtw_ps_deny_cancel"]
            self.assertEqual(events, expected)
            self.assertEqual(cpu.mem_read(mlme + 9, 1), b"\0")
            # Remove the external condition and retry on this same adapter.
            if fault == "race":
                put(mlme + 4, 8)
            cpu.mem_write(block, b"\0")
            put(req + 48, 0)
            events.clear()
            fault = None
        self.assertEqual(connect(), 0)
        self.assertEqual(events, ["rtw_ps_deny", "auth", second if pinned or wpa2 else third,
                                  "timer", "rtw_ps_deny_cancel"])

        if wpa2:
            security = adapter + 6696
            self.assertEqual(cpu.mem_read(security + 5680, len(rsn)), rsn)
            for offset in (4, 96):
                self.assertEqual(cpu.mem_read(security + offset, 4), struct.pack("<I", 4))

    def test_protected_candidate(self):
        self.replay(wpa2=True)

    def test_retry(self):
        for fault in ("blocked", "wake", "group", "alloc1", "alloc2", "auth", "race", "join"):
            with self.subTest(fault=fault):
                self.replay(fault)

    def test_selection(self):
        for ssid, pinned in ((b"mid4x10", False), (b"mid4x10", True), (b"\0mid4x10", False)):
            with self.subTest(ssid=ssid, pinned=pinned):
                self.replay(ssid=ssid, pinned=pinned)
