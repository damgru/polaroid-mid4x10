"""Replay ARM secondary startup against simulated CRU and SRAM, never a device."""
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest

from check_radio import cells
from stock_kernel import decompress, kernel_symbols, matched_kernel

FILES = ("STOCK_DTB", "STOCK_BOOT", "STOCK_RECOVERY", "SMP_BUILD", "SMP_SOURCE")
CRU, SRAM = 0xfed00000, 0xfeda8000
GATES = range(CRU + 0xd0, CRU + 0xfc, 4)
RESET = CRU + 0x110
PAGE_OFFSET = 0xc0000000
RAM = 0x60000000


def word(value):
    return struct.pack("<I", value)


def reset_ids(tree):
    controller = "/clock-controller@20000000"
    handle, = cells(tree, controller, "phandle")
    ids = []
    for core in range(1, 4):
        parent, index = cells(tree, f"/cpus/cpu@f0{core}", "resets")
        if parent != handle or index >= 16:
            raise ValueError("expected first CRU reset register")
        ids.append(index)
    return ids


class WaitIsolationTest(unittest.TestCase):
    @unittest.skipUnless(all(os.getenv(k) for k in ("WAIT_USB_BUILD", "WAIT_PANEL_BUILD", "SMP_BUILD")),
                         "needs both diagnostic kernels and the SMP Android build")
    def test_wait_excludes_secondary_startup(self):
        from check_appended import symbols
        from pack_probe import check_probe_kernel

        startup = {"rk3036_smp_prepare_cpus", "rockchip_boot_secondary",
                   "smp_prepare_cpus", "secondary_startup"}
        resets = {"rockchip_softrst_assert", "rockchip_softrst_deassert"}
        control = symbols(Path(os.environ["SMP_BUILD"]) / "vmlinux")
        self.assertFalse((startup | resets) - control.keys())
        for name in ("WAIT_USB_BUILD", "WAIT_PANEL_BUILD"):
            with self.subTest(build=name):
                root = Path(os.environ[name])
                kernel = (root / "arch/arm/boot/zImage").read_bytes()
                check_probe_kernel(kernel, sd_wait=True, panel=name == "WAIT_PANEL_BUILD")
                linked = symbols(root / "vmlinux")
                self.assertFalse(resets - linked.keys())
                self.assertFalse(startup & linked.keys())


