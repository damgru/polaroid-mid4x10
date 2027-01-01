"""Offline checks for physical Rockchip kernel outputs."""

import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest


from check_radio import cells
from check_stock import check_board, read_local


KERNEL = Path(__file__).with_name("kernel")
SCRIPT = KERNEL / "check-rk312x.sh"
CONFIG = ("COMMON_CLK_ROCKCHIP", "CLK_RK312X", "RESET_CONTROLLER")
SYMBOLS = ("rk3126_clk_init", "rk3128_clk_init", "rockchip_register_softrst_lut",
           "rockchip_register_restart_notifier")


class Rk312xTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.out = Path(directory.name)
        self.config = self.out / ".config"
        self.symbols = self.out / "System.map"
        self.options = "".join(f"CONFIG_{value}=y\n" for value in CONFIG)
        self.config.write_text(self.options)

    def verify(self, stage, missing=None):
        result = subprocess.run([SCRIPT, stage, self.out], text=True, capture_output=True)
        if missing is None:
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(missing, result.stderr)

    def test_require_builtins_before_compiling(self):
        self.verify("config")
        for value in CONFIG:
            with self.subTest(value=value):
                required = f"CONFIG_{value}=y"
                self.config.write_text(self.options.replace(required, f"CONFIG_{value}=m"))
                self.verify("config", required)

    def test_optee_rng_requires_a_single_builtin_backend(self):
        options = self.options + "CONFIG_HW_RANDOM=y\nCONFIG_OPTEE=y\nCONFIG_TEE=y\nCONFIG_HW_RANDOM_OPTEE=y\n"
        self.config.write_text(options)
        self.verify("config")
        rng = ("optee_rng_probe", "optee_rng_read", "devm_hwrng_register")
        rows = "".join(f"c0000000 t {name}\n" for name in SYMBOLS + rng)
        self.symbols.write_text(rows)
        self.verify("linked")
        for symbol in rng:
            self.symbols.write_text(rows.replace(symbol, symbol + "_unrelated"))
            self.verify("linked", symbol)
        for option in ("TEE", "OPTEE", "HW_RANDOM"):
            self.config.write_text(options.replace(f"CONFIG_{option}=y", f"CONFIG_{option}=m"))
            self.verify("config", option)
        for extra in ("VIRTIO=m", "ROCKCHIP=y"):
            self.config.write_text(options + "CONFIG_HW_RANDOM_" + extra + "\n")
            self.verify("config", "additional RNG backend")

    def test_android_needs_arm_jit_and_slub_patches(self):
        options = ("BPF_JIT_ALWAYS_ON", "ARM_V7_SLUB_CMPXCHG64", "HAVE_ALIGNED_STRUCT_PAGE")
        jit = ("jit_add32", "jit_add64", "jit_fetch_add64", "jit_xchg64", "jit_cmpxchg64")
        config = self.options + "".join(f"CONFIG_{value}=y\n" for value in options)
        rows = "".join(f"c0000000 t {name}\n" for name in SYMBOLS + jit)
        self.symbols.write_text(rows)
        for option in options:
            self.config.write_text(config.replace(f"CONFIG_{option}=y", ""))
            self.verify("linked")
            self.verify("android", option)
        self.config.write_text(config)
        self.verify("android")
        for symbol in jit:
            self.symbols.write_text(rows.replace(symbol + "\n", symbol + "_unrelated\n"))
            self.verify("linked")
            self.verify("android", symbol)

    def test_android_network_requires_backports_and_logging(self):
        options = ("BPF_JIT_ALWAYS_ON", "ARM_V7_SLUB_CMPXCHG64", "HAVE_ALIGNED_STRUCT_PAGE",
                   "NETFILTER_XT_TARGET_IDLETIMER", "NETFILTER_XT_MATCH_QUOTA")
        functions = SYMBOLS + ("jit_add32", "jit_add64", "jit_fetch_add64", "jit_xchg64",
                               "jit_cmpxchg64", "idletimer_event", "quota_mt2")
        config = self.options + "".join(f"CONFIG_{value}=y\n" for value in options)
        rows = "".join(f"c0000000 t {name}\n" for name in functions) + "c1000000 d qlog_nl_event\n"
        self.symbols.write_text(rows)
        for option in options:
            self.config.write_text(config.replace(f"CONFIG_{option}=y", f"CONFIG_{option}=m"))
            self.verify("android-network", option)
        self.config.write_text(config)
        self.verify("android-network")
        for symbol in ("idletimer_event", "quota_mt2", "qlog_nl_event"):
            self.symbols.write_text(rows.replace(symbol, symbol + "_unrelated"))
            self.verify("android")
            self.verify("android-network", symbol)
        self.symbols.write_text(rows.replace(" d qlog", " t qlog"))
        self.verify("android-network", "qlog_nl_event")

    def test_reject_incomplete_or_unrelated_symbols(self):
        self.verify("linked", "System.map")
        rows = [f"c0000000 {kind} {symbol}\n" for symbol, kind in zip(SYMBOLS, "ttTT")]
        self.symbols.write_text("".join(rows))
        self.verify("linked")
        for symbol in SYMBOLS:
            with self.subTest(symbol=symbol):
                self.symbols.write_text("".join(rows).replace(symbol, symbol + "_unrelated"))
                self.verify("linked", symbol)


@unittest.skipUnless(os.getenv("PROBE_BUILD") and os.getenv("STOCK_DTB"),
                     "requires the storage-free kernel output and original board DTB")
