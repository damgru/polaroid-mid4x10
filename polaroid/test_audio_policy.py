"""Exercise the Android 17 AIDL policy reader with the product's actual XML files."""
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
import unittest
from xml.etree import ElementTree

from android.check_product import AUDIO

ANDROID = Path(__file__).resolve().parent / "android"
BOARD = ANDROID / "mid4x10"
POLICY = "audio_policy_configuration.xml"


class PolicyTest(unittest.TestCase):
    def test_primary_devices(self):
        root = ElementTree.parse(BOARD / POLICY)
        primary = root.find("./modules/module[@name='primary']")
        self.assertEqual(primary.findtext("defaultOutputDevice"), "Speaker")
        ports = {p.get("tagName"): p for p in primary.findall("./devicePorts/devicePort")}
        for name, kind in (("Speaker", "OUT_SPEAKER"), ("Wired Headphones", "OUT_WIRED_HEADPHONE"),
                           ("Wired Headset", "OUT_WIRED_HEADSET"), ("Built-In Mic", "IN_BUILTIN_MIC")):
            port = ports[name]
            self.assertEqual(port.get("type"), "AUDIO_DEVICE_" + kind)
            self.assertIsNone(port.get("address"))
            direction = "input" if kind.startswith("IN_") else "output"
            mix = primary.find(f"./mixPorts/mixPort[@name='primary {direction}']")
            self.assertEqual(mix.get("maxOpenCount"), "1")
            self.assertEqual(port.find("profile").attrib, mix.find("profile").attrib)

    @unittest.skipUnless(os.getenv("AUDIO_PRODUCT"), "requires an Android 17 build with xsdc")
    def test_android_reader(self):
        product = Path(os.environ["AUDIO_PRODUCT"]).resolve()
        root = product.parents[3]
        hal = root / "hardware/interfaces/audio/aidl/default"
        xsdc = product.parents[2] / "host/linux-x86/bin/xsdc"
        schema = hal / "config/audioPolicy/audio_policy_configuration.xsd"
        manifest = ElementTree.parse(hal / "android.hardware.audio.service-aidl.xml")
        names = {h.findtext("fqname") for h in manifest.findall("hal")
                 if h.findtext("name") == "android.hardware.audio.core" and h.findtext("version") == "4"}
        self.assertEqual(names, {"IModule/default", "IModule/r_submix", "IModule/bluetooth", "IConfig/default"})
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            board = out / "device/polaroid/mid4x10"
            board.parent.mkdir(parents=True)
            board.symlink_to(BOARD)
            (out / "hardware").symlink_to(root / "hardware")
            (out / "frameworks").symlink_to(root / "frameworks")
            # Expand the audio include and AOSP effects makefile without starting another Soong build.
            result = subprocess.check_output(["make", "-s", "-f", "-"], cwd=out, text=True, input="""
inherit-product = $(if $(filter %audio.mk %audio_effects.mk,$(1)),$(eval include $(1)))
include device/polaroid/mid4x10/BoardConfig.mk
include device/polaroid/mid4x10/polaroid_mid4x10.mk
show:
	@echo $(PRODUCT_PACKAGES)
	@echo $(filter %xml,$(PRODUCT_COPY_FILES))
""")
            packages, copies = result.splitlines()
            self.assertEqual(set(packages.split()), AUDIO | {"android.hardware.power-service.example"})
            xml = copies.split()
            # The Go profile also includes a Launcher3 feature declaration.
            self.assertIn("frameworks/native/data/etc/android.software.app_widgets.xml:"
                          "system/vendor/etc/permissions/android.software.app_widgets.xml", xml)
            for pair in xml:
                src, dst = pair.split(":")
                if dst == "system/vendor/etc/permissions/android.software.app_widgets.xml":
                    continue
                self.assertEqual(Path(dst).parent, Path("system/vendor/etc"))
                shutil.copyfile(out / src, out / Path(dst).name)
            subprocess.run(["xmllint", "--nonet", "--noout", "--xinclude", "--schema", schema, POLICY],
                           cwd=out, check=True)
            subprocess.run([xsdc, schema, "-c", "-p", "android.audio.policy.configuration", "-o", out],
                           check=True)
            flags = subprocess.check_output(["pkg-config", "--cflags", "--libs", "libxml-2.0"], text=True)
            subprocess.run(["c++", "-std=c++17", "-include", "memory", "-I", out / "include",
                            "-I", root / "system/tools/xsdc/utils/include", ANDROID / "audio_policy_test.cpp",
                            *out.glob("*.cpp"), *shlex.split(flags), "-o", out / "reader"], cwd=out, check=True)
            subprocess.run([out / "reader", POLICY], cwd=out, check=True)
