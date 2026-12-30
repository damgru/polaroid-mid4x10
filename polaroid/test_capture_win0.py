"""Model a live RK3126 scanout with synthetic registers and RAM only."""
import struct
import unittest
import zlib

from capture_win0 import HEIGHT, PAGE, WIDTH, capture, layout


DIR, PT0, PT1 = 0x60100000, 0x60101000, 0x60102000
TOP, BOTTOM = 0x65000000, 0x62000000
SPLIT = 213


class Win0Test(unittest.TestCase):
    def reset_scanout(self):
        self.vop = [0] * 16
        self.vop[0] = 1
        self.vop[8] = (5 << 22) - SPLIT * PAGE
        self.vop[11:15] = [1024, WIDTH, 599 << 16 | 1023, 599 << 16 | 1023]
        self.mmu = [DIR, 1]
        self.tables = {addr: [0] * 1024 for addr in (DIR, PT0, PT1)}
        self.tables[DIR][4:6] = [PT0 | 1, PT1 | 1]
        self.pages = []
        for y in range(HEIGHT):
            addr = TOP + y * PAGE if y < SPLIT else BOTTOM + (y - SPLIT) * PAGE
            self.pages.append(addr)
            iova = self.vop[8] + y * PAGE
            self.tables[PT0 if y < SPLIT else PT1][(iova >> 12) & 1023] = addr | 3
        self.colors = {TOP: b"\x11\x22\x33\xff", BOTTOM: b"\x44\x55\x66\x00"}

    def registers(self):
        return self.vop, self.mmu

    def read(self, addr, size):
        if addr in self.tables:
            self.assertEqual(size, PAGE)
            return struct.pack("<1024I", *self.tables[addr])
        self.assertEqual(size, (SPLIT if addr == TOP else HEIGHT - SPLIT) * PAGE)
        return self.colors[addr] * (size // 4)

    def test_discontinuous_scanout_and_channel_order(self):
        self.reset_scanout()
        for swap in (False, True):
            self.vop[0] = 1 | (swap << 15)
            self.assertEqual(layout(self.registers, self.read), (self.pages, swap))
            png = capture(self.registers, self.read)
            self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(struct.unpack_from(">IIBB", png, 16), (1024, 600, 8, 2))
            pixels = zlib.decompress(png[png.index(b"IDAT") + 4:])
            order = 1 if swap else -1
            rows = [b"\0" + color[:3][::order] * WIDTH for color in self.colors.values()]
            self.assertEqual(pixels, rows[0] * SPLIT + rows[1] * (HEIGHT - SPLIT))

    def test_unsupported_layout(self):
        self.reset_scanout()
        for target, index, value in ((self.vop, 0, 3), (self.vop, 8, 1), (self.vop, 12, 512),
                                     (self.mmu, 1, 5), (self.tables[DIR], 5, PT1),
                                     (self.tables[PT1], 0, BOTTOM | 1),
                                     (self.tables[PT1], 0, TOP | 3),
                                     (self.tables[PT1], 0, DIR | 3)):
            old, target[index] = target[index], value
            with self.subTest(index=index, value=value), self.assertRaises(ValueError):
                layout(self.registers, self.read)
            target[index] = old

    def test_solid_even_with_different_alpha(self):
        self.reset_scanout()
        self.colors[BOTTOM] = self.colors[TOP][:3] + b"\0"
        with self.assertRaisesRegex(ValueError, "solid"):
            capture(self.registers, self.read)

    def test_unstable_frame(self):
        for fault in ("short", "pixels", "mapping", "order"):
            self.reset_scanout()

            def read(addr, size):
                data = self.read(addr, size)
                if addr == TOP:
                    if fault == "short":
                        return data[:-4]
                    if fault == "pixels":
                        self.colors[TOP] = b"\xaa" * 4
                    if fault == "mapping":
                        self.tables[PT1][0] = 0x69000003
                    if fault == "order":
                        self.vop[0] |= 1 << 15
                return data

            with self.subTest(fault=fault), self.assertRaisesRegex(ValueError, "changed"):
                capture(self.registers, read)
