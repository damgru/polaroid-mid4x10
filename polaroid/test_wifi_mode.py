"""Replay RTL8723BS interface changes through the ARM disconnect queue."""
import errno
import os
import struct
import unittest

from test_wifi_resume import link_driver


ADHOC, STATION, AP, MONITOR = 1, 2, 3, 6
STATE = {ADHOC: 0x20, STATION: 0x08, AP: 0x10}


@unittest.skipUnless(os.getenv("WIFI_ARM_MODULE"), "requires private ARM r8723bs.ko and Unicorn")
class WifiModeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base, cls.code, cls.sym, traps = link_driver()
        traps += ["netdev_open", "_rtw_pwr_wakeup", "rtw_free_assoc_resources",
                  "rtw_indicate_disconnect", "start_ap_mode", "rtw_setopmode_cmd"]
        cls.reserved = "rtw_prepare_opmode" in cls.sym
        if cls.reserved:
            traps += ["rtw_set_to_roam", "rtw_scan_abort", "LeaveAllPowerSaveMode"]
        cls.stubs = {cls.sym[name]: name for name in traps}

    def replay(self, old, target, fault, *, leave=False):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
        from unicorn.arm_const import UC_ARM_REG_R0 as R0, UC_ARM_REG_R1 as R1, UC_ARM_REG_R2 as R2
        from unicorn.arm_const import UC_ARM_REG_SP as SP, UC_ARM_REG_LR as LR, UC_ARM_REG_PC as PC

        cpu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        cpu.mem_map(self.base, 0x100000)
        cpu.mem_write(self.base, self.code)
        cpu.mem_map(0x800000, 0x10000)
        cpu.mem_map(0x10000, 0x90000)
        adapter, net, wdev, dvobj, param, obj, stack, done = range(0x10000, 0x90000, 0x10000)

        mode_param, mode_obj = 0x81000, 0x82000
        buffers = (mode_param, mode_obj, param, obj) if self.reserved else (param, obj)

        def put(addr, value):
            cpu.mem_write(addr, struct.pack("<I", value))

        def get(addr):
            return struct.unpack("<I", cpu.mem_read(addr, 4))[0]

        # Linux 7.3.9 board layout, including the actual command queue.
        put(net + 0x680, adapter)
        put(adapter + 20, dvobj)
        put(adapter + 0x3ca8, wdev)
        cpu.mem_write(adapter + 15309, b"\x01")
        put(wdev + 4, old)
        put(adapter + 0xf4, old)
        put(adapter + 28, STATE[old] | 1)
        action = adapter + 0x135c  # dialog token, padding, receive sequence
        put(action, 0x12340056)
        priv = adapter + 0x1368
        head = priv + 32
        cpu.mem_write(head, struct.pack("<II", head, head))
        put(priv + 80, adapter)
        allocations, freed, events, locks = [], [], [], []

        calls = []

        def hook(cpu, address, size, data):
            name = self.stubs.get(address)
            if not name:
                return
            calls.append(name)
            a, b, c = (cpu.reg_read(reg) for reg in (R0, R1, R2))
            result = 0
            if name == "netdev_open":
                self.assertEqual(a, net)
            elif name == "_rtw_pwr_wakeup":
                self.assertEqual(a, adapter)
                result = 1
            elif name == "__kmalloc_cache_noprof":
                allocations.append(c)
                if len(allocations) != fault:
                    result = buffers[len(allocations) - 1]
            elif name in ("rtw_set_to_roam", "rtw_scan_abort", "LeaveAllPowerSaveMode"):
                self.assertTrue(leave)
                self.assertEqual(a, adapter)
            elif name == "kfree":
                freed.append(a)
            elif name in ("_raw_spin_lock_irqsave", "_raw_spin_lock_bh"):
                self.assertNotIn(a, locks)
                locks.append(a)
            elif name in ("_raw_spin_unlock_irqrestore", "_raw_spin_unlock_bh"):
                self.assertEqual(locks.pop(), a)
            elif name == "complete":
                self.assertEqual(a, priv)
                events.append("queued")
                if fault == "late":
                    put(priv + 72, 0)
            elif name == "rtw_setopmode_cmd":
                self.assertFalse(locks)
                self.assertEqual((a, b, c), (adapter, target, 1))
                events.append(name)
                result = 1
            elif name in ("rtw_free_assoc_resources", "rtw_indicate_disconnect", "start_ap_mode"):
                self.assertEqual(a, adapter)
                self.assertEqual(locks, [adapter + 24])
                events.append(name)
                if name == "rtw_indicate_disconnect":
                    put(adapter + 28, STATE[old])
            else:
                self.fail(name)
            cpu.reg_write(R0, result)
            cpu.reg_write(PC, cpu.reg_read(LR))

        def call(name, *args):
            for reg, value in zip((R0, R1, R2), args):
                cpu.reg_write(reg, value)
            cpu.reg_write(SP, stack)
            cpu.reg_write(LR, done)
            cpu.emu_start(self.sym[name], done, count=5000)
            self.assertEqual(cpu.reg_read(PC), done)
            self.assertEqual(cpu.reg_read(SP), stack)
            self.assertFalse(locks)
            return cpu.reg_read(R0)

        cpu.hook_add(UC_HOOK_CODE, hook)
        put(priv + 72, int(fault != "stopped"))
        change = "cfg80211_rtw_leave_ibss" if leave else "cfg80211_rtw_change_iface"
        if target == MONITOR:
            self.assertEqual(call(change, 0, net, target), -errno.EOPNOTSUPP & 0xffffffff)
            self.assertEqual(calls, ["netdev_open", "_rtw_pwr_wakeup"])
            self.assertEqual((get(wdev + 4), get(adapter + 0xf4)), (old, old))
            self.assertEqual(get(adapter + 28), STATE[old] | 1)
            self.assertEqual(get(action), 0x12340056)
            return
        if fault == "late":
            self.assertEqual(call(change, 0, net, target), -errno.EIO & 0xffffffff)
            self.assertEqual(allocations, [4, 36, 4, 36])
            self.assertEqual(freed, [mode_param, mode_obj])
            self.assertEqual(events.count("queued"), 1)
            self.assertEqual(call("rtw_dequeue_cmd", priv), obj)
            self.assertEqual(call("rtw_dequeue_cmd", priv), 0)
            self.assertEqual(get(wdev + 4), old)
            self.assertEqual(get(adapter + 0xf4), target)
            self.assertEqual(get(adapter + 28), STATE[target])
            return
        self.assertEqual(call(change, 0, net, target), -errno.EPERM & 0xffffffff)
        count = 2 if fault == "stopped" else fault
        self.assertEqual(allocations, [4, 36, 4, 36][:count])
        expected_free = count if fault == "stopped" else count - 1
        self.assertCountEqual(freed, buffers[:expected_free])
        self.assertEqual(events, [])
        self.assertEqual(call("rtw_dequeue_cmd", priv), 0)
        self.assertEqual((get(wdev + 4), get(adapter + 0xf4)), (old, old))
        self.assertEqual(get(adapter + 28), STATE[old] | 1)
        self.assertEqual(get(action), 0x12340056)

        # Remove only the injected failure and retry on the same station.
        fault = None
        allocations.clear()
        freed.clear()
        put(priv + 72, 1)
        self.assertEqual(call(change, 0, net, target), 0)
        expected = ["queued", "rtw_free_assoc_resources", "rtw_indicate_disconnect"]
        if target == AP:
            expected.append("start_ap_mode")
        self.assertEqual(events, expected + ["queued" if self.reserved else "rtw_setopmode_cmd"])
        self.assertEqual((get(wdev + 4), get(adapter + 0xf4)), (target, target))
        self.assertEqual(get(adapter + 28), STATE[target])
        self.assertEqual(get(action), 0x12340056 if leave else 0xffff00ff)
        self.assertFalse(freed)
        self.assertEqual(call("rtw_dequeue_cmd", priv), obj)
        self.assertEqual(cpu.mem_read(obj, 16), struct.pack("<IHHII", adapter, 15, 0, param, 4))
        self.assertEqual(get(param), 0)
        if self.reserved:
            self.assertEqual(call("rtw_dequeue_cmd", priv), mode_obj)
            self.assertEqual(cpu.mem_read(mode_obj, 16),
                             struct.pack("<IHHII", adapter, 17, 0, mode_param, 4))
            self.assertEqual(get(mode_param), target)
        self.assertEqual(call("rtw_dequeue_cmd", priv), 0)

    def test_unsupported_mode(self):
        self.replay(STATION, MONITOR, None)

    def test_disconnect_refusal_and_retry(self):
        for old, target in ((STATION, AP), (STATION, ADHOC), (ADHOC, STATION)):
            for fault in (1, 2, "stopped"):
                with self.subTest(old=old, target=target, fault=fault):
                    self.replay(old, target, fault)

    def test_reserved_mode_and_disconnect(self):
        if not self.reserved:
            if os.getenv("WIFI_REQUIRE_RESERVE"):
                self.fail("mode reservation missing from SD module")
            self.skipTest("older module without mode reservation")
        for old, target, leave in ((STATION, AP, False), (STATION, ADHOC, False),
                                   (ADHOC, STATION, False), (ADHOC, STATION, True)):
            for fault in ((1, 2, 3, 4, "stopped", "late") if leave else (3, 4, "late")):
                with self.subTest(old=old, target=target, fault=fault, leave=leave):
                    self.replay(old, target, fault, leave=leave)
