"""Private DDR entry and bank handoff tests. No physical RAM training."""
import os
from pathlib import Path
import struct
import tempfile
import unittest

from check_fdt_relocation import relocate
from check_radio import cells
from check_rkbin import pinned
from check_sd_selector import load
from stock_clocks import CRU, TAG
from stock_relocation import PARAMS
import test_rockusb_reset

CODE = 0x10081000  # synthetic SRAM placement for position-independent code
UART = 0x20068000
FLAG = 0x200081c8


@unittest.skipUnless(os.getenv("RKBIN_INPUTS"), "needs DDR 2.03 and Unicorn")
class DdrEntry(unittest.TestCase):
    def replay(self, marker, capacity=1 << 30, memory_ok=True, lock=True):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE, UC_HOOK_MEM_READ
        from unicorn.arm_const import (UC_CPU_ARM_CORTEX_A7, UC_ARM_REG_R0 as R0, UC_ARM_REG_R1 as R1,
                                       UC_ARM_REG_PC as PC, UC_ARM_REG_SP as SP, UC_ARM_REG_LR as LR)

        code = pinned(Path(os.environ["RKBIN_INPUTS"]), "RK3126_DDR3_300M_V2.03.bin")
        cpu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_A7)
        for page in (0x10080000, CODE, CODE + 4096, 0x10101000, CRU, 0x20004000,
                     0x20008000, UART, PARAMS):
            cpu.mem_map(page, 4096)
        cpu.mem_write(CODE, code)
        self.assertEqual(code[:4], b"RK31")
        cpu.mem_write(TAG, struct.pack("<I", 0x3136))
        cpu.mem_write(FLAG, struct.pack("<I", marker))
        cpu.mem_write(UART + 20, struct.pack("<I", 64))
        cpu.mem_write(0x20004048, struct.pack("<I", 1))
        stop = CODE + 4096
        cpu.reg_write(SP, CODE + 8192)
        cpu.reg_write(LR, stop)
        serial, clocks, delays, writes = bytearray(), [], [], []
        # Replace controller setup, training and RAM probing with explicit outcomes.
        stubs = dict.fromkeys((0x336, 0x248, 0x852, 0x8ec, 0x3d6, 0x4b0, 0x2d6, 0x4ea, 0x980), 0)
        stubs.update({0xab6: capacity, 0xcec: int(memory_ok)})

        def step(vm, address, size, data):
            offset = address - CODE
            if offset == 0xf4:
                clocks.append((vm.reg_read(R0), vm.reg_read(R1)))
            if address == 0x10101e24:
                delays.append(vm.reg_read(R0))
            elif offset not in stubs:
                return
            vm.reg_write(R0, stubs.get(offset, 0))
            vm.reg_write(PC, vm.reg_read(LR))

        def write(vm, access, addr, size, value, data):
            if addr == UART:
                serial.append(value & 255)
            if CRU <= addr < CRU + 0x1000 or PARAMS <= addr < PARAMS + 4096:
                writes.append((addr, value))

        def pll(vm, access, addr, size, value, data):
            if lock and addr in (CRU + 4, CRU + 20):
                vm.mem_write(addr, struct.pack("<I", 1 << 10))

        cpu.hook_add(UC_HOOK_CODE, step)
        cpu.hook_add(UC_HOOK_MEM_WRITE, write)
        cpu.hook_add(UC_HOOK_MEM_READ, pll, begin=CRU, end=CRU + 31)
        # The ARM branch follows the four-byte platform tag.
        end = stop if capacity and memory_ok else CODE + 0xcea
        cpu.emu_start(CODE + 4, end, count=100000)
        self.assertEqual(cpu.reg_read(PC), end)
        if end == stop:
            self.assertEqual(cpu.reg_read(SP), CODE + 8192)
        return cpu.reg_read(R0), clocks, delays, writes, bytes(serial), bytes(cpu.mem_read(PARAMS, 24))

    def test_normal(self):
        for capacity in (512 << 20, 1024 << 20):
            result, clocks, delays, writes, serial, record = self.replay(0, capacity)
            self.assertEqual((result, clocks, delays), (0, [(0, 300), (1, 600)], [1, 1]))
            self.assertEqual(writes[:8], [
                (CRU + 64, 0x10000), (CRU, 0x7fff604b), (CRU + 4, 0x11ff1041), (CRU + 64, 0x10001),
                (CRU + 64, 0x100000), (CRU + 16, 0x7fff304b), (CRU + 20, 0x11ff1041),
                (CRU + 64, 0x100010)])
            self.assertIn(b"DDR3\r\n300MHz\r\nOUT", serial)
            self.assertEqual(record, struct.pack("<IIQQ", 1, 0, 0x60000000, capacity))

    def test_training_failure(self):
        for capacity, ok in ((0, True), (1 << 30, False)):
            *_, writes, serial, record = self.replay(0, capacity, ok)
            self.assertFalse(any(addr >= PARAMS for addr, _ in writes))
            self.assertNotIn(b"OUT", serial)
            self.assertEqual(record, bytes(24))

    def test_no_lock(self):
        result, clocks, delays, *_ = self.replay(0, lock=False)
        self.assertEqual((result, clocks, len(delays)), (0, [(0, 300), (1, 600)], 2000))

    @unittest.skipUnless(os.getenv("SD_SELECTOR"), "needs factory U-Boot")
    def test_reset_marker(self):
        reset = test_rockusb_reset.ResetTest()
        for mode in (0, 3):
            _, writes = reset.replay(mode)
            marker = {addr: value for addr, size, value in writes}.get(FLAG, 0)
            if mode == 3:
                self.assertEqual(marker, 0xef08a53c)
                self.assertEqual(self.replay(marker), (1, [], [], [], b"", bytes(24)))
            else:
                self.assertEqual(self.replay(marker)[0], 0)

    @unittest.skipUnless(os.getenv("SD_SELECTOR") and os.getenv("SD_DTB"), "needs loader and tree")
    def test_bank_handoff(self):
        record = self.replay(0)[-1]
        loader = load(Path(os.environ["SD_SELECTOR"]))
        tree = Path(os.environ["SD_DTB"]).read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "handoff.dtb"
            _, _, result = relocate(loader, tree, prepare=lambda _: tree, ddr_record=record)
            path.write_bytes(result)
            self.assertEqual(cells(path, "/memory@60000000", "reg"), (0x60000000, 1 << 30))
            with self.assertRaisesRegex(ValueError, "DDR record disagrees"):
                relocate(loader, tree, prepare=lambda _: tree, ddr_record=record,
                         excluded=(0x68400000, 0x1000000))
