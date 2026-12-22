import gzip
import struct
import unittest

from check_stock import BOOT, PAGE
from pack_probe import check_probe_kernel, check_wait_log, pack, reproduce
from test_check_stock import synthetic_layout


class ContainerTest(unittest.TestCase):
    def setUp(self):
        image, self.tree, base = synthetic_layout()
        self.kernel = b"K" * (PAGE + 1)
        self.ramdisk = b"\x1f\x8b" + bytes(PAGE - 2)
        self.second = image[base:base + 2560]
        self.image = pack(self.kernel, self.ramdisk, self.second, BOOT)

    def test_round_trip(self):
        self.assertEqual(len(self.image), 5 * PAGE)
        self.assertEqual(reproduce(self.image + bytes(PAGE), BOOT, self.tree),
                         (self.kernel, self.second))

    def test_corruption(self):
        for index in (576, PAGE, 3 * PAGE - 1, 3 * PAGE + 3, 5 * PAGE - 1):
            with self.subTest(index=index), self.assertRaisesRegex(ValueError, "round trip"):
                bad = bytearray(self.image)
                bad[index] ^= 1
                reproduce(bad, BOOT, self.tree)

    def test_capacity(self):
        with self.assertRaises(ValueError):
            pack(self.kernel, self.ramdisk, self.second, len(self.image) - 1)


class ProbeConfigTest(unittest.TestCase):
    CONFIG = (b"CONFIG_KERNEL_GZIP=y\nCONFIG_IKCONFIG=y\n# CONFIG_BLOCK is not set\n"
              b"# CONFIG_MMC is not set\n# CONFIG_SMP is not set\n")

    @staticmethod
    def image(data):
        kernel = bytearray(96)
        kernel.extend(gzip.compress(data, mtime=0))
        size_ptr = len(kernel) - 4
        kernel.extend(bytes(44))
        struct.pack_into("<III", kernel, 36, 0x016f2818, 0, len(kernel))
        struct.pack_into("<I", kernel, 56, 64)
        struct.pack_into("<7I", kernel, 64, 6, 0x5a534c4b, size_ptr, 4096, 0x8000, 65536, 0)
        return kernel

    @staticmethod
    def embedded(config):
        return b"IKCFG_ST" + gzip.compress(config, mtime=0) + b"IKCFG_ED"

    def test_single_core_ram_only(self):
        check_probe_kernel(self.image(b"Linux" + self.embedded(self.CONFIG) + b"tail"))

    def test_android_sd_panic_policy(self):
        from board_sd import check_panic_policy
        timeout = b"CONFIG_PANIC_TIMEOUT=0\n"
        good = self.image(self.embedded(self.CONFIG + timeout))
        self.assertTrue(check_panic_policy(good))
        self.assertTrue(check_panic_policy(good, alias_vm=True))
        for setting in (b"", b"CONFIG_PANIC_TIMEOUT=10\n", b"CONFIG_PANIC_TIMEOUT=-1\n", timeout * 2):
            kernel = self.image(self.embedded(self.CONFIG + setting))
            with self.subTest(setting=setting), self.assertRaisesRegex(ValueError, "PANIC_TIMEOUT"):
                check_panic_policy(kernel)
            if setting == b"CONFIG_PANIC_TIMEOUT=10\n":
                self.assertFalse(check_panic_policy(kernel, alias_vm=True))
            else:
                with self.assertRaisesRegex(ValueError, "PANIC_TIMEOUT"):
                    check_panic_policy(kernel, alias_vm=True)

    def test_sd_wait_needs_usb_and_binder(self):
        keys = (b"CONFIG_DEVTMPFS", b"CONFIG_USB_DWC2", b"CONFIG_USB_DWC2_PERIPHERAL",
                b"CONFIG_USB_G_SERIAL", b"CONFIG_USB_U_SERIAL", b"CONFIG_ANDROID_BINDER_IPC",
                b"CONFIG_ANDROID_BINDERFS", b"CONFIG_COMMON_CLK_ROCKCHIP", b"CONFIG_CLK_RK312X",
                b"CONFIG_RESET_CONTROLLER")
        timeout = b"CONFIG_PANIC_TIMEOUT=0\n"
        config = self.CONFIG + timeout + b"".join(k + b"=y\n" for k in keys)
        for setting in (b"", b"CONFIG_PANIC_TIMEOUT=10\n", b"CONFIG_PANIC_TIMEOUT=-1\n", timeout * 2):
            image = self.image(self.embedded(config.replace(timeout, setting)))
            check_probe_kernel(image)
            with self.subTest(setting=setting), self.assertRaisesRegex(ValueError, "PANIC_TIMEOUT"):
                check_probe_kernel(image, sd_wait=True)
        check_probe_kernel(self.image(self.embedded(config)), sd_wait=True)
        for key in keys:
            bad = config.replace(key + b"=y", key + b"=m")
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, key.decode()):
                check_probe_kernel(self.image(self.embedded(bad)), sd_wait=True)

    def test_exclude_virtual_usb_host(self):
        for value in (b"m", b"y"):
            with self.assertRaisesRegex(ValueError, "virtual USB host"):
                check_probe_kernel(self.image(self.embedded(self.CONFIG + b"CONFIG_USB_DUMMY_HCD=" + value)),
                                   sd_wait=True)

    def test_sd_wait_log(self):
        good = (b"MIDB147PCE51: PID1 ready\r\nMIDB147PCE51: binderfs protocol 8 x3 ready\r\n"
                b"MIDB147PCE51: diskless SD wait entered\r\n")
        check_wait_log(good)
        for bad in (good * 2, good.replace(b"8 x3", b"7 x3"), good + b"requesting reboot",
                    good + b"Kernel panic", good + b"probe failed", good + b"Restarting system"):
            with self.assertRaises(ValueError):
                check_wait_log(bad)

    def test_storage_and_smp(self):
        for key in (b"CONFIG_BLOCK", b"CONFIG_MMC", b"CONFIG_SMP"):
            disabled = b"# " + key + b" is not set"
            for value in (b"", key + b"=y", key + b"=m", disabled + b"\n" + key + b"=y"):
                with self.subTest(value=value), self.assertRaisesRegex(ValueError, key.decode()):
                    check_probe_kernel(self.image(self.embedded(self.CONFIG.replace(disabled, value))))

    def test_missing_duplicate_or_corrupt_config(self):
        good = self.embedded(self.CONFIG)
        for data in (b"Linux", good * 2, good[:-8], good[:-10] + good[-8:],
                     self.embedded(b"CONFIG_IKCONFIG=y\n"), self.embedded(bytes((1 << 20) + 1))):
            with self.subTest(size=len(data)), self.assertRaises(ValueError):
                check_probe_kernel(self.image(data))

    def test_invalid_arm_payload(self):
        kernel = self.image(self.embedded(self.CONFIG))
        for offset in (36, 56, 68, 72, 96, len(kernel) - 52):
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                bad = kernel.copy()
                bad[offset] ^= 1
                check_probe_kernel(bad)
