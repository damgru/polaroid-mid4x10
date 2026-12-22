"""Exercise private ext4 copy preparation on throwaway host images."""
import hashlib
import os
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
