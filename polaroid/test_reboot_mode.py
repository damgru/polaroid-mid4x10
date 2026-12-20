"""Compare the factory restart callback, board DT and U-Boot in simulated RAM."""
import os
from pathlib import Path
import struct
import subprocess
import unittest

from check_radio import cells
from check_sd_selector import BASE, load
from stock_kernel import decompress, kernel_symbols, matched_kernel


FILES = ("STOCK_DTB", "STOCK_BOOT", "STOCK_RECOVERY", "SD_SELECTOR", "SD_REBOOT_DTB")


@unittest.skipUnless(all(os.getenv(k) for k in FILES), "requires private images, new SD tree and Unicorn")
class RebootModeTest(unittest.TestCase):
    def test_restart_requests(self):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
        from unicorn.arm_const import (UC_ARM_REG_R0 as R0, UC_ARM_REG_R1 as R1,
                                       UC_ARM_REG_R2 as R2, UC_ARM_REG_R3 as R3,
                                       UC_ARM_REG_PC as PC, UC_ARM_REG_SP as SP, UC_ARM_REG_LR as LR)

        dtb, boot, recovery, loader, tree = (Path(os.environ[k]) for k in FILES)
        raw = decompress(matched_kernel(dtb, boot, recovery))
        symbols = kernel_symbols(raw)
        _, base = next(symbols)
        restart = dict(symbols)[b"rk312x_restart"]
        pmu = "/syscon@100a0000"
        node = pmu + "/reboot-mode"
        phys, length = cells(tree, pmu, "reg")
        offset, = cells(tree, node, "offset")
        self.assertEqual((phys, length, offset), (0x100a0000, 4096, 0x38))
        vm = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        vm.mem_map(base, 16 << 20)
        vm.mem_write(base, raw)
        vm.mem_map(BASE, 1 << 20)
        vm.mem_write(BASE, load(loader))
        # Factory virtual mappings of the CRU and PMU. No physical device access.
        for address in (0xfed00000, 0xfed20000, phys, 0x10000):
            vm.mem_map(address, 4096)
        done = BASE + 0xff000
        calls = []

        def intercept(cpu, pc, size, arg):
            if pc == BASE + 0x19754:
                calls.append(tuple(cpu.reg_read(reg) for reg in (R0, R1, R2, R3)))
            cpu.reg_write(R0, 0)
            cpu.reg_write(PC, cpu.reg_read(LR))

        for address in (BASE + 0x19754, BASE + 0x1be94):
            vm.hook_add(UC_HOOK_CODE, intercept, begin=address, end=address)

        def run(start):
            vm.reg_write(SP, 0x11000)
            vm.reg_write(LR, done)
            vm.emu_start(start, done, count=1000)
            self.assertEqual(vm.reg_read(PC), done)

        vm.mem_write(BASE + 0x83e80, struct.pack("<I", BASE + 0x45df4))  # factory eMMC driver
        for cmd, expected in (("normal", 1), ("loader", 0), ("bootloader", 0), ("recovery", 3), ("fastboot", 5)):
            with self.subTest(command=cmd):
                vm.mem_write(0x10000, cmd.encode() + b"\0")
                vm.mem_write(0xfed20000 + offset, bytes(8))
                vm.reg_write(R1, 0x10000)
                run(restart)
                word = bytes(vm.mem_read(0xfed20000 + offset, 4))
                self.assertEqual(struct.unpack("<I", word), cells(tree, node, "mode-" + cmd))
                vm.mem_write(phys + offset, word)
                calls.clear()
                run(BASE + 0xbb74)
                self.assertEqual(vm.reg_read(R0), expected)
                self.assertEqual(calls, [(0, 0, 0, 0)] if cmd in ("loader", "bootloader") else [])


@unittest.skipUnless(os.getenv("SD_REBOOT_BUILD"), "requires a Linux 7.3.9 SD build and Unicorn")
class MainlineModeTest(unittest.TestCase):
    def test_pmu_writes(self):
        """Use the linked notifier and syscon callback with a synthetic ARM32 driver instance."""
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
        from unicorn.arm_const import (UC_ARM_REG_R0 as R0, UC_ARM_REG_R1 as R1,
                                       UC_ARM_REG_R2 as R2, UC_ARM_REG_R3 as R3,
                                       UC_ARM_REG_PC as PC, UC_ARM_REG_SP as SP, UC_ARM_REG_LR as LR)

        build = Path(os.environ["SD_REBOOT_BUILD"])
        tree = build / "rk3126-midb147pce51-sd.dtb"
        node = "/syscon@100a0000/reboot-mode"
        self.assertEqual(subprocess.check_output(["fdtget", "-ts", tree, node, "compatible"]).split(),
                         [b"syscon-reboot-mode"])
        self.assertEqual(set(subprocess.check_output(["fdtget", "-p", tree, node]).split()),
                         {b"compatible", b"offset", b"mode-normal", b"mode-loader", b"mode-bootloader",
                          b"mode-recovery", b"mode-fastboot"})
        symbol = {fields[2]: int(fields[0], 16) for line in (build / "System.map").read_text().splitlines()
                  if len(fields := line.split()) == 3}
        vm = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        vm.mem_map(0xc0000000, 32 << 20)
        vm.mem_write(symbol["_text"], (build / "arch/arm/boot/Image").read_bytes())
        vm.mem_map(0x10000, 0x8000)

        def put(ptr, *values):
            vm.mem_write(ptr, struct.pack(f"<{len(values)}I", *values))

        # Linux 7.3.9 syscon_reboot_mode, mode_info and reboot_mode_driver.
        driver, regmap, arg, done = 0x10000, 0x11000, 0x12000, 0x13000
        head, notifier = driver + 8, driver + 20
        put(driver, regmap)
        put(driver + 16, symbol["syscon_reboot_mode_write"])
        put(driver + 32, *cells(tree, node, "offset"), 0xffffffff)
        commands = ("normal", "bootloader", "loader", "recovery", "fastboot")
        links = [head] + [0x14008 + 64 * i for i in range(len(commands))] + [head]
        put(head, links[1], links[-2])
        for i, cmd in enumerate(commands, 1):
            link = links[i]
            put(link - 8, link + 8, *cells(tree, node, "mode-" + cmd), links[i + 1], links[i - 1])
            vm.mem_write(link + 8, cmd.encode() + b"\0")

        writes = []

        def intercept(cpu, pc, size, data):
            writes.append(tuple(cpu.reg_read(reg) for reg in (R0, R1, R2, R3)))
            cpu.reg_write(R0, 0)
            cpu.reg_write(PC, cpu.reg_read(LR))

        write = symbol["regmap_update_bits_base"]
        vm.hook_add(UC_HOOK_CODE, intercept, begin=write, end=write)
        for cmd, code in ((None, 0), ("normal", 0), ("loader", 1), ("bootloader", 1),
                          ("recovery", 3), ("fastboot", 9), ("unknown", None)):
            with self.subTest(command=cmd):
                writes.clear()
                vm.mem_write(arg, (cmd or "").encode() + b"\0")
                vm.reg_write(R0, notifier)
                vm.reg_write(R1, 1)
                vm.reg_write(R2, arg if cmd else 0)
                vm.reg_write(SP, 0x18000)
                vm.reg_write(LR, done)
                vm.emu_start(symbol["reboot_mode_notify"], done, count=5000)
                self.assertEqual(vm.reg_read(PC), done)
                self.assertEqual(writes, [] if code is None else [(regmap, 0x38, 0xffffffff, 0x5242c300 + code)])
