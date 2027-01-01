"""Exercise private ext4 copy preparation on throwaway host images."""
import hashlib
import os
import re
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from prepare_vm_copy import EGL, prepare, shared


class PrivateCopyTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.source = Path(directory.name) / "base.raw"
        self.output = self.source.with_name("copy.raw")
        with self.source.open("xb") as file:
            file.truncate(16 << 20)
        subprocess.run(["mkfs.ext4", "-q", "-b", "4096", self.source], check=True)

    def test_camera_allocator_requires_probe_and_guarded_base(self):
        with self.assertRaisesRegex(ValueError, "requires --vm-camera-probe"):
            prepare(self.source, self.output, vm_camera_gralloc=self.source)
        with patch("prepare_vm_copy.probe_guest") as guest:
            guest.return_value.contents.side_effect = [b"", b"backend_vkms"]
            with self.assertRaisesRegex(ValueError, "guarded QEMU"):
                prepare(self.source, self.output, vm_camera_probe=(self.source, self.source),
                        vm_camera_gralloc=self.source)
        self.assertFalse(self.output.exists())

    def test_camera_allocator_rejects_driver_without_nv12(self):
        driver = self.source.parent / "libminigbm_gralloc.so"
        driver.write_bytes(b"QEMU Rockchip render client: guarded PRIME imports")
        with patch("prepare_vm_copy.probe_guest") as guest, \
                patch("ram.mesa_files.dependencies", return_value=["libdrm.so"]):
            guest.return_value.contents.side_effect = [b"", driver.read_bytes()]
            with self.assertRaisesRegex(ValueError, "render-camera"):
                prepare(self.source, self.output, vm_camera_probe=(self.source, self.source),
                        vm_camera_gralloc=driver)
        self.assertFalse(self.output.exists())

    def test_camera_probe_rejects_existing_video_rules(self):
        with patch("prepare_vm_copy.probe_guest") as guest:
            guest.return_value.contents.return_value = b"/dev/video0 0660 system camera\n"
            with self.assertRaisesRegex(ValueError, "existing video device"):
                prepare(self.source, self.output, vm_camera_probe=(self.source, self.source))
            self.assertFalse(self.output.exists())

    @unittest.skipUnless(os.environ.get("DW_CAMERA_IMAGE"), "requires private ARM guest and camera artifacts")
    def test_camera_probe_image(self):
        from audit_image import Ext4
        from ram.system_disk import CAMERA_SERVICE

        base = Path(os.environ["DW_CAMERA_IMAGE"])
        provider = Path(os.environ["DW_CAMERA_PROVIDER"])
        apk = Path(os.environ["DW_CAMERA_APK"])
        driver = os.environ.get("DW_CAMERA_GRALLOC")
        prepare(base, self.output, vm_camera_probe=(provider, apk),
                vm_camera_gralloc=Path(driver) if driver else None)
        if driver:
            lib = "/system/vendor/lib/libminigbm_gralloc.so"
            self.assertEqual(Ext4(self.output).contents(lib), Path(driver).read_bytes())
            self.assertEqual(Ext4(self.output).label(lib).rstrip(b"\0"), b"u:object_r:same_process_hal_file:s0")
        fs = Ext4(self.output)
        path = "/system/vendor/bin/hw/" + CAMERA_SERVICE
        self.assertFalse(Ext4(base).read("stat", path))
        self.assertEqual(fs.label(path).rstrip(b"\0"), b"u:object_r:hal_camera_default_exec:s0")
        self.assertEqual(fs.contents(path, limit=4 << 20), (provider / CAMERA_SERVICE).read_bytes())
        self.assertEqual(fs.contents("/system/etc/MidCamera2Probe.bin"), apk.read_bytes())
        self.assertIn(b"service check media.camera", fs.contents("/system/etc/camera2_probe.bin"))
        self.assertIn(b"export vendor.minigbm.debug 0", fs.contents("/system/etc/init/mid4x10-vm-minigbm.rc"))
        self.assertIn(b"/dev/video0 0660 cameraserver camera", fs.contents("/system/vendor/etc/ueventd.rc"))

    def add_guest_props(self, vendor=""):
        root = self.source.parent
        (root / "props").write_text("ro.build.type=userdebug\nro.build.version.sdk=37\n")
        (root / "vendor").write_text("ro.product.vendor.device=mid4x10\n" + vendor)
        subprocess.run(["debugfs", "-w", "-f", "-", self.source], cwd=root,
                       input=b"mkdir /system\nmkdir /system/vendor\nmkdir /system/etc\nmkdir /system/etc/sysconfig\n"
                             b"write props /system/build.prop\nwrite vendor /system/vendor/build.prop\n",
                       check=True, capture_output=True)

    def test_skip_only_dsu_notification_on_private_copy(self):
        import xml.etree.ElementTree as ET
        from audit_image import Ext4

        self.add_guest_props("ro.vendor.product.cpu.abilist=armeabi-v7a,armeabi\n")
        with self.assertRaisesRegex(ValueError, "missing Dynamic System APK"):
            prepare(self.source, self.output, vm_skip_dsu_notification=True)
        self.assertFalse(self.output.exists())
        root = "/system/priv-app/DynamicSystemInstallationService"
        apk = root + "/DynamicSystemInstallationService.apk"
        subprocess.run(["debugfs", "-w", "-f", "-", self.source], cwd=self.source.parent,
                       input=f"mkdir /system/priv-app\nmkdir {root}\nwrite props {apk}\n",
                       check=True, capture_output=True, text=True)
        prepare(self.source, self.output, vm_skip_dsu_notification=True)
        stage = "/system/etc/sysconfig/skip-dsu-notification.xml"
        self.assertFalse(Ext4(self.source).read("stat", stage))
        self.assertEqual(Ext4(self.output).contents(apk), Ext4(self.source).contents(apk))
        config = ET.fromstring(Ext4(self.output).contents(stage))
        package, = config
        component, = package
        self.assertEqual((config.tag, package.tag, component.tag), ("config", "component-override", "component"))
        self.assertEqual(package.attrib, {"package": "com.android.dynsystem"})
        self.assertEqual(component.attrib, {"class": ".BootCompletedReceiver", "enabled": "false"})
        with self.assertRaisesRegex(ValueError, "existing Dynamic System"):
            prepare(self.output, self.source.parent / "duplicate.raw", vm_skip_dsu_notification=True)

    def test_dsu_rejects_dynamic_properties_before_staging(self):
        for prop in (b"ro.boot.dynamic_partitions=true", b"ro.gsid.image_running=1",
                     b"gsid.image_installed=true", b"ro.virtual_ab.enabled=1"):
            with self.subTest(prop=prop), patch("prepare_vm_copy.probe_guest") as guest:
                fs = guest.return_value
                fs.contents.side_effect = lambda name: (b"ro.vendor.product.cpu.abilist=armeabi-v7a,armeabi"
                                                        if "vendor" in name else prop)
                with self.assertRaisesRegex(ValueError, "dynamic system configuration"):
                    prepare(self.source, self.output, vm_skip_dsu_notification=True)
                self.assertFalse(self.output.exists())

    def test_skip_only_settings_16k_receiver(self):
        import xml.etree.ElementTree as ET
        from audit_image import Ext4
        stage = "/system/etc/sysconfig/skip-16k-receiver.xml"
        self.add_guest_props("ro.product.build.16k_page.enabled=false\n"
                             "ro.vendor.product.cpu.abilist=armeabi-v7a,armeabi\n")
        prepare(self.source, self.output, vm_skip_16k_receiver=True)
        self.assertFalse(Ext4(self.source).read("stat", stage))
        config = ET.fromstring(Ext4(self.output).contents(stage))
        self.assertEqual(config.tag, "config")
        package, = config
        self.assertEqual(package.tag, "component-override")
        self.assertEqual(package.attrib, {"package": "com.android.settings"})
        component, = package
        self.assertEqual(component.tag, "component")
        self.assertEqual(component.attrib, {"class": ".development.Enable16KBootReceiver", "enabled": "false"})
        with self.assertRaisesRegex(ValueError, "existing Settings"):
            prepare(self.output, self.source.parent / "duplicate.raw", vm_skip_16k_receiver=True)

    def test_16k_receiver_guard(self):
        prop = b"ro.product.build.16k_page.enabled=false\n"
        abi = b"ro.vendor.product.cpu.abilist=armeabi-v7a,armeabi\n"
        for vendor in (abi, prop, prop + abi + prop, prop.replace(b"false", b"true") + abi,
                       prop + abi.replace(b"armeabi-v7a", b"arm64-v8a")):
            with patch("prepare_vm_copy.probe_guest") as guest:
                guest.return_value.contents.return_value = vendor
                with self.assertRaisesRegex(ValueError, "16 KiB"):
                    prepare(self.source, self.output, vm_skip_16k_receiver=True)
                self.assertFalse(self.output.exists())

    def test_restart_requires_matching_downloads_copy(self):
        from audit_image import Ext4
        self.add_guest_props()
        root = self.source.parent
        target = "/system/etc/provider_restart.bin"
        with self.assertRaisesRegex(ValueError, "requires matching Downloads"):
            prepare(self.source, self.output, vm_provider_restart=True)
        self.assertFalse(self.output.exists())
        ram = Path(__file__).resolve().parent / "ram"
        subprocess.run(["debugfs", "-w", "-f", "-", self.source], cwd=ram,
                       input=b"write download_probe.sh /system/etc/download_probe.bin\n"
                             b"write download_probe.sh /system/etc/MidDownload.bin\n",
                       check=True, capture_output=True)
        prepare(self.source, self.output, vm_provider_restart=True)
        self.assertFalse(Ext4(self.source).read("stat", target))
        self.assertEqual(Ext4(self.output).contents(target), (ram / "provider_restart.sh").read_bytes())
        with self.assertRaisesRegex(ValueError, "existing provider restart"):
            prepare(self.output, root / "again.raw", vm_provider_restart=True)
        self.assertFalse((root / "again.raw").exists())

    def test_public_probe_only_in_explicit_private_copy(self):
        from audit_image import Ext4
        stage = "/system/etc/public_probe.bin"
        root = self.source.parent
        self.add_guest_props()
        prepare(self.source, self.output)
        self.assertFalse(Ext4(self.output).read("stat", stage))
        probe = root / "probe.raw"
        prepare(self.output, probe, vm_public_probe=True)
        self.assertFalse(Ext4(self.output).read("stat", stage))
        self.assertEqual(Ext4(probe).contents(stage),
                         (Path(__file__).parent / "ram/public_probe.sh").read_bytes())
        with self.assertRaisesRegex(ValueError, "existing virtual SD probe"):
            prepare(probe, root / "again.raw", vm_public_probe=True)
        self.assertFalse((root / "again.raw").exists())

    def test_picker_is_opt_in_and_requires_publisher(self):
        roots = (self.source.parent, self.source.parent)
        with patch("prepare_vm_copy.probe_guest") as guest, \
                patch("android.build_picker_probe.build") as build:
            guest.return_value.read.return_value = b""
            with self.assertRaisesRegex(ValueError, "expected Downloads probe"):
                prepare(self.source, self.output, vm_picker_probe=roots)
            self.assertFalse(self.output.exists())
            guest.return_value.read.return_value = b"existing"
            with self.assertRaisesRegex(ValueError, "existing picker probe"):
                prepare(self.source, self.output, vm_picker_probe=roots)
            self.assertFalse(self.output.exists())
            build.assert_not_called()

    def test_stage_picker_after_downloads(self):
        roots = (self.source.parent, self.source.parent)
        with patch("prepare_vm_copy.add_download_probe") as publish, \
                patch("prepare_vm_copy.probe_guest") as guest, \
                patch("android.build_picker_probe.build") as build, \
                patch("prepare_vm_copy.write_probe") as write:
            def lookup(command, path):
                publish.assert_called_once()
                self.assertEqual(command, "stat")
                return b"installed" if "download" in path.lower() else b""
            guest.return_value.read.side_effect = lookup
            prepare(self.source, self.output, vm_download_probe=roots, vm_picker_probe=roots)
            build.assert_called_once()
            write.assert_called_once()
            self.assertEqual(write.call_args.args[-1], {
                "picker/MidPicker.apk": "/system/etc/MidPicker.bin",
                "picker_probe.sh": "/system/etc/picker_probe.bin",
            })

    def test_shared_feature_removed_only_on_copy(self):
        subprocess.run(["debugfs", "-w", "-R", "feature shared_blocks", self.source],
                       capture_output=True, check=True)
        self.assertTrue(shared(self.source))
        before = self.source.read_bytes()
        prepare(self.source, self.output)
        self.assertEqual(self.source.read_bytes(), before)
        self.assertFalse(shared(self.output))
        self.assertEqual(self.output.stat().st_mode & 0o777, 0o600)
        self.assertFalse(self.source.samefile(self.output))

    def test_no_shared_blocks(self):
        prepare(self.source, self.output)
        self.assertEqual(self.source.read_bytes(), self.output.read_bytes())

    def test_no_replace(self):
        self.output.symlink_to("missing")
        with self.assertRaises(ValueError):
            prepare(self.source, self.output)
        self.assertTrue(self.output.is_symlink())
        with self.assertRaises(ValueError):
            prepare(self.source, self.source)

    def test_unshare_checker_error_is_terminal(self):
        checker = self.source.parent / "e2fsck"
        checker.write_text("#!/bin/sh\nexit 4\n")
        checker.chmod(0o700)
        with patch("prepare_vm_copy.shutil.which", return_value=str(checker)), \
                patch("prepare_vm_copy.shared", return_value=True):
            with self.assertRaisesRegex(ValueError, "failed to unshare"):
                prepare(self.source, self.output)
        self.assertFalse(self.output.exists())

    @unittest.skipUnless(os.access("/usr/sbin/e2fsck", os.X_OK), "requires system checker")
    def test_retry_after_noop_unshare(self):
        checker = self.source.parent / "e2fsck"
        checker.write_text("#!/bin/sh\nexit 0\n")
        checker.chmod(0o700)
        with patch("prepare_vm_copy.shutil.which", return_value=str(checker)):
            self.test_shared_feature_removed_only_on_copy()

    def test_failed_unshare_not_published(self):
        with patch("prepare_vm_copy.shared", return_value=True):
            with self.assertRaises(ValueError):
                prepare(self.source, self.output)
        self.assertFalse(self.output.exists())

    def test_missing_software_hals_not_published(self):
        with self.assertRaisesRegex(ValueError, "gatekeeper.nonsecure"):
            prepare(self.source, self.output, lvds_egl=self.source.parent)
        self.assertFalse(self.output.exists())

    def test_preopt_needs_software_guest(self):
        with self.assertRaisesRegex(ValueError, "gatekeeper.nonsecure"):
            prepare(self.source, self.output, preopt_out=self.source.parent)
        self.assertFalse(self.output.exists())

    @unittest.skipUnless(os.getenv("DW_VKMS_SOURCE") and os.getenv("DW_VM_OUT"),
                         "needs a private software VM with matching AOSP output")
    def test_preopt_copy(self):
        from android import build_apex_preopt as pre
        source = Path(os.environ["DW_VKMS_SOURCE"])
        out = Path(os.environ["DW_VM_OUT"])
        prepare(source, self.output, preopt_out=out)
        for apk in pre.targets():
            path = "/system/framework/oat/arm/" + pre.stem(apk)
            for ext in (".odex", ".vdex"):
                self.assertTrue(pre.read_ext4(self.output, path + ext))
                with self.assertRaisesRegex(ValueError, "cannot read"):
                    pre.read_ext4(source, path + ext)

    def test_settings_speed_rejects_mismatched_guest(self):
        from android import build_apex_preopt as pre

        out = self.source.parent
        system = out / "target/product/mid4x10/system"
        apk = "system_ext/priv-app/Settings/Settings.apk"
        vdex = "system_ext/priv-app/Settings/oat/arm/Settings.vdex"
        for name in (pre.REF, *("framework/arm/" + v for v in pre.BOOT),
                     pre.jar_path(pre.HTTP), *(pre.jar_path("/system" + v) for v in pre.WINDOW),
                     apk, vdex):
            path = system / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"matched")
        for changed in (pre.REF, apk, vdex):
            with self.subTest(changed=changed), patch("prepare_vm_copy.probe_guest") as guest, \
                    patch.object(pre, "read_ext4") as read, patch.object(pre, "flags") as flags:
                read.side_effect = lambda _, name: b"bad" if name == "/system/" + changed else b"matched"
                with self.assertRaisesRegex(ValueError, "different Settings"):
                    prepare(self.source, self.output, vm_settings_speed=out)
                guest.assert_called_once()
                flags.assert_not_called()
                self.assertFalse(self.output.exists())

    @unittest.skipUnless(os.getenv("DW_SETTINGS_BASE") and os.getenv("DW_SETTINGS_TRIAL"),
                         "needs a private ARM guest and its Settings speed copy")
    def test_settings_speed_copy(self):
        from android import build_apex_preopt as pre
        from audit_image import Ext4

        source = Path(os.environ["DW_SETTINGS_BASE"])
        trial = Path(os.environ["DW_SETTINGS_TRIAL"])
        root = "/system/system_ext/priv-app/Settings/"
        apk = root + "Settings.apk"
        base = root + "oat/arm/Settings"
        libs = (pre.HTTP, *("/system" + v for v in pre.WINDOW))
        stored = pre.context([f"{lib}*{pre.checksum(pre.read_ext4(source, lib))}" for lib in libs])
        ref = pre.read_ext4(source, "/system/" + pre.REF)
        for path in (apk, base + ".vdex", "/system/" + pre.REF, *libs):
            self.assertTrue(pre.read_ext4(source, path) == pre.read_ext4(trial, path), path)
        odex = base + ".odex"
        self.assertEqual(Ext4(source).label(odex), Ext4(trial).label(odex))
        for image, compiler in ((source, "verify"), (trial, "speed")):
            pre.verify_art(ref, pre.read_ext4(image, odex), pre.read_ext4(image, base + ".vdex"),
                           apk, stored, compiler)

    def test_media_speed_rejects_full_preopt(self):
        out = self.source.parent
        with patch("prepare_vm_copy.raw_system") as raw:
            with self.assertRaises(ValueError):
                prepare(self.source, self.output, preopt_out=out, vm_media_speed=out)
            raw.assert_not_called()
        self.assertFalse(self.output.exists())

    @unittest.skipUnless(os.getenv("DW_MEDIA_BASE") and os.getenv("DW_MEDIA_OUT"),
                         "needs a private preoptimized ARM guest and matching AOSP output")
    def test_media_speed_copy(self):
        from android import build_apex_preopt as pre
        source = Path(os.environ["DW_MEDIA_BASE"])
        out = Path(os.environ["DW_MEDIA_OUT"])
        apk, = (path for path in pre.targets() if path.endswith("/MediaProvider.apk"))
        stem = "/system/framework/oat/arm/" + pre.stem(apk)
        odex, vdex = stem + ".odex", stem + ".vdex"
        apex = "/system/apex/com.android.mediaprovider.apex"

        def digest():
            with source.open("rb") as stream:
                return hashlib.file_digest(stream, "sha256").digest()

        def label(image, path):
            return subprocess.check_output(["debugfs", "-R", f"ea_get -f /dev/stdout {path} security.selinux",
                                            image], stderr=subprocess.PIPE)

        before = digest()
        prepare(source, self.output, vm_media_speed=out)
        self.assertEqual(digest(), before)
        self.assertFalse(shared(self.output))
        for path in (odex, vdex, apex):
            with self.subTest(path=path):
                original = label(source, path)
                self.assertTrue(original)
                self.assertEqual(label(self.output, path), original)
        for path in (vdex, apex):
            with self.subTest(path=path):
                self.assertTrue(pre.read_ext4(source, path) == pre.read_ext4(self.output, path))
        old = pre.read_ext4(source, odex)
        speed = pre.read_ext4(self.output, odex)
        self.assertTrue(old != speed)
        pre.verify_art(old, speed, pre.read_ext4(self.output, vdex), apk, pre.tag(old, "classpath"), "speed")

    def test_widgets_need_software_guest(self):
        with self.assertRaisesRegex(ValueError, "gatekeeper.nonsecure"):
            prepare(self.source, self.output, widgets=self.source.parent)
        self.assertFalse(self.output.exists())

    @unittest.skipUnless(os.getenv("DW_VKMS_SOURCE") and os.getenv("DW_WIDGET_AOSP"),
                         "needs a private software VM without widgets and matching AOSP")
    def test_widgets_copy(self):
        from audit_image import Ext4
        from prepare_vm_copy import WIDGETS
        source = Path(os.environ["DW_VKMS_SOURCE"])
        aosp = Path(os.environ["DW_WIDGET_AOSP"])
        xml = Path("frameworks/native/data/etc/android.software.app_widgets.xml")
        bad = self.source.parent / xml
        bad.parent.mkdir(parents=True)
        bad.write_bytes((aosp / xml).read_bytes().replace(b"app_widgets", b"app_invalid"))
        with self.assertRaisesRegex(ValueError, "unexpected Android 17 widget"):
            prepare(source, self.output, widgets=self.source.parent)
        self.assertFalse(self.output.exists())
        prepare(source, self.output, widgets=aosp)
        self.assertFalse(Ext4(source).read("stat", WIDGETS))
        self.assertEqual(Ext4(self.output).contents(WIDGETS), (aosp / xml).read_bytes())
        other = self.output.with_name("duplicate.raw")
        with self.assertRaisesRegex(ValueError, "existing widget"):
            prepare(self.output, other, widgets=aosp)
        self.assertFalse(other.exists())

    def test_render_scheduling_requires_software_guest(self):
        with self.assertRaisesRegex(ValueError, "gatekeeper.nonsecure"):
            prepare(self.source, self.output, vm_render_other=True)
        self.assertFalse(self.output.exists())

    @unittest.skipUnless(os.getenv("DW_VKMS_SOURCE"), "needs a private software VM")
    def test_render_scheduling(self):
        from audit_image import Ext4
        source = Path(os.environ["DW_VKMS_SOURCE"])
        before = Ext4(source)
        path = "/system/build.prop"
        old = before.contents(path)
        prepare(source, self.output, vm_render_other=True)
        after = Ext4(self.output)
        self.assertTrue(after.contents(path) == old + b"\ndebug.sf.disable_sched_fifo_re=true\n")
        self.assertTrue(before.contents(path) == old)
        self.assertEqual(before.label(path), after.label(path))
        self.assertEqual(before.read("stat", path).split(b"Mode:")[1].split()[0],
                         after.read("stat", path).split(b"Mode:")[1].split()[0])
        other = self.output.with_name("duplicate.raw")
        with self.assertRaisesRegex(ValueError, "existing RenderEngine"):
            prepare(self.output, other, vm_render_other=True)
        self.assertFalse(other.exists())

    def test_layout_launcher_rejects_mixed_options_and_unpinned_apk(self):
        product = self.source.parent
        request = (product, self.source)
        with self.assertRaisesRegex(ValueError, "choose one launcher"):
            prepare(self.source, self.output, vm_layout_launcher=request, vm_launcher_speed=product)
        for other in ({"vm_layout_launcher": request}, {"vm_launcher_speed": product}):
            with self.assertRaisesRegex(ValueError, "choose one launcher"):
                prepare(self.source, self.output, vm_shadow_layout_launcher=request, **other)
        with self.assertRaisesRegex(ValueError, "missing or empty regular file"):
            prepare(self.source, self.output, vm_layout_launcher=request)
        with patch("tee_image.launcher_files", return_value=[]), \
                patch("tee_image.rebuild_launcher_art") as build, \
                patch("android.build_apex_preopt.read_ext4", return_value=b"matched"), \
                patch.object(Path, "read_bytes", return_value=b"matched"), \
                patch("prepare_vm_copy.read_local", return_value=b"untrusted"):
            with self.assertRaisesRegex(ValueError, "unexpected layout launcher APK"):
                prepare(self.source, self.output, vm_layout_launcher=request)
            from prepare_vm_copy import LAYOUT_APK, SHADOW_LAYOUT_APK
            for option, wrong in (("vm_shadow_layout_launcher", LAYOUT_APK),
                                  ("vm_layout_launcher", SHADOW_LAYOUT_APK)):
                with patch("prepare_vm_copy.hashlib.sha256") as digest:
                    digest.return_value.hexdigest.return_value = wrong
                    with self.assertRaisesRegex(ValueError, "unexpected layout launcher APK"):
                        prepare(self.source, self.output, **{option: request})
            build.assert_not_called()
        self.assertFalse(self.output.exists())

    @unittest.skipUnless(os.getenv("DW_LAUNCHER_BASE") and os.getenv("DW_LAUNCHER_LAYOUT"),
                         "needs private original and XML launcher systems")
    def test_layout_launcher_readback(self):
        from prepare_vm_copy import LAYOUT_APK
        self.check_launcher("DW_LAUNCHER_LAYOUT", LAYOUT_APK, priority=False)

    @unittest.skipUnless((os.getenv("DW_LAUNCHER_PRIORITY_BASE") or os.getenv("DW_LAUNCHER_BASE"))
                         and os.getenv("DW_LAUNCHER_SHADOW_LAYOUT"),
                         "needs private priority and shadow launcher systems")
    def test_shadow_layout_launcher_readback(self):
        from prepare_vm_copy import SHADOW_LAYOUT_APK
        self.check_launcher("DW_LAUNCHER_SHADOW_LAYOUT", SHADOW_LAYOUT_APK, priority=True)

    def check_launcher(self, image, expected, *, priority):
        from android.build_apex_preopt import tag, verify_art
        from audit_image import Ext4
        from tee_image import launcher_files
        base = os.getenv("DW_LAUNCHER_PRIORITY_BASE") if priority else None
        before = Ext4(Path(base or os.environ["DW_LAUNCHER_BASE"]))
        after = Ext4(Path(os.environ[image]))
        original = dict(launcher_files(before, priority=priority))
        root = "system_ext/priv-app/Launcher3QuickStep/"
        apk = root + "Launcher3QuickStep.apk"
        oat = root + "oat/arm/Launcher3QuickStep.odex"
        vdex = oat.removesuffix(".odex") + ".vdex"
        current = {}
        for rel, data in original.items():
            path = "/system/" + rel
            current[rel] = after.contents(path, limit=32 << 20)
            self.assertTrue(current[rel] != data)
            self.assertEqual(after.label(path), before.label(path))
            self.assertRegex(after.read("stat", path), rb"Mode:\s+0644\b")
        self.assertEqual(hashlib.sha256(current[apk]).hexdigest(), expected)
        verify_art(original[oat], current[oat], current[vdex], "/system/" + apk,
                   tag(original[oat], "classpath"), "verify")
        with self.assertRaises(ValueError):
            dict(launcher_files(after, priority=priority))

    def test_launcher_speed_rejects_missing_apk(self):
        with self.assertRaisesRegex(ValueError, "missing or empty regular file"):
            prepare(self.source, self.output, vm_launcher_speed=self.source.parent)
        self.assertFalse(self.output.exists())

    def test_launcher_speed_rejects_mixed_build_before_compiling(self):
        from prepare_vm_copy import speed_launcher
        with patch("tee_image.launcher_files", return_value=[]), \
                patch("tee_image.rebuild_launcher_art") as build, \
                patch("android.build_apex_preopt.read_ext4", side_effect=[b"wifi", b"guest"]), \
                patch.object(Path, "read_bytes", side_effect=[b"wifi", b"other"]):
            with self.assertRaisesRegex(ValueError, "different launcher dependency: framework/arm/boot.art"):
                speed_launcher(self.source, self.source.parent, self.source.parent)
            build.assert_not_called()

    @unittest.skipUnless(os.getenv("DW_LAUNCHER_BASE") and os.getenv("DW_LAUNCHER_SPEED"),
                         "needs private original and compiled launcher systems")
    def test_launcher_speed_readback(self):
        from android.build_apex_preopt import read_ext4, tag, verify_art
        from audit_image import Ext4
        from tee_image import launcher_files
        before = Ext4(Path(os.environ["DW_LAUNCHER_BASE"]))
        after = Ext4(Path(os.environ["DW_LAUNCHER_SPEED"]))
        original = dict(launcher_files(before))
        root = "system_ext/priv-app/Launcher3QuickStep/"
        apk = root + "Launcher3QuickStep.apk"
        oat = root + "oat/arm/Launcher3QuickStep.odex"
        vdex = oat.removesuffix(".odex") + ".vdex"
        wifi = "framework/oat/arm/apex@com.android.wifi@javalib@service-wifi.jar@classes.odex"
        for path in (apk, vdex, wifi):
            target = "/system/" + path
            self.assertTrue(read_ext4(before.path, target) == read_ext4(after.path, target))
        self.assertFalse(shared(after.path))
        target = "/system/" + oat
        self.assertEqual(after.label(target), before.label(target))
        speed = after.contents(target, limit=128 << 20)
        verify_art(original[oat], speed, original[vdex], "/system/" + apk, tag(original[oat], "classpath"), "speed")
        with self.assertRaisesRegex(ValueError, "invalid compilation"):
            verify_art(original[oat], speed, original[vdex], "/system/" + apk, tag(original[oat], "classpath"), "verify")

    def test_skip_pulse_requires_unambiguous_guest(self):
        from check_audio_boot import low_rate_clip
        from prepare_vm_copy import skip_pulse
        with self.assertRaisesRegex(ValueError, "existing animation"):
            prepare(self.source, self.output, low_rate=True, vm_skip_pulse=True)
        self.assertFalse(self.output.exists())
        props = (b"ro.product.system.device=mid4x10\nro.build.type=userdebug\n"
                 b"ro.hw_timeout_multiplier=50\nservice.sf.prime_shader_cache=0\n")
        clip = low_rate_clip()
        with patch("audit_image.Ext4") as ext, patch("prepare_vm_copy.append_property") as append:
            fs = ext.return_value
            fs.read.side_effect = lambda _, path: path == "/system/vendor/etc/build.prop"
            for fields, reason in (
                ([props.replace(b"userdebug", b"user")], "userdebug"),
                ([props.replace(b"multiplier=50", b"multiplier=1")], "userdebug"),
                ([props, b"different"], "original VM pulse"),
                ([props + b"debug.sf.nobootanimation=0", clip, b""], "existing boot animation"),
                ([props, clip, b" debug.sf.boot_animation ?=true"], "existing boot animation"),
            ):
                fs.contents.side_effect = fields
                with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                    skip_pulse(self.source, self.source.parent)
            append.assert_not_called()
            fs.contents.side_effect = [props, clip, b"# debug.sf.boot_animation=1"]
            skip_pulse(self.source, self.source.parent)
            append.assert_called_once_with(self.source, self.source.parent, fs, "/system/build.prop",
                                           props, b"debug.sf.nobootanimation=1")

    @unittest.skipUnless(os.getenv("DW_PULSE_IMAGE"), "requires a private pulse guest")
    def test_skip_pulse_copy(self):
        from prepare_vm_copy import pulse_properties
        from audit_image import Ext4
        source = Path(os.environ["DW_PULSE_IMAGE"])
        before = Ext4(source)
        path = "/system/build.prop"
        old = before.contents(path)
        with self.assertRaisesRegex(ValueError, "expected one VM"):
            pulse_properties(source, skipped=True)
        prepare(source, self.output, vm_skip_pulse=True)
        pulse_properties(self.output, skipped=True)
        with self.assertRaisesRegex(ValueError, "existing boot animation"):
            pulse_properties(self.output)
        after = Ext4(self.output)
        self.assertEqual(after.contents(path), old + b"\ndebug.sf.nobootanimation=1\n")
        self.assertEqual(before.contents(path), old)
        self.assertEqual(before.label(path), after.label(path))
        clip = "/system/media/bootanimation.zip"
        self.assertEqual(before.contents(clip), after.contents(clip))

    def test_blast_rejects_property_overrides(self):
        from check_audio_boot import low_rate_clip
        from prepare_vm_copy import blast_transitions, BLAST_KEY

        props = (b"ro.product.system.device=mid4x10\nro.build.type=userdebug\n"
                 b"ro.hw_timeout_multiplier=50\nservice.sf.prime_shader_cache=0\n"
                 b"debug.sf.nobootanimation=1\n")
        with patch("audit_image.Ext4") as ext, patch("prepare_vm_copy.append_property") as append:
            fs = ext.return_value
            fs.read.side_effect = lambda _, path: path == "/system/vendor/etc/build.prop"
            for vendor in (BLAST_KEY + b"=true", b" " + BLAST_KEY + b" ?=false"):
                fs.contents.side_effect = [props, low_rate_clip(), vendor]
                with self.assertRaisesRegex(ValueError, "existing transition sync"):
                    blast_transitions(self.source, self.source.parent)
            append.assert_not_called()
            fs.contents.side_effect = [props, low_rate_clip(), b"# " + BLAST_KEY + b"=true"]
            blast_transitions(self.source, self.source.parent)
            append.assert_called_once_with(self.source, self.source.parent, fs, "/system/build.prop",
                                           props, BLAST_KEY + b"=true")

    @unittest.skipUnless(os.getenv("DW_BLAST_IMAGE"), "requires a private no-pulse VM")
    def test_blast_copy(self):
        from audit_image import Ext4

        source = Path(os.environ["DW_BLAST_IMAGE"])
        path = "/system/build.prop"
        old = Ext4(source).contents(path)
        prepare(source, self.output, vm_blast=True)
        self.assertEqual(Ext4(source).contents(path), old)
        self.assertEqual(Ext4(self.output).contents(path),
                         old + b"\npersist.wm.debug.shell_transit_blast=true\n")
        self.assertEqual(Ext4(source).label(path), Ext4(self.output).label(path))
        duplicate = self.output.with_name("duplicate.raw")
        with self.assertRaisesRegex(ValueError, "existing transition sync"):
            prepare(self.output, duplicate, vm_blast=True)
        self.assertFalse(duplicate.exists())

    def test_single_queue_requires_low_ram_and_no_override(self):
        from check_audio_boot import low_rate_clip
        from prepare_vm_copy import ordinary_broadcast_queue, BROADCAST_KEY, SINGLE_QUEUE

        props = (b"ro.product.system.device=mid4x10\nro.build.type=userdebug\n"
                 b"ro.hw_timeout_multiplier=50\nservice.sf.prime_shader_cache=0\n"
                 b"debug.sf.nobootanimation=1\n")
        low = b"ro.config.low_ram=true\n"
        clip = low_rate_clip()
        with patch("audit_image.Ext4") as ext, patch("prepare_vm_copy.append_property") as append:
            fs = ext.return_value
            fs.read.side_effect = lambda _, path: path == "/system/vendor/build.prop"
            for vendor in (b"", low * 2, b"ro.config.low_ram=false", low + SINGLE_QUEUE,
                           low + b" persist.device_config." + BROADCAST_KEY + b" ?=2"):
                fs.contents.side_effect = [props, clip, vendor]
                with self.subTest(vendor=vendor), self.assertRaises(ValueError):
                    ordinary_broadcast_queue(self.source, self.source.parent)
            append.assert_not_called()
            fs.contents.side_effect = [props, clip, low, props + b"\n" + SINGLE_QUEUE + b"\n"]
            ordinary_broadcast_queue(self.source, self.source.parent)
            append.assert_called_once_with(self.source, self.source.parent, fs, "/system/build.prop",
                                           props, SINGLE_QUEUE)

    @unittest.skipUnless(os.getenv("DW_QUEUE_IMAGE"), "requires a private low RAM no-pulse VM")
    def test_single_queue_copy(self):
        from audit_image import Ext4
        from prepare_vm_copy import single_broadcast_queue

        source = Path(os.environ["DW_QUEUE_IMAGE"])
        path = "/system/build.prop"
        old = Ext4(source).contents(path)
        prepare(source, self.output, vm_single_queue=True)
        self.assertEqual(Ext4(self.output).contents(path), single_broadcast_queue(old))
        self.assertEqual(Ext4(source).contents(path), old)
        self.assertEqual(Ext4(source).label(path), Ext4(self.output).label(path))
        duplicate = self.output.with_name("duplicate.raw")
        with self.assertRaisesRegex(ValueError, "existing broadcast queue"):
            prepare(self.output, duplicate, vm_single_queue=True)
        self.assertFalse(duplicate.exists())

    def test_surfaceflinger_only(self):
        from check_audio_boot import low_rate_clip
        from prepare_vm_copy import ordinary_surfaceflinger, SF_SCHED
        for other in ("vm_render_other", "vm_timed_render_other", "low_rate", "vm_skip_pulse"):
            with self.subTest(other=other), self.assertRaisesRegex(ValueError, "default RenderEngine"):
                prepare(self.source, self.output, vm_sf_other=True, **{other: True})
        props = (b"ro.product.system.device=mid4x10\nro.build.type=userdebug\n"
                 b"ro.hw_timeout_multiplier=50\nservice.sf.prime_shader_cache=0\n"
                 b"debug.sf.nobootanimation=1\n")
        clip = low_rate_clip()
        with patch("audit_image.Ext4") as ext, patch("prepare_vm_copy.append_property") as append:
            fs = ext.return_value
            fs.read.side_effect = lambda _, path: path == "/system/vendor/etc/build.prop"
            for fields, reason in (
                ([props + SF_SCHED + b"=true", clip], "existing graphics"),
                ([props, clip, b" debug.sf.disable_sched_fifo_re ?=false"], "existing graphics"),
                ([props, clip, b"", SF_SCHED + b"_binder\0"], "missing SurfaceFlinger"),
                ([props.replace(b"nobootanimation=1", b"nobootanimation=0"), clip, b""], "expected one VM"),
            ):
                fs.contents.side_effect = fields
                with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                    ordinary_surfaceflinger(self.source, self.source.parent)
            append.assert_not_called()
            fs.contents.side_effect = [props, clip, b"", SF_SCHED + b"\0"]
            ordinary_surfaceflinger(self.source, self.source.parent)
            append.assert_called_once_with(self.source, self.source.parent, fs, "/system/build.prop",
                                           props, b"debug.sf.disable_sched_fifo_sf=true")

    @unittest.skipUnless(os.getenv("DW_SF_BASE"), "requires a private no-pulse VM")
    def test_surfaceflinger_copy(self):
        from audit_image import Ext4, audit_variant
        source = Path(os.environ["DW_SF_BASE"])
        before = Ext4(source)
        path = "/system/build.prop"
        old = before.contents(path)
        prepare(source, self.output, vm_sf_other=True)
        after = Ext4(self.output)
        self.assertEqual(after.contents(path), old + b"\ndebug.sf.disable_sched_fifo_sf=true\n")
        self.assertEqual(before.contents(path), old)
        self.assertEqual(after.label(path), before.label(path))
        for binary in ("surfaceflinger", "audioserver"):
            self.assertEqual(after.contents("/system/bin/" + binary, limit=32 << 20),
                             before.contents("/system/bin/" + binary, limit=32 << 20))
        with self.assertRaises(ValueError):
            audit_variant(after, "tablet")

    def test_timed_render_requires_queue_probe(self):
        from prepare_vm_copy import ordinary_render_thread
        with self.assertRaisesRegex(ValueError, "one RenderEngine"):
            prepare(self.source, self.output, vm_render_other=True, vm_timed_render_other=True)
        with patch("audit_image.Ext4") as ext:
            for marker in (b"AssetManagerTime\0", b"runqueue_us=%lld margin_us=%lld"):
                ext.return_value.contents.return_value = marker
                with self.subTest(marker=marker), self.assertRaisesRegex(ValueError, "instrumentation"):
                    ordinary_render_thread(self.source, self.source.parent, timed=True)
            ext.return_value.contents.side_effect = [
                b"AssetManagerTime\0runqueue_us=%lld margin_us=%lld", b"ro.build.type=user\n"]
            with self.assertRaisesRegex(ValueError, "userdebug"):
                ordinary_render_thread(self.source, self.source.parent, timed=True)
        self.assertFalse(self.output.exists())

    @unittest.skipUnless(os.getenv("DW_ASSETMANAGER_IMAGE"), "requires a private timed VM image")
    def test_timed_render_copy(self):
        from audit_image import Ext4, audit_variant
        source = Path(os.environ["DW_ASSETMANAGER_IMAGE"])
        before = Ext4(source)
        path = "/system/build.prop"
        old = before.contents(path)
        prepare(source, self.output, vm_timed_render_other=True)
        after = Ext4(self.output)
        self.assertEqual(after.contents(path), old + b"\ndebug.sf.disable_sched_fifo_re=true\n")
        self.assertEqual(before.contents(path), old)
        self.assertEqual(before.label(path), after.label(path))
        with self.assertRaisesRegex(ValueError, "VM AssetManager timing probe"):
            audit_variant(after, "tablet")
        with self.assertRaisesRegex(ValueError, "existing RenderEngine"):
            prepare(self.output, self.output.with_name("duplicate.raw"), vm_timed_render_other=True)

    @unittest.skipUnless(os.getenv("DW_RENDER_DEFAULT") and os.getenv("DW_RENDER_OTHER"),
                         "requires two private OP-TEE VM policy captures")
    def test_render_policy_on_guest(self):
        self.check_policy_pair("DW_RENDER", main=False)

    @unittest.skipUnless(os.getenv("DW_SF_DEFAULT") and os.getenv("DW_SF_OTHER"),
                         "requires two private SurfaceFlinger policy captures")
    def test_sf_policy_on_guest(self):
        self.check_policy_pair("DW_SF", main=True)

    def check_policy_pair(self, prefix, *, main):
        realtime = [b"1", b"2"]
        for name, value, policy in ((prefix + "_DEFAULT", b"", realtime),
                                    (prefix + "_OTHER", b"true", [b"0", b"-"])):
            with self.subTest(name=name):
                lines = Path(os.environ[name]).read_bytes().splitlines()
                launches = [line.split()[-1] for line in lines
                            if re.search(rb"started service 'surfaceflinger' has pid [1-9]\d*$", line)]
                self.assertEqual(len(launches), 1)
                pid = launches[0]
                self.assertEqual(lines.count(b"MID4X10-policy-start"), 1)
                self.assertEqual(lines.count(b"MID4X10-policy-end"), 1)
                data = lines[lines.index(b"MID4X10-policy-start") + 1:lines.index(b"MID4X10-policy-end")]
                self.assertTrue(data)
                # The serial shell may echo the next USB query before getprop returns.
                if data[0].startswith(b"echo MID4X10-usb-start; dumpsys -t 45 usb | "):
                    data = data[1:]
                self.assertTrue(data)
                self.assertEqual(data[0], value)
                rows = [line.split() for line in data[1:] if line.split()[:1] == [pid]]
                primary = [row for row in rows if row[:2] == [pid, pid]]
                self.assertEqual(primary, [[pid, pid, *(policy if main else realtime), b"surfaceflinger"]])
                engine = [row for row in rows if row[-1] == b"RenderEngine"]
                self.assertEqual(len(engine), 1)
                self.assertNotEqual(engine[0][1], pid)
                self.assertTrue(engine[0][1].isdigit())
                self.assertEqual(engine[0][2:-1], realtime if main else policy)

    def test_logcat_needs_software_guest(self):
        with self.assertRaisesRegex(ValueError, "gatekeeper.nonsecure"):
            prepare(self.source, self.output, vm_logcat=True)
        self.assertFalse(self.output.exists())

    @unittest.skipUnless(os.getenv("DW_VKMS_SOURCE"), "needs a private software VM")
    def test_logcat_copy(self):
        from audit_image import Ext4
        source = Path(os.environ["DW_VKMS_SOURCE"])
        old, new = Ext4(source), Ext4(self.output)
        path = "/system/etc/init/hw/init.rc"
        before = old.contents(path)
        anchor = b"    exec - system system -- /system/bin/vdc keymaster earlyBootEnded"
        prefix = b"    mkdir /data/misc/logd 0750 logd log\n    start logcatd\n"
        prepare(source, self.output, vm_logcat=True)
        self.assertEqual(old.contents(path), before)
        self.assertEqual(new.contents(path), before.replace(anchor, prefix + anchor))
        self.assertEqual(new.label(path), old.label(path))
        self.assertRegex(new.read("stat", path), rb"Mode:\s+0644\b")
        other = self.output.with_name("duplicate.raw")
        with self.assertRaisesRegex(ValueError, "existing logcatd"):
            prepare(self.output, other, vm_logcat=True)
        self.assertFalse(other.exists())

    @unittest.skipUnless(os.getenv("DW_VKMS_SOURCE"), "needs a private software VM")
    def test_wake_copy(self):
        from audit_image import Ext4
        from prepare_vm_copy import WAKE_PATH, WAKE_SERVICE, wake_script
        source = Path(os.environ["DW_VKMS_SOURCE"])
        prepare(source, self.output, vm_wake=True)
        fs = Ext4(self.output)
        rc = fs.contents("/system/etc/init/hw/init.rc")
        self.assertEqual(rc.count(WAKE_SERVICE), 1)
        self.assertEqual(rc.count(b"start logcatd"), 1)
        self.assertEqual(fs.contents(WAKE_PATH), wake_script())
        self.assertFalse(Ext4(source).read("stat", WAKE_PATH))
        self.assertLess(wake_script().index(b"CredentialType: NONE"), wake_script().index(b"dismiss-keyguard"))

    def test_repeat_script(self):
        from prepare_vm_copy import wake_script
        with self.assertRaisesRegex(ValueError, "repeat needs"):
            prepare(self.source, self.output, vm_repeat=True)
        script = wake_script(repeat=True)
        subprocess.run(["sh", "-n"], input=script, check=True)
        self.assertTrue(script.startswith(wake_script().replace(b"grep -qx ", b"grep -x >/dev/null ")))
        self.assertNotIn(b"display | grep -q", script)
        self.assertIn(b"display 2>&1 && echo ok", script)
        self.assertLess(script.index(b"mCurrentFocus=Window.*"), script.index(b"input keyevent SLEEP"))
        self.assertLess(script.index(b"mScreenState=OFF"), script.rindex(b"input keyevent WAKEUP"))
        self.assertEqual(script.count(b"CredentialType: NONE"), 2)
        self.assertLess(script.rindex(b"CredentialType: NONE"), script.rindex(b"dismiss-keyguard"))

    def test_chain_requires_installation(self):
        for surface, error in ((False, "Chain needs --vm-install-codec"), (True, "choose one codec")):
            with self.assertRaisesRegex(ValueError, error):
                prepare(self.source, self.output, vm_codec_surface=surface, vm_codec_chain=True, vm_wake=True)
            self.assertFalse(self.output.exists())

    def test_surface_requires_installation(self):
        with self.assertRaisesRegex(ValueError, "Surface needs --vm-install-codec"):
            prepare(self.source, self.output, vm_codec_surface=True, vm_wake=True)
        self.assertFalse(self.output.exists())

    def test_codec_requires_one_wake(self):
        for wake, repeat in ((False, False), (True, True)):
            with self.assertRaisesRegex(ValueError, "single --vm-wake"):
                prepare(self.source, self.output, vm_install_codec=(self.source, self.source),
                        vm_wake=wake, vm_repeat=repeat)
            self.assertFalse(self.output.exists())

    @unittest.skipUnless(all(os.getenv(k) for k in ("DW_VKMS_SOURCE", "DW_WIDGET_AOSP", "DW_VM_OUT")),
                         "needs a private software VM with AOSP build tools")
    def test_private_codec_install(self):
        from prepare_vm_copy import CODEC_PATH, WAKE_PATH, software_guest, wake_script
        import io
        import zipfile
        source = Path(os.environ["DW_VKMS_SOURCE"])
        product = Path(os.environ["DW_VM_OUT"]) / "target/product/mid4x10"
        prepare(source, self.output, vm_wake=True, vm_install_codec=(Path(os.environ["DW_WIDGET_AOSP"]), product))
        fs = software_guest(self.output)
        from audit_image import CODEC2_AIDL, codec2_properties
        self.assertEqual(codec2_properties(fs), [CODEC2_AIDL])
        self.assertFalse(software_guest(source).read("stat", CODEC_PATH))
        script = fs.contents(WAKE_PATH)
        self.assertTrue(script.startswith(wake_script()))
        self.assertIn(b"cmd package install --user 0", script)
        self.assertIn(b"cmd activity start --user 0", script)
        self.assertIn(CODEC_PATH.encode(), script)
        subprocess.run(["sh", "-n"], input=script, check=True)
        with zipfile.ZipFile(io.BytesIO(fs.contents(CODEC_PATH))) as apk:
            self.assertTrue(apk.read("classes.dex"))
            self.assertEqual(sorted(n for n in apk.namelist() if n.startswith("assets/frame")),
                             [f"assets/frame{i}" for i in range(4)])

    def test_post_wake_gesture_script(self):
        from prepare_vm_copy import wake_script
        with self.assertRaisesRegex(ValueError, "gesture needs"):
            prepare(self.source, self.output, vm_gesture=True)
        script = wake_script(repeat=True, gesture=True)
        subprocess.run(["sh", "-n"], input=script, check=True)
        self.assertTrue(script.startswith(wake_script(repeat=True)))
        self.assertEqual(script.count(b"input touchscreen swipe"), 1)
        self.assertIn(b"input touchscreen swipe 512 405 512 35 900 || exit 1", script)
        self.assertLess(script.index(b"capture before"), script.index(b"input touchscreen swipe"))
        self.assertLess(script.index(b"capture apps"), script.index(b"input keyevent BACK"))
        self.assertLess(script.index(b"input keyevent BACK"), script.index(b"capture return"))

    def test_gesture_animator_scale(self):
        from prepare_vm_copy import wake_script
        with self.assertRaisesRegex(ValueError, "scale needs"):
            prepare(self.source, self.output, vm_animator_scale="0.0")
        with self.assertRaisesRegex(ValueError, "invalid animator"):
            wake_script(repeat=True, gesture=True, animator_scale="0.0; exit")
        default = wake_script(repeat=True, gesture=True)
        self.assertNotIn(b"animator_duration_scale", default)
        for value in ("0.0", "1.0"):
            script = wake_script(repeat=True, gesture=True, animator_scale=value)
            subprocess.run(["sh", "-n"], input=script, check=True)
            self.assertTrue(script.startswith(wake_script(repeat=True)))
            put = script.index(b"settings put global animator_duration_scale " + value.encode())
            read = script.index(b"settings get global animator_duration_scale")
            self.assertLess(put, read)
            self.assertLess(read, script.index(b"capture before"))

    def test_repeat_ignores_boot_lock(self):
        from ram.secure_guest import REPEAT_LOCK
        def step(src, dst):
            return (f"FINISHED transition: TransitionStep(from={src}, to={dst}, value=1.0, "
                    "transitionState=FINISHED, ownerName=test)\n").encode()
        boot = step("OFF", "LOCKSCREEN")
        gone = step("LOCKSCREEN", "GONE")
        asleep = boot + gone + step("GONE", "DOZING")
        ready = asleep + step("DOZING", "LOCKSCREEN")
        for log, ok in ((boot, False), (asleep, False), (ready, True), (ready + gone, False)):
            run = subprocess.run(["sh", "-c", b"logcat() { cat; }; " + REPEAT_LOCK], input=log)
            self.assertEqual(run.returncode, 0 if ok else 1)

    def test_sleep_requires_complete_display_dump(self):
        from prepare_vm_copy import wake_script
        script = wake_script(repeat=True).split(b"input keyevent SLEEP || exit 1\n")[1].splitlines()[0]
        for output, status, expected in (("  mScreenState=OFF", 0, True),
                                         ("  mScreenState=OFF", 1, False),
                                         ("  mScreenState=ON", 0, False),
                                         ("  mScreenState=OFF\nDUMP TIMEOUT", 0, False),
                                         ("  mScreenState=OFF\n  mScreenState=ON", 0, False)):
            with self.subTest(output=output, status=status):
                stub = f"sleep() {{ :; }}\ndumpsys() {{ echo '{output}'; return {status}; }}\n"
                run = subprocess.run(["sh"], input=stub.encode() + script, capture_output=True)
                self.assertEqual(run.returncode, 0 if expected else 1)
                self.assertEqual(run.stdout, b"asleep\n" if expected else b"")

    def test_indicator_needs_software_guest(self):
        with self.assertRaisesRegex(ValueError, "gatekeeper.nonsecure"):
            prepare(self.source, self.output, low_rate=True)
        self.assertFalse(self.output.exists())

    @unittest.skipUnless(os.getenv("DW_VKMS_SOURCE"), "needs a private software VM")
    def test_low_rate_copy(self):
        from audit_image import Ext4
        from check_audio_boot import low_rate_clip
        source = Path(os.environ["DW_VKMS_SOURCE"])
        prepare(source, self.output, low_rate=True)
        old, new = Ext4(source), Ext4(self.output)
        self.assertFalse(old.read("stat", "/system/media"))
        self.assertTrue(new.contents("/system/media/bootanimation.zip") == low_rate_clip())
        self.assertTrue(old.contents(EGL) == new.contents(EGL))
        other = self.output.with_name("duplicate.raw")
        with self.assertRaisesRegex(ValueError, "existing media directory"):
            prepare(self.output, other, low_rate=True)
        self.assertFalse(other.exists())

    @unittest.skipUnless(os.getenv("DW_VKMS_SOURCE") and os.getenv("DW_LVDS_MESA"),
                         "needs a private software VM and Rockchip Mesa")
    def test_egl_only(self):
        from audit_image import Ext4
        source = Path(os.environ["DW_VKMS_SOURCE"])
        package = Path(os.environ["DW_LVDS_MESA"])

        def digest():
            with source.open("rb") as stream:
                return hashlib.file_digest(stream, "sha256").digest()

        before = digest()
        prepare(source, self.output, lvds_egl=package)
        self.assertEqual(digest(), before)
        old, new = Ext4(source), Ext4(self.output)
        self.assertTrue(b"vkms" in old.contents(EGL))
        self.assertTrue(new.contents(EGL) == (package / "egl/libEGL_mid4x10.so").read_bytes())
        self.assertEqual(new.label(EGL), old.label(EGL))
        self.assertRegex(new.read("stat", EGL), rb"Mode:\s+0644\b")
        for path in ("libgallium_dri.so", "hw/mapper.minigbm.so", "libminigbm_gralloc.so"):
            name = "/system/vendor/lib/" + path
            self.assertTrue(old.contents(name, limit=64 << 20) == new.contents(name, limit=64 << 20))
        other = self.output.with_name("duplicate.raw")
        with self.assertRaisesRegex(ValueError, "expected VM VKMS EGL"):
            prepare(self.output, other, lvds_egl=package)
        self.assertFalse(other.exists())
