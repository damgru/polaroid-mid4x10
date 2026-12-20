import hashlib
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

import extract_touch as touch
from android.check_product import check_touch
from ram import system_disk


class TouchTableTest(unittest.TestCase):
    def setUp(self):
        self.table = b"".join(
            struct.pack("<II", 0xf0, page) +
            b"".join(struct.pack("<II", reg, 0) for reg in range(0, 128, 4))
            for page in touch.PAGES
        )

    def test_firmware_marker_and_axis_order(self):
        table = bytearray(self.table)
        for index, slot, value in ((147, 1, 0x3670), (4, 10, 480), (4, 11, 800)):
            struct.pack_into("<I", table, (index * 33 + slot) * 8 + 4, value)
        with patch.object(touch, "TABLE_SHA256", hashlib.sha256(table).hexdigest()):
            self.assertEqual(touch.profile(table), (0x3670, 800, 480))
            table[-1] ^= 1
            with self.assertRaisesRegex(ValueError, "payload"):
                touch.profile(table)

    def test_optional_private_firmware(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            check_touch(root)
            directory = root / "vendor/polaroid/mid4x10/silead"
            directory.mkdir(parents=True)
            with self.assertRaises(ValueError):
                check_touch(root)
            (directory / touch.NAME).write_bytes(self.table)
            with self.assertRaisesRegex(ValueError, "payload"):
                check_touch(root)
            with patch.object(touch, "TABLE_SHA256", hashlib.sha256(self.table).hexdigest()):
                check_touch(root)

    def test_require_touch_modules_and_shell_reader(self):
        log = (b"Loaded kernel module /lib/modules/silead.ko\n"
               b"Loaded kernel module /lib/modules/mid4x10_touch_test.ko\n"
               b"SVC_EXEC service 'exec 2 (/system/bin/mid4x10-touch-test)' pid 59 "
               b"(uid 2000 gid 2000+1 context u:r:shell:s0) started; waiting...\n"
               b"Service 'exec 2 (/system/bin/mid4x10-touch-test)' (pid 59) exited with status 0 waiting\n"
               b"Received sys.powerctl='reboot'")
        system_disk.verify_touch(log)
        for token in (b"silead.ko", b"touch_test.ko", b"uid 2000", b"shell:s0", b"(pid 59)", b"status 0"):
            with self.assertRaises(ValueError):
                system_disk.verify_touch(log.replace(token, b"wrong"))

    def test_structure_and_hash(self):
        self.assertEqual(len(self.table), 39072)
        with patch.object(touch, "TABLE_SHA256", hashlib.sha256(self.table).hexdigest()):
            touch.validate(self.table)
            for pos, message in ((4, "page"), (8, "register"), (-1, "payload")):
                changed = bytearray(self.table)
                changed[pos] ^= 1
                with self.assertRaisesRegex(ValueError, message):
                    touch.validate(changed)
            with self.assertRaisesRegex(ValueError, "truncated"):
                touch.validate(self.table[:-1])

    def test_unknown_stream_is_never_decompressed(self):
        with patch.object(touch.subprocess, "run") as run:
            with self.assertRaisesRegex(ValueError, "kernel stream"):
                touch.extract(bytes(20000))
            run.assert_not_called()

    def test_private_output_is_exclusive(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            target = directory / touch.NAME
            touch.save(directory, self.table)
            self.assertEqual(target.stat().st_mode & 0o077, 0)
            with self.assertRaises(FileExistsError):
                touch.save(directory, b"")
            self.assertEqual(target.read_bytes(), self.table)
            alias = directory / "repo"
            alias.symlink_to(Path(__file__).resolve().parent)
            with self.assertRaisesRegex(ValueError, "outside"):
                touch.save(alias, self.table)
