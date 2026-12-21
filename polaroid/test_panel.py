"""Compile the passive panel timing and optionally compare the private vendor DTB."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from check_stock import TIMING, check_board


def cell(path, node, key):
    return int(subprocess.check_output(["fdtget", "-t", "u", path, node, key]))


def arm_image(build):
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM

    symbols = {row[2]: int(row[0], 16) for line in (build / "System.map").read_text().splitlines()
               if len(row := line.split()) == 3}
    vm = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    vm.mem_map(0xc0000000, 32 << 20)
    vm.mem_write(symbols["_text"], (build / "arch/arm/boot/Image").read_bytes())
    vm.mem_map(0x10000, 0x8000)
    return vm, symbols


@unittest.skipUnless(shutil.which("dtc") and shutil.which("fdtget"), "requires dtc and fdtget")
class PanelTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tree = Path(tmp.name) / "panel.dtb"
        source = '/dts-v1/; / { panel { /include/ "mid4x10-panel-timing.dtsi" }; };'
        subprocess.run(["dtc", "-I", "dts", "-O", "dtb", "-o", self.tree],
                       input=source, text=True, cwd=Path(__file__).parent / "kernel", check=True)
        keys = subprocess.check_output(["fdtget", "-p", self.tree, "/panel/panel-timing"],
                                       text=True).split()
        self.mode = {key: cell(self.tree, "/panel/panel-timing", key) for key in keys}

    def test_running_mode(self):
        m = self.mode
        self.assertEqual((m["hactive"], m["vactive"]), (1024, 600))
        self.assertEqual(m["clock-frequency"], 39600000)
        totals = [sum(m[axis + field] for field in ("active", "front-porch", "sync-len",
                                                    "back-porch")) for axis in "hv"]
        self.assertEqual(totals, [1152, 616])
        self.assertEqual(round(m["clock-frequency"] / (totals[0] * totals[1])), 56)
        for key in ("hsync-active", "vsync-active", "de-active", "pixelclk-active"):
            self.assertEqual(m[key], 0)

    @unittest.skipUnless(os.getenv("STOCK_DTB"), "set STOCK_DTB for board comparison")
    def test_only_clock_differs(self):
        stock = Path(os.environ["STOCK_DTB"])
        check_board(stock.read_bytes())
        self.assertEqual(cell(stock, "/display-timings", "native-mode"),
                         cell(stock, TIMING, "phandle"))
        for key, value in self.mode.items():
            with self.subTest(key=key):
                expected = 42000000 if key == "clock-frequency" else value
                self.assertEqual(cell(stock, TIMING, key), expected)

    @unittest.skipUnless(os.getenv("DISPLAY_DTB"), "set DISPLAY_DTB for DRM graph checks")
    def test_isolated_display(self):
        tree = Path(os.environ["DISPLAY_DTB"])
        for node in ("display-subsystem", "vop@1010e000", "lvds", "phy@20038000",
                     "regulator-panel", "panel", "backlight", "pwm@20050000",
                     "mmc@10214000", "mmc@10218000", "mmc@1021c000"):
            self.assertEqual(subprocess.check_output(
                ["fdtget", tree, "/" + node, "status"]).strip(), b"disabled")
        for a, b in (("/vop@1010e000/port/endpoint@2", "/lvds/ports/port@0/endpoint"),
                     ("/lvds/ports/port@1/endpoint", "/panel/port/endpoint")):
            self.assertEqual(cell(tree, a, "remote-endpoint"), cell(tree, b, "phandle"))
            self.assertEqual(cell(tree, b, "remote-endpoint"), cell(tree, a, "phandle"))
        for node, prop, endpoint in (("/panel", "power-supply", "/regulator-panel"),
                                     ("/panel", "backlight", "/backlight"),
                                     ("/lvds", "phys", "/phy@20038000")):
            self.assertEqual(cell(tree, node, prop), cell(tree, endpoint, "phandle"))
        self.assertEqual(subprocess.check_output(
            ["fdtget", tree, "/panel", "data-mapping"]).strip(), b"jeida-18")
        for key, value in self.mode.items():
            self.assertEqual(cell(tree, "/panel/panel-timing", key), value)
        # Stock SurfaceFlinger reports these densities independently of
        # ro.sf.lcd_density. Nominal millimetres are not a physical measurement.
        for axis, key, dpi in (("h", "width-mm", 159.568100), ("v", "height-mm", 160.421051)):
            mm = cell(tree, "/panel", key)
            self.assertGreater(mm, 0)
            self.assertAlmostEqual(self.mode[axis + "active"] * 25.4 / mm, dpi, places=5)

    @unittest.skipUnless(os.getenv("DISPLAY_DTB") and os.getenv("STOCK_DTB"),
                         "set DISPLAY_DTB and STOCK_DTB for power and PWM checks")
    def test_display_wiring(self):
        stock, tree = (Path(os.environ[key]) for key in ("STOCK_DTB", "DISPLAY_DTB"))

        def cells(path, node, key):
            return list(map(int, subprocess.check_output(
                ["fdtget", "-tu", path, node, key]).split()))

        self.assertEqual(cell(stock, TIMING, "screen-type"), 2)
        self.assertEqual(cell(stock, TIMING, "out-face"), 0x21)
        self.assertEqual(cell(stock, TIMING, "lvds-format"), 2)
        lcd = "/lcdc@1010e000/power_ctr/lcd_en"
        power = "/regulator-panel"
        for path, bank, node, key in (
            (stock, "/pinctrl@20008000/gpio0@2007c000", lcd, "gpios"),
            (tree, "/pinctrl/gpio@2007c000", power, "gpio"),
        ):
            self.assertEqual(cells(path, node, key), [cell(path, bank, "phandle"), 27, 1])
        self.assertNotIn(b"enable-active-high", subprocess.check_output(
            ["fdtget", "-p", tree, power]).split())
        self.assertEqual(cell(tree, power, "startup-delay-us"),
                         1000 * cell(stock, lcd, "rockchip,delay"))
        light = "/backlight"
        for path, flags in ((stock, []), (tree, [0])):
            self.assertEqual(cells(path, light, "pwms"),
                             [cell(path, "/pwm@20050000", "phandle"), 0, 25000] + flags)
            self.assertEqual(cell(path, light, "default-brightness-level"), 128)
        self.assertEqual(cells(stock, light, "brightness-levels"), list(range(256)))
        self.assertEqual(cells(tree, light, "brightness-levels"), [0, 255])
        self.assertEqual(cell(tree, light, "num-interpolated-steps"), 255)

    @unittest.skipUnless(os.getenv("PANEL_BUILD"), "requires ARM SD build and Unicorn")
    def test_lvds_connector(self):
        """Exercise the linked DRM mode conversion and LVDS connector update."""
        import struct
        from unicorn.arm_const import (UC_ARM_REG_R0 as R0, UC_ARM_REG_R1 as R1,
                                       UC_ARM_REG_R2 as R2, UC_ARM_REG_LR as LR,
                                       UC_ARM_REG_PC as PC, UC_ARM_REG_SP as SP)

        build = Path(os.environ["PANEL_BUILD"])
        tree = build / "rk3126-midb147pce51-sd.dtb"
        mode = {k: cell(tree, "/panel/panel-timing", k) for k in self.mode}
        self.assertEqual(mode, self.mode)
        self.assertEqual(subprocess.check_output(["fdtget", tree, "/panel", "status"]).strip(), b"disabled")
        vm, symbols = arm_image(build)
        panel, connector, copy, node, stop = 0x10000, 0x11000, 0x12000, 0x13000, 0x14000
        # Linux 7.3.9 ARM32 panel_lvds embeds dmode at +68 and bus_flags at +180.
        dmode = panel + 68

        def start(name, *args):
            for reg, value in zip((R0, R1, R2), args):
                vm.reg_write(reg, value)
            vm.reg_write(SP, 0x18000)
            vm.reg_write(LR, stop)
            vm.reg_write(PC, symbols[name])

        def until(name=None):
            address = symbols[name] if name else stop
            vm.emu_start(vm.reg_read(PC), address, count=2000)
            self.assertEqual(vm.reg_read(PC), address)
            return tuple(vm.reg_read(r) for r in (R0, R1, R2))

        def respond(value=0):
            vm.reg_write(R0, value)
            vm.reg_write(PC, vm.reg_read(LR))

        start("of_get_drm_panel_display_mode", node, dmode, panel + 180)
        np, key, ptr = until("of_get_display_timing")
        self.assertEqual((np, bytes(vm.mem_read(key, 13))), (node, b"panel-timing\0"))
        keys = ["clock-frequency"] + [a + f for a in "hv" for f in
                                      ("active", "front-porch", "back-porch", "sync-len")]
        # Substitute OF lookups and name formatting. Each min/typ/max triplet
        # has one value. HSYNC, VSYNC and DE low, pixel data on falling edge.
        vm.mem_write(ptr, b"".join(struct.pack("<III", *([mode[k]] * 3)) for k in keys)
                     + struct.pack("<I", 0x95))
        respond()
        until("snprintf")
        respond(8)
        for prop in ("width-mm", "height-mm"):
            np, key, ptr = until("of_property_read_variable_u32_array")
            self.assertEqual((np, bytes(vm.mem_read(key, len(prop) + 1))), (node, prop.encode() + b"\0"))
            vm.mem_write(ptr, struct.pack("<I", cell(tree, "/panel", prop)))
            respond(1)
        self.assertEqual(until()[0], 0)
        self.assertEqual(struct.unpack("<I10H", vm.mem_read(dmode, 24)),
                         (39600, 1024, 1042, 1052, 1152, 0, 600, 606, 608, 616, 0))
        # Substitute DRM allocation and registration, keeping the actual
        # panel callback responsible for the preferred flag and both bounds.
        start("panel_lvds_get_modes", panel, connector)
        self.assertEqual(until("drm_mode_duplicate")[1], dmode)
        vm.mem_write(copy, bytes(vm.mem_read(dmode, 112)))
        respond(copy)
        self.assertEqual(until("drm_mode_probed_add")[:2], (connector, copy))
        self.assertEqual(vm.mem_read(copy + 62, 1)[0] & 0x48, 0x48)
        respond()
        info, fmt, count = until("drm_display_info_set_bus_formats")
        self.assertEqual((info, fmt, count), (connector + 112, panel + 184, 1))
        self.assertEqual(struct.unpack("<II", vm.mem_read(info, 8)), (163, 95))
        respond()
        self.assertEqual(until("drm_connector_set_panel_orientation")[0], connector)
        respond()
        self.assertEqual(until()[0], 1)

    @unittest.skipUnless(os.getenv("PANEL_BUILD") and os.getenv("STOCK_DTB"),
                         "requires Linux 7.3.9 ARM SD build, stock DTB and Unicorn")
    def test_pixel_clock(self):
        """Compare factory CRU wiring with the actual ARM mux and divider callbacks."""
        import struct
        from unicorn.arm_const import (UC_ARM_REG_R0 as R0, UC_ARM_REG_R1 as R1,
                                       UC_ARM_REG_R2 as R2, UC_ARM_REG_LR as LR,
                                       UC_ARM_REG_PC as PC, UC_ARM_REG_SP as SP)
        from check_radio import cells

        build = Path(os.environ["PANEL_BUILD"])
        stock = Path(os.environ["STOCK_DTB"])
        tree = build / "rk3126-midb147pce51-sd.dtb"
        cru = "/clock-controller@20000000"
        handle = cell(tree, cru, "phandle")
        self.assertEqual(cells(tree, cru, "assigned-clocks"), (handle, 4))
        parent = cell(tree, cru, "assigned-clock-rates")
        rate = cell(tree, "/panel/panel-timing", "clock-frequency")
        self.assertEqual((parent, rate), (594000000, 39600000))
        vop = "/vop@1010e000"
        names = subprocess.check_output(["fdtget", "-ts", tree, vop, "clock-names"]).split()
        index = 2 * names.index(b"dclk_vop")
        self.assertEqual(cells(tree, vop, "clocks")[index:index + 2], (handle, 190))
        self.assertEqual(subprocess.check_output(["fdtget", tree, vop, "status"]).strip(), b"disabled")

        sel = "/clocks/clock_regs/clk_sel_cons/sel-con@00b0"
        mux, div = sel + "/dclk_lcdc0_mux", sel + "/dclk_lcdc0_div"
        self.assertEqual(cells(stock, "/clocks", "ranges")[1], cells(tree, cru, "reg")[0])
        self.assertEqual(cells(stock, sel, "reg"), (0xb0, 4))
        self.assertEqual(cells(stock, mux, "rockchip,bits"), (0, 2))
        self.assertEqual(cells(stock, div, "rockchip,bits"), (8, 8))
        self.assertEqual(cell(stock, div, "clocks"), cell(stock, mux, "phandle"))
        gpll = "/clocks/clock_regs/pll_cons/pll-clk@0030"
        self.assertEqual(cells(stock, mux, "clocks")[1], cell(stock, gpll, "phandle"))
        self.assertEqual(subprocess.check_output(["fdtget", stock, gpll, "clock-output-names"]).strip(),
                         b"clk_gpll")

        vm, symbols = arm_image(build)

        def string(ptr):
            return bytes(vm.mem_read(ptr, 32)).split(b"\0")[0]

        # ARM32 rockchip_clk_branch, 68 bytes. Stop at the next linked branch table.
        table = symbols["common_clk_branches"]
        end = symbols["rk3128_clk_branches"]
        rows = [struct.unpack("<17I", vm.mem_read(ptr, 68)) for ptr in range(table, end - 67, 68)]
        branch, = [row for row in rows if row[0] == 190]
        self.assertEqual(string(branch[2]), b"dclk_vop")
        parents, flags, offset, mux_bits, mux_table, div_offset, div_bits, div_table, gate, gate_bits = branch[4:14]
        self.assertEqual((parents, flags, offset, mux_table, div_offset, div_table), (4, 0, 0xb0, 0, 0, 0))
        self.assertEqual((gate, gate_bits), (0xdc, 0x301))
        mux_shift, mux_width, mux_flags, _ = struct.pack("<I", mux_bits)
        div_shift, div_width, div_flags, _ = struct.pack("<I", div_bits)
        self.assertEqual((mux_shift, mux_width, mux_flags), (0, 2, 4))
        self.assertEqual((div_shift, div_width, div_flags), (8, 8, 8))
        self.assertEqual(string(struct.unpack("<I", vm.mem_read(branch[3] + 4, 4))[0]), b"gpll")

        # Synthetic clk_mux and clk_divider instances. Emulate the CRU's
        # upper-half write mask between calls, never access physical registers.
        reg, source, divider, stop = 0x10000 + offset, 0x11000, 0x12000, 0x13000
        vm.mem_write(source + 12, struct.pack("<IIIBB", reg, 0, (1 << mux_width) - 1, mux_shift, mux_flags))
        vm.mem_write(divider + 12, struct.pack("<IBBH", reg, div_shift, div_width, div_flags))

        def call(name, *args):
            for register, value in zip((R0, R1, R2), args):
                vm.reg_write(register, value)
            vm.reg_write(SP, 0x18000)
            vm.reg_write(LR, stop)
            vm.emu_start(symbols[name], stop, count=2000)
            self.assertEqual(vm.reg_read(PC), stop)
            return vm.reg_read(R0)

        # All six unrelated bits, four prior parents and every old divider.
        for initial in range(0, 0x10000, 0x101):
            value = initial
            vm.mem_write(reg, struct.pack("<I", value))
            for name, args, expected in (("clk_mux_set_parent", (source, 1), 0x00030001),
                                         ("clk_divider_set_rate", (divider, rate, parent), 0xff000e00)):
                self.assertEqual(call(name, *args), 0)
                word, = struct.unpack("<I", vm.mem_read(reg, 4))
                self.assertEqual(word, expected)
                value = (value & ~(word >> 16)) | (word & 0xffff)
                vm.mem_write(reg, struct.pack("<I", value))
            self.assertEqual(value, (initial & 0xfc) | 0xe01)
            self.assertEqual(call("clk_divider_recalc_rate", divider, parent), rate)
