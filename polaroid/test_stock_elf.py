"""Offline stock library checks. No system libraries are executed."""
import os
from pathlib import Path
import re
import struct
import unittest

from recover_stock_apps import BLOCK, debugfs
from stock_elf import AAC, GAP_BYTES, LIBRARIES, gold_table, restore, sections


class TableTest(unittest.TestCase):
    def test_derive_from_relocations_without_reading_got(self):
        layout = {b".got": (0x4000, 0x3000, 24), b".plt": (0x1234, 0, 0),
                  b".dynamic": (0, 0, 8), b".rel.dyn": (0, 8, 8), b".rel.plt": (0, 16, 16)}
        data = struct.pack("<8I", 3, 0x4004, 0x4000, 21, 0x4010, 22, 0x4014, 22)
        self.assertEqual(gold_table(data, layout), bytes(16) + struct.pack("<II", 0x1234, 0x1234))
        for index in (8, 12, 16, 20, 24, 28):
            damaged = bytearray(data)
            damaged[index] ^= 4
            with self.subTest(index=index), self.assertRaisesRegex(ValueError, "relocation"):
                gold_table(damaged, layout)

    def test_reject_unknown_input(self):
        with self.assertRaisesRegex(ValueError, "ARM"):
            sections(bytes(52))
        with self.assertRaisesRegex(ValueError, "length"):
            restore(AAC, bytes(52), bytes(52))
        with self.assertRaisesRegex(ValueError, "donor"):
            restore(AAC, bytes(AAC.length), bytes(AAC.mirror_length))


@unittest.skipUnless(os.getenv("STOCK_SYSTEM"), "private stock image before library recovery")
class StockLibraryTest(unittest.TestCase):
    def test_only_marked_sectors_change(self):
        with Path(os.environ["STOCK_SYSTEM"]).open("rb") as stream:
            for spec in LIBRARIES:
                with self.subTest(name=spec.path):
                    stream.seek(spec.block * BLOCK)
                    source = stream.read(spec.length)
                    stream.seek(spec.mirror * BLOCK)
                    donor = stream.read(spec.mirror_length)
                    result = restore(spec, source, donor)
                    end = spec.gap + GAP_BYTES
                    self.assertTrue(result[:spec.gap] == source[:spec.gap])
                    self.assertTrue(result[end:] == source[end:])
                    self.assertTrue(result[spec.gap:end] == donor[spec.gap:end])
                    with self.assertRaisesRegex(ValueError, "damage"):
                        restore(spec, result, donor)
                    with self.assertRaisesRegex(ValueError, "reconstructed"):
                        restore(spec, b"?" + source[1:], donor)

    def test_other_codecs_without_using_their_got(self):
        image = Path(os.environ["STOCK_SYSTEM"])
        names = re.findall(rb"/libstagefright_soft_([a-z0-9]+)\.so/", debugfs(image, "ls -p /lib"))
        self.assertEqual(len(names), 19)
        for name in names:
            if name == b"aacenc":
                continue
            with self.subTest(codec=name):
                data = debugfs(image, "cat /lib/libstagefright_soft_" + name.decode() + ".so")
                layout = sections(data)
                _, start, size = layout[b".got"]
                masked = data[:start] + bytes(size) + data[start + size:]
                if name in (b"amrwbenc", b"hevcdec"):
                    with self.assertRaisesRegex(ValueError, "relocation"):
                        gold_table(masked, layout)
                else:
                    self.assertTrue(gold_table(masked, layout) == data[start:start + size])
