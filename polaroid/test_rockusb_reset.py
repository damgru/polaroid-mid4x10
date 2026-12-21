"""Private ARM test of the factory RockUSB reset decision. No USB transport."""
import os
from pathlib import Path
import struct
import unittest

from check_sd_selector import BASE, load


@unittest.skipUnless(os.getenv("SD_SELECTOR"), "requires private U-Boot and Unicorn")
class ResetTest(unittest.TestCase):
    def replay(self, mode, cbw=None):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE
        from unicorn.arm_const import (UC_ARM_REG_R0 as R0, UC_ARM_REG_R4 as R4,
                                       UC_ARM_REG_R5 as R5, UC_ARM_REG_PC as PC,
                                       UC_ARM_REG_LR as LR, UC_ARM_REG_SP as SP,
                                       UC_ARM_REG_CPSR as CPSR)

        vm = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        vm.mem_map(BASE, 1 << 20)
        vm.mem_write(BASE, load(Path(os.environ["SD_SELECTOR"])))
        for page in (0x100a0000, 0x20008000, 0x20000000):
            vm.mem_map(page, 4096)

        def put(address, value):
            vm.mem_write(address, struct.pack("<I", value))

        def word(address):
            return struct.unpack("<I", vm.mem_read(address, 4))[0]

        command = BASE + 0xa5e00
        stack = BASE + 0xff000
        stop = BASE + 0xfe000
        driver = BASE + 0x45df4
        self.assertEqual(word(driver), 0x20002)
        put(BASE + 0x83e80, driver)
        put(BASE + 0xa5764 + 248, BASE + 0xd0000)  # synthetic endpoint
        if cbw is None:
            vm.mem_write(command + 207, bytes((0xff, mode)))
        else:
            vm.mem_write(command + 192, cbw)
        vm.mem_write(command + 140, b"\xff")
        vm.reg_write(CPSR, 0x13)  # SVC with IRQ and FIQ initially enabled
        vm.reg_write(SP, stack)
        vm.reg_write(LR, stop)
        writes, calls = [], []

        def observe(cpu, access, addr, size, value, data):
            if not stack - 256 <= addr < stack:
                writes.append((addr, size, value))

        def step(cpu, pc, size, data):
            offset = pc - BASE
            if offset in (0x2b5b4, 0x694, 0x670, 0x616c, 0x60e4):
                # Skip delay and cache maintenance, retain interrupt masking,
                # storage teardown dispatch and reset register writes.
                if offset == 0x2b5b4:
                    self.assertEqual(cpu.reg_read(R0), 10)
                calls.append(offset)
                cpu.reg_write(PC, cpu.reg_read(LR))
            elif offset in (0x8710, 0x1dc8, 0x5e00, 0x87d0, 0xf680):
                calls.append(offset)
            elif offset == 0xfe3c:
                self.fail("unexpected loader lock request")

        vm.hook_add(UC_HOOK_MEM_WRITE, observe)
        vm.hook_add(UC_HOOK_CODE, step)
        vm.emu_start(BASE + 0x18f4c, stop, count=120)
        self.assertEqual((vm.reg_read(PC), vm.reg_read(SP)), (stop, stack))
        self.assertEqual(writes, [(BASE + 0xd0018, 4, 0), (command + 52, 4, 255),
                                  (command + 80, 4, mode or 255), (command + 136, 4, 0),
                                  (command + 140, 1, 0), (command + 1, 1, 4)])
        writes.clear()
        # Resume at reset_flag processing after the simulated USB status phase.
        vm.reg_write(R4, command)
        vm.reg_write(R5, command)
        end = BASE + (0x19be0 if mode == 1 else 0x1dfc)
        vm.emu_start(BASE + 0x19b88, end, count=120)
        self.assertEqual(vm.reg_read(PC), end)
        self.assertEqual(vm.reg_read(CPSR) & 0xc0, 0 if mode == 1 else 0xc0)
        return calls, writes

    def test_reset_modes(self):
        for mode in (0, 1, 3):
            with self.subTest(mode=mode):
                calls, writes = self.replay(mode)
                flag = [(0x100a0038, 4, 0xef08a53c), (0x200081c8, 4, 0xef08a53c)]
                reset = [(0x20008040, 4, 0x11010000), (0x20000104, 4, 0xeca8)]
                if mode == 1:
                    self.assertEqual((calls, writes), ([], []))
                    continue
                self.assertEqual(calls, ([0x8710] if mode == 3 else []) +
                                 [0x2b5b4, 0x1dc8, 0x5e00, 0x87d0, 0xf680, 0x694, 0x670, 0x616c, 0x60e4])
                self.assertEqual(writes, [(BASE + 0xa5e50, 4, 0)] + (flag if mode == 3 else []) + reset)
