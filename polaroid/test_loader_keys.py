"""Private ARM replay of the factory boot key decision. No USB or media I/O."""
import os
from pathlib import Path
import struct
import unittest

from check_radio import cells
from check_sd_selector import BASE, load


@unittest.skipUnless(os.getenv("SD_SELECTOR") and os.getenv("STOCK_DTB"),
                     "requires private U-Boot, stock DTB and Unicorn")
class LoaderKeyTest(unittest.TestCase):
    def test_failed_storage_init(self):
        """Check the return to the init list, not the intervening board callbacks."""
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
        from unicorn.arm_const import (UC_ARM_REG_R0 as R0, UC_ARM_REG_R1 as R1,
                                       UC_ARM_REG_R2 as R2, UC_ARM_REG_PC as PC,
                                       UC_ARM_REG_LR as LR, UC_ARM_REG_SP as SP)

        vm = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        vm.mem_map(BASE, 1 << 20)
        vm.mem_write(BASE, load(Path(os.environ["SD_SELECTOR"])))
        vm.reg_write(SP, BASE + 0xff000)
        attempts = []
        messages = []

        def word(address):
            return struct.unpack("<I", vm.mem_read(address, 4))[0]

        def intercept(cpu, pc, size, arg):
            offset = pc - BASE
            value = cpu.reg_read(R0)
            if offset in (0xf534, 0xfd24):
                attempts.append((offset, value))
                cpu.reg_write(R0, 1)  # Simulated failure of every storage driver.
            elif offset == 0x2b3a4:
                self.assertEqual((cpu.reg_read(R1), cpu.reg_read(R2)), (0, 11))
                cpu.mem_write(value, bytes(11))
            elif offset == 0x1be94:
                messages.append(bytes(cpu.mem_read(value, 32)).split(b"\0")[0].strip())
            else:
                self.assertEqual((offset, value), (0x1b68, 0x13))
            cpu.reg_write(PC, cpu.reg_read(LR))

        for offset in (0xf534, 0xfd24, 0x2b3a4, 0x1be94, 0x1b68):
            vm.hook_add(UC_HOOK_CODE, intercept, begin=BASE + offset, end=BASE + offset)
        self.assertEqual(word(BASE + 0x46008), BASE + 0x13970)
        self.assertEqual(word(BASE + 0x46028), BASE + 0x10c48)
        done = BASE + 0xffff0
        vm.reg_write(LR, done)
        vm.emu_start(word(BASE + 0x46008), done, count=250)
        self.assertEqual(vm.reg_read(PC), done)
        self.assertEqual(attempts, [(0xf534, 0), (0xf534, 2), (0xfd24, 0)])
        self.assertEqual(messages, [b"storage init fail!"])
        self.assertEqual(word(word(BASE + 0x83e80)), 0xffff)
        self.assertEqual(vm.reg_read(R0), 0)

    def test_key_selection(self):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
        from unicorn.arm_const import (UC_ARM_REG_R0 as R0, UC_ARM_REG_R1 as R1,
                                       UC_ARM_REG_R2 as R2, UC_ARM_REG_R3 as R3,
                                       UC_ARM_REG_R4 as R4, UC_ARM_REG_PC as PC,
                                       UC_ARM_REG_LR as LR, UC_ARM_REG_SP as SP)

        dtb = Path(os.environ["STOCK_DTB"])
        adc = "/adc@2006c000"
        data, _ = cells(dtb, adc, "reg")
        ctrl = data + 8
        self.assertEqual(cells(dtb, adc + "/key", "io-channels"), (*cells(dtb, adc, "phandle"), 2))
        keys = [adc + "/key/" + key + "-key" for key in ("vol-up", "vol-down", "back")]
        self.assertEqual([cells(dtb, path, "linux,code") for path in keys], [(115,), (114,), (158,)])
        up, down, back = (cells(dtb, path, "rockchip,adc_value")[0] for path in keys)
        self.assertEqual((up, down, back), (1, 512, 768))

        vm = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        vm.mem_map(BASE, 1 << 20)
        vm.mem_write(BASE, load(Path(os.environ["SD_SELECTOR"])))
        usb = 0x10180000
        for address in (data, usb, 0x20008000, 0x100a0000):
            vm.mem_map(address, 4096)
        vm.reg_write(SP, BASE + 0xff000)

        def put(ptr, val):
            vm.mem_write(ptr, struct.pack("<I", val))

        messages = []
        calls = []

        def intercept(cpu, pc, size, arg):
            offset = pc - BASE
            result = 0
            if offset == 0x86fc:  # Delay during ADC conversion.
                state, = struct.unpack("<I", cpu.mem_read(ctrl, 4))
                self.assertIn(state, (0, 0x2a))
                if state:
                    put(data, next(samples))
                    put(ctrl, state | 0x40)
            elif offset == 0x1be94:
                messages.append(bytes(cpu.mem_read(cpu.reg_read(R0), 40)).split(b"\0")[0].strip())
            elif offset == 0x19754:  # Stub do_rockusb before any command executes.
                calls.append(tuple(cpu.reg_read(reg) for reg in (R0, R1, R2, R3)))
                result = usb_result
            else:
                self.assertIn(offset, (0x2219c, 0x2b5b4, 0xbb08))
            cpu.reg_write(R0, result)
            cpu.reg_write(PC, cpu.reg_read(LR))

        for offset in (0x2219c, 0x86fc, 0x2b5b4, 0x1be94, 0x19754, 0xbb08):
            vm.hook_add(UC_HOOK_CODE, intercept, begin=BASE + offset, end=BASE + offset)

        # Initialize all three ADC descriptors. Stop before the separate power key lookup.
        vm.emu_start(BASE + 0xb8f0, BASE + 0xb9a4, count=100)
        self.assertEqual(vm.reg_read(PC), BASE + 0xb9a4)
        vm.reg_write(SP, BASE + 0xff000)

        def trial(values, *, vbus, expected, reboot=0, timeout=False, sd_mode=None):
            nonlocal samples, usb_result
            usb_result = int(timeout)
            # Model the reboot word and the media state observed by check_sd_parm.
            put(0x100a0038, reboot)
            put(BASE + 0x83e80, BASE + 0xf0000)
            put(BASE + 0xf0000, 0x00020002 if sd_mode is None else 0x00040000)
            put(BASE + 0x83788, sd_mode or 0)
            samples = iter(values)
            put(usb, int(vbus) << 19)
            messages.clear()
            calls.clear()
            vm.emu_start(BASE + 0xbf58, BASE + 0xbf7c, count=1500)
            self.assertEqual(vm.reg_read(PC), BASE + 0xbf7c)
            self.assertEqual(list(samples), [])
            self.assertEqual(calls, [(0, 1, 0, 0)] if expected == "rockusb" else [])
            override = reboot == 0x5242c303 or sd_mode == 2
            self.assertEqual(messages, ([] if override else [b"checkKey", b"vbus = %d"]) +
                             ([(expected + " key pressed.").encode()] if expected else []))
            modes = {"rockusb": 3 if timeout else 0, "recovery": 3, "fastboot": 5,
                     None: 3 if override else 0}
            self.assertEqual(vm.reg_read(R4), modes[expected])

        samples, usb_result = None, 0
        for vbus in (False, True):
            for value in range(1024):
                with self.subTest(vbus=vbus, value=value):
                    expected = None
                    if value <= 30:
                        expected = "rockusb" if vbus else "recovery"
                    elif vbus and 170 <= value <= 180:
                        expected = "fastboot"
                    trial([value] * 30, vbus=vbus, expected=expected)

        # Each candidate has its own ten-sample window. Eight hits do not suffice.
        for hits in (8, 9):
            window = [up] * hits + [1023] * (10 - hits)
            trial(window * 3, vbus=True, expected="rockusb" if hits == 9 else None)
            trial(window * 3, vbus=False, expected="recovery" if hits == 9 else None)
        trial([up] * 30, vbus=True, reboot=0x5242c300, expected="rockusb", timeout=True)
        trial([up] * 30, vbus=True, sd_mode=1, expected="rockusb")
        trial([], vbus=True, reboot=0x5242c303, expected=None)
        trial([], vbus=True, sd_mode=2, expected=None)
