import struct
import unittest
import zlib

from capture_vkms import BASE, RAM, PAGE, WIDTH, HEIGHT, capture, layout


class VkmsTest(unittest.TestCase):
    def setUp(self):
        self.mem = bytearray(0x10000 + PAGE * HEIGHT)
        self.plane = BASE + 0x400
        self.funcs = BASE + 0x1000
        self.start = 0xf1bc7000
        for offset, value in ((0x400 + 100, self.funcs), (0x400 + 892, BASE + 0x900),
                              (0x900, self.plane), (0x908, BASE + 0x1100),
                              (0x900 + 220, BASE + 0x1200), (0x1200 + 36, self.start),
                              (0x1100 + 96, WIDTH), (0x1100 + 100, HEIGHT),
                              (0x1100 + 56, PAGE), (0x1100 + 48, BASE + 0x1300)):
            self.word(offset, value)
        self.mem[0x1300:0x1304] = b"AB24"
        for row in range(HEIGHT):
            addr = self.start + PAGE * row
            table = 0x9000 + ((addr >> 20) - (self.start >> 20)) * 1024
            self.word(0x4000 + (addr >> 20) * 4, RAM + table + 1)
            page = 0x10000 + (HEIGHT - 1 - row) * PAGE
            self.word(table + ((addr >> 12) & 255) * 4, RAM + page + 2)
            self.mem[page:page + PAGE] = bytes([row % 256, 2, 3, 255]) * WIDTH

    def word(self, offset, value):
        struct.pack_into("<I", self.mem, offset, value)

    def test_scattered_rows(self):
        # Sparse fixture substitutes the size check only.
        class Memory(bytearray):
            def __len__(self):
                return RAM
        memory = Memory(self.mem)
        png = capture(memory, self.funcs)
        rows = zlib.decompress(png[41:-16])
        self.assertEqual(rows, b"".join(b"\0" + bytes([i % 256, 2, 3]) * WIDTH
                                       for i in range(HEIGHT)))
        memory[-1] = 0
        with self.assertRaisesRegex(ValueError, "opaque"):
            capture(memory, self.funcs)
        memory[0x1300:0x1304] = b"XB24"
        self.assertEqual(png, capture(memory, self.funcs))

    def test_wrong_layout(self):
        first = 0x9000 + ((self.start >> 12) & 255) * 4
        for offset, value in ((0x900, 0), (0x1300, 0), (0x1100 + 56, 1),
                              (0x1200 + 36, self.start + 1), (first, 0),
                              (first, RAM + 0x10000 + 2), (first, 0x90000002)):
            with self.subTest(offset=offset, value=value):
                original = self.mem[offset:offset + 4]
                self.word(offset, value)
                with self.assertRaises(ValueError):
                    layout(self.mem, self.plane, self.funcs)
                self.mem[offset:offset + 4] = original
