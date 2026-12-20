"""Private ARM integration checks over a synthetic sparse SD file."""
import os
from pathlib import Path
import tempfile
import unittest

from check_sd_selector import load
from check_stock import BLOCK, BOOT, PAGE
from loader_cmdline import android_record, command
from pack_probe import pack
from qemu_stock_reset import run
from recover_boot_regions import FW_BASE
from stock_slot_reads import BOOT_LBA, read_slot


@unittest.skipUnless(all(os.getenv(k) for k in ("RKRAM_WORK", "SD_SELECTOR", "STOCK_PARM")),
                     "requires private virtual monitor, U-Boot and PARM")
class SlotReadTest(unittest.TestCase):
    def setUp(self):
        self.loader = Path(os.environ["SD_SELECTOR"])
        self.payload = load(self.loader)
        record = android_record(Path(os.environ["STOCK_PARM"]).read_bytes())
        self.line = command(record, original=False)
        self.kernel = b"K" * (PAGE + 1)
        self.ram = b"R" * 4095
        self.disk = tempfile.TemporaryFile()
        self.addCleanup(self.disk.close)
        self.disk.seek(FW_BASE * BLOCK)
        self.disk.write(record)
        self.disk.seek(BOOT_LBA * BLOCK)
        self.disk.write(pack(self.kernel, self.ram, b"resource", BOOT))

    def replay(self):
        vm = run(Path(os.environ["RKRAM_WORK"]), self.loader, relocate=True)
        read_slot(vm, self.payload, self.disk, self.line, (0x40000, 1), self.kernel, self.ram)

    @unittest.skipUnless(os.getenv("SD_DTB"), "needs the board SD tree")
    def test_sd_entry_matches_linked_loader(self):
        from check_fdt_relocation import relocate
        from qemu_early import TRUST_BASE, TRUST_SIZE
        tree = Path(os.environ["SD_DTB"]).read_bytes()
        jumps = []
        options = dict(prepare=lambda _: tree, parameter=self.line, storage=(0x40000, 1),
                       ramdisk_size=len(self.ram), excluded=(TRUST_BASE, TRUST_SIZE), on_entry=jumps.append)
        linked = relocate(self.payload, tree, **options)
        vm = run(Path(os.environ["RKRAM_WORK"]), self.loader, relocate=True)
        with tempfile.TemporaryDirectory() as directory:
            image = Path(directory) / "card"
            with image.open("wb") as target:
                for lba, size in ((FW_BASE, 128 * BLOCK), (BOOT_LBA, 4 * PAGE)):
                    self.disk.seek(lba * BLOCK)
                    target.seek(lba * BLOCK)
                    target.write(self.disk.read(size))
            result = relocate(self.payload, tree, relocated=(vm, self.kernel, self.ram), sd_image=image, **options)
        self.assertEqual(result, linked)
        self.assertEqual(jumps, [(0, 3066, linked[0], lr, 0x62000000) for lr in (0x60005b34, 0x6594eb34)])

    def test_controller_retries(self):
        read = self.disk.read
        for failures in (1, 2, 3):
            attempts = []

            def transfer(size):
                if self.disk.tell() == BOOT_LBA * BLOCK + PAGE:
                    attempts.append(size)
                    if len(attempts) <= failures:
                        if failures == 1:
                            raise OSError("read failed")
                        return read(size - BLOCK)
                return read(size)

            self.disk.read = transfer
            if failures == 3:
                with self.assertRaisesRegex(ValueError, "rejected Android slot"):
                    self.replay()
            else:
                self.replay()
            self.assertEqual(attempts, [33 * BLOCK] * min(3, failures + 1))

    def test_wrong_magic(self):
        self.disk.seek(BOOT_LBA * BLOCK)
        self.disk.write(b"BADMAGIC")
        with self.assertRaisesRegex(ValueError, "rejected Android slot"):
            self.replay()

    def test_damaged_ramdisk(self):
        self.disk.seek(BOOT_LBA * BLOCK + 3 * PAGE)
        self.disk.write(b"X")
        with self.assertRaisesRegex(ValueError, "payload differs"):
            self.replay()
