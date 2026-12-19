import unittest

from android.check_product import EXPECTED, check


class ProductTest(unittest.TestCase):
    def setUp(self):
        self.values = dict(EXPECTED, PRODUCT_USE_DYNAMIC_PARTITIONS="",
                           PRODUCT_VENDOR_PROPERTIES="ro.config.low_ram=true ro.zygote?=zygote32")

    def verify(self, **overrides):
        values = {**self.values, **overrides}
        check("\n".join(f"{key}='{value}'" for key, value in values.items()))

    def test_valid(self):
        self.verify()

    def test_wrong_release_arch_or_layout(self):
        for key, value in (("PLATFORM_VERSION", "16"), ("TARGET_ARCH", "arm64"),
                           ("TARGET_CPU_VARIANT", "generic"), ("TARGET_SCREEN_DENSITY", "240"),
                           ("BOARD_SYSTEMIMAGE_PARTITION_SIZE", "1073741824"),
                           ("PRODUCT_USE_DYNAMIC_PARTITIONS", "true")):
            with self.subTest(key=key), self.assertRaises(SystemExit):
                self.verify(**{key: value})

    def test_missing_or_conflicting_vendor_flags(self):
        flags = self.values["PRODUCT_VENDOR_PROPERTIES"]
        for value in ("", "ro.zygote=zygote32", flags + " ro.zygote=zygote64",
                      flags + " ro.config.low_ram=false"):
            with self.subTest(value=value), self.assertRaises(SystemExit):
                self.verify(PRODUCT_VENDOR_PROPERTIES=value)
