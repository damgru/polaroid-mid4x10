"""Run the ARM32 H5 startup, sleep and rollback paths without physical GPIO access."""
import os
from pathlib import Path
import re
import struct
import subprocess
import unittest


@unittest.skipUnless(os.getenv("H5_ARM_OBJECT"), "needs the private Linux 7.3.9 hci_h5.o and Unicorn")
class H5PowerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        obj = Path(os.environ["H5_ARM_OBJECT"])
        cls.code = subprocess.check_output(["llvm-objcopy", "-O", "binary", "-j", ".text", obj, "-"])
        cls.base = 0x10000
        symbols = subprocess.check_output(["llvm-nm", "-S", obj], text=True)
        cls.func = {name: cls.base + int(offset, 16) for offset, name in re.findall(
            r"^([0-9a-f]+) [0-9a-f]+ t (h5_\w+)$", symbols, re.M)}
        rel = subprocess.check_output(["llvm-objdump", "-r", obj], text=True)
        section = rel.split("RELOCATION RECORDS FOR [.text]:")[1].split("\n\n")[0]
        cls.calls = {cls.base + int(offset, 16): name for offset, name in re.findall(
            r"^([0-9a-f]+) R_ARM_(?:CALL|JUMP24)\s+(\S+)$", section, re.M)}

    def replay(self, fail, cleanup_fail, wake, runtime_pm, *, sleep=None, allocation_error=False,
               uart_error=None):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
        from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                                       UC_ARM_REG_LR,
                                       UC_ARM_REG_PC, UC_ARM_REG_SP)

        cpu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        cpu.mem_map(self.base, 0x10000)
        cpu.mem_write(self.base, self.code)
        cpu.mem_map(0, 4096)  # unresolved jiffies load for mod_timer()
        cpu.mem_map(0x20000, 0x8000)
        hu, serdev, h5, vendor, done = 0x20000, 0x21000, 0x22000, 0x23000, 0x24000

        def put(address, value):
            cpu.mem_write(address, struct.pack("<I", value))

        # Clang 21 offsets in the Polaroid ARM SD build. Exercise serdev only.
        put(hu + 4, serdev)
        put(serdev + 0x40, h5)
        put(h5 + 0xb4, 0 if runtime_pm else 4)  # RTL8723BS uses H5_WAKEUP_DISABLE
        put(h5 + 0xec, vendor)
        put(h5 + 0xf4, 1)
        put(h5 + 0xf8, wake)
        put(vendor + 4, self.func["h5_btrtl_open"])
        put(vendor + 8, self.func["h5_btrtl_close"])
        put(vendor + 12, self.func["h5_btrtl_suspend"])
        put(vendor + 16, self.func["h5_btrtl_resume"])
        writes, sleeps, calls, uart, bits = [], [], [], [], []

        reprobe = 0x25000

        def step(vm, pc, size, data):
            name = self.calls.get(pc)
            if name is None:
                return
            a, b = vm.reg_read(UC_ARM_REG_R0), vm.reg_read(UC_ARM_REG_R1)
            calls.append(name)
            if name.startswith("serdev_device_set_"):
                self.assertEqual(a, serdev)
                uart.append((name.removeprefix("serdev_device_set_"), b))
            if name == "_set_bit":
                bits.append((a, b))
            if name in ("h5_close", "h5_reset_rx"):
                vm.reg_write(UC_ARM_REG_LR, pc + 4)
                vm.reg_write(UC_ARM_REG_PC, self.func[name])
                return
            result = 0
            if name == "gpiod_set_value_cansleep":
                writes.append((a, b))
                if len(writes) == fail:
                    self.assertNotEqual(a, 0)
                    result = -5  # EIO
                elif cleanup_fail and len(writes) > fail and a:
                    result = -1  # EPERM during rollback
            elif name == "__kmalloc_cache_noprof":
                result = 0 if allocation_error else reprobe
            elif name == "get_device":
                self.assertEqual(a, serdev)
                result = serdev
            elif name == "queue_work_on":
                self.assertEqual(vm.reg_read(UC_ARM_REG_R2), reprobe + 4)
                self.assertEqual(struct.unpack("<I", vm.mem_read(reprobe, 4))[0], serdev)
                result = 1
            elif name == "msleep":
                sleeps.append(a)
            elif name == "serdev_device_set_baudrate":
                result = {"baud": 0, "fallback": 9600}.get(uart_error, b)
            elif name == "serdev_device_set_parity":
                result = -22 if uart_error == "parity" else 0
            else:
                self.assertIn(name, {"_set_bit", "_clear_bit", "timer_init_key", "timer_delete_sync",
                                     "mod_timer", "skb_queue_purge_reason", "sk_skb_reason_drop",
                                     "serdev_device_set_flow_control",
                                     "__pm_runtime_set_status", "__pm_runtime_use_autosuspend",
                                     "pm_runtime_set_autosuspend_delay", "pm_runtime_enable",
                                     "__pm_runtime_disable", "_dev_warn"})
            vm.reg_write(UC_ARM_REG_R0, result & 0xffffffff)
            # A tail call jumps back to the caller, a BL continues at PC+4.
            tail = (vm.mem_read(pc, 4)[3] & 15) == 10
            vm.reg_write(UC_ARM_REG_PC, vm.reg_read(UC_ARM_REG_LR) if tail else pc + 4)

        cpu.hook_add(UC_HOOK_CODE, step)
        cpu.reg_write(UC_ARM_REG_R0, hu)
        cpu.reg_write(UC_ARM_REG_SP, 0x28000)
        cpu.reg_write(UC_ARM_REG_LR, done)
        cpu.emu_start(self.func["h5_open"], done, count=1000)
        self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), done)
        error = -22 if uart_error == "parity" else -5 if fail or uart_error else 0
        self.assertEqual(cpu.reg_read(UC_ARM_REG_R0), error & 0xffffffff)
        self.assertEqual(struct.unpack("<I", cpu.mem_read(hu + 0x6c, 4))[0], 0 if error else h5)
        expected_uart = [("flow_control", 0), ("parity", 1)]
        if uart_error != "parity":
            expected_uart.append(("baudrate", 115200))
        self.assertEqual(uart, expected_uart)
        self.assertEqual(bits.count((3, hu + 16)), int(not error))  # HCI_UART_INIT_PENDING
        sequence = [(1, 0), (wake, 0), (1, 1), (wake, 1)]
        self.assertEqual(writes, sequence[:fail] + [(wake, 0), (1, 0)] if error else sequence)
        self.assertEqual(sleeps, ([] if fail <= 2 else [100]) if error else [100, 500])
        self.assertEqual(calls.count("mod_timer"), int(not error))
        self.assertEqual(calls.count("timer_delete_sync"), int(bool(error)))
        self.assertEqual(calls.count("skb_queue_purge_reason"), 3 if error else 0)
        self.assertEqual(calls.count("pm_runtime_enable"), int(runtime_pm))
        self.assertEqual(calls.count("__pm_runtime_disable"), int(runtime_pm and bool(error)))
        self.assertEqual(calls.count("_dev_warn"), (2 if wake else 1) if cleanup_fail else 0)

        if sleep is None:
            return

        # Model successful UART setup, then invoke the actual serdev PM callbacks.
        resume, flow, fail, cleanup_fail = sleep
        put(h5 + 0xb4, (0 if runtime_pm else 4) | (8 if flow else 0))
        writes.clear()
        uart.clear()
        calls.clear()
        cpu.reg_write(UC_ARM_REG_R0, serdev)
        cpu.reg_write(UC_ARM_REG_LR, done)
        entry = "h5_serdev_resume" if resume else "h5_serdev_suspend"
        cpu.emu_start(self.func[entry], done, count=500)
        self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), done)
        result = struct.unpack("<i", struct.pack("<I", cpu.reg_read(UC_ARM_REG_R0)))[0]
        if resume and not runtime_pm:
            self.assertEqual(result, -12 if allocation_error else 0)
            self.assertEqual(calls, ["__kmalloc_cache_noprof"] +
                             ([] if allocation_error else ["get_device", "queue_work_on"]))
            return

        self.assertEqual(result, -5 if fail else 0)
        self.assertNotIn("queue_work_on", calls)
        expected = [(wake, 1)] if resume else [(wake, 0)]
        if not resume and not runtime_pm and fail != 1:
            expected.append((1, 0))
        if not resume and fail and wake:
            expected.append((wake, 1))
        self.assertEqual(writes, expected)
        control = [] if resume else [("flow_control", 0)]
        if flow and ((resume and not fail) or (not resume and fail)):
            control.append(("flow_control", 1))
        self.assertEqual(uart, control)
        self.assertEqual(calls.count("_dev_warn"), int(cleanup_fail))

    def test_rtl8723bs_reprobe(self):
        for flow in (False, True):
            for oom in (False, True):
                with self.subTest(flow=flow, allocation_error=oom):
                    self.replay(0, False, 0, False, sleep=(True, flow, 0, False),
                                allocation_error=oom)

    def test_sleep_gpio_errors(self):
        for flow in (False, True):
            # Real board: enable only. Also check shared H5 wake and runtime-PM paths.
            for wake, runtime_pm in ((0, False), (2, False), (2, True)):
                for resume in ((False, True) if runtime_pm else (False,)):
                    failures = (0, 1) if runtime_pm else ((0, 1, 2) if wake else (0, 2))
                    for failure in failures:
                        for rollback in ((False, True) if failure and wake and not resume else (False,)):
                            with self.subTest(wake=wake, runtime=runtime_pm, resume=resume,
                                              flow=flow, fail=failure, rollback=rollback):
                                self.replay(0, False, wake, runtime_pm,
                                            sleep=(resume, flow, failure, rollback))

    def test_reset_and_rollback(self):
        for wake, runtime_pm in ((0, False), (2, False), (2, True)):
            for fail in ((0, 1, 3) if not wake else range(5)):
                for cleanup_fail in ((False, True) if fail else (False,)):
                    with self.subTest(wake=wake, pm=runtime_pm, fail=fail, rollback=cleanup_fail):
                        self.replay(fail, cleanup_fail, wake, runtime_pm)

    @unittest.skipUnless(os.getenv("H5_UART_CHECK"), "requires the additional UART patch")
    def test_open_uart_errors(self):
        for wake, runtime_pm in ((0, False), (2, False), (2, True)):
            for fault in ("baud", "parity"):
                for rollback in (False, True):
                    with self.subTest(wake=wake, pm=runtime_pm, fault=fault, rollback=rollback):
                        self.replay(0, rollback, wake, runtime_pm, uart_error=fault)

    @unittest.skipUnless(os.getenv("H5_UART_CHECK"), "requires the additional UART patch")
    def test_vq0_baud_change(self):
        for code in (0x04928002, 0x01128002):
            for accepted in (False, True):
                with self.subTest(code=code, accepted=accepted):
                    self.setup_uart(code, accepted)

    @unittest.skipUnless(os.getenv("H5_TTY_OBJECT"), "requires negotiated UART speed check")
    def test_silent_fallback(self):
        for wake, runtime_pm in ((0, False), (2, False), (2, True)):
            with self.subTest(wake=wake, pm=runtime_pm):
                self.replay(0, False, wake, runtime_pm, uart_error="fallback")
        for code in (0x04928002, 0x01128002):
            with self.subTest(code=code):
                self.setup_uart(code, False, fallback=115200)

    def setup_uart(self, code, accepted, fallback=0):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
        from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                                       UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP)

        cpu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        cpu.mem_map(self.base, 0x10000)
        cpu.mem_write(self.base, self.code)
        cpu.mem_map(0, 4096)  # unresolved stack guard
        cpu.mem_map(0x20000, 0x8000)
        hu, serdev, h5, hdev, done, info, skb = range(0x20000, 0x27000, 4096)

        def put(ptr, value):
            cpu.mem_write(ptr, struct.pack("<I", value))

        put(h5 + 0xdc, hu)
        put(hu + 4, serdev)
        put(hu + 8, hdev)
        calls = []

        def step(vm, pc, size, data):
            name = self.calls.get(pc)
            if name is None:
                return
            calls.append(name)
            a, b, c, d = (vm.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3))
            result = 0
            if name == "btrtl_initialize":
                self.assertEqual(a, hdev)
                result = info
            elif name == "btrtl_get_uart_settings":
                self.assertEqual((a, b), (hdev, info))
                put(c, 1500000)
                put(d, code)
                flow, = struct.unpack("<I", vm.mem_read(vm.reg_read(UC_ARM_REG_SP), 4))
                vm.mem_write(flow, b"\x01")
            elif name == "__hci_cmd_sync":
                self.assertEqual((a, b, c), (hdev, 0xfc17, 4))
                self.assertEqual(vm.mem_read(d, 4), struct.pack("<I", code))
                result = skb
            elif name == "serdev_device_set_baudrate":
                self.assertEqual((a, b), (serdev, 1500000))
                result = b if accepted else fallback
            elif name == "serdev_device_set_flow_control":
                self.assertEqual((a, b), (serdev, 1))
            elif name == "btrtl_free":
                self.assertEqual(a, info)
            elif name == "btrtl_download_firmware":
                self.assertEqual((a, b), (hdev, info))
            vm.reg_write(UC_ARM_REG_R0, result)
            tail = (vm.mem_read(pc, 4)[3] & 15) == 10
            vm.reg_write(UC_ARM_REG_PC, vm.reg_read(UC_ARM_REG_LR) if tail else pc + 4)

        cpu.hook_add(UC_HOOK_CODE, step)
        cpu.reg_write(UC_ARM_REG_R0, h5)
        cpu.reg_write(UC_ARM_REG_SP, 0x28000)
        cpu.reg_write(UC_ARM_REG_LR, done)
        cpu.emu_start(self.func["h5_btrtl_setup"], done, count=1000)
        self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), done)
        expected = ["btrtl_initialize", "btrtl_get_uart_settings", "__hci_cmd_sync",
                    "sk_skb_reason_drop", "usleep_range_state", "serdev_device_set_baudrate"]
        if accepted:
            expected += ["serdev_device_set_flow_control", "_set_bit", "btrtl_download_firmware",
                         "usleep_range_state", "btrtl_set_quirks"]
        self.assertEqual(calls, expected + ["btrtl_free"])
        self.assertEqual(cpu.reg_read(UC_ARM_REG_R0), 0 if accepted else 0xfffffffb)
