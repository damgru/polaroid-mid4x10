"""Exercise both RTL8723BS disconnect command lifetimes on ARMv7."""
import os
import struct
import unittest

from test_wifi_resume import link_driver


@unittest.skipUnless(os.getenv("WIFI_ARM_MODULE"), "requires private ARM r8723bs.ko and Unicorn")
class WifiDisconnectTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base, cls.code, cls.sym, traps = link_driver()
        cls.stubs = {cls.sym[name]: name for name in traps + ["disconnect_hdl"]}

    def replay(self, *, queued, timeout=500, fail_alloc=None, stopped=False, status=0):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
        from unicorn.arm_const import UC_ARM_REG_R0 as R0, UC_ARM_REG_R1 as R1, UC_ARM_REG_R2 as R2
        from unicorn.arm_const import UC_ARM_REG_SP as SP, UC_ARM_REG_LR as LR, UC_ARM_REG_PC as PC

        cpu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        cpu.mem_map(self.base, 0x100000)
        cpu.mem_write(self.base, self.code)
        cpu.mem_map(0x800000, 0x10000)
        cpu.mem_map(0x10000, 0x90000)
        adapter, param, obj, stack, done = 0x10000, 0x20000, 0x30000, 0x80000, 0x90000

        # Linux 7.3.9 board layout. Run the module's actual filter and queue.
        priv = adapter + 0x1368
        head = priv + 32
        cpu.mem_write(head, struct.pack("<II", head, head))
        cpu.mem_write(priv + 72, struct.pack("<I", int(not stopped)))
        cpu.mem_write(priv + 80, struct.pack("<I", adapter))
        cpu.mem_write(adapter + 15309, b"\x01")
        cpu.mem_write(adapter + 28, struct.pack("<I", 8))
        allocations, freed, calls, locks = [], [], [], []

        def hook(cpu, address, size, data):
            name = self.stubs.get(address)
            if not name:
                return
            a, b, c = (cpu.reg_read(reg) for reg in (R0, R1, R2))
            result = 0
            if name == "__kmalloc_cache_noprof":
                allocations.append(c)
                if len(allocations) != fail_alloc:
                    result = (param, obj)[len(allocations) - 1]
            elif name == "kfree":
                self.assertFalse(locks)
                freed.append(a)
            elif name == "disconnect_hdl":
                self.assertEqual(a, adapter)
                calls.append(struct.unpack("<I", cpu.mem_read(b, 4))[0])
                result = status
            elif name in ("_raw_spin_lock_irqsave", "_raw_spin_lock_bh"):
                self.assertFalse(locks)
                locks.append(a)
            elif name in ("_raw_spin_unlock_irqrestore", "_raw_spin_unlock_bh"):
                self.assertEqual(locks.pop(), a)
            elif name == "complete":
                self.assertEqual(a, priv)
                calls.append("queued")
            else:
                self.fail(name)
            cpu.reg_write(R0, result)
            cpu.reg_write(PC, cpu.reg_read(LR))

        cpu.hook_add(UC_HOOK_CODE, hook)

        def call(name, *args):
            for reg, value in zip((R0, R1, R2), args):
                cpu.reg_write(reg, value)
            cpu.reg_write(SP, stack)
            cpu.reg_write(LR, done)
            cpu.emu_start(self.sym[name], done, count=2000)
            self.assertEqual(cpu.reg_read(PC), done)
            self.assertEqual(cpu.reg_read(SP), stack)
            self.assertFalse(locks)
            return cpu.reg_read(R0)

        result = call("rtw_disassoc_cmd", adapter, timeout, int(queued))
        if not queued:
            self.assertEqual(calls, [timeout])
            self.assertEqual(result, int(status == 0))
            self.assertEqual(allocations, [])
            self.assertEqual(freed, [])
            return

        self.assertEqual(allocations, [4] if fail_alloc == 1 else [4, 36])
        if fail_alloc or stopped:
            self.assertEqual(result, 0)
            self.assertEqual(calls, [])
            expected = [] if fail_alloc == 1 else [param]
            self.assertEqual(freed, [param, obj] if stopped else expected)
        else:
            self.assertEqual(result, 1)
            self.assertEqual(calls, ["queued"])
            self.assertFalse(freed)
            self.assertEqual(call("rtw_dequeue_cmd", priv), obj)
            self.assertEqual(cpu.mem_read(obj, 16), struct.pack("<IHHII", adapter, 15, 0, param, 4))
            self.assertEqual(cpu.mem_read(param, 4), struct.pack("<I", timeout))
            cpu.mem_write(obj + 6, bytes([status]))
            call("rtw_disassoc_cmd_callback", adapter, obj)
            self.assertEqual(cpu.mem_read(adapter + 28, 4), struct.pack("<I", 9 if status else 8))
            self.assertEqual(freed, [param, obj])
        self.assertEqual(call("rtw_dequeue_cmd", priv), 0)

    def test_direct_without_heap(self):
        for timeout in (0, 500):
            with self.subTest(timeout=timeout):
                self.replay(queued=False, timeout=timeout, fail_alloc=1)

    def test_direct_handler_failure(self):
        self.replay(queued=False, status=3)

    def test_queue_rejection(self):
        for index in (1, 2):
            self.replay(queued=True, fail_alloc=index)
        self.replay(queued=True, stopped=True)

    def test_queued_completion(self):
        self.replay(queued=True, timeout=0)
        self.replay(queued=True, status=3)  # H2C_DROPPED
