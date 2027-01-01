"""Replay RTL8723BS HAL mode restore and queued mode changes on ARMv7."""
import os
import struct
import unittest

from test_wifi_resume import link_driver


@unittest.skipUnless(os.getenv("WIFI_ARM_MODULE"), "requires private ARM r8723bs.ko and Unicorn")
class WifiOpmodeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base, cls.code, cls.sym, traps = link_driver()
        traps += ["rtl8723bs_hal_init", "rtw_hal_set_hwreg", "rtw_btcoex_media_status_notify",
                  "rtw_sec_restore_wep_key", "init_hw_mlme_ext", "rtw_bb_rf_gain_offset"]
        cls.stubs = {cls.sym[name]: name for name in traps}

    def replay(self, mode, *, queued=False, fail=0):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
        from unicorn.arm_const import UC_ARM_REG_R0 as R0, UC_ARM_REG_R1 as R1, UC_ARM_REG_R2 as R2
        from unicorn.arm_const import UC_ARM_REG_SP as SP, UC_ARM_REG_LR as LR, UC_ARM_REG_PC as PC

        cpu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        cpu.mem_map(self.base, 0x100000)
        cpu.mem_write(self.base, self.code)
        cpu.mem_map(0x800000, 0x10000)
        cpu.mem_map(0x10000, 0x90000)
        adapter, dvobj, param, obj, stack, done = 0x10000, 0x20000, 0x30000, 0x40000, 0x80000, 0x90000

        def put(addr, value):
            cpu.mem_write(addr, struct.pack("<I", value))

        # Linux 7.3.9 MID layout. Leave the actual HAL wrapper, command
        # construction, queue filter, dequeue and setopmode_hdl in ARM code.
        put(adapter + 20, dvobj)
        put(dvobj + 0xd4, adapter)
        put(adapter + 28, (0, 0x20, 8, 0x10)[mode])
        ready = adapter + 15309
        cpu.mem_write(ready, bytes([queued]))
        priv = adapter + 0x1368
        head = priv + 32
        cpu.mem_write(head, struct.pack("<II", head, head))
        put(priv + 72, int(fail != "stopped"))
        put(priv + 80, adapter)
        allocated, freed, events, locks = [], [], [], []

        def hook(cpu, address, size, data):
            name = self.stubs.get(address)
            if not name:
                return
            a, b, c = (cpu.reg_read(reg) for reg in (R0, R1, R2))
            result = 0
            if name == "__kmalloc_cache_noprof":
                allocated.append(c)
                if len(allocated) != fail:
                    result = (param, obj)[len(allocated) - 1]
            elif name == "kfree":
                freed.append(a)
            elif name in ("_raw_spin_lock_irqsave", "_raw_spin_lock_bh"):
                locks.append(a)
            elif name in ("_raw_spin_unlock_irqrestore", "_raw_spin_unlock_bh"):
                self.assertEqual(locks.pop(), a)
            elif name == "complete":
                self.assertEqual(a, priv)
                events.append("queued")
            else:
                self.assertEqual(a, adapter)
                if name == "rtl8723bs_hal_init":
                    result = int(fail != "hal")
                elif name == "rtw_hal_set_hwreg":
                    self.assertEqual((b, cpu.mem_read(c, 1)), (2, bytes([mode])))
                    self.assertEqual(cpu.mem_read(ready, 1), b"\0")
                elif name == "rtw_btcoex_media_status_notify":
                    self.assertEqual(b, 1)
                events.append(name)
            cpu.reg_write(R0, result)
            cpu.reg_write(PC, cpu.reg_read(LR))

        cpu.hook_add(UC_HOOK_CODE, hook)

        def call(name, *args):
            for reg, value in zip((R0, R1, R2), args):
                cpu.reg_write(reg, value)
            cpu.reg_write(SP, stack)
            cpu.reg_write(LR, done)
            cpu.emu_start(self.sym[name], done, count=3000)
            self.assertEqual((cpu.reg_read(PC), cpu.reg_read(SP)), (done, stack))
            self.assertFalse(locks)
            return cpu.reg_read(R0)

        if not queued:
            self.assertEqual(call("rtw_hal_init", adapter), int(fail != "hal"))
            self.assertEqual(cpu.mem_read(ready, 1), bytes([fail != "hal"]))
            expected = ["rtl8723bs_hal_init"]
            if fail != "hal":
                if mode:
                    expected.append("rtw_hal_set_hwreg")
                if mode == 3:
                    expected.append("rtw_btcoex_media_status_notify")
                expected.extend(["rtw_sec_restore_wep_key", "init_hw_mlme_ext", "rtw_bb_rf_gain_offset"])
            self.assertEqual(events, expected)
            self.assertFalse(allocated or freed)
            return

        self.assertEqual(call("rtw_setopmode_cmd", adapter, mode, 1), int(not fail))
        self.assertEqual(allocated, [4] if fail == 1 else [4, 36])
        if fail:
            self.assertFalse(events)
            self.assertEqual(freed, {1: [], 2: [param], "stopped": [param, obj]}[fail])
        else:
            self.assertEqual(events, ["queued"])
            self.assertFalse(freed)
            self.assertEqual(call("rtw_dequeue_cmd", priv), obj)
            self.assertEqual(cpu.mem_read(obj, 16), struct.pack("<IHHII", adapter, 17, 0, param, 4))
            self.assertEqual(cpu.mem_read(param, 4), struct.pack("<I", mode))
            call("rtw_free_cmd_obj", obj)
            self.assertEqual(freed, [param, obj])
        self.assertEqual(call("rtw_dequeue_cmd", priv), 0)

    def test_hal_without_heap(self):
        for mode in (0, 1, 2, 3):
            with self.subTest(mode=mode):
                self.replay(mode, fail=1)
        self.replay(2, fail="hal")

    def test_queued_mode_changes(self):
        for mode in (1, 2, 3):
            for fail in (0, 1, 2, "stopped"):
                with self.subTest(mode=mode, fail=fail):
                    self.replay(mode, queued=True, fail=fail)
