"""Compare stock raw key decisions with the compiled ARM32 adc-keys poller."""
import os
from pathlib import Path
import re
import struct
import subprocess
import unittest

from stock_kernel import decompress, kernel_symbols, matched_kernel
from test_input import cells


FILES = ("STOCK_DTB", "STOCK_BOOT", "STOCK_RECOVERY", "INPUT_DTB", "ADC_ARM_OBJECT")


@unittest.skipUnless(all(os.getenv(k) for k in FILES), "needs private matched images, input DTB and ARM object")
class AdcWindowTest(unittest.TestCase):
    def test_all_counts(self):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
        from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                                      UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_SP, UC_ARM_REG_LR,
                                      UC_ARM_REG_PC)

        stock, boot, recovery, tree, obj = (Path(os.environ[k]) for k in FILES)
        raw = decompress(matched_kernel(stock, boot, recovery))
        syms = dict(kernel_symbols(raw))
        base = next(kernel_symbols(raw))[1]
        poll = syms[b"adc_key_poll"]
        vm = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        vm.mem_map(base, 16 << 20)
        vm.mem_write(base, raw)
        vm.mem_map(0x10000, 4096)
        # One stock entry at a time. Stop before the debounce timer is armed.
        entry = 0x10000 + 100
        vm.mem_write(0x10000, struct.pack("<I", 1))
        keys = []
        for vendor, name in (("vol-up", "volume-up"), ("vol-down", "volume-down"), ("back", "back")):
            old = "/adc@2006c000/key/" + vendor + "-key"
            new = "/adc-keys/button-" + name
            count, = cells(stock, old, "rockchip,adc_value")
            code, = cells(stock, old, "linux,code")
            voltage, = cells(tree, new, "press-threshold-microvolt")
            self.assertEqual(cells(tree, new, "linux,code"), [code])
            keys.append((count, voltage // 1000, code))

        def original(sample):
            pressed = []
            for nominal, _, code in keys:
                vm.mem_write(entry + 20, struct.pack("<II", nominal, 2))
                vm.reg_write(UC_ARM_REG_R4, sample)
                vm.reg_write(UC_ARM_REG_R5, 0x10000 + 20)
                vm.emu_start(poll + 0x44, poll + 0xa0, count=40)
                self.assertEqual(vm.reg_read(UC_ARM_REG_PC), poll + 0xa0)
                state, = struct.unpack("<I", vm.mem_read(entry + 24, 4))
                self.assertEqual(state, int(abs(sample - nominal) < 70))
                if state:
                    pressed.append(code)
            self.assertLessEqual(len(pressed), 1)
            return pressed[0] if pressed else 0

        # Clang 21 ARM32 SD build. Feed the IIO fractional-log2 result and
        # observe input_event before evdev suppresses repeated key states.
        code = subprocess.check_output(["llvm-objcopy", "-O", "binary", "-j", ".text", obj, "-"])
        symbols = subprocess.check_output(["llvm-nm", obj], text=True)
        start = 0x10000 + int(re.search(r"^([0-9a-f]+) t adc_keys_poll$", symbols, re.M)[1], 16)
        rel = subprocess.check_output(["llvm-objdump", "-r", obj], text=True)
        calls = {0x10000 + int(addr, 16): name for addr, name in
                 re.findall(r"^([0-9a-f]+) R_ARM_CALL\s+(\S+)$",
                            rel.split("RELOCATION RECORDS FOR [.text]:")[1].split("\n\n")[0], re.M)}
        arm = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        arm.mem_map(0, 4096)  # unresolved stack protector symbol
        arm.mem_map(0x10000, 0x8000)
        arm.mem_write(0x10000, code)
        device, state, table, done = 0x12000, 0x13000, 0x14000, 0x15000
        arm.mem_write(device + 0x1d0, struct.pack("<I", state))
        arm.mem_write(table, b"".join(struct.pack("<II", mv, key) for _, mv, key in keys))
        keyup, = cells(tree, "/adc-keys", "keyup-threshold-microvolt")
        tolerance, = cells(tree, "/adc-keys", "polaroid,press-tolerance-microvolt")
        ref, = cells(tree, "/regulator-adc-ref", "regulator-min-microvolt")
        self.assertEqual((ref, keyup, tolerance), (1800000, 1800000, 122000))
        events = []

        def intercept(cpu, pc, size, data):
            name = calls.get(pc)
            if not name:
                return
            if name == "iio_read_channel_processed":
                if sample is not None:
                    cpu.mem_write(cpu.reg_read(UC_ARM_REG_R1), struct.pack("<I", sample * (ref // 1000) >> 10))
                cpu.reg_write(UC_ARM_REG_R0, 0xfffffffb if sample is None else 0)
            else:
                self.assertEqual(name, "input_event")
                events.append(tuple(cpu.reg_read(reg) for reg in (UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)))
            cpu.reg_write(UC_ARM_REG_PC, pc + 4)

        arm.hook_add(UC_HOOK_CODE, intercept)
        stock_keys = [original(i) for i in range(1024)]
        self.assertEqual(sum(bool(k) for k in stock_keys), 349)
        for limit in (0xffffffff, tolerance // 1000):
            previous = differences = 0
            arm.mem_write(state, struct.pack("<6I", 1, len(keys), 0, keyup // 1000, table, limit))
            for sample in [*range(1024), 1, 512, 768, None, 512, None]:
                events.clear()
                arm.reg_write(UC_ARM_REG_R0, device)
                arm.reg_write(UC_ARM_REG_SP, 0x18000)
                arm.reg_write(UC_ARM_REG_LR, done)
                arm.emu_start(start, done, count=200)
                self.assertEqual(arm.reg_read(UC_ARM_REG_PC), done)
                actual, = struct.unpack("<I", arm.mem_read(state + 8, 4))
                expected = 0 if sample is None else stock_keys[sample]
                differences += expected != actual
                if limit != 0xffffffff or sample is None:
                    self.assertEqual(actual, expected, sample)
                reports = [(1, previous, 0)] if previous and previous != actual else []
                if actual:
                    reports.append((1, actual, 1))
                self.assertEqual(events, reports + [(0, 0, 0)])
                previous = actual
            self.assertEqual(differences, 548 if limit == 0xffffffff else 0)
