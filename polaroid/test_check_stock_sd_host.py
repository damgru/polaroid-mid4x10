"""Exercise the stock MMC probe against a synthetic sysfs tree, without adb."""
from pathlib import Path
import subprocess
import tempfile
import unittest

from check_stock_sd_host import SHELL, sectors


class StockSDHostTest(unittest.TestCase):
    def setUp(self):
        tree = tempfile.TemporaryDirectory()
        self.addCleanup(tree.cleanup)
        self.root = Path(tree.name).resolve()
        hosts = self.root / "sys/class/mmc_host"
        hosts.mkdir(parents=True)
        for index, address in enumerate(("1021c000", "10214000", "10218000")):
            name = f"mmc{index}"
            target = self.root / f"sys/devices/{address}.rksdmmc/mmc_host/{name}"
            target.mkdir(parents=True)
            (hosts / name).symlink_to(target)
        self.hosts = hosts
        self.card(0, "MMC")
        self.card(2, "SDIO")

    def card(self, index, kind):
        card = self.hosts / f"mmc{index}/mmc{index}:abcd"
        card.mkdir()
        (card / "type").write_text(kind + "\n")
        return card

    def probe(self, success=True):
        props = """
getprop() {
    case "$1" in
        ro.product.model) echo MID4X10 ;;
        ro.build.version.release) echo 5.1.1 ;;
        sys.boot_completed) echo 1 ;;
        *) exit 2 ;;
    esac
}
"""
        command = props + SHELL.replace('"/sys/', '"$1/sys/')
        run = subprocess.run(["sh", "-c", command, "probe", self.root], capture_output=True)
        self.assertEqual(run.returncode, 0 if success else 2, run.stderr)
        return run.stdout.replace(bytes(self.root), b"")

    def test_no_enumeration(self):
        self.assertIsNone(sectors(self.probe()))

    def test_sd_only_under_external_controller(self):
        disk = self.card(1, "SD") / "block/mmcblk1"
        disk.mkdir(parents=True)
        (disk / "size").write_text("8388608\n")
        snapshot = self.probe()
        self.assertEqual(sectors(snapshot.replace(b"\n", b"\r\n")), 8388608)
        for before, after in ((b"mmcblk1", b"mmcblk0"), (b"mmcblk1", b"mmcblk1p1"),
                              (b"8388608", b"0"), (b" SD\n", b" MMC\n"),
                              (b"10214000", b"1021c000"), (b"mmc1:", b"mmc0:"),
                              (b" SDIO", b" SD"), (b"END\n", b""), (b"END", b"END\nEND")):
            with self.subTest(before=before), self.assertRaises(ValueError):
                sectors(snapshot.replace(before, after))

    def test_missing_disk_is_not_empty_slot(self):
        self.card(1, "SD")
        with self.assertRaises(ValueError):
            sectors(self.probe(success=False))

    def test_missing_host_is_not_empty_slot(self):
        (self.hosts / "mmc1").unlink()
        with self.assertRaises(ValueError):
            sectors(self.probe(success=False))

    def test_wrong_kind_is_not_empty_slot(self):
        self.card(1, "MMC")
        with self.assertRaises(ValueError):
            sectors(self.probe())

    def test_match_reader_geometry(self):
        from check_stock_sd_host import match_reader
        for name in ("sdb", "mmcblk0"):
            disk = self.root / name
            (disk / "queue").mkdir(parents=True)
            (disk / "device").mkdir()
            sizes = {"queue/logical_block_size": "512", "size": "31116288"}
            sizes.update({"removable": "1"} if name == "sdb" else {"device/type": "SD"})
            for key, value in sizes.items():
                (disk / key).write_text(value + "\n")
            self.assertEqual(match_reader(31116288, name, self.root), 31116288)
            for key, value in sizes.items():
                (disk / key).write_text("0" if key != "device/type" else "MMC")
                with self.subTest(key=key), self.assertRaises(ValueError):
                    match_reader(31116288, name, self.root)
                (disk / key).write_text(value)
            for count in (13461504, 31116289, 67109888):
                (disk / "size").write_text(str(count))
                with self.subTest(count=count), self.assertRaises(ValueError):
                    match_reader(count, name, self.root)
        for name in ("sdb1", "mmcblk0p1", "/dev/sdb", "../sdb", "nvme0n1"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                match_reader(31116288, name, self.root)