class ProbeBoardTest(unittest.TestCase):
    def setUp(self):
        self.build = Path(os.environ["PROBE_BUILD"])
        self.probe = self.build / "rk3126-midb147pce51-probe.dtb"
        self.stock = Path(os.environ["STOCK_DTB"])
        check_board(read_local(self.stock, 1 << 20))

    def test_linked_peripherals_and_storage_exclusion(self):
        subprocess.run([SCRIPT, "linked", self.build], check=True)
        config = set((self.build / ".config").read_text().splitlines())
        for option in ("BLOCK", "MTD", "MMC", "MODULES"):
            self.assertIn(f"# CONFIG_{option} is not set", config)
        for address in ("10214000", "10218000", "1021c000"):
            self.assertEqual(subprocess.check_output(
                ["fdtget", self.probe, "/mmc@" + address, "status"]).strip(), b"disabled")
        symbols = {line.split()[-1] for line in (self.build / "System.map").read_text().splitlines()
                   if re.search(" [tT] ", line)}
        for name in ("gic_of_init", "arch_timer_of_init", "rk_timer_init", "of_fixed_clk_setup",
                     "rockchip_pinctrl_probe", "rockchip_gpio_probe", "dw8250_probe",
                     "serial8250_console_setup", "rockchip_usb2phy_probe", "dwc2_driver_probe",
                     "acm_bind", "gserial_init", "gs_console_init"):
            self.assertIn(name, symbols)

    def test_wait_probe_console(self):
        from check_sd_routing import check_console
        from pack_probe import wait_tree
        original = self.probe.read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            dt = Path(tmp) / "probe.dtb"
            dt.write_bytes(wait_tree(original))
            check_console(dt)
            trust = "/reserved-memory/optee@68400000"
            self.assertEqual(cells(dt, trust, "reg"), (0x68400000, 0x1000000))
            self.assertEqual(cells(dt, trust, "no-map"), ())
            for node in ("serial@20068000", "mmc@10214000", "mmc@10218000", "mmc@1021c000"):
                self.assertEqual(subprocess.check_output(
                    ["fdtget", dt, "/" + node, "status"]).strip(), b"disabled")
            self.assertEqual(subprocess.check_output(
                ["fdtget", dt, "/usb@10180000", "status"]).strip(), b"okay")
            dt.write_bytes(original)
            subprocess.run(["fdtput", "-ts", dt, "/timer@20044040", "status", "okay"], check=True)
            with self.assertRaisesRegex(ValueError, "timer routing"):
                wait_tree(dt.read_bytes())
            dt.write_bytes(original)
            subprocess.run(["fdtput", "-ts", dt, "/usb@10180000", "status", "disabled"], check=True)
            with self.assertRaisesRegex(ValueError, "USB peripheral"):
                wait_tree(dt.read_bytes())
        self.assertEqual(self.probe.read_bytes(), original)

    def test_clock_tree_and_stock_interrupts(self):
        dt, stock = self.probe, self.stock
        uart, usb = "/serial@20068000", "/usb@10180000"
        phy = "/syscon@20008000/usb2phy@17c"
        ctrl = "/clock-controller@20000000"
        cru, = cells(dt, ctrl, "phandle")
        self.assertEqual(cells(dt, ctrl, "clocks"), cells(dt, "/oscillator", "phandle"))
        self.assertEqual(cells(dt, "/oscillator", "clock-frequency"), (24000000,))
        self.assertEqual(cells(dt, "/", "interrupt-parent"),
                         cells(dt, "/interrupt-controller@10139000", "phandle"))
        for node, irq in ((usb, 10), (uart, 22), ("/timer@20044000", 28)):
            self.assertEqual(cells(dt, node, "reg"), cells(stock, node, "reg"))
            self.assertEqual(cells(dt, node, "interrupts"), (0, irq, 4))
            self.assertEqual(cells(stock, node, "interrupts"), (0, irq, 4))
        for key in ("reg-io-width", "reg-shift", "clock-frequency"):
            self.assertEqual(cells(dt, uart, key), cells(stock, uart, key))
        self.assertEqual(cells(dt, usb, "phys"), cells(dt, phy + "/otg-port", "phandle"))
        self.assertEqual(cells(dt, phy + "/otg-port", "interrupts")[:3],
                         cells(stock, "/dwc-control-usb@20008000", "interrupts"))
        header = self.build / "source/include/dt-bindings/clock/rk3128-cru.h"
        ids = {key: int(value) for key, value in re.findall(r"#define\s+(\w+)\s+(\d+)", header.read_text())}
        clocks = {uart: ("SCLK_UART2", "PCLK_UART2"), usb: ("HCLK_OTG",),
                  phy: ("SCLK_OTGPHY0",), "/pinctrl/gpio@20080000": ("PCLK_GPIO1",)}
        for index in range(6):
            timer = f"/timer@{0x20044000 + 32 * index:x}"
            status = subprocess.check_output(["fdtget", "-d", "okay", dt, timer, "status"]).strip()
            self.assertEqual(status, b"okay" if index < 2 else b"disabled", timer)
            clocks[timer] = ("PCLK_TIMER", f"SCLK_TIMER{index}")
        for node, names in clocks.items():
            expected = tuple(cell for name in names for cell in (cru, ids[name]))
            self.assertEqual(cells(dt, node, "clocks"), expected, node)
        self.assertEqual(cells(dt, phy, "assigned-clock-parents"), cells(dt, phy, "phandle"))
        self.assertEqual(cells(dt, phy, "assigned-clocks"), (cru, ids["SCLK_USB480M"]))


if __name__ == "__main__":
    unittest.main()
