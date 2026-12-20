"""Replay only the matched ARM mute callbacks. All external I/O is simulated."""
import os
from pathlib import Path
import struct
import subprocess
import unittest

from check_radio import cells
from stock_kernel import decompress, kernel_symbols, matched_kernel


FILES = ("STOCK_DTB", "STOCK_BOOT", "STOCK_RECOVERY")
CODEC = "/codec@20030000"
ROUTES = b"OFF RCV SPK HP HP_NO_MIC BT SPK_HP RING_SPK RING_HP RING_HP_NO_MIC RING_SPK_HP".split()


@unittest.skipUnless(all(os.getenv(k) for k in FILES), "requires private matched images and Unicorn")
class StockAmpTest(unittest.TestCase):
    def test_mute_paths(self):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
        from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                                       UC_ARM_REG_LR, UC_ARM_REG_SP, UC_ARM_REG_PC)

        dtb, boot, recovery = (Path(os.environ[k]) for k in FILES)
        raw = decompress(matched_kernel(dtb, boot, recovery))
        symbols = kernel_symbols(raw)
        _, base = next(symbols)
        mute, control = b"rk312x_digital_mute", b"rk312x_codec_ctl_gpio"
        wanted = {mute, control, b"rk312x_priv", b"axp_client", b"rk312x_playback_path_mode",
                  b"axp192_reg_read", b"axp192_reg_write", b"__gpio_set_value", b"msleep", b"printk"}
        addr = {}
        for name, value in symbols:
            if name in wanted:
                self.assertNotIn(name, addr)
                addr[name] = value
        self.assertEqual(addr.keys(), wanted)

        vm = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        vm.mem_map(base, 16 << 20)
        vm.mem_write(base, raw)
        private, client, done = 0x10000, 0x11000, 0x12000
        vm.mem_map(private, 0x4000)

        def put(pointer, value):
            vm.mem_write(pointer, struct.pack("<I", value))

        put(addr[b"rk312x_priv"], private)
        put(addr[b"axp_client"], client)
        bank, pin, flags = cells(dtb, CODEC, "spk_ctl_io")
        self.assertEqual((bank,), cells(dtb, "/pinctrl@20008000/gpio0@2007c000", "phandle"))
        self.assertEqual((pin, flags), (30, 0))
        props = subprocess.check_output(["fdtget", "-p", dtb, CODEC], text=True).split()
        self.assertNotIn("hp_ctl_io", props)
        put(private + 0x18, pin)
        put(private + 0x20, 0xffffffff)  # No HP GPIO in the matched DT.
        put(private + 0x44, 1)  # Assume zero-initialized flags on absent HP GPIO.
        put(private + 0x48, 1 - flags)
        for offset, prop, expected in ((0x1c, "spk_use_axp", 1), (0x24, "spk-mute-delay", 200),
                                       (0x34, "rk312x_for_mid", 1)):
            value, = cells(dtb, CODEC, prop)
            self.assertEqual(value, expected)
            put(private + offset, value)

        events = []
        register = 0

        def step(cpu, pc, size, _):
            nonlocal register
            if addr[mute] <= pc < addr[mute] + 244 or addr[control] <= pc < addr[control] + 344:
                return
            a, b, c = (cpu.reg_read(reg) for reg in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2))
            if pc in (addr[b"axp192_reg_read"], addr[b"axp192_reg_write"]):
                self.assertEqual((a, b), (client, 0x12))
                if pc == addr[b"axp192_reg_read"]:
                    self.assertTrue(done < c < private + 0x4000)
                    cpu.mem_write(c, bytes([register]))
                    events.append(("read", register))
                else:
                    register = c
                    events.append(("write", c))
            elif pc == addr[b"__gpio_set_value"]:
                events.append(("gpio", a, b))
            elif pc == addr[b"msleep"]:
                events.append(("wait", a))
            elif pc != addr[b"printk"]:
                self.fail("unexpected call outside mute callbacks")
            cpu.reg_write(UC_ARM_REG_R0, 0)
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

        vm.hook_add(UC_HOOK_CODE, step)
        for route, label in enumerate(ROUTES):
            pointer, = struct.unpack("<I", vm.mem_read(addr[b"rk312x_playback_path_mode"] + route * 4, 4))
            self.assertEqual(vm.mem_read(pointer, len(label) + 1), label + b"\0")
            put(private + 0x58, route)
            for muted in (0, 1):
                with self.subTest(route=label, muted=muted):
                    events.clear()
                    register = initial = 0xa2 | (4 if muted else 0)
                    vm.reg_write(UC_ARM_REG_SP, private + 0x4000)
                    vm.reg_write(UC_ARM_REG_LR, done)
                    vm.reg_write(UC_ARM_REG_R0, 0)
                    vm.reg_write(UC_ARM_REG_R1, muted)
                    vm.emu_start(addr[mute], done, count=500)
                    self.assertEqual(vm.reg_read(UC_ARM_REG_PC), done)
                    self.assertEqual(vm.reg_read(UC_ARM_REG_R0), 0)
                    if not muted and label in (b"OFF", b"RCV", b"BT"):
                        self.assertEqual(events, [])
                    else:
                        final = initial ^ 4
                        self.assertEqual(events, [("read", initial), ("write", final),
                                                  ("gpio", 30, 1 - muted), ("wait", 200),
                                                  ("read", final), ("write", final)])
