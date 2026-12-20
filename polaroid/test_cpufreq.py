"""Exercise stock residency and Linux clock coverage without a live device."""
import unittest

from check_cpufreq import compare, KHZ


class CpuFreqTest(unittest.TestCase):
    def test_tables(self):
        points = tuple(n for rate in KHZ for n in (rate, 1150000))
        stats = b"".join(f"{rate} 1\r\n".encode() for rate in KHZ)
        driver = "".join(f"RK3128_CPUCLK_RATE({rate * 1000}, 1, 1),\n"
                         f"RK3036_PLL_RATE({rate * 1000}, 1, {rate // 4000}, 3, 2, 1, 0),\n"
                         for rate in KHZ)
        compare(stats, points, (24000000,), driver)
        for sample, table, source in (
            (stats[:-12], points, driver),
            (stats.replace(b" 1", b" 0"), points, driver),
            (stats.replace(b"216000", b"408000"), points, driver),
            (stats, points[:-1], driver),
            (stats, points, driver.replace("216000000, 1, 54", "216000000, 1, 55")),
            (stats, points, driver.replace("RK3128_CPUCLK_RATE", "OTHER")),
            (stats, points, driver + driver),
        ):
            with self.subTest(sample=sample, table=table, source=source), self.assertRaises(ValueError):
                compare(sample, table, (24000000,), source)
