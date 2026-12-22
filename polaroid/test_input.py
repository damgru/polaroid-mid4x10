import os
from pathlib import Path
import re
import subprocess
import unittest


BOARD = os.getenv("INPUT_DTB")
STOCK = os.getenv("STOCK_DTB")
PRODUCT = os.getenv("INPUT_PRODUCT")


def cells(tree, node, key):
    return [int(value) for value in subprocess.check_output(
        ["fdtget", "-tu", tree, node, key], text=True).split()]


def string(tree, node, key):
    return subprocess.check_output(["fdtget", "-ts", tree, node, key], text=True).strip()


@unittest.skipUnless(BOARD and STOCK, "set INPUT_DTB and STOCK_DTB")
class InputTreeTest(unittest.TestCase):
    def test_adc(self):
        old = "/adc@2006c000"
        adc = "/saradc@2006c000"
        self.assertEqual(cells(STOCK, old, "reg"), cells(BOARD, adc, "reg"))
        self.assertEqual(string(BOARD, adc, "status"), "okay")
        self.assertEqual(cells(STOCK, old + "/key", "io-channels"), cells(STOCK, old, "phandle") + [2])
        self.assertEqual(cells(BOARD, "/adc-keys", "io-channels"), cells(BOARD, adc, "phandle") + [2])
        ref = cells(STOCK, old, "rockchip,adc-vref")[0] * 1000
        self.assertEqual(ref, 1800000)
        self.assertEqual(cells(BOARD, adc, "vref-supply"), cells(BOARD, "/regulator-adc-ref", "phandle"))
        for limit in ("min", "max"):
            self.assertEqual(cells(BOARD, "/regulator-adc-ref", f"regulator-{limit}-microvolt"), [ref])
        self.assertEqual(cells(BOARD, "/adc-keys", "keyup-threshold-microvolt"), [ref])
        for vendor, name in (("vol-up", "volume-up"), ("vol-down", "volume-down"), ("back", "back")):
            before = f"{old}/key/{vendor}-key"
            after = f"/adc-keys/button-{name}"
            count, = cells(STOCK, before, "rockchip,adc_value")
            self.assertEqual(cells(BOARD, after, "linux,code"), cells(STOCK, before, "linux,code"))
            self.assertEqual(cells(BOARD, after, "press-threshold-microvolt"), [round(count * ref / 1024)])

    def test_power(self):
        for tree, bank, key, wake in (
                (STOCK, "/pinctrl@20008000/gpio2@20084000", "/adc@2006c000/key/power-key", "gpio-key,wakeup"),
                (BOARD, "/pinctrl/gpio@20084000", "/gpio-keys/button-power", "wakeup-source")):
            self.assertEqual(cells(tree, key, "gpios"), cells(tree, bank, "phandle") + [10, 1])
            self.assertEqual(cells(tree, key, "linux,code"), [116])
            self.assertEqual(cells(tree, key, wake), [])
        pin = "/pinctrl/buttons/power-button"
        self.assertEqual(cells(BOARD, "/gpio-keys", "pinctrl-0"), cells(BOARD, pin, "phandle"))
        self.assertEqual(cells(BOARD, pin, "rockchip,pins")[:3], [2, 10, 0])

    def test_touch_irq_route_and_unverified_controller(self):
        bus = "/i2c@2005a000"
        touch = bus + "/ts@40"
        bank = "/pinctrl@20008000/gpio0@2007c000"
        self.assertEqual(string(STOCK, touch, "compatible"), "gslX680")
        self.assertEqual(cells(STOCK, touch, "reg"), [0x40])
        self.assertEqual(cells(STOCK, bank, "reg"), cells(BOARD, "/pinctrl/gpio@2007c000", "reg"))
        # Vendor GPIO flags are not a mainline interrupt specifier.
        self.assertEqual(cells(STOCK, touch, "irp-gpio"), cells(STOCK, bank, "phandle") + [2, 4])
        for axis in ("x", "y"):
            self.assertEqual(cells(STOCK, touch, "revert_" + axis), [0])
        # Do not bind the QEMU model to an unidentified physical controller.
        new = bus + "/touchscreen@40"
        self.assertEqual(string(BOARD, new, "status"), "disabled")
        self.assertEqual(cells(BOARD, new, "reg"), [0x40])
        self.assertEqual(cells(BOARD, new, "interrupt-parent"),
                         cells(BOARD, "/pinctrl/gpio@2007c000", "phandle"))
        self.assertEqual(cells(BOARD, new, "interrupts"), [2, 4])  # IRQ_TYPE_LEVEL_HIGH
        self.assertEqual(cells(BOARD, new, "silead,max-fingers"), [5])
        for axis, maximum in (("x", 800), ("y", 480)):
            self.assertEqual(cells(BOARD, new, "touchscreen-size-" + axis), [maximum + 1])
        props = subprocess.check_output(["fdtget", "-p", BOARD, new], text=True).split()
        self.assertFalse({"compatible", "power-gpios", "reset-gpios"}.intersection(props))

    def test_motion(self):
        bus = "/i2c@2005a000"
        stock = bus + "/sensor@3d"
        new = bus + "/accelerometer@3d"
        self.assertEqual(string(STOCK, stock, "compatible"), "gs_stk8312")
        self.assertEqual(cells(STOCK, stock, "irq_enable"), [0])
        self.assertEqual(cells(STOCK, stock, "layout"), [6])
        self.assertEqual(string(BOARD, bus, "status"), "okay")
        self.assertEqual(string(BOARD, new, "compatible"), "sensortek,stk8312")
        self.assertEqual(cells(BOARD, new, "reg"), cells(STOCK, stock, "reg"))
        self.assertNotIn("interrupts", subprocess.check_output(["fdtget", "-p", BOARD, new], text=True))

    @unittest.skipUnless(PRODUCT, "set INPUT_PRODUCT to the AOSP mid4x10 product output")
    def test_android_key_layout(self):
        root = Path(PRODUCT).resolve().parents[3]
        layout = (root / "frameworks/base/data/keyboards/Generic.kl").read_text()
        for key, action in (("volume-up", "VOLUME_UP"), ("volume-down", "VOLUME_DOWN"),
                            ("back", "BACK"), ("power", "POWER")):
            group = "gpio" if key == "power" else "adc"
            code, = cells(BOARD, f"/{group}-keys/button-{key}", "linux,code")
            self.assertRegex(layout, re.compile(rf"^key\s+{code}\s+{action}\b", re.MULTILINE))


