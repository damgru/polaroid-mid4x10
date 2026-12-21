"""Replay stock ARM rfkill callbacks with synthetic GPIO, pinctrl and PMIC I/O."""
import os
from pathlib import Path
import struct
import subprocess
import unittest

from check_radio import cells
from stock_kernel import decompress, kernel_symbols, matched_kernel


FILES = ("STOCK_DTB", "STOCK_BOOT", "STOCK_RECOVERY")


@unittest.skipUnless(all(os.getenv(k) for k in FILES), "needs private matched firmware and Unicorn")
class StockRadioTest(unittest.TestCase):
    def test_radio_transitions(self):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE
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
        # Run the WLAN probe on a synthetic platform_device. Resolve OF
        # lookups against the matched device tree, including absent keys.
        node = "/wireless-wlan"
        props = set(subprocess.check_output(["fdtget", "-p", dtb, node], text=True).split())
        self.assertEqual(props, {"compatible", "wifi_chip_type", "sdio_vref",
                                 "WIFI,axp_gpio", "axp_gpio_level", "status"})
        device, of_node = 0x17000, 0x17180
        put(device + 0x10 + 0x13c, of_node)
        put(addr["rockchip_soc_id"], 0x31260000)
        allocations = iter([(0x334, 0x11000), (0x90, 0x10000)])
        reads = []
        writes = []
        vm.mem_map(0xfed10000, 4096)
        vm.hook_add(UC_HOOK_MEM_WRITE, lambda cpu, access, ptr, size, val, data:
                    writes.append((ptr, size, val)), begin=0xfed10000, end=0xfed10fff)

        # Bluetooth uses the post-probe structure with no shared power.
        put(bt, 0x12000)
        put(0x12000, 0x13000)
        for offset in (16, 96, 176):
            put(0x13000 + offset, 0xffffffff)
        pin, = cells(dtb, "/wireless-bluetooth", "BT,axp_gpio")
        active, = cells(dtb, "/wireless-bluetooth", "axp_bt_gpio_level")
        self.assertEqual((pin, active), (4, 1))
        put(addr["axp_bt_gpio"], pin)
        put(addr["axp_bt_gpio_level"], active)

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
            ("wlan_platdata_parse_dt", "rockchip_wifi_country_code"),
            ("rockchip_wifi_ref_voltage", "bluesleep_write_proc_lpm"),
            ("rockchip_wifi_voltage_select", "console_conditional_schedule"),
            ("rfkill_rk_set_power", "rfkill_rk_setup_gpio"),
            ("rfkill_rk_sleep_bt", "bluesleep_write_proc_btwrite"),
            ("rfkill_get_wifi_power_state", "rockchip_wifi_ref_voltage"),
            ("rfkill_get_bt_power_state", "net_ctl_header_lookup"),
            ("axp192_gpio_request", "axp192_gpio_output"),
            ("axp192_gpio_output", "axp192_gpio_input"),
            ("axp192_gpio_direct_output", "axp192_gpio_direct_input"))]
        events = []

        def step(cpu, pc, size, _):
            if pc == addr["rockchip_wifi_ref_voltage"]:
                events.append(("vref_request", cpu.reg_read(UC_ARM_REG_R0)))
            if pc == addr["rockchip_wifi_voltage_select"]:
                events.append(("select", struct.unpack("<I", cpu.mem_read(0x11000, 4))[0]))
            if any(start <= pc < end for start, end in allowed):
                return
            a, b, c = (cpu.reg_read(reg) for reg in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2))
            result = 0
            if pc == addr["kmem_cache_alloc_trace"]:
                length, result = next(allocations)
                self.assertEqual(c, length)
            elif pc == addr["__memzero"]:
                self.assertEqual((a, b), (0x11000, 0x334))
                cpu.mem_write(a, bytes(b))
            elif pc in (addr["of_property_read_string"], addr["of_property_read_u32_array"],
                        addr["of_get_named_gpio_flags"], addr["of_find_property"]):
                self.assertEqual(a, of_node)
                key = bytes(cpu.mem_read(b, 64)).split(b"\0")[0].decode()
                if key not in props:
                    if pc != addr["of_find_property"]:
                        result = -2 if pc == addr["of_get_named_gpio_flags"] else -22
                else:
                    reads.append(key)
                    if key == "wifi_chip_type":
                        self.assertEqual(pc, addr["of_property_read_string"])
                        chip = subprocess.check_output(["fdtget", "-t", "s", dtb, node, key]).strip()
                        self.assertEqual(chip, b"rtl8723bs_vq0")
                        cpu.mem_write(0x17200, chip + b"\0")
                        put(c, 0x17200)
                    else:
                        self.assertEqual(pc, addr["of_property_read_u32_array"])
                        self.assertEqual(cpu.reg_read(UC_ARM_REG_R3), 1)
                        value, = cells(dtb, node, key)
                        put(c, value)
            elif pc == addr["strcpy"]:
                self.assertEqual(b, 0x17200)
                cpu.mem_write(a, bytes(cpu.mem_read(b, len(b"rtl8723bs_vq0") + 1)))
                result = a
            elif pc == addr["axp192_reg_update"]:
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
            elif pc not in (addr["printk"], addr["wakeup_source_prepare"],
                             addr["wakeup_source_add"], addr["fb_register_client"]):
                self.fail(f"unexpected external call at {pc:#x}")
            cpu.reg_write(UC_ARM_REG_R0, result)
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

        vm.hook_add(UC_HOOK_CODE, step)

        def invoke(entry, a, b):
            for reg, value in ((UC_ARM_REG_R0, a), (UC_ARM_REG_R1, b),
                               (UC_ARM_REG_SP, 0x18000), (UC_ARM_REG_LR, done)):
                vm.reg_write(reg, value)
            vm.emu_start(addr[entry], done, count=2000)
            self.assertEqual(vm.reg_read(UC_ARM_REG_PC), done)
            self.assertEqual(vm.reg_read(UC_ARM_REG_R0), 0)

        invoke("rfkill_wlan_probe", device, 0)
        self.assertEqual(reads, ["wifi_chip_type", "WIFI,axp_gpio", "axp_gpio_level"])
        self.assertEqual(cells(dtb, node, "WIFI,axp_gpio"), (3,))
        self.assertEqual(cells(dtb, node, "axp_gpio_level"), (1,))
        self.assertEqual(events, [("mode", 0x81, 0x83), ("clear", 1), ("select", 0)])
        self.assertEqual(writes, [])
        # WLAN already requested GPIO3. Add the Bluetooth GPIO4 request.
        events = events[:1]
        invoke("axp192_gpio_request", 4, 0)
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

        self.assertEqual(writes, [])
        # Positive control only. The same kernel's RK3288 path must read
        # the property and perform a masked write to the simulated GRF.
        put(addr["rockchip_soc_id"], 0x32880000)
        reads.clear()
        events.clear()
        invoke("wlan_platdata_parse_dt", device + 0x10, 0x11000)
        self.assertIn("sdio_vref", reads)
        invoke("rockchip_wifi_voltage_select", 0, 0)
        self.assertEqual(events, [("select", 1800)])
        self.assertEqual(writes, [(0xfed10380, 4, 0x100010)])
