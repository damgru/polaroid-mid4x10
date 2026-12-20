"""Private Rockchip parameter conversion and optional ARM argument replay."""
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest

from check_fdt_relocation import relocate
from check_sd_selector import load
from check_sd_routing import check_console, check_routing, uses_cd_gpio
from loader_cmdline import LEGACY, OEM, android_record, command
from qemu_early import TRUST_BASE, TRUST_SIZE, early
from recover_boot_regions import checked_payload, rockchip_crc
from sd_boot import board_tree, stock_layout
from test_recover_boot_regions import layout


def record(prefix=OEM):
    table = layout().split(b"mtdparts=test:")[1]
    payload = (b"#CMDLINE:ignored\r\nCMDLINE:" + prefix + LEGACY +
               b" mtdparts=rk29xxnand:" + table + b"\r\n")
    return (struct.pack("<4sI", b"PARM", len(payload)) + payload +
            struct.pack("<I", rockchip_crc(payload))).ljust(4096, b"\0")


class ParameterTest(unittest.TestCase):
    def test_only_active_arguments_change(self):
        original = record()
        edited = android_record(original)
        self.assertEqual(len(edited), 4096)
        self.assertEqual(stock_layout(edited), stock_layout(original))
        self.assertEqual(checked_payload(edited, b"PARM"), checked_payload(original, b"PARM").replace(OEM, b""))
        self.assertNotIn(b"androidboot.", command(edited, original=False))
        self.assertIn(b"androidboot.selinux=permissive", command(original, original=True))

    def test_refuse_unrecognized_inputs(self):
        damaged = bytearray(record())
        damaged[21] ^= 1
        for invalid in (damaged, record()[:-1], record(OEM + b"extra=1 "), android_record(record())):
            with self.assertRaises(ValueError):
                android_record(invalid)
        with self.assertRaisesRegex(ValueError, "loader arguments"):
            early(Path("unused"), loader_args="android")

    @unittest.skipUnless(all(os.getenv(k) for k in ("SD_SELECTOR", "EARLY_QEMU_BUILD", "STOCK_PARM")),
                         "requires private U-Boot, SD tree, PARM and Unicorn")
    def test_sd_bootargs(self):
        from check_sd_parm import probe, selection
        code = load(Path(os.environ["SD_SELECTOR"]))
        self.assertIsNone(probe(code, None))
        tree = (Path(os.environ["EARLY_QEMU_BUILD"]) / "rk3126-midb147pce51-sd.dtb").read_bytes()
        original = Path(os.environ["STOCK_PARM"]).read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sd.dtb"
            for stock, data in ((True, original), (False, android_record(original))):
                line, state = selection(code, data.ljust(128 * 512, b"\0"), stock=stock)
                self.assertEqual(state, (0x00040000, 1))
                self.assertEqual(line, command(data, original=stock))
                _, _, blob = relocate(code, tree, prepare=lambda _: tree, parameter=line, storage=state)
                path.write_bytes(blob)
                check_routing(path)
                if not stock:
                    check_console(path)
                words = subprocess.check_output(["fdtget", "-ts", path, "/chosen", "bootargs"]).split()
                self.assertIn(b"storagemedia=sd", words)
                self.assertNotIn(LEGACY, words)
                self.assertIn(line.split()[-1], words)
                self.assertEqual(b"androidboot.selinux=permissive" in words, stock)
                self.assertEqual(b"androidboot.hardware=rk30board" in words, stock)

    @unittest.skipUnless(all(os.getenv(k) for k in ("RKRAM_WORK", "SD_SELECTOR", "SD_DTB", "STOCK_PARM")),
                         "needs virtual monitor, stock files, SD tree and Unicorn")
    def test_relocated_sd_arguments(self):
        from check_sd_parm import selection
        from qemu_stock_reset import run
        from stock_relocation import BOARD
        loader = Path(os.environ["SD_SELECTOR"])
        work = Path(os.environ["RKRAM_WORK"])
        code = load(loader)
        tree = Path(os.environ["SD_DTB"]).read_bytes()
        data = android_record(Path(os.environ["STOCK_PARM"]).read_bytes())
        line, state = selection(code, data.ljust(128 * 512, b"\0"), stock=False)
        jumps = []
        options = dict(prepare=lambda _: tree, parameter=line, storage=state, ramdisk_size=4096,
                       excluded=(TRUST_BASE, TRUST_SIZE), on_entry=jumps.append)
        linked = relocate(code, tree, **options)
        vm = run(work, loader, relocate=True)
        slot = (vm, b"K" * 8192, b"R" * 4096)
        self.assertEqual(relocate(code, tree, relocated=slot, **options), linked)
        self.assertEqual(jumps, [(0, 3066, linked[0], lr, 0x62000000) for lr in (0x60005b34, 0x6594eb34)])
        self.assertEqual(vm.mem_read(0x62000000, 8192), slot[1])
        vm = run(work, loader, relocate=True)
        vm.mem_write(BOARD + 0x50, bytes(8))
        with self.assertRaisesRegex(ValueError, "DRAM bank handoff"):
            relocate(code, tree, relocated=(vm, *slot[1:]), **options)
        self.assertEqual(len(jumps), 2)

    @unittest.skipUnless(all(os.getenv(k) for k in ("SD_SELECTOR", "SD_DTB", "STOCK_DTB", "STOCK_PARM")),
                         "requires stock images, SD DTB and Unicorn")
    def test_full_board_sd_handoff(self):
        from check_sd_parm import selection
        from uuid import uuid4

        code = load(Path(os.environ["SD_SELECTOR"]))
        data = android_record(Path(os.environ["STOCK_PARM"]).read_bytes())
        line, state = selection(code, data.ljust(128 * 512, b"\0"), stock=False)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sd.dtb"
            tree, _ = board_tree(Path(os.environ["SD_DTB"]), path, str(uuid4()),
                                 full_stock=Path(os.environ["STOCK_DTB"]), firmware_banks=True)
            jumps = []
            address, _, blob = relocate(code, tree, prepare=lambda _: tree, parameter=line, storage=state,
                                        excluded=(TRUST_BASE, TRUST_SIZE), on_entry=jumps.append)
            self.assertEqual(jumps, [(0, 3066, address, 0x60005b34, 0x62000000)])
            path.write_bytes(blob)
            check_routing(path, require_cd_gpio=uses_cd_gpio(Path(os.environ["SD_DTB"])))
            check_console(path)
            words = subprocess.check_output(["fdtget", "-ts", path, "/chosen", "bootargs"]).split()
            self.assertIn(b"storagemedia=sd", words)
            self.assertIn(b"maxcpus=4", words)
            self.assertFalse(any(arg.startswith(b"mem=") for arg in words))


if __name__ == "__main__":
    unittest.main()
