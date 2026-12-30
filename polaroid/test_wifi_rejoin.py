"""Rejoin a scanned network after a failed RTL8723BS disconnect submission."""
import os
import struct
import unittest

from test_wifi_resume import link_driver


@unittest.skipUnless(os.getenv("WIFI_ARM_MODULE"), "requires private ARM r8723bs.ko and Unicorn")
class WifiRejoinTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base, cls.code, cls.sym, traps = link_driver()
        traps += ["rtw_enqueue_cmd", "rtw_indicate_disconnect", "rtw_free_assoc_resources",
                  "rtw_joinbss_cmd", "rtw_sitesurvey_cmd", "rtw_os_xmit_schedule",
                  "rtw_cfg80211_surveydone_event_callback", "rtw_cfg80211_indicate_scan_done"]
        cls.stubs = {cls.sym[name]: name for name in traps}

    def replay(self, deferred, fault):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
        from unicorn.arm_const import UC_ARM_REG_R0 as R0, UC_ARM_REG_R1 as R1, UC_ARM_REG_R2 as R2
        from unicorn.arm_const import UC_ARM_REG_SP as SP, UC_ARM_REG_LR as LR, UC_ARM_REG_PC as PC

        cpu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        cpu.mem_map(self.base, 0x100000)
        cpu.mem_write(self.base, self.code)
        cpu.mem_map(0x800000, 0x10000)
        cpu.mem_map(0x10000, 0x90000)
        adapter, candidate, ssid, heap, done = 0x10000, 0x20000, 0x30000, 0x40000, 0x90000

        def put(addr, value):
            cpu.mem_write(addr, struct.pack("<I", value))

        # Linux 7.3.9 ARMv7 station, linked with join result 7.
        mlme = adapter + 24
        head = mlme + 60
        put(adapter + 20, 0x50000)  # dvobj including active power state
        put(mlme + 36, adapter)
        put(mlme + 4, 9)
        put(adapter + 168, 7)
        cpu.mem_write(adapter + 15309, b"\x01")
        for entry, other in ((head, candidate), (candidate, head)):
            cpu.mem_write(entry, struct.pack("<II", other, other))
        cpu.mem_write(candidate + 32, bytes([2, 0, 0, 0, 0, 1]))
        put(candidate + 76, 1)  # privacy bit
        network = struct.pack("<I32s", 6, b"midlab")
        cpu.mem_write(candidate + 40, network)
        cpu.mem_write(ssid, network)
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
            elif name == "memcpy":
                cpu.mem_write(a, bytes(cpu.mem_read(b, c)))
                result = a
            elif name == "bcmp":
                result = int(cpu.mem_read(a, c) != cpu.mem_read(b, c))
            elif name == "__kmalloc_cache_noprof":
                allocations += 1
                if fault != allocations:
                    result = heap + 256 * allocations
            elif name == "rtw_enqueue_cmd":
                self.assertEqual(held, [mlme, head + 8])
                self.assertEqual(cpu.mem_read(b + 4, 2), b"\x0f\x00")
                events.append("submit")
                result = int(fault != "reject")
            elif name == "rtw_indicate_disconnect":
                events.append("disconnect")
                put(mlme + 4, 8)
            elif name == "rtw_free_assoc_resources":
                events.append("free")
            elif name == "rtw_joinbss_cmd":
                self.assertEqual(b, candidate)
                events.append("join")
                result = 1
            elif name == "rtw_sitesurvey_cmd":
                self.fail("unexpected new survey")
            elif name == "rtw_cfg80211_indicate_scan_done":
                self.assertFalse(held)
                events.append("scan-done")
            elif name not in ("kfree", "mod_timer", "timer_delete_sync", "rtw_os_xmit_schedule",
                               "rtw_cfg80211_surveydone_event_callback"):
                self.fail(name)
            cpu.reg_write(R0, result)
            cpu.reg_write(PC, cpu.reg_read(LR))

        def call(name):
            cpu.reg_write(SP, 0x9ff00)
            cpu.reg_write(R0, adapter)
            cpu.reg_write(R1, 0)
            cpu.reg_write(R2, ssid)
            cpu.reg_write(LR, done)
            cpu.emu_start(self.sym[name], done, count=20000)
            self.assertEqual(cpu.reg_read(PC), done)
            self.assertFalse(held)
            return cpu.reg_read(R0)

        cpu.hook_add(UC_HOOK_CODE, hook)
        if deferred:
            put(mlme + 4, 9 | 0x800)
            self.assertEqual(call("rtw_set_802_11_connect"), 1)
            self.assertFalse(events)
            call("rtw_surveydone_event_callback")
        else:
            self.assertEqual(call("rtw_set_802_11_connect"), 0)
        expected = ["submit"] if fault == "reject" else []
        self.assertEqual(events, expected + (["scan-done"] if deferred else []))
        self.assertEqual(cpu.mem_read(mlme + 4, 4), struct.pack("<I", 9))
        self.assertEqual(cpu.mem_read(mlme + 9, 1), b"\0")
        self.assertEqual(cpu.mem_read(adapter + 168, 4), struct.pack("<I", 7))

        events.clear()
        fault = None
        self.assertEqual(call("rtw_set_802_11_connect"), 1)
        self.assertEqual(events, ["submit", "disconnect", "free", "join"])
        self.assertEqual(cpu.mem_read(mlme + 4, 4), struct.pack("<I", 0x88))

    def test_immediate(self):
        for fault in (1, 2, "reject"):
            with self.subTest(fault=fault):
                self.replay(False, fault)

    def test_after_survey(self):
        for fault in (1, 2, "reject"):
            with self.subTest(fault=fault):
                self.replay(True, fault)
