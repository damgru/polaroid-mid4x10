"""Protect external boot input geometry, console privacy and milestone checks."""
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from check_metadata_boot import verify_pair
from image_boot import STAGES, check_handoff, check_metadata, private_log, raw_system, save_data


class ImageBootTest(unittest.TestCase):
    def test_sparse_bounds_before_conversion(self):
        def header(count=1):
            return struct.pack("<I4H4I", 0xed26ff3a, 1, 0, 28, 12, 4096, count, 1, 0)

        def chunk(kind=0xcac3, blocks=1, total=12):
            return struct.pack("<HHII", kind, 0, blocks, total)

        with tempfile.TemporaryDirectory() as directory, patch("image_boot.subprocess.run") as run:
            tmp = Path(directory)
            image = tmp / "system.img"
            for data in (header(524289) + chunk(blocks=524289), header() + chunk()[:-1],
                         header() + chunk(blocks=2), header() + chunk() + b"x",
                         header(2) + chunk(), header() + chunk(0xcac1, 1, 4108) + bytes(4095),
                         header() + chunk(0xcac2, 1, 15) + bytes(3), header() + chunk(0xcac5),
                         header() + chunk(0xcac4, 1, 16) + bytes(4), bytes(4096)):
                image.write_bytes(data)
                with self.assertRaises(ValueError):
                    raw_system(image, tmp)
            run.assert_not_called()

    def test_save_only_guest_data(self):
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            disk, output = tmp / "guest", tmp / "data"
            disk.write_bytes(b"system" + bytes(2**20) + b"test" + b"metadata")
            save_data(disk, output, 6, 2**20 + 4)
            self.assertEqual(output.read_bytes(), bytes(2**20) + b"test")
            self.assertEqual(output.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(FileExistsError):
                save_data(disk, output, 6, 4)
            with self.assertRaises(ValueError):
                save_data(disk, tmp / "bad", 6, disk.stat().st_size)
            self.assertFalse((tmp / "bad").exists())

    def test_metadata_precedes_switch_root(self):
        log = (b"EXT4-fs (mmcblk0p4): mounted filesystem uuid r/w with ordered data mode.\n"
               b"__mount(source=/dev/block/by-name/mid4x10-meta,target=/metadata,type=ext4)=0: Success\n"
               b"Switching root to '/system'\nLoading SELinux policy\n")
        check_metadata(log)
        for bad in (log.replace(b" r/w ", b" ro "), log.replace(b"mmcblk0p4", b"mmcblk0p3"),
                    log.replace(b"mid4x10-meta", b"metadata"), log.replace(b"=0:", b"=-1:"),
                    log + b'Failed to create "/metadata/apex/config/mount_before_data"'):
            with self.assertRaises(ValueError):
                check_metadata(bad)

    def test_metadata_reboot_requires_persistence(self):
        prefix = (b"EXT4-fs (mmcblk0p4): mounted filesystem 11111111-2222-3333-4444-555555555555 r/w data\n"
                  b"__mount(source=/dev/block/by-name/mid4x10-meta,target=/metadata,type=ext4)=0: Success\n"
                  b"Switching root to '/system'\nLoading SELinux policy\n")
        suffix = (b"Service 'early_system_aconfigd_platform_init' (pid 1) exited with status 0 waiting\n"
                  b"apexd: Marking APEXd as activated\nService 'art_boot' (pid 2) exited with status 0 waiting\n"
                  b"Umounted /dev/block/mmcblk0p4:/metadata opts rw\nReboot ending, jumping to kernel\n")
        first = prefix + b"copy system storage files to persist and boot directories\n" + suffix
        second = prefix + b"".join(b"reuse boot storage files for container " + name + b"\r\n"
                                   for name in (b"system", b"system_ext", b"product", b"vendor")) + suffix
        verify_pair(first, second)
        for bad in (first, second.replace(b"system\r", b"other\r"), second.replace(b"1111", b"9999"),
                    second.replace(b"status 0", b"status 1"), second.replace(b"Umounted", b"Failed")):
            with self.assertRaises(ValueError):
                verify_pair(first, bad)

    def test_private_console_is_exclusive(self):
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "console"
            with private_log(log) as stream:
                stream.write(b"test")
            self.assertEqual(log.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(FileExistsError):
                private_log(log)
            self.assertEqual(log.read_bytes(), b"test")
            with self.assertRaises(ValueError):
                private_log(Path(__file__))

    def test_handoff_requires_ordered_stages_and_read_only_system(self):
        hardware = (b"smp: Brought up 1 node, 4 CPUs\n"
                    b"OF: reserved mem: 0x7dc00000..0x7fbfffff (32768 KiB) nomap non-reusable boot-logo@7dc00000\n"
                    b"Memory: 958960K/1048576K available (61524K reserved, 204800K highmem)\n")
        log = hardware + b"\n".join(s + (b"uuid ro without journal" if s.startswith(b"EXT4") else b"")
                                    for s in STAGES)
        check_handoff(log)
        stop = b"Got shutdown_command 'reboot' Calling HandlePowerctlMessage()"
        vold = b"Service vold has 'reboot_on_failure' option and failed"
        check_handoff(log + stop + vold)
        with self.assertRaises(ValueError):
            check_handoff(log + vold + stop)
        for stage in STAGES:
            with self.assertRaises(ValueError):
                check_handoff(log.replace(stage, b""))
        for bad in (log.replace(b" ro ", b" rw "), log + b"Kernel panic", log + b"avc:  denied",
                    log + b"received SIGABRT", log + b"reboot,bpfloader-failed",
                    log + b"Service bpfloader has 'reboot_on_failure' option and failed",
                    log + b"__vm_enough_memory: pid: 347, comm: dex2oat32", log.replace(STAGES[0], b"") + STAGES[0]):
            with self.assertRaises(ValueError):
                check_handoff(bad)
