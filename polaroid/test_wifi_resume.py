"""Run Linux 7.3.9 ARMv7 RTL8723BS PM callbacks against simulated SDIO and tasks."""
import errno
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest


def link_driver(eth=None):
    obj = Path(os.environ["WIFI_ARM_MODULE"])
    with tempfile.TemporaryDirectory() as tmp:
        elf = Path(tmp) / "wifi"
        if eth:
            combined = Path(tmp) / "combined.o"
            subprocess.run(["ld.lld", "-r", obj, eth, "-o", combined], check=True)
            obj = combined
        undefined = subprocess.check_output(["llvm-nm", "-u", obj], text=True)
        traps = [line.split()[-1] for line in undefined.splitlines()]
        base = 0x100000
        subprocess.run(["ld.lld", "-Ttext=0x100000", "-e", "rtw_resume_common",
                        *(f"--defsym={name}={0x800000 + 128 * i:#x}" for i, name in enumerate(traps)),
                        obj, "-o", elf], check=True)
        symbols = subprocess.check_output(["llvm-nm", elf], text=True)
        sym = {name: int(addr, 16) for addr, _, name in
               (line.split() for line in symbols.splitlines() if len(line.split()) == 3)}
        code = subprocess.check_output(["llvm-objcopy", "-O", "binary", elf, "-"])
    return base, code, sym, traps


