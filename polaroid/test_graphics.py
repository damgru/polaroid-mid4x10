"""Validate the Android HAL registrations and vendor file labels for the tablet."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from xml.etree import ElementTree

from android.build_minigbm_probe import core_sources
from android.check_product import GRAPHICS
from ram.mesa_files import dependencies

ALLOCATOR = "android.hardware.graphics.allocator-service.minigbm"
COMPOSER = "android.hardware.composer.hwc3-service.drm"


class GraphicsTest(unittest.TestCase):
    @unittest.skipUnless(os.getenv("GRAPHICS_PRODUCT"), "requires a Polaroid AOSP build")
    def test_modules_and_service_registration(self):
        product = Path(os.environ["GRAPHICS_PRODUCT"]).resolve()
        external = product.parents[3] / "external"
        modules = set((product / "all_modules.txt").read_text().splitlines())
        self.assertFalse({name for name in GRAPHICS - modules if not name.startswith("lib")})
        self.assertTrue(all(path.is_file() for path in core_sources(external / "minigbm")))
        gralloc = external / "minigbm/cros_gralloc"
        for base, binary, name, version, interface in (
            (gralloc / "aidl/allocator", ALLOCATOR, "allocator", "3", "IAllocator"),
            (external / "drm_hwcomposer/hwc3/hwc3-drm", COMPOSER, "composer3", "5", "IComposer"),
        ):
            rc = base.with_suffix(".rc").read_text()
            self.assertEqual(rc.splitlines()[0].split()[2], "/vendor/bin/hw/" + binary)
            hal = ElementTree.parse(base.with_suffix(".xml")).find("hal")
            self.assertEqual(hal.get("format"), "aidl")
            self.assertEqual(hal.findtext("name"), "android.hardware.graphics." + name)
            self.assertEqual(hal.findtext("version"), version)
            self.assertEqual(hal.findtext("interface/name"), interface)
            self.assertEqual(hal.findtext("interface/instance"), "default")
        mapper = ElementTree.parse(gralloc / "mapper_stablec/mapper.minigbm.xml").find("hal")
        self.assertEqual(mapper.get("format"), "native")
        self.assertEqual(mapper.findtext("version"), "5.0")
        self.assertEqual(mapper.findtext("interface/instance"), "minigbm")

    @unittest.skipUnless(os.getenv("GRAPHICS_POLICY"), "requires AOSP file contexts and matchpathcon")
    def test_service_and_library_contexts(self):
        policy = Path(os.environ["GRAPHICS_POLICY"])
        board = Path(__file__).parent / "android/mid4x10/sepolicy/vendor/file_contexts"
        expected = {"bin/hw/android.hardware.sensors-service.mid4x10": "hal_sensors_default_exec",
                    "bin/hw/" + ALLOCATOR: "hal_graphics_allocator_default_exec",
                    "bin/hw/" + COMPOSER: "hal_graphics_composer_default_exec"}
        for library in ("hw/mapper.minigbm", "hw/gralloc.minigbm", "libminigbm_gralloc",
                        "libdrm", "libgallium_dri", "egl/libEGL_mid4x10", "egl/libGLESv2_mid4x10",
                        "egl/libGLESv1_CM_mid4x10"):
            expected["lib/" + library + ".so"] = "same_process_hal_file"
        with tempfile.TemporaryDirectory() as tmp:
            contexts = Path(tmp) / "file_contexts"
            contexts.write_bytes(b"\n".join(p.read_bytes() for p in
                                 (policy / "plat_file_contexts", policy / "vendor_file_contexts", board)))
            devices = ["card0", "card1", "renderD128", "controlD64", "card10", "renderD129"]
            result = subprocess.run(["matchpathcon", "-N", "-n", "-f", contexts,
                                     "/dev/dri", *("/dev/dri/" + node for node in devices)],
                                    check=True, text=True, capture_output=True)
            self.assertEqual(result.stdout.splitlines(),
                             ["u:object_r:gpu_device:s0"] + ["u:object_r:graphics_device:s0"] * 2 + ["u:object_r:gpu_device:s0"] +
                             ["u:object_r:device:s0"] * 3)
            for root in ("/vendor/", "/system/vendor/"):
                result = subprocess.run(["matchpathcon", "-N", "-n", "-f", contexts,
                                         *(root + path for path in expected)],
                                        check=True, text=True, capture_output=True)
                self.assertEqual(result.stdout.splitlines(),
                                 [f"u:object_r:{label}:s0" for label in expected.values()])

    @unittest.skipUnless(os.getenv("GRALLOC_OUT"), "requires ARM gralloc probe libraries")
    def test_gralloc_runtime_loading(self):
        out = Path(os.environ["GRALLOC_OUT"])
        client = dependencies(out / "libmid4x10_gralloc_probe.so")
        hal = dependencies(out / "gralloc.minigbm.so")
        self.assertIn("libhardware.so", client)
        self.assertNotIn("gralloc.minigbm.so", client)
        self.assertNotIn("libmid4x10_minigbm_probe.so", client)
        self.assertIn("libmid4x10_minigbm_probe.so", hal)
        self.assertIn("libdmabufheap.so", hal)
        mapper = out / "mapper.minigbm.so"
        if mapper.exists():
            self.assertIn(mapper.name, client)
            self.assertIn("libgralloctypes.so", dependencies(mapper))
        else:
            self.assertNotIn(mapper.name, client)