@unittest.skipUnless(all(os.getenv(k) for k in FILES), "needs private pair and ARM Linux build")
class SecondaryBootTest(unittest.TestCase):
    def test_handoff(self):
        dtb, boot, recovery, build, source = (Path(os.environ[k]) for k in FILES)
        raw = decompress(matched_kernel(dtb, boot, recovery))
        stock = dict(kernel_symbols(raw))
        linux = (build / "arch/arm/boot/Image").read_bytes()
        symbols = {name: int(addr, 16) for addr, _, name in
                   map(bytes.split, (build / "System.map").read_bytes().splitlines())}
        tree = build / "rk3126-midb147pce51-sd.dtb"
        self.assertEqual(cells(tree, "/sram@10080000", "reg")[0], 0x10080000)
        default = reset_ids(tree)
        self.assertEqual(default, [5, 6, 7])
        # Compile the candidate separately. Never edit the packaged DTB.
        with tempfile.TemporaryDirectory() as tmp:
            lab = Path(tmp) / "lab.dtb"
            src = subprocess.check_output([
                "clang", "-E", "-nostdinc", "-I", source / "include",
                "-I", source / "arch/arm/boot/dts/rockchip", "-undef", "-D__DTS__",
                "-x", "assembler-with-cpp", "-"], cwd=Path(__file__).parent / "kernel",
                input=b'#include "rk3126-midb147pce51-sd.dts"\n#include "mid4x10-cpu-reset-lab.dtsi"\n')
            subprocess.run(["dtc", "-I", "dts", "-O", "dtb", "-o", lab], input=src, check=True)
            candidate = reset_ids(lab)
        self.assertEqual(candidate, [1, 2, 3])
        self.replay(raw, stock, None)
        for ids in (default, candidate):
            self.replay(linux, symbols, ids)

    def register_resets(self, vm, symbols):
        """Run RK3128 controller setup up to the generic reset framework."""
        from unicorn.arm_const import (UC_ARM_REG_R0 as R0, UC_ARM_REG_R1 as R1,
                                       UC_ARM_REG_R2 as R2, UC_ARM_REG_R3 as R3,
                                       UC_ARM_REG_PC as PC, UC_ARM_REG_SP as SP,
                                       UC_ARM_REG_LR as LR)

        # clk-rk3128.c registers nine banks without a lookup table. The
        # fifth AAPCS argument is ROCKCHIP_SOFTRST_HIWORD_MASK on the stack.
        vm.reg_write(R0, 0x10100)
        vm.reg_write(R1, 0)
        vm.reg_write(R2, 9)
        vm.reg_write(R3, RESET)
        vm.reg_write(SP, 0x10ff8)
        vm.mem_write(0x10ff8, word(1))
        alloc = symbols[b"__kmalloc_cache_noprof"]
        vm.emu_start(symbols[b"rockchip_register_softrst_lut"], alloc, count=100)
        self.assertEqual(vm.reg_read(PC), alloc)
        # Supply zeroed private RAM in place of kzalloc.
        controller = 0x10200
        self.assertTrue(0 < vm.reg_read(R2) <= 512)
        vm.mem_write(controller, bytes(512))
        vm.reg_write(R0, controller)
        register = symbols[b"reset_controller_register"]
        vm.emu_start(vm.reg_read(LR), register, count=100)
        self.assertEqual(vm.reg_read(PC), register)
        self.assertEqual(vm.reg_read(R0), controller)
        ops, = struct.unpack("<I", vm.mem_read(controller, 4))
        self.assertEqual(ops, symbols[b"rockchip_softrst_ops"])
        assert_pc, release_pc = struct.unpack("<II", vm.mem_read(ops + 4, 8))
        self.assertEqual(assert_pc, symbols[b"rockchip_softrst_assert"])
        self.assertEqual(release_pc, symbols[b"rockchip_softrst_deassert"])
        return controller, {"assert": assert_pc, "release": release_pc}

    def replay(self, image, symbols, ids):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE
        from unicorn.arm_const import (UC_CPU_ARM_CORTEX_A7, UC_ARM_REG_R0 as R0,
                                       UC_ARM_REG_R1 as R1, UC_ARM_REG_PC as PC,
                                       UC_ARM_REG_SP as SP, UC_ARM_REG_LR as LR)

        stock = ids is None
        vm = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        vm.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_A7)
        vm.mem_map(PAGE_OFFSET, 32 << 20)
        vm.mem_write(min(symbols.values()) if stock else symbols[b"_text"], image)
        for address in (CRU, SRAM, 0x10000):
            vm.mem_map(address, 4096)
        start = symbols[b"rockchip_boot_secondary"]
        domain = symbols[b"rk312x_sys_set_power_domain" if stock else b"pmu_set_power_domain"]
        # Apply only the __pa_symbol fixups within the selected routine. Linux
        # uses relative entries here, the older kernel absolute addresses.
        patched = []
        for pos in range(symbols[b"__pv_table_begin"], symbols[b"__pv_table_end"], 4):
            addr, = struct.unpack("<i", vm.mem_read(pos, 4))
            addr = (addr if stock else addr + pos) & 0xffffffff
            if (domain if stock else start) <= addr < (domain + 0x100 if stock else domain):
                op, = struct.unpack("<I", vm.mem_read(addr, 4))
                self.assertEqual(op & 255, 0x81)
                patched.append((op >> 8) & 15)
                vm.mem_write(addr, bytes([0xa0 if patched[-1] == 4 else 0]))
        self.assertEqual(patched, [4] if stock else [4, 8])

        events = []

        def write(cpu, access, addr, size, value, arg):
            self.assertEqual(size, 4)
            events.append((addr, value))

        for address in (CRU, SRAM):
            vm.hook_add(UC_HOOK_MEM_WRITE, write, begin=address, end=address + 4095)

        def stub(cpu, pc, size, kind):
            if kind == "delay":
                events.append(("delay", cpu.reg_read(R0)))
            elif kind in ("assert", "release"):
                # Dispatch the DT reset ID to the linked controller callback.
                handle = cpu.reg_read(R0)
                self.assertIn(handle, (1, 2, 3))
                cpu.reg_write(R0, controller)
                cpu.reg_write(R1, ids[handle - 1])
                cpu.reg_write(PC, callbacks[kind])
                return
            cpu.reg_write(R0, 0)
            cpu.reg_write(PC, cpu.reg_read(LR))

        hooks = {0x10004: "delay"}
        vm.mem_write(symbols[b"arm_delay_ops"] + 4, word(0x10004))
        vm.mem_write(symbols[b"ncores"], word(4))
        if stock:
            vm.mem_write(symbols[b"rockchip_pmu_ops"], word(domain))
        else:
            vm.emu_start(symbols[b"rk3036_smp_prepare_cpus"],
                         symbols[b"rockchip_smp_prepare_cpus"], count=12)
            self.assertEqual(vm.reg_read(PC), symbols[b"rockchip_smp_prepare_cpus"])
            controller, callbacks = self.register_resets(vm, symbols)
            vm.mem_write(symbols[b"sram_base_addr"], word(SRAM))
            for i in range(1, 4):
                vm.mem_write(symbols[b"cpu_rstc"] + 4 * i, word(i))
            hooks.update({symbols[b"arm_heavy_mb"]: "barrier",
                          symbols[b"reset_control_assert"]: "assert",
                          symbols[b"reset_control_deassert"]: "release"})
        for pc, kind in hooks.items():
            vm.hook_add(UC_HOOK_CODE, stub, kind, begin=pc, end=pc)

        entry = symbols[b"secondary_startup"] - PAGE_OFFSET + RAM
        for core in range(1, 4):
            bit = core if stock else ids[core - 1]
            for on in (False, True):
                with self.subTest(stock=stock, core=core, bit=bit, on=on):
                    events.clear()
                    for i, gate in enumerate(GATES):
                        vm.mem_write(gate, word(0x1234 + i))
                    vm.reg_write(SP, 0x11000)
                    vm.reg_write(LR, 0x10000)
                    vm.reg_write(R0, core + 3 if stock and not on else core)
                    vm.reg_write(R1, 0)
                    vm.emu_start(start if on else domain, 0x10000, count=1000)
                    self.assertEqual(vm.reg_read(PC), 0x10000)
                    self.assertEqual(vm.reg_read(R0), 0)
                    expected = [(RESET, (0x10000 if on else 0x10001) << bit)]
                    if on:
                        expected += [("delay", 0x10624c if stock else 0xccccb60),
                                     (SRAM + 8, entry), (SRAM + 4, 0xdeadbeaf)]
                    if stock:
                        expected = ([(g, 0xffff0000) for g in GATES] + expected +
                                    [(g, 0xffff1234 + i) for i, g in enumerate(GATES)])
                    self.assertEqual(events, expected)

    def test_prepare_with_four_possible_cores(self):
        """QEMU virt falls back to one possible core. Force four for this comparison."""
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM
        from unicorn.arm_const import (UC_CPU_ARM_CORTEX_A7, UC_ARM_REG_R0 as R0,
                                       UC_ARM_REG_PC as PC, UC_ARM_REG_SP as SP,
                                       UC_ARM_REG_LR as LR, UC_ARM_REG_C13_C0_3 as THREAD)

        build = Path(os.environ["SMP_BUILD"])
        image = (build / "arch/arm/boot/Image").read_bytes()
        sym = {name: int(addr, 16) for addr, _, name in
               map(str.split, (build / "System.map").read_text().splitlines())}
        for limit in (4, 1, 0):
            with self.subTest(maxcpus=limit):
                vm = Uc(UC_ARCH_ARM, UC_MODE_ARM)
                vm.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_A7)
                vm.mem_map(PAGE_OFFSET, 32 << 20)
                vm.mem_write(sym["_text"], image)
                vm.mem_map(0x10000, 4096)
                vm.reg_write(THREAD, 0x10200)
                vm.reg_write(SP, 0x11000)
                vm.reg_write(LR, 0x10000)
                vm.mem_write(0x10100, str(limit).encode() + b"\0")
                vm.reg_write(R0, 0x10100)
                vm.emu_start(sym["maxcpus"], 0x10000, count=2000)
                self.assertEqual(vm.reg_read(PC), 0x10000)
                value, = struct.unpack("<I", vm.mem_read(sym["setup_max_cpus"], 4))
                self.assertEqual(value, limit)

                # Deliberately omit the extra nr_cpus=1 restriction. Use the
                # linked operations table, stopping at the first platform call.
                vm.mem_write(sym["__num_possible_cpus"], word(4))
                vm.mem_write(sym["__cpu_possible_mask"], word(15))
                vm.mem_write(sym["smp_ops"], bytes(vm.mem_read(sym["rk3036_smp_ops"], 16)))
                vm.reg_write(LR, 0x10000)
                vm.reg_write(R0, value)
                platform = sym["rk3036_smp_prepare_cpus"]
                vm.emu_start(sym["smp_prepare_cpus"], platform, count=200)
                self.assertEqual(vm.reg_read(PC), platform if limit else 0x10000)
