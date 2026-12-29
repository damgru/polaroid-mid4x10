"""No device access. Exercise full comparisons, size checks and reader guards."""
from io import BytesIO
import os
from pathlib import Path
import stat
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from check_sd_readback import check_gaps, compare, identity, verify
from check_stock_sd_host import match_reader


class ReadbackTest(unittest.TestCase):
    def test_probe_gaps(self):
        size = 8195 * 512
        data = bytearray(size)
        regions = [(size - 512, 16), (512, 8)]
        for start, length in regions:
            data[start:start + length] = b"x" * length
        check_gaps(BytesIO(data), size, regions)
        for index in (0, 511, 520, 1024, 520 + 8192 * 512, size - 513, size - 496, size - 1):
            with self.subTest(index=index):
                data[index] = 1
                with self.assertRaisesRegex(ValueError, f"LBA {index // 512}$"):
                    check_gaps(BytesIO(data), size, regions)
                data[index] = 0
        with self.assertRaisesRegex(ValueError, "short reference"):
            check_gaps(BytesIO(data[:-1]), size, regions)

    def test_gap_bounds(self):
        for regions in ([(-1, 1)], [(1, -1)], [(7, 2)], [(1, 3), (3, 1)]):
            with self.assertRaisesRegex(ValueError, "invalid probe region"):
                check_gaps(BytesIO(bytes(8)), 8, regions)
        with patch("check_sd_readback.identity") as reader:
            with self.assertRaisesRegex(ValueError, "require probe"):
                verify(Path("unused"), "sdc", zero_gaps=True)
            reader.assert_not_called()

    def test_exact_sector(self):
        count = 8193
        reference = bytes(count * 512)
        compare(BytesIO(reference), BytesIO(reference), count)
        for sector in (0, 64, 199, 8191, 8192):
            data = bytearray(reference)
            data[sector * 512 + 511] = 1
            with self.subTest(sector=sector), self.assertRaisesRegex(ValueError, f"LBA {sector}$"):
                compare(BytesIO(reference), BytesIO(data), count)

    def test_eof_and_short_reads(self):
        block = bytes(512)
        for bad in (b"", block[:-1], block + b"x"):
            for a, b in ((block, bad), (bad, block)):
                with self.assertRaises(ValueError):
                    compare(BytesIO(a), BytesIO(b), 1)

    def test_reader(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            disk = root / "sdc"
            (disk / "queue").mkdir(parents=True)
            count = 10 * 1024 * 1024
            for key, value in (("dev", "8:32"), ("size", count), ("diskseq", 18),
                               ("removable", 1), ("queue/logical_block_size", 512)):
                (disk / key).write_text(str(value))
            self.assertEqual(identity("sdc", count, root), (os.makedev(8, 32), 18))
            with self.assertRaisesRegex(ValueError, "insufficient"):
                match_reader(count, "sdc", root)
            for name in ("sdc1", "/dev/sdc", "../sdc", "nvme0n1"):
                with self.assertRaises(ValueError):
                    identity(name, count, root)
            (disk / "diskseq").write_text("0")
            with self.assertRaises(ValueError):
                identity("sdc", count, root)

    def test_diskseq_at_each_readback_boundary(self):
        count = 200
        data = bytes(count * 512)
        device = os.makedev(8, 32)
        info = SimpleNamespace(st_mode=stat.S_IFBLK, st_rdev=device)
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "probe.raw"
            path.write_bytes(data)
            path.chmod(0o400)
            for sequences, error in (((18, 19), "reader changed before readback"),
                                     ((18, 18, 19), "reader changed during readback"),
                                     ((18, 18, 18), None)):
                reader = BytesIO(data)
                with self.subTest(sequences=sequences), patch("check_sd_readback.check_sectors"), \
                        patch("check_sd_readback.sd_idblock.verify"), \
                        patch("check_sd_readback.identity", side_effect=[(device, n) for n in sequences]), \
                        patch("check_sd_readback.os.open", return_value=-1), \
                        patch("check_sd_readback.os.fdopen", return_value=reader), \
                        patch("check_sd_readback.os.fstat", side_effect=[path.stat(), info, path.stat()]), \
                        patch("check_sd_readback.compare", wraps=compare) as comparison:
                    if error:
                        with self.assertRaisesRegex(ValueError, error):
                            verify(path, "sdc")
                    else:
                        self.assertEqual(verify(path, "sdc"), count)
                    self.assertEqual(comparison.call_count, int(len(sequences) == 3))
                    self.assertTrue(reader.closed)

    def test_open_only_after_valid_reference(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "probe.raw"
            with path.open("wb") as file:
                file.truncate(31116288 * 512)
            with patch("check_sd_readback.os.open") as opened:
                with self.assertRaisesRegex(ValueError, "read-only"):
                    verify(path, "sdc")
                path.chmod(0o400)
                with self.assertRaisesRegex(ValueError, "ID block"):
                    verify(path, "sdc")
                opened.assert_not_called()
                with patch("check_sd_readback.sd_idblock.verify"), patch(
                    "check_sd_readback.identity", return_value=(os.makedev(8, 32), 18)
                ):
                    opened.side_effect = PermissionError("busy")
                    with self.assertRaises(PermissionError):
                        verify(path, "sdc")
                    opened.assert_called_once_with(Path("/dev/sdc"), os.O_RDONLY | os.O_EXCL | os.O_NOFOLLOW)
