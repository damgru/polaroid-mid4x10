import unittest

from android.check_product import (
    AUDIO, BOARD_FLAGS, EXPECTED, GRAPHICS, HEALTH, INSTALL, NETWORK, POWER_SERVICE, SENSORS,
    REFERENCE_SERVICES, VM_HAL, VM_PRODUCT, check,
)


REQUIRED = AUDIO | HEALTH | NETWORK | SENSORS | {POWER_SERVICE}


class ProductTest(unittest.TestCase):
    def setUp(self):
        self.values = dict(EXPECTED, PRODUCT_USE_DYNAMIC_PARTITIONS="", PRODUCT_PACKAGES=" ".join(REQUIRED),
                           PRODUCT_SYSTEM_PROPERTIES="ro.adb.secure=1",
                           PRODUCT_VENDOR_PROPERTIES="ro.config.low_ram=true ro.zygote?=zygote32 media.c2.hal.selection=aidl")

    def verify(self, **overrides):
        values = {**self.values, **overrides}
        check("\n".join(f"{key}='{value}'" for key, value in values.items()))

    def test_reject_compression_override(self):
        with self.assertRaisesRegex(SystemExit, "PRODUCT_COMPRESSED_APEX"):
            self.verify(PRODUCT_COMPRESSED_APEX="true")

    def test_reject_uffd_mismatch(self):
        with self.assertRaisesRegex(SystemExit, "PRODUCT_ENABLE_UFFD_GC"):
            self.verify(PRODUCT_ENABLE_UFFD_GC="false")

    def test_valid(self):
        self.verify()

    def test_required_hardware_modules(self):
        for package in REQUIRED:
            with self.subTest(package=package), self.assertRaises(SystemExit):
                self.verify(PRODUCT_PACKAGES=" ".join(REQUIRED - {package}))

    def test_reference_services_are_vm_debug_only(self):
        debug = " ".join(sorted(VM_HAL))
        values = dict(self.values, TARGET_PRODUCT=VM_PRODUCT, PRODUCT_PACKAGES_DEBUG=debug,
                      PRODUCT_SYSTEM_PROPERTIES="ro.adb.secure=1 ro.hw_timeout_multiplier=50 service.sf.prime_shader_cache=0")
        data = "\n".join(f"{key}='{value}'" for key, value in values.items())
        check(data, vm=True)
        for replacement in ("", "ro.hw_timeout_multiplier=1", "ro.hw_timeout_multiplier?=50"):
            with self.assertRaisesRegex(SystemExit, "hw_timeout_multiplier"):
                check(data.replace("ro.hw_timeout_multiplier=50", replacement), vm=True)
        for replacement in ("", "service.sf.prime_shader_cache=1", "service.sf.prime_shader_cache?=0"):
            with self.assertRaisesRegex(SystemExit, "prime_shader_cache"):
                check(data.replace("service.sf.prime_shader_cache=0", replacement), vm=True)
        for module in VM_HAL:
            with self.assertRaises(SystemExit):
                check(data.replace(module, ""), vm=True)
            with self.assertRaises(SystemExit):
                self.verify(PRODUCT_PACKAGES_DEBUG=module)
            with self.assertRaises(SystemExit):
                self.verify(PRODUCT_PACKAGES_DEBUG=module + ":32")
            with self.assertRaises(SystemExit):
                self.verify(PRODUCT_PACKAGES=self.values["PRODUCT_PACKAGES"] + " " + module)

    def test_standalone_reference_services(self):
        for module in REFERENCE_SERVICES:
            for name in (module, module + ":32"):
                with self.subTest(name=name), self.assertRaisesRegex(SystemExit, "standalone reference"):
                    self.verify(PRODUCT_PACKAGES_DEBUG=name)
                with self.assertRaisesRegex(SystemExit, "standalone reference"):
                    self.verify(PRODUCT_PACKAGES=self.values["PRODUCT_PACKAGES"] + " " + name)

    def test_codec2_aidl_only_on_vendor(self):
        flags = self.values["PRODUCT_VENDOR_PROPERTIES"]
        for prop in ("", "media.c2.hal.selection=hidl", "media.c2.hal.selection?=aidl"):
            with self.assertRaisesRegex(SystemExit, "media.c2"):
                self.verify(PRODUCT_VENDOR_PROPERTIES=flags.replace("media.c2.hal.selection=aidl", prop))
        with self.assertRaisesRegex(SystemExit, "media.c2"):
            self.verify(PRODUCT_SYSTEM_PROPERTIES="media.c2.hal.selection=hidl")

    def test_host_authorization(self):
        for setting in ("", "ro.adb.secure=0", "ro.adb.secure?=1", "ro.adb.secure=1 ro.adb.secure=1"):
            with self.subTest(setting=setting), self.assertRaisesRegex(SystemExit, "ro.adb.secure"):
                self.verify(PRODUCT_SYSTEM_PROPERTIES=setting)
        for key in ("VENDOR", "PRODUCT", "ODM", "SYSTEM_EXT"):
            var = f"PRODUCT_{key}_PROPERTIES"
            with self.subTest(key=key), self.assertRaisesRegex(SystemExit, "ro.adb.secure"):
                self.verify(**{var: self.values.get(var, "") + " ro.adb.secure=0"})

    def test_device_preserves_shader_cache_default(self):
        for key in ("SYSTEM", "VENDOR", "PRODUCT", "ODM", "SYSTEM_EXT"):
            with self.subTest(key=key), self.assertRaisesRegex(SystemExit, "prime_shader_cache"):
                self.verify(**{f"PRODUCT_{key}_PROPERTIES": "service.sf.prime_shader_cache=0"})

    def test_device_preserves_default_timeouts(self):
        for key in ("SYSTEM", "VENDOR", "PRODUCT", "ODM", "SYSTEM_EXT"):
            with self.subTest(key=key), self.assertRaisesRegex(SystemExit, "hw_timeout_multiplier"):
                self.verify(**{f"PRODUCT_{key}_PROPERTIES": "ro.hw_timeout_multiplier?=50"})

    def test_reject_conflicting_power_providers(self):
        packages = self.values["PRODUCT_PACKAGES"] + " power.default"
        self.verify(PRODUCT_PACKAGES=packages)
        for extra in (POWER_SERVICE, "com.android.hardware.power"):
            with self.subTest(extra=extra), self.assertRaisesRegex(SystemExit, "AIDL Power"):
                self.verify(PRODUCT_PACKAGES=packages + " " + extra)
            with self.subTest(debug=extra), self.assertRaisesRegex(SystemExit, "AIDL Power"):
                self.verify(PRODUCT_PACKAGES_DEBUG=extra)
        with self.assertRaisesRegex(SystemExit, "AIDL Power"):
            self.verify(PRODUCT_PACKAGES=packages.replace(POWER_SERVICE, ""), PRODUCT_PACKAGES_DEBUG=POWER_SERVICE)

    def test_one_power_provider_for_hint_manager(self):
        from pathlib import Path
        import subprocess
        import xml.etree.ElementTree as ET

        board = Path(__file__).parent / "android/mid4x10"
        result = subprocess.check_output(
            ["make", "--no-print-directory", "-s", "-f", "-"], cwd=board, text=True,
            input="""PRODUCT_PACKAGES := power.default
include polaroid_mid4x10.mk
show:
\t@echo $(PRODUCT_PACKAGES) $(PRODUCT_PACKAGES_DEBUG)
""")
        packages = result.split()
        self.assertEqual(packages.count("power.default"), 1)
        self.assertEqual(packages.count("android.hardware.power-service.example"), 1)
        self.assertNotIn("com.android.hardware.power", packages)
        # The service installs its own fragment. Do not duplicate it in the device root.
        names = ET.parse(board / "manifest.xml").findall("hal/name")
        self.assertNotIn("android.hardware.power", [node.text for node in names])

    def test_no_example_sensors(self):
        with self.assertRaises(SystemExit):
            self.verify(PRODUCT_PACKAGES=self.values["PRODUCT_PACKAGES"] + " com.android.hardware.sensors")

    def test_graphics_requires_all_packages_and_matching_properties(self):
        self.values["PRODUCT_VENDOR_PROPERTIES"] += (
            " ro.hardware.egl=mid4x10 ro.hardware.gralloc=minigbm ro.opengles.version=131072")
        self.values["PRODUCT_PACKAGES"] = " ".join(sorted(REQUIRED | GRAPHICS))
        data = "\n".join(f"{key}='{value}'" for key, value in self.values.items())
        check(data, graphics=True)
        for token in (*GRAPHICS, "ro.hardware.gralloc=minigbm", "ro.hardware.egl=mid4x10",
                      "ro.opengles.version=131072"):
            with self.subTest(token=token), self.assertRaises(SystemExit):
                check(data.replace(token, ""), graphics=True)

    def test_full_product_rejects_missing_or_shadowed_board_files(self):
        values = dict(self.values, **BOARD_FLAGS)
        values["PRODUCT_PACKAGES"] += " " + " ".join(GRAPHICS)
        values["PRODUCT_VENDOR_PROPERTIES"] += (
            " ro.hardware.egl=mid4x10 ro.hardware.gralloc=minigbm ro.opengles.version=131072")
        values["PRODUCT_COPY_FILES"] = " ".join(f"{src}:{dest}" for dest, src in INSTALL.items())
        values["PRODUCT_PRODUCT_PROPERTIES"] = " ".join(
            f"bluetooth.profile.{profile}.enabled=true" for profile in
            ("a2dp.source", "avrcp.target", "gatt", "hid.host", "opp"))
        data = "\n".join(f"{key}='{value}'" for key, value in values.items())
        check(data, full=True)
        vm = dict(values, TARGET_PRODUCT=VM_PRODUCT, PRODUCT_PACKAGES_DEBUG=" ".join(VM_HAL),
                  PRODUCT_SYSTEM_PROPERTIES="ro.adb.secure=1 ro.hw_timeout_multiplier=50 service.sf.prime_shader_cache=0",
                  BOARD_VENDOR_SEPOLICY_DIRS=values["BOARD_VENDOR_SEPOLICY_DIRS"] + " device/polaroid/mid4x10/sepolicy/vm",
                  SYSTEM_EXT_PRIVATE_SEPOLICY_DIRS=values["SYSTEM_EXT_PRIVATE_SEPOLICY_DIRS"] +
                  " device/polaroid/mid4x10/sepolicy/vm_system_ext")
        tablet_rule = "fstab.mid4x10:system/etc/fstab.mid4x10"
        vm_rule = "fstab.mid4x10.vm:system/etc/fstab.mid4x10"
        vm_data = "\n".join(f"{key}='{value}'" for key, value in vm.items())
        check(vm_data.replace(tablet_rule, vm_rule), full=True, vm=True)
        with self.assertRaisesRegex(SystemExit, "fstab.mid4x10"):
            check(vm_data, full=True, vm=True)
        with self.assertRaisesRegex(SystemExit, "fstab.mid4x10"):
            check(data.replace(tablet_rule, vm_rule), full=True)
        common = values["SYSTEM_EXT_PRIVATE_SEPOLICY_DIRS"]
        vm_path = vm["SYSTEM_EXT_PRIVATE_SEPOLICY_DIRS"]
        for invalid in ("", vm_path):
            with self.assertRaisesRegex(SystemExit, "SYSTEM_EXT_PRIVATE_SEPOLICY_DIRS"):
                check(data.replace(common, invalid), full=True)
        with self.assertRaisesRegex(SystemExit, "SYSTEM_EXT_PRIVATE_SEPOLICY_DIRS"):
            check(vm_data.replace(tablet_rule, vm_rule).replace(vm_path, common), full=True, vm=True)
        for dest, src in INSTALL.items():
            rule = f"{src}:{dest}"
            with self.subTest(dest=dest), self.assertRaises(SystemExit):
                check(data.replace(rule, ""), full=True)
            with self.subTest(duplicate=dest), self.assertRaises(SystemExit):
                check(data.replace(rule, f"other:{dest} {rule}"), full=True)
        for token in ("bluetooth.profile.a2dp.source.enabled=true", "NL80211", "libEGL_mid4x10",
                      "device/polaroid/mid4x10/manifest.xml", "202604",
                      "device/polaroid/mid4x10/overlay", "device/polaroid/mid4x10/sepolicy/vendor"):
            with self.subTest(token=token), self.assertRaises(SystemExit):
                check(data.replace(token, ""), full=True)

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


