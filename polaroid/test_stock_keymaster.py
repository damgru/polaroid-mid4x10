"""Small host tests. No image or binary fixture is distributed."""
import os
from pathlib import Path
import struct
import unittest
from unittest.mock import patch

from check_stock_keymaster import check, dynamic, init_check, module_arch


class StockKeymasterTest(unittest.TestCase):
    def test_module_architecture(self):
        def module(bits, machine, kind=1):
            data = bytearray(80)
            data[:7] = b"\x7fELF" + bytes((bits, 1, 1))
            struct.pack_into("<HH", data, 16, kind, machine)
            return data + b"\0.modinfo\0"

        self.assertEqual(module_arch(module(1, 40)), "ARM32")
        self.assertEqual(module_arch(module(2, 183)), "AArch64")
        for bad in (module(2, 40), module(1, 183), module(1, 40, 3),
                    module(1, 40) + b"!RR!", b""):
            with self.assertRaises(ValueError):
                module_arch(bad)

    def test_only_active_services(self):
        service = b"service keystore /system/bin/keystore /data/misc/keystore\n"
        init_check(service + b"# insmod /system/lib/modules/optee.ko\n")
        for bad in (b"", service * 2, service + b"    insmod /system/lib/modules/optee.ko\n",
                    service + b"service tee-supplicant /system/bin/tee-supplicant\n"):
            with self.assertRaises(ValueError):
                init_check(bad)

    def test_dynamic_tags(self):
        strings = b"\0HMI\0libsoftkeymaster.so\0"
        tags = struct.pack("<IIIIII", 1, 5, 0, 0, 1, 1)
        symbol = struct.pack("<IIIBBH", 1, 0, 0, 17, 0, 7)
        blob = strings + tags + symbol
        layout = {b".dynstr": (0, 0, len(strings)),
                  b".dynamic": (0, len(strings), len(tags)),
                  b".dynsym": (0, len(strings) + len(tags), len(symbol))}
        with patch("check_stock_keymaster.sections", return_value=layout):
            self.assertEqual(dynamic(blob), ({b"libsoftkeymaster.so"}, {(b"HMI", True)}))
            with self.assertRaises(ValueError):
                dynamic(blob[:-1])

    @unittest.skipUnless(os.getenv("STOCK_WORK"), "requires private Android system copies")
    def test_private_copies(self):
        private = Path(os.environ["STOCK_WORK"])
        for image in ("system.img", "candidate.img"):
            check(private / image, private.parent / "outputs/MIDB147PCE51.dtb", private / "boot.img")
