"""ARM32 replay of serdev-ttyport with simulated tty driver fallback."""
import os
from pathlib import Path
import re
import struct
import subprocess
import unittest


@unittest.skipUnless(os.getenv("H5_TTY_OBJECT"), "requires Linux 7.3.9 ARM serdev-ttyport.o")
class SerdevBaudTest(unittest.TestCase):
    def test_negotiated_rate(self):
        obj = os.environ["H5_TTY_OBJECT"]
        code = subprocess.check_output(["llvm-objcopy", "-O", "binary", "-j", ".text", obj, "-"])
        symbols = subprocess.check_output(["llvm-nm", obj], text=True)
        base = 0x10000
        entry = base + int(re.search(r"^([0-9a-f]+) t ttyport_set_baudrate$", symbols, re.M)[1], 16)
        rel = subprocess.check_output(["llvm-objdump", "-r", obj], text=True)
        section = rel.split("RELOCATION RECORDS FOR [.text]:")[1].split("\n\n")[0]
        calls = {base + int(off, 16): name for off, name in re.findall(
            r"^([0-9a-f]+) R_ARM_CALL\s+(\S+)$", section, re.M)}
        self.replay(base, code, entry, calls, linked=False)

    @unittest.skipUnless(os.getenv("H5_LINKED_BUILD"), "requires linked SD kernel")
    def test_linked_rate(self):
        from check_boot_memory import check_build
        build = Path(os.environ["H5_LINKED_BUILD"])
        check_build(build)  # Verify that Image exactly matches the decompressed zImage.
        code = (build / "arch/arm/boot/Image").read_bytes()
        symbols = {}
        for line in (build / "System.map").read_text().splitlines():
            fields = line.split()
            if len(fields) == 3:
                symbols[fields[2]] = int(fields[0], 16)
        base = symbols["_text"]
        self.assertEqual(base, 0xc0008000)
        calls = {symbols[name]: name for name in (
            "down_read", "up_read", "tty_termios_encode_baud_rate", "tty_set_termios")}
        self.replay(base, code, symbols["ttyport_set_baudrate"], calls, linked=True)

    def replay(self, base, code, entry, calls, *, linked):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
        from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                                       UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP)
        for wanted, actual in ((115200, 9600), (1500000, 115200), (115200, 115200),
                               (1500000, 1500000), (1500000, 0)):
            with self.subTest(request=wanted, result=actual):
                cpu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
                cpu.mem_map(0, 4096)
                cpu.mem_map(base, (len(code) + 4095) & ~4095)
                cpu.mem_write(base, code)
                cpu.mem_map(0x20000, 0x8000)
                ctrl, port, tty, done = range(0x20000, 0x24000, 4096)
                # Clang 21 ARM SD build, tty_struct.termios and ktermios.c_ospeed.
                termios, speed = tty + 140, 40
                cpu.mem_write(ctrl + 64, struct.pack("<I", port))
                cpu.mem_write(port + 4, struct.pack("<I", tty))
                order = []

                def step(vm, pc, size, data):
                    name = calls.get(pc)
                    if not name:
                        return
                    order.append(name)
                    a, b, c = (vm.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2))
                    if name in ("down_read", "up_read"):
                        self.assertEqual(a, tty + 104)
                    elif name == "tty_termios_encode_baud_rate":
                        self.assertEqual((b, c), (wanted, wanted))
                        vm.mem_write(a + speed, struct.pack("<I", wanted))
                    elif name == "tty_set_termios":
                        self.assertEqual(a, tty)
                        self.assertEqual(vm.mem_read(b + speed, 4), struct.pack("<I", wanted))
                        vm.mem_write(termios + speed, struct.pack("<I", actual))
                    else:
                        self.fail(name)
                    vm.reg_write(UC_ARM_REG_R0, 0)
                    vm.reg_write(UC_ARM_REG_PC, vm.reg_read(UC_ARM_REG_LR) if linked else pc + 4)

                cpu.hook_add(UC_HOOK_CODE, step)
                cpu.reg_write(UC_ARM_REG_R0, ctrl)
                cpu.reg_write(UC_ARM_REG_R1, wanted)
                cpu.reg_write(UC_ARM_REG_SP, 0x28000)
                cpu.reg_write(UC_ARM_REG_LR, done)
                cpu.emu_start(entry, done, count=500)
                self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), done)
                self.assertEqual(cpu.reg_read(UC_ARM_REG_R0), actual)
                self.assertEqual(order, ["down_read", "up_read", "tty_termios_encode_baud_rate",
                                         "tty_set_termios", "down_read", "up_read"])
