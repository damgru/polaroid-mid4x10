"""Check published ARM captures. Review visible content manually before staging."""
from hashlib import sha256
from pathlib import Path
import re
import struct
import unittest
import zlib

from capture_win0 import HEIGHT, WIDTH


ROOT = Path(__file__).resolve().parents[1]
GALLERY = ROOT / "polaroid/gallery"


class GalleryTest(unittest.TestCase):
    def test_full_size_links(self):
        readme = (ROOT / "README.md").read_text()
        gallery = readme.split("## Galeria", 1)[1].split("\n## ", 1)[0]
        links = re.findall(r"\[!\[([^\]]+)\]\(([^)]+)\)\]\(([^)]+)\)", gallery)
        self.assertTrue(links)
        self.assertEqual(len(links), gallery.count("!["))
        for description, image, target in links:
            self.assertTrue(description.strip())
            self.assertEqual(image, target)
        self.assertCountEqual([image for _, image, _ in links],
                              [p.relative_to(ROOT).as_posix() for p in GALLERY.glob("*.png")])

    def test_native_frames(self):
        seen = {}
        for path in sorted(GALLERY.glob("*.png")):
            with self.subTest(path=path.name):
                self.assertFalse(path.is_symlink())
                with path.open("rb") as stream:
                    self.assertEqual(stream.read(8), b"\x89PNG\r\n\x1a\n")
                    # The shared encoder emits one RGB data chunk and no metadata.
                    for tag in (b"IHDR", b"IDAT", b"IEND"):
                        size, kind = struct.unpack(">I4s", stream.read(8))
                        self.assertEqual(kind, tag)
                        data = stream.read(size)
                        self.assertEqual(stream.read(4), struct.pack(">I", zlib.crc32(tag + data)))
                        if tag == b"IHDR":
                            self.assertEqual(struct.unpack(">IIBBBBB", data), (WIDTH, HEIGHT, 8, 2, 0, 0, 0))
                        elif tag == b"IDAT":
                            stride = 1 + 3 * WIDTH
                            decoder = zlib.decompressobj()
                            rows = decoder.decompress(data, stride * HEIGHT + 1)
                            self.assertTrue(decoder.eof and not decoder.unused_data)
                            self.assertEqual(len(rows), stride * HEIGHT)
                            self.assertEqual(rows[::stride], bytes(HEIGHT))
                            digest = sha256(rows).digest()
                            self.assertNotIn(digest, seen, seen.get(digest))
                            seen[digest] = path.name
                        else:
                            self.assertEqual(size, 0)
                    self.assertFalse(stream.read(1))