class FstabProductTest(unittest.TestCase):
    def test_only_vm_writable_partitions_skip_trim(self):
        from pathlib import Path
        import subprocess
        board = Path(__file__).parent / "android/mid4x10"
        tablet = (board / "fstab.mid4x10").read_bytes()
        self.assertNotIn(b"notrim", tablet)
        writable = {b"/data", b"/metadata"}
        rows = tablet.splitlines()
        self.assertEqual({row.split()[1] for row in rows}, writable | {b"/system"})
        expected = b"".join(row + (b",notrim" if row.split()[1] in writable else b"") + b"\n"
                            for row in rows)
        self.assertEqual((board / "fstab.mid4x10.vm").read_bytes(), expected)
        for product, suffix in (("polaroid_mid4x10", ""), (VM_PRODUCT, ".vm"), ("other_vm", "")):
            output = subprocess.check_output(
                ["make", "--no-print-directory", "-s", "-f", "-", "TARGET_PRODUCT=" + product],
                cwd=board, text=True, input="""TARGET_COPY_OUT_SYSTEM := system
include polaroid_mid4x10.mk
show:
\t@echo $(PRODUCT_COPY_FILES)
""")
            rules = [item for item in output.split() if item.endswith(":system/etc/fstab.mid4x10")]
            self.assertEqual(rules, [f"device/polaroid/mid4x10/fstab.mid4x10{suffix}:system/etc/fstab.mid4x10"])


