import struct
import tempfile
import unittest
from pathlib import Path
import zipfile

from check_space import capex_space, expanded_size


class SpaceTest(unittest.TestCase):
    def test_expanded_geometry(self):
        with tempfile.TemporaryDirectory() as directory:
            image = Path(directory) / "system.img"
            image.write_bytes(bytes(4096))
            self.assertEqual(expanded_size(image), 4096)
            for blocks in (524288, 524289):
                image.write_bytes(struct.pack("<I4H4I", 0xED26FF3A, 1, 0, 28, 12, 4096, blocks, 1, 0)
                                  + struct.pack("<HHII", 0xCAC3, 0, blocks, 12))
                self.assertEqual(expanded_size(image), blocks * 4096)
            image.write_bytes(image.read_bytes()[:24])
            with self.assertRaises(ValueError):
                expanded_size(image)

    def test_capex_rounds_each_package(self):
        with tempfile.TemporaryDirectory() as directory:
            system = Path(directory)
            for folder in ("apex", "product/apex"):
                (system / folder).mkdir(parents=True)
                with zipfile.ZipFile(system / folder / "test.capex", "w", zipfile.ZIP_DEFLATED) as z:
                    z.writestr("original_apex", bytes(4097))
            self.assertEqual(capex_space(system), (2, 16384))
            with zipfile.ZipFile(system / "apex/broken.capex", "w") as z:
                z.writestr("other", bytes(1))
            with self.assertRaises(ValueError):
                capex_space(system)
