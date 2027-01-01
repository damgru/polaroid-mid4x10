"""Exercise RTL8723BS producer and worker shutdown on the private ARM module."""
import os
import struct
import unittest

from test_wifi_resume import link_driver


@unittest.skipUnless(os.getenv("WIFI_ARM_MODULE"), "requires private ARM r8723bs.ko and Unicorn")
class WifiDrainTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base, cls.code, cls.sym, traps = link_driver()
        cls.stubs = {cls.sym[name]: name for name in traps + ["rtw_unregister_cmd_alive"]}

    def setUp(self):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
        from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2
        from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC

        self.args = (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2)
        self.sp, self.lr, self.pc = UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC
        cpu = self.cpu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        cpu.mem_map(self.base, 0x100000)
        cpu.mem_write(self.base, self.code)
        cpu.mem_map(0x800000, 0x10000)
        cpu.mem_map(0x10000, 0x90000)
        self.adapter, self.obj, self.param, self.payload = 0x10000, 0x30000, 0x40000, 0x50000
        # Linux 7.3.9 MID layout. draining occupies padding after stop_req.
        self.priv = self.adapter + 0x1368
        self.head = self.priv + 32
        self.running, self.draining = self.priv + 72, self.priv + 77
        self.put(self.head, self.head)
        self.put(self.head + 4, self.head)
        self.put(self.priv + 80, self.adapter)
        self.put(self.running, 1)
        self.put(self.adapter + 0x3bd4, 1)
        cpu.mem_write(self.adapter + 15309, b"\1")
        self.alloc = self.fail_at = 0
        self.lock = None
        self.pause_drain = False
        self.close_on_lock = False
        self.freed, self.wakes, self.states = [], [], []
        self.running_at_wake = []
        cpu.hook_add(UC_HOOK_CODE, self.hook)

    def put(self, addr, value):
        self.cpu.mem_write(addr, struct.pack("<I", value))

    def hook(self, cpu, address, size, data):
        name = self.stubs.get(address)
        if not name:
            return
        a = cpu.reg_read(self.args[0])
        result = 0
        if name == "__kmalloc_cache_noprof":
            self.alloc += 1
            if self.alloc != self.fail_at:
                result = (self.obj, self.param)[self.alloc - 1]
        elif name == "kfree":
            self.assertIsNone(self.lock)
            self.freed.append(a)
        elif name == "_raw_spin_lock_irqsave":
            self.assertIsNone(self.lock)
            self.lock = a
            if self.close_on_lock:
                # The worker wins the queue lock just before this producer.
                cpu.mem_write(self.draining, b"\1")
                self.close_on_lock = False
        elif name == "_raw_spin_unlock_irqrestore":
            self.assertEqual(self.lock, a)
            self.lock = None
        elif name == "complete":
            self.assertIsNone(self.lock)
            self.wakes.append(a)
            self.running_at_wake.append(cpu.mem_read(self.running, 1)[0])
            self.states.append(cpu.mem_read(self.draining, 1)[0])
        elif name == "wait_for_completion_interruptible":
            result = 0xffffffff  # signal during the worker's first sleep
        elif name == "wait_for_completion":
            self.assertIsNone(self.lock)
            self.assertEqual(a, self.priv + 16)
        elif name == "rtw_unregister_cmd_alive":
            self.assertEqual(cpu.mem_read(self.draining, 1), b"\1")
            if self.pause_drain:
                cpu.reg_write(self.pc, cpu.reg_read(self.lr))
                cpu.emu_stop()
                return
        elif name != "kernel_sigaction":
            self.fail(name)
        cpu.reg_write(self.args[0], result)
        cpu.reg_write(self.pc, cpu.reg_read(self.lr))

    def call(self, name, *args):
        for reg, value in zip(self.args, args):
            self.cpu.reg_write(reg, value)
        self.cpu.reg_write(self.sp, 0x80000)
        self.cpu.reg_write(self.lr, 0x90000)
        self.cpu.emu_start(self.sym[name], 0x90000, count=5000)
        self.assertEqual(self.cpu.reg_read(self.pc), 0x90000)
        self.assertIsNone(self.lock)
        return self.cpu.reg_read(self.args[0])

    def test_stop_rejects_producer_before_worker_exits(self):
        self.call("rtw_stop_cmd_thread", self.adapter)
        self.assertEqual(self.wakes, [self.priv])
        self.assertEqual(self.states, [1])
        self.assertEqual(self.call("rtw_setopmode_cmd", self.adapter, 2, 1), 0)
        self.assertCountEqual(self.freed, [self.obj, self.param])
        self.assertEqual(self.call("rtw_dequeue_cmd", self.priv), 0)

    def test_signal_exit_drains_accepted_event_and_reopens_on_restart(self):
        self.assertEqual(self.call("rtw_c2h_wk_cmd", self.adapter, self.payload), 1)
        self.assertFalse(self.freed)
        for _ in range(2):
            self.assertEqual(self.call("rtw_cmd_thread", self.adapter), 0)
            self.assertEqual(self.states[0], 0)
            self.assertEqual(self.cpu.mem_read(self.running, 4), bytes(4))
            self.assertCountEqual(self.freed, [self.payload, self.param, self.obj])
            self.assertEqual(self.call("rtw_dequeue_cmd", self.priv), 0)

    def test_submit_after_last_dequeue_before_worker_returns(self):
        # Pause real ARM code after it observed an empty queue, before it
        # clears cmdthd_running. Run the producer with a separate stack.
        self.pause_drain = True
        self.cpu.reg_write(self.args[0], self.adapter)
        self.cpu.reg_write(self.sp, 0x70000)
        self.cpu.reg_write(self.lr, 0x90000)
        self.cpu.emu_start(self.sym["rtw_cmd_thread"], 0x90000, count=5000)
        self.assertNotEqual(self.cpu.reg_read(self.pc), 0x90000)
        self.assertEqual(self.states, [0])
        self.assertEqual(self.cpu.mem_read(self.running, 4), struct.pack("<I", 1))
        worker = self.cpu.context_save()
        self.assertEqual(self.call("rtw_c2h_wk_cmd", self.adapter, self.payload), 0)
        self.assertCountEqual(self.freed, [self.obj, self.param, self.payload])
        self.cpu.context_restore(worker)
        self.cpu.emu_start(self.cpu.reg_read(self.pc), 0x90000, count=5000)
        self.assertEqual(self.cpu.reg_read(self.pc), 0x90000)
        self.assertEqual(self.cpu.mem_read(self.running, 4), bytes(4))
        self.assertEqual(self.call("rtw_dequeue_cmd", self.priv), 0)

    def test_sdio_event_rejection(self):
        self.close_on_lock = True
        self.assertEqual(self.call("rtw_c2h_wk_cmd", self.adapter, self.payload), 0)
        self.assertCountEqual(self.freed, [self.obj, self.param, self.payload])
        self.assertFalse(self.wakes)
        self.assertEqual(self.call("rtw_dequeue_cmd", self.priv), 0)

    def test_packet_rejection_keeps_caller_owned_buffer(self):
        self.close_on_lock = True
        self.assertEqual(self.call("rtw_c2h_packet_wk_cmd", self.adapter, self.payload, 16), 0)
        self.assertCountEqual(self.freed, [self.obj, self.param])
        self.assertFalse(self.wakes)

    def test_sdio_event_allocation_failures(self):
        for fault in (1, 2):
            self.fail_at, self.alloc = fault, 0
            self.freed.clear()
            self.assertEqual(self.call("rtw_c2h_wk_cmd", self.adapter, self.payload), 0)
            self.assertCountEqual(self.freed, [self.payload] + [self.obj] * (fault - 1))
            self.assertFalse(self.wakes)

    @unittest.skipUnless(os.getenv("WIFI_REQUIRE_WORKER"), "requires worker lifecycle patch")
    def test_no_stale_exit_ack_after_signal(self):
        for n in (1, 2):
            self.assertEqual(self.call("rtw_cmd_thread", self.adapter), 0)
            self.call("rtw_stop_cmd_thread", self.adapter)
            self.assertEqual(self.wakes, [self.priv + 16] * n)
            self.assertEqual(self.running_at_wake, [1] * n)

    @unittest.skipUnless(os.getenv("WIFI_REQUIRE_WORKER"), "requires worker lifecycle patch")
    def test_stop_during_signal_drain_acknowledged_once(self):
        self.pause_drain = True
        self.cpu.reg_write(self.args[0], self.adapter)
        self.cpu.reg_write(self.sp, 0x70000)
        self.cpu.reg_write(self.lr, 0x90000)
        self.cpu.emu_start(self.sym["rtw_cmd_thread"], 0x90000, count=5000)
        self.assertNotEqual(self.cpu.reg_read(self.pc), 0x90000)
        worker = self.cpu.context_save()
        self.call("rtw_stop_cmd_thread", self.adapter)
        self.assertEqual(self.wakes, [self.priv + 16, self.priv])
        self.cpu.context_restore(worker)
        self.cpu.emu_start(self.cpu.reg_read(self.pc), 0x90000, count=5000)
        self.assertEqual(self.cpu.reg_read(self.pc), 0x90000)
        self.assertEqual(self.wakes, [self.priv + 16, self.priv, self.priv + 16])
        self.assertEqual(self.running_at_wake, [1, 1, 0])
        self.assertEqual(self.states, [0, 1, 1])
