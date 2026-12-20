"""Compare a private factory time_in_state snapshot with RK312x clock tables."""
import argparse
from pathlib import Path
import re

from check_radio import cells
from check_stock import check_board, read_local, require


KHZ = (216000, 408000, 600000, 696000, 816000, 1008000, 1200000)


def compare(stats, points, oscillator, driver):
    require(points[::2] == KHZ and len(points) == 2 * len(KHZ), "Unexpected stock CPU table")
    require(oscillator == (24000000,), "Unexpected input clock")
    rows = stats.splitlines()
    require(len(rows) == len(KHZ), "Incomplete time_in_state")
    for row, khz in zip(rows, KHZ, strict=True):
        match = re.fullmatch(rb"([0-9]+)\s+([0-9]+)\s*", row)
        require(match and int(match[1]) == khz and int(match[2]) > 0,
                f"Missing factory residency at {khz} kHz")
        hz = khz * 1000
        require(re.search(rf"^\s*RK3128_CPUCLK_RATE\({hz},", driver, re.M),
                f"Missing ARM clock rate {hz}")
        pll = re.findall(rf"^\s*RK3036_PLL_RATE\({hz},\s*([0-9, ]+)\)", driver, re.M)
        require(len(pll) == 1, f"Expected one PLL entry for {hz}")
        ref, fb, post1, post2, integer, frac = map(int, pll[0].split(","))
        require(min(ref, fb, post1, post2) > 0 and integer == 1 and frac == 0 and
                oscillator[0] * fb == hz * ref * post1 * post2, f"PLL mismatch at {hz}")


def check(stock, stats, linux):
    check_board(read_local(stock, 1024 * 1024))
    points = cells(stock, "/dvfs/vd_arm/pd_core/clk_core", "operating-points")
    oscillator = cells(stock, "/clocks/fixed_rate_cons/xin24m", "clock-frequency")
    driver = linux / "drivers/clk/rockchip/clk-rk3128.c"
    compare(read_local(stats, 4096), points, oscillator, driver.read_text())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stock", type=Path)
    parser.add_argument("stats", type=Path)
    parser.add_argument("linux", type=Path)
    args = parser.parse_args()
    check(args.stock, args.stats, args.linux)
    print("Seven factory CPU frequencies match ARM and PLL tables. Voltage control untested.")
