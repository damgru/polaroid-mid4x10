import os
import unittest
from pathlib import Path
from check_mdns_stamp import END, MDNS, START, read, reconstruct, restore


def flip(data, i):
    return data[:i] + bytes([data[i] ^ 1]) + data[i + 1:]


@unittest.skipUnless(os.getenv("LOADER_SAMPLES") and os.getenv("STOCK_SYSTEM"), "private stock inputs")
class TestStamp(unittest.TestCase):
    def test_candidate(self):
        src, donor, block = read(Path(os.environ["STOCK_SYSTEM"]),
                                 Path(os.environ["LOADER_SAMPLES"]) / "sample-1499816")
        old = restore(MDNS, src, donor)
        new = reconstruct(src, donor, block)
        self.assertEqual(new[:START] + new[END:], old[:START] + old[END:])
        self.assertEqual(new[START:END], src[START:END])
        self.assertEqual(sum(a != b for a, b in zip(old, new)), 9)
        for bad in (block[:-1], block + b"\0", flip(block, START % 4096)):
            with self.assertRaisesRegex(ValueError, "Loader"):
                reconstruct(src, donor, bad)
        with self.assertRaisesRegex(ValueError, "version"):
            reconstruct(flip(src, START), donor, flip(block, START % 4096))
        with self.assertRaisesRegex(ValueError, "donor"):
            reconstruct(src, flip(donor, START), block)