class VmGraphicsTest(unittest.TestCase):
    def test_minigbm_config_only_in_vm_product(self):
        from pathlib import Path
        import subprocess
        board = Path(__file__).parent / "android/mid4x10"
        name = "mid4x10-vm-minigbm.rc"
        for vm in (False, True):
            product = "polaroid_mid4x10_vm.mk" if vm else "polaroid_mid4x10.mk"
            output = subprocess.check_output(
                ["make", "--no-print-directory", "-s", "-f", "-"], cwd=board, text=True,
                input=f"TARGET_COPY_OUT_SYSTEM := system\ninclude {product}\n"
                      "show:\n\t@echo $(PRODUCT_COPY_FILES)\n")
            rules = [item for item in output.split() if name in item]
            expected = f"device/polaroid/mid4x10/{name}:system/etc/init/{name}"
            self.assertEqual(rules, [expected] if vm else [])


class SwapProductTest(unittest.TestCase):
    def test_swap_files_and_label(self):
        from pathlib import Path
        import subprocess
        board = Path(__file__).parent / "android/mid4x10"
        result = subprocess.check_output(
            ["make", "--no-print-directory", "-s", "-f", "-"], cwd=board, text=True,
            input="""TARGET_COPY_OUT_SYSTEM := system
TARGET_COPY_OUT_VENDOR := system/vendor
include BoardConfig.mk
include polaroid_mid4x10.mk
show:
\t@echo $(PRODUCT_COPY_FILES)
\t@echo $(BOARD_VENDOR_SEPOLICY_DIRS)
""")
        copies, policy = result.splitlines()
        prefix = "device/polaroid/mid4x10/"
        self.assertEqual(set(copies.split()), {
            "frameworks/native/data/etc/android.software.app_widgets.xml:"
            "system/vendor/etc/permissions/android.software.app_widgets.xml",
            prefix + "fstab.mid4x10:system/etc/fstab.mid4x10",
            prefix + "mid4x10-storage.rc:system/etc/init/mid4x10-storage.rc",
            prefix + "fstab.mid4x10.zram:system/etc/fstab.mid4x10.zram",
            prefix + "mid4x10-zram.rc:system/etc/init/mid4x10-zram.rc",
            prefix + "mid4x10-prng.rc:system/system_ext/etc/init/mid4x10-prng.rc",
            prefix + "mid4x10-usb.rc:system/etc/init/mid4x10-usb.rc",
        })
        self.assertEqual(policy, prefix + "sepolicy/vendor")
        contexts = (board / "sepolicy/vendor/file_contexts").read_text().splitlines()
        self.assertEqual([field for line in contexts if line.startswith("/dev/") for field in line.split()],
                         ["/dev/block/zram0", "u:object_r:swap_block_device:s0",
                          "/dev/block/by-name/mid4x10-data", "u:object_r:userdata_block_device:s0",
                          "/dev/rfkill", "u:object_r:vendor_mid4x10_rfkill_device:s0",
                          "/dev/dri", "u:object_r:gpu_device:s0",
                          "/dev/dri/card0", "u:object_r:graphics_device:s0",
                          "/dev/dri/card1", "u:object_r:graphics_device:s0",
                          "/dev/dri/renderD128", "u:object_r:gpu_device:s0"])
        self.assertEqual((board / "mid4x10-storage.rc").read_text().split(),
                         ["on", "late-fs", "mount_all", "/system/etc/fstab.mid4x10", "--late"])
        self.assertEqual((board / "fstab.mid4x10.zram").read_text().split(),
                         ["/dev/block/zram0", "none", "swap", "defaults",
                          "zramsize=536870912,swapprio=100"])
