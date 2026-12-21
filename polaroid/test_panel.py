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
        # Resolve the original gate providers by phandle, not by DTB numbering.
        lvds = "/lvds@20038000"
        self.assertEqual(subprocess.check_output(["fdtget", "-ts", stock, lvds, "clock-names"]).split(),
                         [b"pclk_lvds", b"pclk_lvds_ctl", b"hclk_vio_h2p"])
        gates = []
        for offset, bit, name in ((0xe4, 0, b"g_pclk_mipiphy"), (0xf4, 6, b"g_pclk_mipi"),
                                  (0xf4, 5, b"g_hclk_vio_h2p")):
            provider = f"/clocks/clock_regs/clk_gate_cons/gate-clk@{offset:04x}"
            self.assertEqual(cells(stock, provider, "reg"), [offset, 4])
            outputs = subprocess.check_output(["fdtget", "-ts", stock, provider, "clock-output-names"])
            self.assertEqual(outputs.split()[bit], name)
            gates.extend((cell(stock, provider, "phandle"), bit))
        self.assertEqual(cells(stock, lvds, "clocks"), gates)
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

    def arm_calls(self, vm, symbols):
        from unicorn.arm_const import (UC_ARM_REG_R0 as R0, UC_ARM_REG_R1 as R1,
                                       UC_ARM_REG_R2 as R2, UC_ARM_REG_LR as LR,
                                       UC_ARM_REG_PC as PC, UC_ARM_REG_SP as SP)

        stop = 0x14000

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

        return start, until, respond

    def read_panel_mode(self, vm, tree, panel, node, start, until, respond):
        import struct

        dmode = panel + 68
        mode = {k: cell(tree, "/panel/panel-timing", k) for k in self.mode}
        self.assertEqual(mode, self.mode)
        self.assertEqual(subprocess.check_output(["fdtget", tree, "/panel", "status"]).strip(), b"disabled")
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
        self.assertEqual(struct.unpack("<I", vm.mem_read(dmode + 24, 4))[0], 0xa)
        return bytes(vm.mem_read(dmode, 28))

    @unittest.skipUnless(os.getenv("PANEL_BUILD"), "requires ARM SD build and Unicorn")
    def test_phy_resources(self):
        """Pass the linked probe's actual clock handles to power_on and power_off."""
        from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
        from unicorn.arm_const import UC_ARM_REG_R0 as R0, UC_ARM_REG_R1 as R1
        import struct

        build = Path(os.environ["PANEL_BUILD"])
        tree = build / "rk3126-midb147pce51-sd.dtb"
        node = "/phy@20038000"
        cru = cell(tree, "/clock-controller@20000000", "phandle")
        names = subprocess.check_output(["fdtget", "-ts", tree, node, "clock-names"]).split()
        self.assertEqual(names, [b"ref", b"pclk", b"pclk_host", b"h2p"])
        ids = [148, 370, 325, 469]
        clocks = dict(zip(names, ids))
        self.assertEqual(subprocess.check_output(["fdtget", "-tu", tree, node, "clocks"]).split(),
                         [str(x).encode() for gate in ids for x in (cru, gate)])
        self.assertEqual(subprocess.check_output(["fdtget", "-tu", tree, node, "resets"]).split(),
                         [str(cru).encode(), b"36"])
        vm, symbols = arm_image(build)
        start, until, respond = self.arm_calls(vm, symbols)
        phy, inno, base, dev, rst = 0x10000, 0x11000, 0x12000, 0x13010, 0x13600
        usage = dev + 272  # device.power.usage_count in this ARM build
        events = []
        calls = {"devm_kmalloc": inno, "of_device_get_match_data": 0x13700,
                 "devm_platform_ioremap_resource": base, "__devm_reset_control_get": rst,
                 "devm_phy_create": phy, "__devm_of_phy_provider_register": 0x13800,
                 "pm_runtime_enable": 0}
        power = ("clk_prepare", "clk_enable", "clk_disable", "clk_unprepare",
                 "__pm_runtime_resume", "__pm_runtime_idle", "reset_control_assert",
                 "reset_control_deassert")

        def stub(cpu, address, size, name):
            arg, arg1 = cpu.reg_read(R0), cpu.reg_read(R1)
            if name == "of_machine_compatible_match":
                respond(int(board))
            elif name in ("devm_clk_get", "devm_clk_get_optional"):
                key = bytes(cpu.mem_read(arg1, 16)).split(b"\0")[0]
                events.append((name, key))
                respond(-517 if failure == events[-1] else clocks[key])
            elif name in power:
                events.append((name, arg))
                if name in ("__pm_runtime_resume", "__pm_runtime_idle"):
                    self.assertEqual(arg, dev)
                    self.assertEqual(arg1, 4 if name == "__pm_runtime_resume" else 5)
                    cpu.mem_write(usage, struct.pack("<I", int(name == "__pm_runtime_resume")))
                respond(-5 if failure == events[-1] else 0)
            elif name in ("dev_err_probe", "_dev_err"):
                events.append(("error", arg))
                respond(arg1)
            else:
                respond(calls.get(name, 0))

        for name in (*calls, *power, "of_machine_compatible_match", "devm_clk_get",
                     "devm_clk_get_optional", "dev_err_probe", "_dev_err", "usleep_range_state",
                     "arm_heavy_mb", "msleep", "__loop_const_udelay"):
            vm.hook_add(UC_HOOK_CODE, stub, name, begin=symbols[name], end=symbols[name])
        vm.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE,
                    lambda *args: events.append(("register", base)), begin=base, end=base + 0x3ff)
        required = [("devm_clk_get", key) for key in names]
        for board, failure in [(False, None), *((True, call) for call in required), (True, None)]:
            with self.subTest(board=board, missing=failure):
                vm.mem_write(inno, bytes(164))
                events.clear()
                start("inno_dsidphy_probe", dev - 16)
                self.assertEqual(until()[0], 2**32 - 517 if failure else 0)
                if failure:
                    self.assertEqual(events, required[:required.index(failure) + 1] + [("error", dev)])
                else:
                    self.assertEqual(events, required if board else
                                     required[:2] + [("devm_clk_get_optional", b"h2p")])

        start("inno_dsidphy_set_mode", phy, 18, 0)
        self.assertEqual(until()[0], 0)
        enable = [(op, gate) for gate in (370, 148, 325, 469) for op in ("clk_prepare", "clk_enable")]
        sequence = enable + [("__pm_runtime_resume", dev), ("reset_control_assert", rst),
                             ("reset_control_deassert", rst)]
        undo = {"clk_prepare": "clk_unprepare", "clk_enable": "clk_disable",
                "__pm_runtime_resume": "__pm_runtime_idle"}
        for failure in [*sequence, None]:
            with self.subTest(failure=failure):
                events.clear()
                start("inno_dsidphy_power_on", phy)
                self.assertEqual(until()[0], 2**32 - 5 if failure else 0)
                done = sequence[:sequence.index(failure)] if failure else sequence
                cleanup = [(undo[op], arg) for op, arg in reversed(done) if op in undo]
                if failure:
                    self.assertEqual(events.count(("error", dev)), 1)
                    self.assertEqual([e for e in events if e[0] != "error"], done + [failure] + cleanup)
                else:
                    self.assertEqual(events[:len(sequence)], sequence)
                    self.assertEqual(events[len(sequence)], ("register", base))
                    events.clear()
                    start("inno_dsidphy_power_off", phy)
                    self.assertEqual(until()[0], 0)
                    self.assertEqual(events[-len(cleanup):], cleanup)
                self.assertEqual(bytes(vm.mem_read(usage, 4)), bytes(4))

    @unittest.skipUnless(os.getenv("PANEL_BUILD"), "requires ARM SD build and Unicorn")
    def test_lvds_phy(self):
        """Exercise the actual Innosilicon LVDS reset and lane sequence."""
        from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
        from unicorn.arm_const import UC_ARM_REG_R0 as R0
        import struct

        build = Path(os.environ["PANEL_BUILD"])
        tree = build / "rk3126-midb147pce51-sd.dtb"
        node = "/phy@20038000"
        self.assertEqual(cell(tree, "/lvds", "phys"), cell(tree, node, "phandle"))
        self.assertEqual(subprocess.check_output(["fdtget", tree, node, "status"]).strip(), b"disabled")
        self.assertEqual(subprocess.check_output(["fdtget", "-tx", tree, node, "reg"]).split(),
                         [b"20038000", b"4000"])
        vm, symbols = arm_image(build)
        start, until, respond = self.arm_calls(vm, symbols)
        phy, inno, base = 0x10000, 0x11000, 0x12000

        def put(ptr, value):
            vm.mem_write(ptr, struct.pack("<I", value))

        def word(ptr):
            return int.from_bytes(vm.mem_read(ptr, 4), "little")

        # Linux 7.3.9 ARM32 phy.dev.driver_data and inno.phy_base.
        put(phy + 64, inno)
        put(inno + 24, base)
        start("inno_dsidphy_set_mode", phy, 18, 0)
        self.assertEqual(until()[0], 0)
        self.assertEqual(word(inno + 36), 18)

        events = []

        def stub(cpu, address, size, name):
            arg = cpu.reg_read(R0)
            if name == "of_machine_compatible_match":
                self.assertEqual(bytes(cpu.mem_read(word(arg), 22)), b"polaroid,midb147pce51\0")
                self.assertEqual(word(arg + 4), 0)
                respond(int(enabled))
                return
            if name in ("reset_control_assert", "reset_control_deassert", "msleep"):
                events.append((name, arg))
            respond()

        def write(cpu, access, addr, size, value, data):
            self.assertEqual(size, 4)
            events.append((addr - base, value))

        # Clocks, PM, reset controller and time are external to this PHY.
        for name in ("clk_prepare", "clk_enable", "__pm_runtime_resume", "reset_control_assert",
                     "reset_control_deassert", "usleep_range_state", "arm_heavy_mb", "msleep",
                     "__loop_const_udelay", "of_machine_compatible_match"):
            vm.hook_add(UC_HOOK_CODE, stub, name, begin=symbols[name], end=symbols[name])
        vm.hook_add(UC_HOOK_MEM_WRITE, write, begin=base, end=base + 0x3ff)
        for enabled in (False, True):
            for initial in (0, 1, 0xfffffffe, 0xffffffff):
                with self.subTest(polaroid=enabled, initial=initial):
                    vm.mem_write(base, bytes(1024))
                    put(base + 0x380, initial)
                    events.clear()
                    start("inno_dsidphy_power_on", phy)
                    self.assertEqual(until()[0], 0)
                    self.assertEqual(events[:2], [("reset_control_assert", 0), ("reset_control_deassert", 0)])
                    held = initial & ~4
                    expected = [(0x380, held)]
                    if enabled:
                        held |= 1
                        expected.append((0x380, held))
                    expected.extend([(0x380, held | 4), (0x384, 0x80)])
                    self.assertEqual([e for e in events if e[0] in (0x380, 0x384)], expected)
                    self.assertEqual(word(base + 0x380), held | 4)
                    self.assertLess(events.index(("msleep", 20)), events.index(expected[0]))
                    self.assertEqual([word(base + off) for off in (0x0c, 0x10, 0x38c, 0x3a0, 0x3ac)],
                                     [2, 28, 2, 0xfc, 0xf8])

    @unittest.skipUnless(os.getenv("PANEL_BUILD"), "requires ARM SD build and Unicorn")
    def test_lvds_output(self):
        """Follow the RK3126 encoder and VOP dither writes with fake devices."""
        from unicorn import UC_HOOK_MEM_WRITE
        from unicorn.arm_const import (UC_ARM_REG_R3 as R3, UC_ARM_REG_R10 as R10,
                                       UC_ARM_REG_PC as PC, UC_ARM_REG_SP as SP)
        import struct

        build = Path(os.environ["PANEL_BUILD"])
        tree = build / "rk3126-midb147pce51-sd.dtb"

        def prop(node, key):
            return subprocess.check_output(["fdtget", "-ts", tree, node, key]).strip()

        board = prop("/", "compatible").split()[0]
        self.assertEqual(board, b"polaroid,midb147pce51")
        output = prop("/lvds", "rockchip,output")
        mapping = prop("/panel", "data-mapping")
        self.assertEqual((output, mapping), (b"lvds", b"jeida-18"))
        dev, lvds, panel, drm, bridge, grf = 0x10000, 0x10400, 0x10800, 0x10c00, 0x11000, 0x11400
        state, vop, atomic, shadow, regs = 0x11800, 0x12000, 0x13000, 0x15000, 0x16000
        encoder = lvds + 48
        vm, symbols = arm_image(build)
        start, until, respond = self.arm_calls(vm, symbols)

        def put(ptr, *values):
            vm.mem_write(ptr, struct.pack(f"<{len(values)}I", *values))

        def word(ptr):
            return int.from_bytes(vm.mem_read(ptr, 4), "little")

        def match(enabled):
            table = until("of_machine_compatible_match")[0]
            self.assertEqual(bytes(vm.mem_read(word(table), len(board) + 1)), board + b"\0")
            self.assertEqual(word(table + 4), 0)
            respond(int(enabled))

        # Linux 7.3.9 ARM32 device, drm_panel and rockchip_lvds offsets.
        put(dev + 64, lvds)
        put(dev + 432, dev + 512)
        put(panel, panel + 64)
        put(panel + 64 + 432, panel + 640)
        put(lvds, dev)
        put(lvds + 8, grf)
        put(lvds + 20, symbols["rk312x_lvds_data"])
        put(vop + 1128, state)
        put(vop + 1340, symbols["rk3126_vop"], shadow, regs)
        put(atomic + 20, atomic + 64)
        # Test the actual MSB selection. Substitute the external PHY calls.
        phy = 0x13900
        for error in (-5, -517, 0):
            start("rk312x_lvds_probe", dev - 16, lvds)
            self.assertEqual(until("regmap_update_bits_base"), (grf, 0x150, 0x80008))
            self.assertEqual(vm.reg_read(R3), 0x80008)
            respond()
            device, name, _ = until("devm_phy_get")
            self.assertEqual((device, bytes(vm.mem_read(name, 5))), (dev, b"dphy\0"))
            respond(phy)
            self.assertEqual(until("phy_init")[0], phy)
            respond()
            self.assertEqual(until("phy_set_mode_ext"), (phy, 18, 0))
            respond()
            self.assertEqual(until("phy_power_on")[0], phy)
            respond(error)
            if error:
                self.assertEqual(until("phy_exit")[0], phy)
                respond()
            self.assertEqual(until()[0], error & 0xffffffff)

        # Pass the actual DRM conversion to the synthetic CRTC state.
        adjusted = self.read_panel_mode(vm, tree, panel, 0x13a00, start, until, respond)
        vm.mem_write(state + 20, adjusted)
        writes = []
        vm.hook_add(UC_HOOK_MEM_WRITE, lambda _, access, addr, size, val, data:
                    writes.append((addr - regs, size, val)), begin=regs, end=regs + 4095)
        for enabled, fmt in ((False, 3), (True, 2)):
            with self.subTest(polaroid=enabled):
                start("rockchip_lvds_bind", dev, 0, drm)
                self.assertEqual(until("of_graph_get_port_by_id")[:2], (dev + 512, 1))
                respond(0x13600)
                until("of_get_next_child")
                respond(0x13700)
                until("of_property_read_variable_u32_array")
                respond(-22)  # single endpoint, no reg
                self.assertEqual(until("drm_of_find_panel_or_bridge"), (dev + 512, 1, 0))
                put(vm.reg_read(R3), panel)
                respond()
                for node, key, value in ((dev + 512, b"rockchip,output", output),
                                         (panel + 640, b"data-mapping", mapping)):
                    np, name, ptr = until("of_property_read_string")
                    self.assertEqual((np, bytes(vm.mem_read(name, len(key) + 1))), (node, key + b"\0"))
                    vm.mem_write(node, value + b"\0")
                    put(ptr, node)
                    respond()
                match(enabled)
                until("drm_of_find_possible_crtcs")
                respond(1)
                self.assertEqual(until("drm_encoder_init")[:2], (drm, encoder))
                respond()
                self.assertEqual(until("drm_panel_bridge_add_typed")[:2], (panel, 7))
                respond(bridge)
                until("drm_panel_put")
                respond()
                self.assertEqual(until("drm_bridge_attach"), (encoder, bridge, 0))
                respond()
                until("drm_bridge_connector_init")
                respond(0x13800)
                until("pm_runtime_enable")
                respond()
                self.assertEqual(until()[0], 0)
                self.assertEqual((word(lvds + 24), word(lvds + 28), word(lvds + 36)), (1, fmt, 0))

                put(state + 304, 0, 0xffffffff, 0)
                start("rockchip_lvds_encoder_atomic_check", encoder, state, 0)
                match(enabled)
                self.assertEqual(until()[0], 0)
                self.assertEqual((word(state + 304), word(state + 308), word(state + 312)),
                                 (7, 0, 6 if enabled else 0))
                start("rk312x_lvds_encoder_enable", encoder)
                self.assertEqual(until("__pm_runtime_resume")[0], dev)
                respond()
                match(enabled)
                mode = (0x03c103c1, 0x03c10340) if enabled else (0x02400240, 0x02400240)
                # Replay the GRF upper-half write enables, including probe MSBSEL.
                words = [0, 0xffff, 0x0081, 0xa53a]
                result = [initial | 8 for initial in words]
                for mask, value in (mode, (0x60006, 0x60000 | fmt << 1)):
                    self.assertEqual(until("regmap_update_bits_base"), (grf, 0x150, mask))
                    self.assertEqual(vm.reg_read(R3), value)
                    bits = value >> 16
                    result = [(old & ~bits) | (value & bits) for old in result]
                    respond()
                for initial, actual in zip(words, result):
                    expected = ((initial & ~0x03cf) | 0x034c if enabled else initial | 0x024e)
                    self.assertEqual(actual, expected)
                until()

                # Skip power and DMA setup between mutex_lock and vblank.
                # Preserve the prologue's vtotal spill across that gap.
                start("vop_crtc_atomic_enable", vop, atomic)
                until("mutex_lock")
                code = symbols["vop_crtc_atomic_enable"]
                self.assertEqual(word(code + 0x218), 0xe58da00c)
                self.assertEqual(word(code + 0x404), 0xe59b053c)
                put(vm.reg_read(SP) + 12, vm.reg_read(R10))
                vm.reg_write(PC, code + 0x404)
                initial = 0xa000080f if not enabled else 0xa000000f
                put(shadow + 4, initial | 0xf0)
                put(shadow + 0x2c, 1 << 10)  # preserve AXI MMU enable
                writes.clear()

                def skip_unused():
                    until("__drm_dev_dbg")
                    respond()

                skip_unused()  # mipi_dual_channel_en
                skip_unused()  # pre_dither_down
                if enabled:
                    match(True)
                skip_unused()  # hpost_st_end
                skip_unused()  # vpost_st_end
                self.assertEqual(until("clk_set_rate")[1], 39600000)
                colors = ([0xa800000f, 0xa800040f, 0xa8000c0f, 0xa8000c00]
                          if enabled else [0xa000000f, 0xa0000000])
                # DSP_CTRL0, LVDS polarity and gate, dither, P888, timings, line flag.
                expected = [(4, initial), (0x2c, 0x08000400), (0x2c, 0x0c000400)]
                expected.extend((4, value) for value in colors)
                expected.extend([(0x6c, 1152 << 16 | 10), (0x70, 110 << 16 | 1134),
                                 (0x74, 616 << 16 | 2), (0x78, 10 << 16 | 610), (0x10, 610 << 12)])
                self.assertEqual(writes, [(offset, 4, value) for offset, value in expected])
                for offset, value in dict(expected).items():
                    self.assertEqual((word(shadow + offset), word(regs + offset)), (value, value))

    @unittest.skipUnless(os.getenv("PANEL_BUILD"), "requires ARM SD build and Unicorn")
    def test_lvds_connector(self):
        """Exercise the linked DRM mode conversion and LVDS connector update."""
        import struct
        build = Path(os.environ["PANEL_BUILD"])
        tree = build / "rk3126-midb147pce51-sd.dtb"
        vm, symbols = arm_image(build)
        panel, connector, copy, node = 0x10000, 0x11000, 0x12000, 0x13000
        # Linux 7.3.9 ARM32 panel_lvds embeds dmode at +68 and bus_flags at +180.
        dmode = panel + 68

        start, until, respond = self.arm_calls(vm, symbols)
        self.read_panel_mode(vm, tree, panel, node, start, until, respond)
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
        # Resolve all four PHY clock IDs and exercise the real ARM gate helpers
        # on a synthetic, unlocked clk_gate with memory in place of CRU MMIO.
        start, until, respond = self.arm_calls(vm, symbols)
        gate_hw = 0x15000
        for ident, name, addr, bit in ((148, b"clk_mipi_24m", 0xd8, 15),
                                       (370, b"pclk_mipiphy", 0xe4, 0),
                                       (325, b"pclk_mipi", 0xf4, 6),
                                       (469, b"hclk_vio_h2p", 0xf4, 5)):
            entry, = [row for row in rows if row[0] == ident]
            self.assertEqual((string(entry[2]), entry[12], entry[13]), (name, addr, 0x300 | bit))
            target = 0x16000 + addr
            vm.mem_write(gate_hw + 12, struct.pack("<III", target, entry[13], 0))
            for func, mask in (("clk_gate_enable", 0x10000), ("clk_gate_disable", 0x10001)):
                start(func, gate_hw)
                until("arm_heavy_mb")
                respond()
                until()
                self.assertEqual(int.from_bytes(vm.mem_read(target, 4), "little"), mask << bit)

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
