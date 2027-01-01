"""Exercise the camera serial protocol with in-memory synthetic RGB frames."""
from pathlib import Path
import struct
import unittest
import zlib

from ram.camera_preview_png import preview_png


def records(data, step=256):
    lines = [b"CIF RGB %d %s\r\n" % (i, data[i:i + step].hex().encode())
             for i in range(0, len(data), step)]
    return lines + [b"CIF RGB end %d\r\n" % len(data)]


class CameraPreviewTest(unittest.TestCase):
    rows = [bytes((y % 256, 83, 171)) * 1024 for y in range(600)]
    rgb = b"".join(rows)
    compressed = zlib.compress(rgb)

    def test_published_nv16m_writeback(self):
        # The last simulated exposure uses slot 1 and vertical 4:2:2
        # chroma averaging. Compute full-range BT.601 independently of libyuv.
        png = Path(__file__).with_name("gallery").joinpath("camera-preview.png").read_bytes()
        length, = struct.unpack_from(">I", png, 33)
        pixels = zlib.decompress(png[41:41 + length])
        self.assertEqual(len(pixels), 600 * 3073)
        for row in range(600):
            line = pixels[row * 3073:(row + 1) * 3073]
            y = row - 60
            if not 0 <= y < 480:
                self.assertFalse(any(line))
                continue
            self.assertFalse(any(line[:1 + 192 * 3]) or any(line[-192 * 3:]))
            top = (65 + (y & ~1)) & 255
            u = (top + ((top + 1) & 255) + 1) // 2 - 128
            for x in range(640):
                luma = (x + y + 1) & 255
                v = ((193 + (x | 1)) & 255) - 128
                rgb = (luma + 1.402 * v, luma - 0.344136 * u - 0.714136 * v, luma + 1.772 * u)
                for channel, value in enumerate(rgb):
                    actual = line[1 + (192 + x) * 3 + channel]
                    if abs(actual - max(0, min(255, round(value)))) > 1:
                        self.fail(f"unexpected RGB channel {channel} at VGA pixel ({x}, {y})")

    def test_lossless_rows(self):
        for step in (1, 256):
            log = b"boot\r\n" + b"".join(records(self.compressed, step)) + b"done\r\n"
            png = preview_png(log)
            self.assertEqual(preview_png(log.replace(b"\r\n", b"\n")), png)
            self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(struct.unpack_from(">IIBB", png, 16), (1024, 600, 8, 2))
            self.assertEqual(png[37:41], b"IDAT")
            length, = struct.unpack_from(">I", png, 33)
            self.assertEqual(zlib.decompress(png[41:41 + length]),
                             b"".join(b"\0" + row for row in self.rows))

    def test_missing_duplicate_or_misordered(self):
        first, second, *rest = records(self.compressed)
        lines = [first, second, *rest]
        for case in ([], [b"CIF RGB end 0\r\n"], lines[1:], [first, *rest],
                     [second, first, *rest], [first, *lines], lines[:-1],
                     [*lines, lines[-1]], [*lines, first], [*lines[:-1], b"CIF RGB end 1\r\n"]):
            with self.assertRaises(ValueError):
                preview_png(b"".join(case))

    def test_invalid_framing(self):
        log = b"".join(records(self.compressed))
        for bad in (b"CIF RGB 0 \r\n", b"CIF RGB 0 a\r\n", b"CIF RGB 0 zz\r\n",
                    b"CIF RGB 0 FF\r\n", b"CIF RGB 0 00\r\r\n", b"CIF RGB 0 00"):
            with self.assertRaises(ValueError):
                preview_png(bad + log)
        for bad in (log[:-1], log.upper(), b"".join(records(self.compressed, 257))):
            with self.assertRaises(ValueError):
                preview_png(bad)

    def test_invalid_zlib_or_frame_size(self):
        data = self.compressed
        for bad in (data[:-1], data[:-1] + bytes([data[-1] ^ 1]), data + b"x", data + data,
                    zlib.compress(self.rgb[:-1]), zlib.compress(self.rgb + b"x"),
                    zlib.compress(bytes(len(self.rgb) * 4))):
            with self.assertRaises(ValueError):
                preview_png(b"".join(records(bad)))