@unittest.skipUnless(os.getenv("WIFI_ARM_MODULE"), "requires private ARM r8723bs.ko and Unicorn")
class WifiResumeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base, cls.code, cls.sym, traps = link_driver()
        traps += ["rtw_reset_drv_sw", "rtw_cancel_all_timer", "rtw_stop_cmd_thread",
                  "rtw_sdio_disable_interrupt", "rtw_hal_init", "rtw_hal_deinit",
                  "rtw_cfg80211_init_wiphy", "hal_btcoex_SuspendNotify"]
        cls.stubs = {cls.sym[name]: name for name in traps}

    def replay(self, fault=None, suspended=True):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
        from unicorn.arm_const import UC_ARM_REG_R0 as R0, UC_ARM_REG_R1 as R1, UC_ARM_REG_SP as SP
        from unicorn.arm_const import UC_ARM_REG_LR as LR, UC_ARM_REG_PC as PC

        cpu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        cpu.mem_map(self.base, 0x100000)
        cpu.mem_write(self.base, self.code)
        cpu.mem_map(0x800000, 0x10000)
        cpu.mem_map(0x10000, 0x70000)
        dev, bus, adapter, net, func, queue, done = range(0x10000, 0x80000, 0x10000)

        def put(address, value):
            cpu.mem_write(address, struct.pack("<I", value))

        # Clang 21 offsets in the ARMv7 SD kernel. Use the actual interface
        # callbacks, including the driver's _SUCCESS vs errno conversion.
        put(dev + 0x40, bus)
        put(bus, adapter)
        put(bus + 0x558, func)
        put(adapter + 0x14, bus)
        put(adapter + 0x3bfc, net)
        put(net + 0x680, adapter)
        put(net + 0x10, queue)
        put(net + 0x2ec, 4)
        for i, name in enumerate(("sdio_init", "sdio_deinit", "sdio_alloc_irq", "sdio_free_irq")):
            put(adapter + 0x3be4 + 4 * i, self.sym[name])
        cpu.mem_write(bus + 0x4a2, bytes([suspended]))
        cpu.mem_write(adapter + 0x3bb8, b"\x01")
        put(self.sym["jiffies"], 1234)
        calls = []
        held = enabled = irq = False

        def hook(cpu, address, size, data):
            nonlocal held, enabled, irq
            name = self.stubs.get(address)
            if not name:
                return
            calls.append(name)
            value = 0
            if name.startswith("sdio_"):
                self.assertEqual(cpu.reg_read(R0), func)
                self.assertEqual(held, name != "sdio_claim_host")
                if name == "sdio_claim_host":
                    held = True
                elif name == "sdio_release_host":
                    held = False
                elif name == fault:
                    value = -errno.ETIMEDOUT
                elif name == "sdio_enable_func":
                    self.assertFalse(enabled)
                    enabled = True
                elif name == "sdio_set_block_size":
                    self.assertEqual(cpu.reg_read(R1), 512)
                elif name == "sdio_disable_func":
                    enabled = False
                elif name == "sdio_claim_irq":
                    self.assertTrue(enabled and not irq)
                    irq = True
                elif name == "sdio_release_irq":
                    self.assertTrue(irq)
                    irq = False
                else:
                    self.fail(name)
            elif name == "rtw_hal_init":
                value = int(fault != name)
            elif name == "mutex_lock_interruptible" and fault == name:
                value = -errno.EINTR
            elif name == "wait_for_completion" and cpu.reg_read(R0) == adapter + 0x1378:
                # Model the worker state when its startup acknowledgement is consumed.
                put(adapter + 0x13b0, int(fault != "worker-exited"))
                cpu.mem_write(adapter + 0x13b5, bytes([fault == "worker-draining"]))
            elif name == "kthread_create_on_node":
                n = calls.count(name)
                value = -errno.ENOMEM if fault == n else 0x75000 + n * 256
            else:
                self.assertIn(name, {
                    "mutex_lock_interruptible", "mutex_unlock", "netdev_crit", "wake_up_process",
                    "complete", "wait_for_completion", "rtw_stop_cmd_thread", "rtw_cancel_all_timer",
                    "rtw_sdio_disable_interrupt", "rtw_reset_drv_sw", "rtw_hal_deinit",
                    "netif_device_attach", "netif_carrier_on", "netif_carrier_off",
                    "netif_tx_stop_all_queues", "mod_timer", "_clear_bit", "netif_tx_wake_queue",
                    "rtw_cfg80211_init_wiphy", "hal_btcoex_SuspendNotify",
                })
            cpu.reg_write(R0, value & 0xffffffff)
            cpu.reg_write(PC, cpu.reg_read(LR))

        cpu.hook_add(UC_HOOK_CODE, hook)

        def run(name, arg):
            cpu.reg_write(SP, 0x7ff00)
            cpu.reg_write(R0, arg)
            cpu.reg_write(LR, done)
            cpu.emu_start(self.sym[name], done, count=5000)
            self.assertEqual(cpu.reg_read(PC), done, calls)
            self.assertFalse(held)
            return cpu.reg_read(R0)

        if not suspended:
            self.assertEqual(run("rtw_sdio_suspend", dev), 0)
        result = run("rtw_sdio_resume", dev)
        if not suspended:
            self.assertEqual((result, calls), (0, []))
            return
        if fault is not None:
            err = errno.ETIMEDOUT if fault in ("sdio_enable_func", "sdio_set_block_size") else errno.EIO
            self.assertEqual(result, (-err) & 0xffffffff, calls)
            self.assertFalse(enabled or irq)
            self.assertEqual(cpu.mem_read(bus + 0x408, 1), b"\0")
            self.assertEqual(cpu.mem_read(bus + 0x4a2, 1), b"\x01")
            self.assertEqual(cpu.mem_read(adapter + 0x12f0, 4), bytes(4))
            self.assertNotIn("hal_btcoex_SuspendNotify", calls)
            self.assertNotIn("netif_carrier_on", calls)
            if fault in ("worker-exited", "worker-draining"):
                self.assertEqual(calls.count("wake_up_process"), 2)
                self.assertEqual(calls.count("rtw_stop_cmd_thread"), 1)
                self.assertIn("rtw_hal_deinit", calls)
            if isinstance(fault, int):
                self.assertEqual(calls.count("wake_up_process"), fault - 1)
                self.assertEqual(calls.count("rtw_stop_cmd_thread"), int(fault == 3))
                self.assertEqual(calls.count("complete"), int(fault >= 2))
                self.assertEqual(calls.count("wait_for_completion"), fault - 1)
                self.assertIn("rtw_hal_deinit", calls)
            self.assertEqual(cpu.mem_read(adapter + 0x3bb8, 1), b"\x01")
            self.assertEqual(calls.count("rtw_cancel_all_timer"), calls.count("rtw_reset_drv_sw"))
            calls.clear()
            self.assertEqual(run("netdev_open", net), (-errno.EBUSY) & 0xffffffff)
            self.assertEqual(calls, [])
            self.assertEqual(run("rtw_sdio_suspend", dev), 0)
            self.assertEqual(calls, [])
            fault = None
            result = run("rtw_sdio_resume", dev)
        self.assertEqual(result, 0)
        self.assertTrue(enabled and irq)
        self.assertEqual(cpu.mem_read(bus + 0x408, 1), b"\x01")
        self.assertEqual(cpu.mem_read(bus + 0x4a2, 1), b"\0")
        self.assertEqual(cpu.mem_read(adapter + 0x12f0, 4), struct.pack("<I", 1234))
        self.assertEqual(calls.count("wake_up_process"), 3)
        self.assertLess(calls.index("netif_carrier_on"), calls.index("hal_btcoex_SuspendNotify"))

    def test_idle_and_active(self):
        self.replay(suspended=False)
        self.replay()

    def test_failure_then_retry(self):
        for fault in ("sdio_enable_func", "sdio_set_block_size", "sdio_claim_irq",
                      "mutex_lock_interruptible", "rtw_hal_init", 1, 2, 3):
            with self.subTest(fault=fault):
                self.replay(fault)

    @unittest.skipUnless(os.getenv("WIFI_REQUIRE_WORKER"), "requires worker lifecycle patch")
    def test_worker_lost_during_resume(self):
        for fault in ("worker-exited", "worker-draining"):
            with self.subTest(fault=fault):
                self.replay(fault)
