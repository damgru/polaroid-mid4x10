"""Check the optional Android graphics modules without publishing the binaries."""
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from android.build_mesa import check_drivers, mesa_source
from android.package_mesa import module
from ram.mesa_files import DRIVERS, dependencies


class MesaTest(unittest.TestCase):
    def test_vkms_fallback_is_vm_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "external/mesa3d"
            target = src / "src/egl/drivers/dri2/platform_android.c"
            target.parent.mkdir(parents=True)
            target.write_bytes(b"unknown EGL implementation")
            self.assertEqual(mesa_source(root, root, vm_softpipe=False), src)
            with self.assertRaisesRegex(ValueError, "Unexpected Mesa Android EGL"):
                mesa_source(root, root, vm_softpipe=True)
            with self.assertRaisesRegex(ValueError, "VM Softpipe"):
                mesa_source(root, root, vm_softpipe=False, vm_lvds=True)
            with self.assertRaisesRegex(ValueError, "VM Softpipe"):
                mesa_source(root, root, vm_softpipe=False, vm_neon_pack=True)
            self.assertFalse((root / "mesa-source").exists())

    @unittest.skipUnless(os.getenv("MESA_AOSP"), "requires Android 17 Mesa source")
    def test_vkms_patch_on_private_copy(self):
        aosp = Path(os.environ["MESA_AOSP"])
        path = Path("src/egl/drivers/dri2/platform_android.c")
        original = aosp / "external/mesa3d" / path
        before = original.read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "external/mesa3d" / path
            src.parent.mkdir(parents=True)
            src.write_bytes(before)
            with self.assertRaisesRegex(ValueError, "Unexpected Gallium"):
                mesa_source(root, root, vm_softpipe=True)
            for name in ("frontends/dri/drisw.c", "winsys/sw/dri/dri_sw_winsys.c",
                         "frontends/dri/dri2.c", "drivers/softpipe/sp_screen.c"):
                rel = Path("src/gallium") / name
                dest = root / "external/mesa3d" / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes((aosp / "external/mesa3d" / rel).read_bytes())
            devices = Path("src/egl/main/egldevice.c")
            target = root / "external/mesa3d" / devices
            target.parent.mkdir(parents=True)
            with self.assertRaisesRegex(ValueError, "Unexpected Mesa EGL device"):
                mesa_source(root, root, vm_softpipe=True)
            target.write_bytes((aosp / "external/mesa3d" / devices).read_bytes())
            options = Path("src/util/os_misc.c")
            lookup = root / "external/mesa3d" / options
            lookup.parent.mkdir(parents=True)
            lookup.write_text("changed source")
            with self.assertRaisesRegex(ValueError, "Unexpected Mesa option lookup"):
                mesa_source(root, root, vm_softpipe=True)
            lookup.write_bytes((aosp / "external/mesa3d" / options).read_bytes())
            generator = Path("src/util/format/u_format_pack.py")
            local = root / "external/mesa3d" / generator
            local.parent.mkdir(parents=True)
            local.write_text("changed generator")
            with self.assertRaisesRegex(ValueError, "Unexpected Mesa RGBA"):
                mesa_source(root, root, vm_softpipe=True, vm_neon_pack=True)
            original_pack = (aosp / "external/mesa3d" / generator).read_bytes()
            local.write_bytes(original_pack)
            private = mesa_source(root, root, vm_softpipe=True)
            self.assertEqual((private / generator).read_bytes(), original_pack)
            neon = mesa_source(root, root / "neon", vm_softpipe=True, vm_neon_pack=True)
            self.assertIn(b"vmlaq_n_f32", (neon / generator).read_bytes())
            self.assertEqual(local.read_bytes(), original_pack)
            self.assertIn(b'prefices[] = { "debug.", "vendor.", "" }', lookup.read_bytes())
            self.assertIn(b'prefices[] = { "debug.", "" }', (private / options).read_bytes())
            self.assertNotIn(b'"vendor."', (private / options).read_bytes())
            scan = (private / devices).read_bytes()
            refresh = scan.index(b"_eglDeviceRefreshList(void)")
            gate = scan.index(b"if (!vm_display_process())", refresh)
            enumerate_drm = scan.index(b"drmGetDevices2(", refresh)
            self.assertIn(b"return count;", scan[gate:enumerate_drm])
            role = (private / "src/egl/main/vm_display.h").read_bytes()
            self.assertIn(b"getegid() == 1003 && (uid == 1000 || uid == 1003)", role)
            self.assertIn(b"DRM_PRIME_CAP_IMPORT", (private / "src/gallium/frontends/dri/drisw.c").read_bytes())
            winsys = (private / "src/gallium/winsys/sw/dri/dri_sw_winsys.c").read_bytes()
            for guard in (b"DMA_BUF_IOCTL_SYNC", b"size > SIZE_MAX", b"fstat(dt->fd", b"whandle->offset"):
                self.assertIn(guard, winsys)
            gallium = private / "src/gallium"
            screen = (gallium / "drivers/softpipe/sp_screen.c").read_bytes()
            self.assertIn(b"format == PIPE_FORMAT_IYUV || format == PIPE_FORMAT_R8_B8_G8_420_UNORM", screen)
            dri = (gallium / "frontends/dri/dri2.c").read_bytes()
            layout = dri[dri.index(b"static bool\nvm_yv12_layout"):dri.index(b"struct dri_image *\ndri2_from_dma_bufs")]
            structure = winsys[winsys.index(b"struct dri_sw_displaytarget\n{"):]
            callbacks = winsys[winsys.index(b"static void\ndri_sw_displaytarget_destroy"):
                               winsys.index(b"static bool\ndri_sw_displaytarget_get_handle")]
            (root / "actual.inc").write_bytes(layout + structure[:structure.index(b"};") + 2] + b"\n" + callbacks)
            harness = Path(__file__).resolve().parent / "android/test_vm_yv12.c"
            subprocess.run(["cc", "-std=c17", "-Wall", "-Werror", "-O1", "-I", root,
                            harness, "-o", root / "test"], check=True)
            subprocess.run([root / "test"], check=True)
            self.assertEqual(src.read_bytes(), before)
            patched = (private / path).read_bytes()
            self.assertIn(b'strcmp(version->name, "vkms") == 0', patched)
            self.assertIn(b'dri2_setup_device(disp, vkms)', patched)
            self.assertIn(b'!drmIsMaster(fd) || drmDropMaster(fd) == 0', patched)
            gate = patched.index(b'if (disp->Options.ForceSoftware && !vm_display_process())')
            skip = patched.index(b'force_pure_swrast = true;', gate)
            normal = patched.index(b'device_opened = droid_open_device(', skip)
            fallback = patched.index(b'loader_open_device("/dev/dri/card0")', normal)
            self.assertIn(b'if (!force_pure_swrast)', patched[skip:normal])
            self.assertIn(b'&& !force_pure_swrast)', patched[normal:fallback])
            self.assertNotEqual(patched, before)
            lvds = mesa_source(root, root / "lvds", vm_softpipe=True, vm_lvds=True)
            rockchip = (lvds / path).read_bytes()
            start = rockchip.index(b'if (disp->Options.ForceSoftware && !vm_display_process())')
            end = rockchip.index(b'if ((!device_opened && disp->Options.ForceSoftware)', start)
            (root / "selection.inc").write_bytes(rockchip[start:end])
            subprocess.run(["cc", "-std=c17", "-Wall", "-Werror", "-O1", "-I", root,
                            harness.with_name("test_vm_egl.c"), "-o", root / "test_egl"], check=True)
            subprocess.run([root / "test_egl"], check=True)
            self.assertIn(b'strcmp(version->name, "rockchip") == 0', rockchip)
            self.assertEqual((private / path).read_bytes(), patched)
            self.assertEqual(src.read_bytes(), before)

    @unittest.skipUnless(os.getenv("MESA_AOSP"), "requires pristine Android 17 minigbm source")
    def test_vkms_gralloc_patch(self):
        path = Path("cros_gralloc/cros_gralloc_driver.cc")
        original = Path(os.environ["MESA_AOSP"]) / "external/minigbm" / path
        before = original.read_bytes()
        self.assertEqual(hashlib.sha256(before).hexdigest(),
                         "98e9054d5f98c3d107c25be6ac240c0b4bb858717860657641479595d3ec3103")
        patch = Path(__file__).resolve().parent / "android/mid4x10-vkms-gralloc.patch"
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / path
            src.parent.mkdir()
            src.write_bytes(before)
            subprocess.run(["git", "apply", "--unidiff-zero", patch], cwd=tmp, check=True)
            after = src.read_bytes()
            self.assertIn(b'!strcmp(drv_get_name(drv), "vkms") && drmIsMaster(fd) && drmDropMaster(fd)', after)
            self.assertEqual(after.count(b"drmDropMaster("), 1)
            subprocess.run(["git", "apply", "--reverse", "--unidiff-zero", patch], cwd=tmp, check=True)
            self.assertEqual(src.read_bytes(), before)

    @unittest.skipUnless(os.getenv("MESA_VM_BUILD") and os.getenv("MESA_DEVICE_BUILD"),
                         "requires both unstripped Mesa builds")
    def test_softpipe_is_opt_in(self):
        for name, softpipe in (("MESA_VM_BUILD", True), ("MESA_DEVICE_BUILD", False)):
            library = Path(os.environ[name]) / "mesa/src/gallium/targets/dri/libgallium_dri.so"
            check_drivers(library, vm_softpipe=softpipe)
            with self.assertRaisesRegex(ValueError, "softpipe selection"):
                check_drivers(library, vm_softpipe=not softpipe)

    @unittest.skipUnless(os.getenv("LVDS_KERNEL_SOURCE"), "requires private Linux source")
    def test_lvds_render_kernel(self):
        kernel = Path(__file__).resolve().parent / "kernel"
        driver = Path("drivers/gpu/drm/rockchip/rockchip_drm_drv.c")
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp) / "linux"
            src = tree / driver
            src.parent.mkdir(parents=True)
            src.write_bytes((Path(os.environ["LVDS_KERNEL_SOURCE"]) / driver).read_bytes())
            subprocess.run(["git", "apply", "--unidiff-zero", kernel / "mid4x10-lvds-render-test.patch"],
                           cwd=tree, check=True)
            text = src.read_text()
            guard = text.index('of_machine_is_compatible("linux,dummy-virt")')
            board = text.index('of_machine_is_compatible("polaroid,midb147pce51")', guard)
            self.assertEqual(text.count("DRIVER_RENDER"), 1)
            self.assertLess(board, text.index("driver_features |= DRIVER_RENDER"))
            out = Path(tmp) / "sd"
            ret = subprocess.run(["bash", kernel / "build-sd.sh", "--android", tree, out],
                                 capture_output=True, text=True)
            self.assertNotEqual(ret.returncode, 0)
            self.assertIn("isolated QEMU kernel only", ret.stderr)
            self.assertFalse(out.exists())

    @unittest.skipUnless(os.getenv("LVDS_ALLOC") and os.getenv("LVDS_RENDER_ALLOC"),
                         "requires both private LVDS allocations")
    def test_lvds_render_client(self):
        for name, enabled in (("LVDS_ALLOC", False), ("LVDS_RENDER_ALLOC", True)):
            lib = Path(os.environ[name]) / "libminigbm_gralloc.so"
            self.assertIn("libdrm.so", dependencies(lib))
            data = lib.read_bytes()
            self.assertIn(b"Failed to release Rockchip master", data)
            self.assertNotIn(b"QEMU VKMS render client", data)
            for marker in (b"QEMU Rockchip render client: guarded PRIME imports",
                           b"Rockchip client rejected invalid or unsupported DMA-BUF"):
                self.assertEqual(marker in data, enabled)

    def test_split_mapper_requires_distinct_devices_and_both_readbacks(self):
        from ram.mapper_render import verify

        log = b"""VKMS separate devices card0 renderD129 verified
VKMS Mapper5 uid=10064 card0=EACCES renderD129 1024x600 CPU pixels verified
VKMS card0 readback confirmed 1024x600 pixels=614400
VKMS Mapper5 uid=10064 card0=EACCES renderD129 1x1 CPU pixels verified
VKMS card0 readback confirmed 1x1 pixels=1
VKMS mapper PASS
MIDB147PCE51: Android child exited cleanly
"""
        self.assertTrue(verify(log, False, split=True))
        frames = (b"VKMS camera NV12 640x480 renderD129 pixels verified\n"
                  b"VKMS camera NV12 638x480 renderD129 pixels verified\n")
        camera = log.replace(b"VKMS mapper PASS", frames + b"VKMS mapper PASS")
        self.assertTrue(verify(camera, False, split=True, camera=True))
        for bad in (log, camera.replace(b"638x480", b"640x480"),
                    camera.replace(b"640x480 renderD129", b"640x480 renderD128"),
                    camera.replace(frames, frames * 2)):
            with self.subTest(log=bad), self.assertRaises(ValueError):
                verify(bad, False, split=True, camera=True)
        single = log.split(b"\n", 1)[1].replace(b"renderD129", b"renderD128")
        self.assertTrue(verify(single, False))
        for bad in (single, log.split(b"\n", 1)[1], log.replace(b"129 1x1", b"128 1x1"),
                    log.replace(b"614400", b"614399"), log + b"Kernel panic"):
            with self.subTest(log=bad), self.assertRaises(ValueError):
                verify(bad, False, split=True)
        with self.assertRaises(ValueError):
            verify(log, False)
        with self.assertRaises(ValueError):
            verify(log, True, split=True)

    def test_rockchip_mapper_requires_driver_order_and_reset(self):
        from rockchip_mapper import verify

        log = b"""2007c000.gpio: probed
1010e000.vop: Adding to iommu group 0
rockchip-drm display-subsystem: bound 1010e000.vop (ops)
rockchip-drm display-subsystem: bound lvds (ops)
[drm] Initialized rockchip 1.0.0 for display-subsystem on minor 0
[drm] Initialized vkms 1.0.0 for vkms on minor 1
VKMS separate devices card0 renderD128 verified
VKMS Mapper5 uid=10064 card0=EACCES renderD128 1024x600 CPU pixels verified
VKMS card0 readback confirmed 1024x600 pixels=614400
VKMS Mapper5 uid=10064 card0=EACCES renderD128 1x1 CPU pixels verified
VKMS card0 readback confirmed 1x1 pixels=1
VKMS mapper PASS
MIDB147PCE51: Android child exited cleanly
reboot: Restarting system
"""
        verify(log, None)
        full = b"VKMS camera NV12 640x480 renderD128 pixels verified\n"
        padded = b"VKMS camera NV12 638x480 renderD128 pixels verified\n"
        end = b"VKMS mapper PASS"
        camera = log.replace(end, full + padded + end)
        verify(camera, None, camera=True)
        for bad in (log, camera.replace(full, b""), camera.replace(padded, full),
                    camera.replace(full + padded, padded + full), camera.replace(b"638x480", b"636x480"),
                    camera.replace(padded, padded.replace(b"renderD128", b"renderD129"))):
            with self.subTest(camera=bad), self.assertRaises(ValueError):
                verify(bad, None, camera=True)
        with self.assertRaises(ValueError):
            verify(camera, None)
        lines = log.splitlines()
        for bad in (b"\n".join(lines[:4] + [lines[5], lines[4]] + lines[6:]),
                    log.replace(b"minor 1", b"minor 0"), log.replace(b"renderD128", b"renderD129"),
                    log.replace(b"614400", b"614399"), log + b"Reboot failed",
                    log + b"QEMU Rockchip render node enabled", log + b"1010e300.iommu: Error"):
            with self.subTest(log=bad), self.assertRaises(ValueError):
                verify(bad, None)
        with self.assertRaises(ValueError):
            verify(log, "heap")

    def test_lima_selection(self):
        src = Path(__file__).parent / "android/test_lima_client.cc"
        with tempfile.TemporaryDirectory() as tmp:
            executable = Path(tmp) / "selector"
            subprocess.run(["g++", "-std=c++17", "-Wall", "-Wextra", "-Werror", src, "-o", executable],
                           check=True)
            subprocess.run([executable], check=True)

    @unittest.skipUnless(os.getenv("LIMA_ALLOC") and os.getenv("VKMS_PAIR_ALLOC"),
                         "requires both private split node builds")
    def test_split_allocators(self):
        for env, tag in (("LIMA_ALLOC", b"Lima render client"), ("VKMS_PAIR_ALLOC", b"VKMS split test")):
            lib = Path(os.environ[env]) / "libminigbm_gralloc.so"
            self.assertIn("libdrm.so", dependencies(lib))
            data = lib.read_bytes()
            for name in (b"Lima render client", b"VKMS split test", b"QEMU Rockchip render client"):
                self.assertEqual(name + b": guarded PRIME imports" in data, name == tag)
            self.assertIn(b"drmGetCap", data)
            self.assertIn(b"Failed to release Rockchip master", data)

    def test_mapper_requires_explicit_selection(self):
        from android.build_lvds_gralloc import build
        from qemu_early import early
        from tee_image import lvds_mapper_bytes
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lib = root / "mapper.minigbm.so"
            lib.write_bytes(b"untested")
            with self.assertRaisesRegex(ValueError, "untested LVDS"):
                lvds_mapper_bytes(lib)
            with self.assertRaisesRegex(ValueError, "VM Mapper5 requires"):
                early(root, dw_lvds_mapper=lib)
            with self.assertRaisesRegex(ValueError, "single library"):
                build(root, root, mapper=True, render=True)
            with self.assertRaisesRegex(ValueError, "single library"):
                build(root, root, lima=True, rockchip_vkms=True)

    @unittest.skipUnless(os.getenv("LVDS_MAPPER"), "requires private Android ARM Mapper5")
    def test_lvds_mapper(self):
        from tee_image import lvds_mapper_bytes
        lib = Path(os.environ["LVDS_MAPPER"])
        self.assertIn(b"AIMapper_loadIMapper", lvds_mapper_bytes(lib))
        self.assertIn("libminigbm_gralloc.so", dependencies(lib))

    def test_module_layout(self):
        for driver in DRIVERS:
            with self.subTest(driver=driver):
                text = module(driver, ["libc.so", "libm.so", "libdl.so", "libc++.so", "liblog.so"])
                self.assertEqual('relative_install_path: "egl"' in text, driver.startswith("egl/"))
                self.assertIn('compile_multilib: "32"', text)
                self.assertIn('stl: "libc++"', text)
                self.assertIn('shared_libs: ["liblog"]', text)
                self.assertIn(f'name: "{Path(driver).stem}"', text)
                self.assertNotIn("check_elf_files: false", text)

    def test_invalid_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "lib.so"
            path.write_bytes(b"\x7fELF\x02\x01" + bytes(10) + b"\x03\x00\xb7\x00")
            alias = Path(tmp) / "alias.so"
            alias.symlink_to(path)
            for item in (path, alias, Path(tmp)):
                with self.assertRaises(ValueError):
                    dependencies(item)

    @unittest.skipUnless(os.getenv("MESA_PACKAGE"), "set MESA_PACKAGE for ARM driver checks")
    def test_private_package(self):
        root = Path(os.environ["MESA_PACKAGE"])
        names = {Path(driver).stem for driver in DRIVERS}
        for driver in DRIVERS:
            libs = dependencies(root / driver)
            if driver.startswith("egl/"):
                self.assertIn("libgallium_dri.so", libs)
        egl = root / "egl/libEGL_mid4x10.so"
        self.assertIn("libnativewindow.so", dependencies(egl))
        symbols = subprocess.check_output(["readelf", "--dyn-syms", "--wide", egl], text=True)
        self.assertIn("AHardwareBuffer_acquire", symbols)
        self.assertNotIn("@LIBNATIVEWINDOW", symbols)
        gallium = root / "libgallium_dri.so"
        symbols = subprocess.check_output(["readelf", "--dyn-syms", "--wide", gallium], text=True)
        self.assertNotIn("@LIBC_DEPRECATED", symbols)
        blueprint = (root / "Android.bp").read_text()
        self.assertEqual(blueprint.count('relative_install_path: "egl"'), 3)
        for name in names:
            self.assertEqual(blueprint.count(f'name: "{name}"'), 1)
        board = Path(__file__).resolve().parent / "android/mid4x10/polaroid_mid4x10.mk"
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "device/polaroid/mid4x10"
            folder.mkdir(parents=True)
            for installed in (False, True):
                if installed:
                    (folder / "mesa").symlink_to(root)
                result = subprocess.check_output(
                    ["make", "-s", "-f", "-"], cwd=tmp, text=True,
                    input=f"""inherit-product-if-exists = $(eval -include $(1))
include {board}
show:
\t@echo $(PRODUCT_PACKAGES)
\t@echo $(PRODUCT_VENDOR_PROPERTIES)
""")
                modules, props = result.splitlines()
                services = {"surfaceflinger", "android.hardware.composer.hwc3-service.drm",
                            "mapper.minigbm", "gralloc.minigbm",
                            "android.hardware.graphics.allocator-service.minigbm"}
                base = {"android.hardware.power-service.example"}
                self.assertEqual(set(modules.split()), base | names | services if installed else base)
                graphics = {"ro.hardware.egl=mid4x10", "ro.hardware.gralloc=minigbm",
                            "ro.opengles.version=131072"}
                common = {"media.c2.hal.selection=aidl"}
                self.assertEqual(set(props.split()), common | graphics if installed else common)
