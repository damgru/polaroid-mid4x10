"""Protect external-only storage routing and GPT first-stage discovery."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from uuid import UUID, uuid4

from check_radio import cells
from check_stock import BOOT
from ram import sd_card, system_disk
from sd_boot import board_tree
from test_ram_abi import files


class SdCardTest(unittest.TestCase):
    def test_requires_named_partition_and_read_only_mount(self):
        parts = dict(files(system_disk.first_stage(b"init", sd=True)))
        self.assertNotIn("fstab.virt", parts)
        self.assertEqual(parts["fstab.mid4x10"].split(),
                         [b"/dev/block/by-name/system", b"/system", b"ext4", b"ro,noatime,noload",
                          b"wait,first_stage_mount", b"/dev/block/by-name/mid4x10-data",
                          b"/data", b"ext4", b"noatime,nosuid,nodev", b"wait,latemount"])
        with self.assertRaisesRegex(ValueError, "GPT SD"):
            system_disk.verify(b"mmcblk0: p1 p2 p3\n/dev/block/vda", sd=True)

    @unittest.skipUnless(shutil.which("sfdisk"), "requires sfdisk")
    def test_geometry_and_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "system.raw"
            source.write_bytes(b"test" * 1024**2)
            card, identity = sd_card.make_card(tmp, source)
            self.assertTrue(UUID(identity).int)
            capacity = card.stat().st_size
            self.assertEqual(capacity & (capacity - 1), 0)
            self.assertLessEqual(sd_card.BOOT_START + BOOT, sd_card.SYSTEM_START)
            with card.open("rb") as stream:
                stream.seek(sd_card.BOOT_START)
                self.assertEqual(stream.read(8), bytes(8))
                stream.seek(sd_card.SYSTEM_START)
                self.assertEqual(stream.read(source.stat().st_size), source.read_bytes())
            with self.assertRaises(FileExistsError):
                sd_card.make_card(tmp, source)

    @unittest.skipUnless(shutil.which("sfdisk"), "requires sfdisk")
    def test_rejects_missing_marker_and_writes_outside_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "system.raw"
            source.write_bytes(bytes(4096))
            card, _ = sd_card.make_card(tmp, source)
            with self.assertRaisesRegex(ValueError, "did not persist"):
                sd_card.verify_writes(card, card)
            guest = Path(tmp) / "guest.raw"
            shutil.copyfile(card, guest)
            with guest.open("r+b") as stream:
                stream.seek(-1, 2)
                stream.write(b"X")
            with self.assertRaisesRegex(ValueError, "beyond data"):
                sd_card.verify_writes(card, guest)
            with guest.open("r+b") as stream:
                stream.seek(sd_card.SYSTEM_START)
                stream.write(b"X")
            with self.assertRaisesRegex(ValueError, "modified"):
                sd_card.verify_writes(card, guest)

    def test_no_host_devices_or_indirect_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "source"
            source.write_bytes(bytes(4096))
            alias = Path(tmp) / "sd.raw"
            alias.symlink_to(source)
            for path in (alias, Path("/dev/null"), Path(tmp)):
                with self.assertRaises(ValueError):
                    sd_card.make_card(tmp, path)
            with self.assertRaises(FileExistsError):
                sd_card.make_card(tmp, source)
            self.assertEqual(source.read_bytes(), bytes(4096))

    @unittest.skipUnless(os.getenv("SD_DTB") and os.getenv("STOCK_DTB"), "requires SD and stock DTBs")
    def test_physical_pinmux(self):
        stock, tree = (Path(os.environ[name]) for name in ("STOCK_DTB", "SD_DTB"))
        old, new = "/rksdmmc@10214000", "/mmc@10214000"
        for a, b in (("bus-width", "bus-width"), ("fifo-depth", "fifo-depth"),
                     ("interrupts", "interrupts"), ("clock-frequency", "max-frequency"),
                     ("card-detect-delay", "card-detect-delay")):
            self.assertEqual(cells(stock, old, a), cells(tree, new, b))
        props = subprocess.check_output(["fdtget", "-p", tree, new]).split()
        for prop in (b"no-mmc", b"no-sdio", b"no-1-8-v"):
            self.assertIn(prop, props)
        groups = [("clk", "clk"), ("cmd", "cmd"), ("dectn", "det"), ("bus-width4", "bus4")]
        for (a, b), left, right in zip(groups, cells(stock, old, "pinctrl-0"),
                                      cells(tree, new, "pinctrl-0"), strict=True):
            vendor = "/pinctrl@20008000/gpio1_sdmmc0/sdmmc0-" + a
            mainline = "/pinctrl/sdmmc/sdmmc-" + b
            self.assertEqual(cells(stock, vendor, "phandle"), (left,))
            self.assertEqual(cells(tree, mainline, "phandle"), (right,))
            pins = cells(tree, mainline, "rockchip,pins")
            packed = tuple(bank << 12 | (10 + pin // 8) << 8 | (pin % 8) << 4 | mux
                           for bank, pin, mux in zip(pins[::4], pins[1::4], pins[2::4], strict=True))
            self.assertEqual(cells(stock, vendor, "rockchip,pins"), packed)
        with tempfile.TemporaryDirectory() as tmp:
            identity = str(uuid4())
            _, args = board_tree(tree, Path(tmp) / "tested.dtb", identity)
            self.assertIn("androidboot.boot_part_uuid=" + identity, args.split())
            self.assertNotIn("ttyS2", args)
