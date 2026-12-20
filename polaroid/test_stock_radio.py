"""Replay stock ARM rfkill callbacks with synthetic GPIO, pinctrl and PMIC I/O."""
import os
from pathlib import Path
import struct
import unittest

from check_radio import cells
from stock_kernel import decompress, kernel_symbols, matched_kernel


FILES = ("STOCK_DTB", "STOCK_BOOT", "STOCK_RECOVERY")


@unittest.skipUnless(all(os.getenv(k) for k in FILES), "needs private matched firmware and Unicorn")
class StockRadioTest(unittest.TestCase):
    def test_radio_transitions(self):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
        from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                                       UC_ARM_REG_LR, UC_ARM_REG_SP, UC_ARM_REG_PC)

        dtb, boot, recovery = (Path(os.environ[k]) for k in FILES)
        raw = decompress(matched_kernel(dtb, boot, recovery))
        symbols = list(kernel_symbols(raw))
        addr = {name.decode(): value for name, value in symbols}
        wlan, bt = [value for name, value in symbols if name == b"g_rfkill"]
        self.assertEqual((wlan + 88, bt + 4), (addr["wifi_power_state"], addr["bt_power_state"]))
        vm = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        base = symbols[0][1]
        vm.mem_map(base, 16 << 20)
        vm.mem_write(base, raw)
        vm.mem_map(0x10000, 0x8000)
        client, pinctrl, done = 0x14000, 0x15000, 0x16000

        def put(pointer, value):
            vm.mem_write(pointer, struct.pack("<I", value))

        put(addr["axp_client"], client)
        # Match the two post-probe control structures. No shared power,
        # regulator switching or extra discrete enable, reset or wake lines.
        profiles = (
            (wlan, "/wireless-wlan", "WIFI,axp_gpio", "axp_gpio_level", (64, 148)),
            (bt, "/wireless-bluetooth", "BT,axp_gpio", "axp_bt_gpio_level", (16, 96, 176)),
        )
        for index, (control, node, key, level, absent) in enumerate(profiles):
            obj = 0x10000 + index * 0x2000
            pdata = obj + 0x1000
            put(control, obj)
            put(obj, pdata)
            for offset in absent:
                put(pdata + offset, 0xffffffff)
            pin, = cells(dtb, node, key)
            active, = cells(dtb, node, level)
            self.assertEqual((pin, active), (3 + index, 1))
            put(addr["axp_bt_gpio" if index else "axp_gpio"], pin)
            put(addr[level], active)

        bank, line, flags = cells(dtb, "/wireless-bluetooth", "uart_rts_gpios")
        self.assertEqual((bank,), cells(dtb, "/pinctrl@20008000/gpio1@20080000", "phandle"))
        self.assertEqual((line, flags), (11, 1))
        pdata = 0x13000  # Bluetooth platform data
        put(pdata + 12, pinctrl)
        put(pdata + 404, 32 + line)
        put(pdata + 472, 1 - flags)
        put(pdata + 476, pinctrl + 4)
        put(pdata + 480, pinctrl + 8)

        allowed = [(addr[name], addr[end]) for name, end in (
            ("rockchip_wifi_power", "rfkill_wlan_probe"),
            ("rfkill_rk_set_power", "rfkill_rk_setup_gpio"),
            ("rfkill_rk_sleep_bt", "bluesleep_write_proc_btwrite"),
            ("rfkill_get_wifi_power_state", "rockchip_wifi_ref_voltage"),
            ("rfkill_get_bt_power_state", "net_ctl_header_lookup"),
            ("axp192_gpio_request", "axp192_gpio_output"),
            ("axp192_gpio_output", "axp192_gpio_input"),
            ("axp192_gpio_direct_output", "axp192_gpio_direct_input"))]
        events = []

        def step(cpu, pc, size, _):
            if any(start <= pc < end for start, end in allowed):
                return
            a, b, c = (cpu.reg_read(reg) for reg in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2))
            if pc == addr["axp192_reg_update"]:
                self.assertEqual((a, b), (client, 0x95))
                events.append(("mode", c, cpu.reg_read(UC_ARM_REG_R3)))
            elif pc in (addr["axp192_reg_set_bits"], addr["axp192_reg_clr_bits"]):
                self.assertEqual((a, b), (client, 0x96))
                events.append(("set" if pc == addr["axp192_reg_set_bits"] else "clear", c))
            elif pc == addr["msleep"]:
                events.append(("ms", a))
            elif pc == addr["pinctrl_select_state"]:
                self.assertEqual(a, pinctrl)
                events.append(("mux", b - pinctrl))
            elif pc == addr["gpio_direction_output"]:
                self.assertEqual(a, 43)
                events.append(("rts", b))
            elif pc == addr["rockchip_wifi_ref_voltage"]:
                events.append(("vref_request", a))
            elif pc != addr["printk"]:
                self.fail(f"unexpected external call at {pc:#x}")
            cpu.reg_write(UC_ARM_REG_R0, 0)
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

        vm.hook_add(UC_HOOK_CODE, step)

        def invoke(entry, a, b):
            for reg, value in ((UC_ARM_REG_R0, a), (UC_ARM_REG_R1, b),
                               (UC_ARM_REG_SP, 0x18000), (UC_ARM_REG_LR, done)):
                vm.reg_write(reg, value)
            vm.emu_start(addr[entry], done, count=2000)
            self.assertEqual(vm.reg_read(UC_ARM_REG_PC), done)
            self.assertEqual(vm.reg_read(UC_ARM_REG_R0), 0)

        # Both probe paths request direction 0 (output). Run the matched
        # GPIO table setup, stopping at the shared PMIC regmap boundary.
        for pin in (3, 4):
            invoke("axp192_gpio_request", pin, 0)
        self.assertEqual(events, [("mode", 0x81, 0x83), ("mode", 0x84, 0x8c)])
        for initial in range(256):
            for sequence in (events, reversed(events)):
                mode = initial
                for _, value, mask in sequence:
                    mode = (mode & ~mask) | value
                self.assertEqual(mode, (initial & 0x70) | 0x85)

        # Both orders exercise the other radio already on and already off.
        for order in ((0, 1), (1, 0)):
            for on in (1, 0):
                for radio in order:
                    events.clear()
                    if radio:
                        entry, a, b = "rfkill_rk_set_power", 0x12000, 1 - on
                        expected = [("clear", 2), ("ms", 20)]
                        if on:
                            expected += [("set", 2), ("mux", 4), ("rts", 0), ("ms", 100),
                                         ("rts", 1), ("mux", 8)]
                    else:
                        entry, a, b = "rockchip_wifi_power", on, 0
                        expected = ([("vref_request", 1), ("set", 1), ("ms", 100)] if on else
                                    [("clear", 1), ("ms", 100), ("vref_request", 0)])
                    invoke(entry, a, b)
                    self.assertEqual(events, expected)
                    self.assertEqual(vm.mem_read(addr["bt_power_state" if radio else "wifi_power_state"], 4),
                                     struct.pack("<I", on))