class MotionServiceTest(unittest.TestCase):
    def test_registration(self):
        from xml.etree import ElementTree
        board = Path(__file__).parent / "android/mid4x10"
        name = "android.hardware.sensors-service.mid4x10"
        files = board / "sensors"
        self.assertIn("device/polaroid/mid4x10/sensors.mk", (board / "polaroid_mid4x10.mk").read_text())
        self.assertIn("PRODUCT_PACKAGES += " + name, (board / "sensors.mk").read_text())
        bp = (files / "Android.bp").read_text()
        self.assertIn(f'name: "{name}"', bp)
        self.assertIn('init_rc: ["sensors.rc"]', bp)
        self.assertIn('vintf_fragments: ["sensors.xml"]', bp)
        xml = ElementTree.parse(files / "sensors.xml")
        self.assertEqual(xml.findtext("hal/version"), "3")
        self.assertIn('"android.hardware.sensors-V3-ndk"', bp)
        rc = (files / "sensors.rc").read_text()
        self.assertIn(f"service vendor.sensors-mid4x10 /vendor/bin/hw/{name}", rc)
        self.assertIn("interface aidl " + xml.findtext("hal/name") + "." + xml.findtext("hal/fqname"), rc)
        self.assertIn("user system", rc)
        self.assertIn("mkdir /config/iio/triggers/hrtimer/mid4x10", rc)

    def test_iio_permissions(self):
        board = Path(__file__).parent / "android/mid4x10"
        perms = [line.split() for line in (board / "ueventd.rc").read_text().splitlines() if "iio:" in line]
        self.assertIn(["/dev/iio:device*", "0400", "system", "system"], perms)
        prefix = "/devices/platform/2005a000.i2c/i2c-2/2-003d/iio:device"
        attrs = {"buffer/enable", "buffer/length", "in_accel_sampling_frequency", "current_timestamp_clock",
                 "trigger/current_trigger", "scan_elements/in_timestamp_en",
                 *(f"scan_elements/in_accel_{axis}_en" for axis in "xyz")}
        self.assertEqual({tuple(row) for row in perms if row[0].startswith("/sys/")},
                         {("/sys" + prefix + "*", attr, "0600", "system", "system") for attr in attrs})
        contexts = (board / "sepolicy/vendor/genfs_contexts").read_text()
        self.assertIn("genfscon sysfs " + prefix + " u:object_r:vendor_mid4x10_accel:s0", contexts)


