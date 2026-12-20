"""Private Rockchip parameter conversion and optional ARM argument replay."""
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest

from check_fdt_relocation import relocate
from check_sd_selector import load
from loader_cmdline import LEGACY, OEM, android_record, command
from qemu_early import early
from recover_boot_regions import checked_payload, rockchip_crc
from sd_boot import stock_layout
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
                words = subprocess.check_output(["fdtget", "-ts", path, "/chosen", "bootargs"]).split()
                self.assertIn(b"storagemedia=sd", words)
                self.assertNotIn(LEGACY, words)
                self.assertIn(line.split()[-1], words)
                self.assertEqual(b"androidboot.selinux=permissive" in words, stock)
                self.assertEqual(b"androidboot.hardware=rk30board" in words, stock)


if __name__ == "__main__":
    unittest.main()
