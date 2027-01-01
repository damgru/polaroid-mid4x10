"""Compare the camera graph with private board data and public source checkouts."""
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

from check_radio import cells


class CameraTest(unittest.TestCase):
    @unittest.skipUnless(os.getenv("CAMERA_DTB") and os.getenv("STOCK_DTB"), "requires both trees")
    def test_powerdown(self):
        old, new = (Path(os.environ[key]) for key in ("STOCK_DTB", "CAMERA_DTB"))
        gpio = "/camera-gpio"
        self.assertEqual(subprocess.check_output(["fdtget", new, gpio, "status"]), b"disabled\n")
        self.assertEqual(cells(new, gpio, "pmic"), cells(new, "/i2c@20072000/pmic@34", "phandle"))
        self.assertEqual(cells(new, gpio, "#gpio-cells"), (2,))
        for model, addr in (("gc0329", "31"), ("gc2145", "3c")):
            vendor = "/rk3126_cif_sensor/" + model
            selector, = cells(old, vendor, "rockchip,axp_powerdown")
            high, = cells(old, vendor, "pwdn_active")
            self.assertEqual(cells(new, "/i2c@20072000/camera@" + addr, "powerdown-gpios"),
                             cells(new, gpio, "phandle") + (selector - 1, 1 - high))

    @unittest.skipUnless(os.getenv("CAMERA_DTB") and os.getenv("STOCK_DTB"), "requires both trees")
    def test_graph(self):
        old, new = (Path(os.environ[key]) for key in ("STOCK_DTB", "CAMERA_DTB"))
        host = "/video-capture@1010a000"
        names = subprocess.check_output(["fdtget", new, host, "clock-names"]).split()
        self.assertIn(names, ([b"aclk", b"hclk"], [b"aclk", b"hclk", b"pclk"]))
        clocks = cells(new, host, "clocks")
        self.assertEqual(clocks[::2], (clocks[0],) * len(names))
        self.assertEqual(clocks[1::2], (198, 470, 371)[:len(names)])
        for key in ("reg", "interrupts"):
            self.assertEqual(cells(old, "/cif@1010a000", key), cells(new, host, key))
        for node in (host, "/i2c@20072000/camera@31", "/i2c@20072000/camera@3c"):
            self.assertEqual(subprocess.check_output(["fdtget", new, node, "status"]), b"disabled\n")
        for model, addr, front in (("gc0329", 0x31, 1), ("gc2145", 0x3c, 0)):
            vendor = "/rk3126_cif_sensor/" + model
            node = f"/i2c@20072000/camera@{addr:x}"
            self.assertEqual(cells(old, vendor, "i2c_add"), (2 * addr,))
            self.assertEqual(cells(new, node, "reg"), (addr,))
            self.assertEqual(cells(old, vendor, "i2c_chl"), (0,))
            self.assertEqual(cells(old, vendor, "cif_chl"), (0,))
            self.assertEqual(cells(old, vendor, "is_front"), (front,))
            self.assertEqual(cells(new, node, "orientation"), (1 - front,))
            self.assertEqual(cells(old, vendor, "orientation"), cells(new, node, "rotation"))
            self.assertEqual(cells(old, vendor, "rockchip,axp_powerdown"), (2 - front,))
            self.assertEqual(cells(old, vendor, "pwdn_active"), (1,))
            self.assertEqual(cells(old, vendor, "mclk_rate"), (24,))
        a = host + "/port/endpoint"
        b = "/i2c@20072000/camera@31/port/endpoint"
        for source, target in ((a, b), (b, a)):
            self.assertEqual(cells(new, source, "remote-endpoint"), cells(new, target, "phandle"))
            for key, value in (("bus-width", 8), ("hsync-active", 1), ("vsync-active", 1), ("pclk-sample", 1)):
                self.assertEqual(cells(new, source, key), (value,))

    @unittest.skipUnless(os.getenv("STOCK_DTB"), "requires vendor tree")
    def test_clock_mux(self):
        old = Path(os.environ["STOCK_DTB"])
        bank = "/clocks/clock_regs/clk_sel_cons/sel-con@00b8"
        mux = bank + "/clk_cif_out_mux"
        oscillator = "/clocks/fixed_rate_cons/xin24m"
        self.assertEqual(cells(old, bank, "reg"), (0x44 + 29 * 4, 4))
        self.assertEqual(cells(old, mux, "rockchip,bits"), (7, 1))
        self.assertEqual(cells(old, mux, "clocks"),
                         cells(old, bank + "/clk_cif_pll_mux", "phandle") + cells(old, oscillator, "phandle"))
        self.assertEqual(cells(old, oscillator, "clock-frequency"), (24000000,))
        self.assertEqual(cells(old, bank + "/clk_cif_out_div", "rockchip,bits"), (2, 5))
        patch = (Path(__file__).parent / "kernel/mid4x10-cif-clock.patch").read_text()
        self.assertIn('"sclk_cif_src", "xin24m"', patch)
        self.assertIn('+\t\t\tRK2928_CLKSEL_CON(29), 7, 1, MFLAGS)', patch)

        self.assertEqual(cells(old, bank + "/clk_cif_out_div", "clocks"), cells(old, mux, "phandle"))
        sel = "/clocks/clock_regs/clk_sel_cons/sel-con@"
        shared = sel + "0078/clk_uart2_pll_mux"
        self.assertEqual(cells(old, sel + "0078", "reg"), (0x78, 4))
        self.assertEqual(cells(old, shared, "rockchip,bits"), (14, 2))
        self.assertEqual(cells(old, sel + "007c/clk_uart1_div", "clocks"), cells(old, shared, "phandle"))
        gate = "/clocks/clock_regs/clk_gate_cons/gate-clk@00dc"
        self.assertEqual(cells(old, gate, "reg"), (0xdc, 4))
        self.assertEqual(cells(old, gate, "clocks")[3:4],
                         cells(old, "/clocks/fixed_rate_cons/pclkin_cif", "phandle"))
        self.assertEqual(cells(old, "/clocks/fixed_factor_cons/pclkin_cif_inv", "clocks"),
                         cells(old, gate, "phandle") + (3,))
        pixel = sel + "00bc/clk_cif0_in_mux"
        self.assertEqual(cells(old, pixel, "rockchip,bits"), (7, 1))
        self.assertEqual(cells(old, pixel, "clocks"),
                         cells(old, "/clocks/fixed_rate_cons/pclkin_cif", "phandle")
                         + cells(old, "/clocks/fixed_factor_cons/pclkin_cif_inv", "phandle"))

    @unittest.skipUnless(os.getenv("CAMERA_KERNEL"), "requires Linux 7.3.9 source")
    def test_clock_writes(self):
        kernel = Path(os.environ["CAMERA_KERNEL"])
        clocks = kernel / "drivers/clk"
        rockchip = (clocks / "rockchip/clk.h").read_text()
        provider = (kernel / "include/linux/clk-provider.h").read_text()
        mux = (clocks / "clk-mux.c").read_text()
        gate = (clocks / "clk-gate.c").read_text()
        inv = (clocks / "rockchip/clk-inverter.c").read_text()
        div = (clocks / "clk-divider.c").read_text()
        files = Path(__file__).resolve().parent / "kernel"
        driver = Path("drivers/clk/rockchip/clk-rk3128.c")

        def section(source, start, end):
            first = source.index(start)
            return source[first:source.index(end, first) + len(end)] + "\n"

        def macro(source, name):
            return section(source, "#define " + name, "\n")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / driver
            target.parent.mkdir(parents=True)
            target.write_bytes((kernel / driver).read_bytes())
            binding = Path("include/dt-bindings/clock/rk3128-cru.h")
            (root / binding).parent.mkdir(parents=True)
            (root / binding).write_bytes((kernel / binding).read_bytes())
            pixel = ["git", "apply", "--unidiff-zero", files / "mid4x10-cif-pixel.patch"]
            if subprocess.run([*pixel, "--reverse", "--check"], cwd=root, capture_output=True).returncode == 0:
                subprocess.run([*pixel, "--reverse"], cwd=root, check=True)
            apply = ["git", "apply", "--unidiff-zero", files / "mid4x10-cif-clock.patch"]
            # Accept a clean export or a copy already carrying this exact change.
            if subprocess.run([*apply, "--reverse", "--check"], cwd=root, capture_output=True).returncode == 0:
                subprocess.run([*apply, "--reverse"], cwd=root, check=True)
            for patched in (False, True):
                if patched:
                    subprocess.run(apply, cwd=root, check=True)
                    subprocess.run(pixel, cwd=root, check=True)
                source = target.read_text()
                parts = [(root / binding).read_text()]
                for name in ("clk_div_table", "clk_mux", "clk_divider"):
                    parts.append(section(provider, "struct " + name + " {", "\n};"))
                parts.extend(line for line in provider.splitlines()
                             if line.startswith(("#define CLK_DIVIDER_", "#define CLK_MUX_", "#define CLK_GATE_")))
                for name in ("clk_div_mask(", "to_clk_mux(", "to_clk_divider("):
                    parts.append(macro(provider, name))
                for name in ("enum rockchip_grf_type", "enum rockchip_clk_branch_type", "struct rockchip_clk_branch"):
                    parts.append(section(rockchip, name + " {", "\n};"))
                for name in ("PNAME(", "RK2928_CLKSEL_CON(", "RK2928_CLKGATE_CON("):
                    parts.append(macro(rockchip, name))
                for name in ("MUX", "DIV", "COMPOSITE_NOMUX", "COMPOSITE_NODIV"):
                    parts.append(section(rockchip, "#define " + name + "(", "\n\t}"))
                for name in ("MFLAGS", "DFLAGS", "GFLAGS"):
                    parts.append(macro(source, name))
                for name in ("mux_clk_cif_out_src_p", "mux_pll_src_4plls_p"):
                    parts.append(section(source, "PNAME(" + name + ")", ";"))
                for var, start in (("cif_mux", "MUX(SCLK_CIF_OUT_SRC,"),
                                   ("cif_div", "DIV(SCLK_CIF_OUT,"),
                                   ("cif_pll", "COMPOSITE_NODIV(SCLK_CIF_SRC,"),
                                   ("uart_mux", 'MUX(0, "uart12_src",'),
                                   ("uart1", 'COMPOSITE_NOMUX(0, "uart1_src",')):
                    branch = section(source, start, "),\n").strip().removesuffix(",")
                    parts.append(f"static struct rockchip_clk_branch {var} = {branch};")
                for name in ("static inline u32 clk_mux_readl", "static inline void clk_mux_writel",
                             "int clk_mux_val_to_index", "unsigned int clk_mux_index_to_val",
                             "static u8 clk_mux_get_parent", "static int clk_mux_set_parent"):
                    parts.append(section(mux, name + "(", "\n}"))
                for name in ("static inline u32 clk_div_readl", "static inline void clk_div_writel",
                             "static unsigned int _get_table_val", "static unsigned int _get_val",
                             "static bool _is_valid_table_div", "static bool _is_valid_div",
                             "int divider_get_val", "static int clk_divider_set_rate"):
                    parts.append(section(div, name + "(", "\n}"))
                if patched:
                    parts.extend([macro(provider, "CLK_IGNORE_UNUSED"),
                                  section(provider, "struct clk_gate {", "\n};"),
                                  macro(provider, "to_clk_gate("),
                                  section(rockchip, "#define HIWORD_UPDATE(", "\n\n"),
                                  macro(rockchip, "ROCKCHIP_INVERTER_HIWORD_MASK"),
                                  section(inv, "struct rockchip_inv_clock {", "\n};"),
                                  macro(inv, "to_inv_clock("), macro(inv, "INVERTER_MASK")])
                    for name, var, start in (("GATE", "pixel_gate", 'GATE(0, "pclkin_cif",'),
                                              ("INVERTER", "pixel_inv", "INVERTER(PCLK_CIF,")):
                        parts.append(section(rockchip, "#define " + name + "(", "\n\t}"))
                        branch = section(source, start, "),\n").strip().removesuffix(",")
                        parts.append(f"static struct rockchip_clk_branch {var} = {branch};")
                    parts.append(section(gate, "static inline u32 clk_gate_readl", "EXPORT_SYMBOL_GPL(clk_gate_is_enabled);")
                                 .replace("EXPORT_SYMBOL_GPL(clk_gate_is_enabled);", ""))
                    parts.append(section(inv, "static int rockchip_inv_get_phase", "static const struct clk_ops")
                                 .split("static const struct clk_ops")[0])
                (root / "clock.inc").write_text("\n".join(parts))
                subprocess.run(["cc", "-std=gnu11", "-O1", "-Wall", "-Werror", "-I", root,
                                f"-DTEST_PIXEL={int(patched)}", files / "test_cif_clock.c", "-o", root / "clock"], check=True)
                result = subprocess.run([root / "clock"], cwd=root, capture_output=True)
                self.assertEqual(result.returncode, 0 if patched else 2, result.stderr)
                self.assertEqual(result.stdout, b"PASS CIF and UART12 isolated\n" if patched
                                 else b"CIF overwrote UART12\n")

    @unittest.skipUnless(os.getenv("LEGACY_CIF") and os.getenv("CAMERA_KERNEL"), "requires CIF sources")
    def test_parallel_registers(self):
        legacy = Path(os.environ["LEGACY_CIF"]).read_text(encoding="latin-1")
        chip = legacy.split('strstr(rockchip_name,"3126")', 1)[1].split("} else", 1)[0]
        self.assertIn("CRU_PCLK_REG30 = 0xbc;", chip)
        self.assertIn("ENANABLE_INVERT_PCLK_CIF0 = ((0x1<<23)|(0x1<<7));", chip)
        self.assertIn("DISABLE_INVERT_PCLK_CIF0  = ((0x1<<23)|(0x0<<7));", chip)
        source = Path(os.environ["CAMERA_KERNEL"]) / "drivers/media/platform/rockchip/rkcif"
        modern = (source / "rkcif-capture-dvp.c").read_text()
        table = modern.split("rkcif_px30_vip_dvp_match_data = {")[1].split("};")[0]
        regs = re.findall(r"\[RKCIF_DVP_(\w+)\] = (0x[0-9a-f]+)", table)
        self.assertEqual(len(regs), 15)
        for key, value in regs:
            match = re.search(r"#define\s+CIF_CIF_" + key + r"\s+(0x[0-9a-f]+)", legacy)
            self.assertIsNotNone(match, key)
            self.assertEqual(int(match[1], 16), int(value, 16), key)