class PowerMonitorTest(unittest.TestCase):
    @unittest.skipUnless(BOARD and STOCK, "set INPUT_DTB and STOCK_DTB")
    def test_rtc(self):
        rtc = "/i2c@20072000/rtc@51"
        self.assertEqual(string(STOCK, rtc, "compatible"), "rtc,hym8563")
        self.assertEqual(string(BOARD, rtc, "compatible"), "haoyu,hym8563")
        self.assertEqual(cells(BOARD, rtc, "reg"), cells(STOCK, rtc, "reg"))
        stock_bank = "/pinctrl@20008000/gpio3@20088000"
        bank, pin, flags = cells(STOCK, rtc, "irq_gpio")
        self.assertEqual([bank], cells(STOCK, stock_bank, "phandle"))
        self.assertEqual(cells(BOARD, rtc, "interrupt-parent"),
                         cells(BOARD, "/pinctrl/gpio@20088000", "phandle"))
        self.assertEqual([pin, flags], [11, 2])
        self.assertEqual(cells(BOARD, rtc, "interrupts"), [pin, 2])
        self.assertEqual(cells(BOARD, rtc, "wakeup-source"), [])
        self.assertEqual(cells(BOARD, rtc, "#clock-cells"), [0])
        self.assertEqual(string(BOARD, rtc, "status"), "disabled")

    @unittest.skipUnless(BOARD and STOCK, "set INPUT_DTB and STOCK_DTB")
    def test_pmic_and_curve(self):
        pmic = "/i2c@20072000/pmic@34"
        old = "/i2c@20072000/axp192@34/axp192-battery"
        self.assertEqual(string(BOARD, "/power-monitor", "compatible"), "polaroid,mid4x10-power")
        self.assertEqual(cells(BOARD, "/power-monitor", "pmic"), cells(BOARD, pmic, "phandle"))
        for node in ("/power-monitor", pmic, "/i2c@20072000"):
            self.assertEqual(string(BOARD, node, "status"), "disabled")
        driver = (Path(__file__).parent / "kernel/axp192/power.h").read_text()
        for name, key in (("voltage", "init-ocv-vol-table"), ("percent", "init-ocv-reg-table")):
            table = re.search(rf"{name}\[\] = {{([^}}]+)}}", driver).group(1)
            self.assertEqual(list(map(int, re.findall(r"\d+", table))), cells(STOCK, old, key))

    @unittest.skipUnless(PRODUCT, "set INPUT_PRODUCT to the AOSP mid4x10 product output")
    def test_health_service(self):
        from xml.etree import ElementTree
        root = Path(PRODUCT).resolve().parents[3]
        hal = root / "hardware/interfaces/health/aidl/default"
        name = "android.hardware.health-service.example"
        board = Path(__file__).parent / "android/mid4x10"
        self.assertIn("device/polaroid/mid4x10/health.mk", (board / "polaroid_mid4x10.mk").read_text())
        self.assertIn("PRODUCT_PACKAGES += " + name, (board / "health.mk").read_text())
        self.assertIn(f'name: "{name}"', (hal / "Android.bp").read_text())
        self.assertIn(f"service vendor.health-default /vendor/bin/hw/{name}", (hal / (name + ".rc")).read_text())
        xml = ElementTree.parse(hal / (name + ".xml"))
        self.assertEqual(xml.findtext("hal/version"), "5")
        self.assertEqual(xml.findtext("hal/fqname"), "IHealth/default")
        prefix = "genfscon sysfs /devices/platform/power-monitor/power_supply"
        rules = (board / "sepolicy/vendor/genfs_contexts").read_text().splitlines()
        self.assertCountEqual([line for line in rules if line.startswith(prefix)], [
            prefix + " u:object_r:sysfs_batteryinfo:s0",
            *(f"{prefix}/{name}/wakeup u:object_r:sysfs_wakeup:s0" for name in ("battery", "usb", "ac")),
        ])
