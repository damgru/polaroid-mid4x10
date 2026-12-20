"""Private matched-image checks and synthetic GPIO mismatches."""
import os
from pathlib import Path
import unittest
from unittest.mock import patch

import check_stock_rtc as rtc
from stock_kernel import kernel_symbols


class RtcTest(unittest.TestCase):
    def test_gpio(self):
        for cells in ((99, 11, 2), (23, 10, 2), (23, 11, 8)):
            with self.subTest(cells=cells), patch.object(rtc, "cells", side_effect=[cells, (23,)]):
                with self.assertRaisesRegex(ValueError, "GPIO or flags"):
                    rtc.verify_tree(None)

    @unittest.skipUnless(all(os.getenv(key) for key in ("STOCK_DTB", "STOCK_BOOT", "STOCK_RECOVERY")),
                         "requires private stock files")
    def test_probe(self):
        dtb, boot, recovery = (Path(os.environ[key]) for key in ("STOCK_DTB", "STOCK_BOOT", "STOCK_RECOVERY"))
        rtc.verify_tree(dtb)
        raw = rtc.decompress(rtc.matched_kernel(dtb, boot, recovery))
        rtc.verify_probe(raw)
        symbols = kernel_symbols(raw)
        _, base = next(symbols)
        probe = next(value for name, value in symbols if name == b"hym8563_probe") - base
        for offset in (0x1a8, 0x1ac, 0x1c0, 0x250, 0x254):
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                bad = bytearray(raw)
                bad[probe + offset] ^= 1
                rtc.verify_probe(bad)
