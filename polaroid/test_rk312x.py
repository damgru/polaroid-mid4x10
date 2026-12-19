"""Offline checks for physical Rockchip kernel outputs."""

from pathlib import Path
import subprocess
import tempfile
import unittest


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

    def test_reject_incomplete_or_unrelated_symbols(self):
        self.verify("linked", "System.map")
        rows = [f"c0000000 {kind} {symbol}\n" for symbol, kind in zip(SYMBOLS, "ttTT")]
        self.symbols.write_text("".join(rows))
        self.verify("linked")
        for symbol in SYMBOLS:
            with self.subTest(symbol=symbol):
                self.symbols.write_text("".join(rows).replace(symbol, symbol + "_unrelated"))
                self.verify("linked", symbol)


if __name__ == "__main__":
    unittest.main()
