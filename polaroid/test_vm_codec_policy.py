"""Test the VM-only MessageQueue policy build and its one-bit limit."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import vm_codec_policy as policy
from prepare_vm_copy import prepare, software_guest


class PolicyTest(unittest.TestCase):
    def test_requires_codec_vm(self):
        with self.assertRaisesRegex(ValueError, "requires --vm-install-codec"):
            prepare(None, None, vm_codec_memfd=True)

    def test_precompiled_policy_without_codec_install(self):
        product = Path("product")
        for extra in (dict(vm_split_memfd=product), dict(vm_wakeup_labels=True), dict(vm_codec_memfd=True)):
            with self.assertRaisesRegex(ValueError, "precompiled"):
                prepare(None, None, vm_precompiled_memfd=product, **extra)
        with tempfile.TemporaryDirectory() as folder:
            source, output = Path(folder) / "base", Path(folder) / "copy"
            source.write_bytes(b"fixture")
            with patch("prepare_vm_copy.raw_system", return_value=source), \
                    patch("prepare_vm_copy.shared", return_value=False), \
                    patch.object(policy, "prepare_policy") as build:
                def stop(work, tmp, tools):
                    self.assertEqual(work.read_bytes(), source.read_bytes())
                    self.assertFalse(work.samefile(source))
                    self.assertEqual(tools, product)
                    raise ValueError("stop before publication")
                build.side_effect = stop
                with self.assertRaisesRegex(ValueError, "stop before publication"):
                    prepare(source, output, vm_precompiled_memfd=product)
                build.assert_called_once()
                self.assertFalse(output.exists())

    def test_split_wakeup_upgrade(self):
        path = policy.VENDOR + "vendor_sepolicy.cil"
        dummy = b'(genfscon sysfs "/devices/platform/dummy_udc.0/udc/dummy_udc.0/state" (u object_r sysfs_udc ((s0) (s0))))'
        parent = b'(genfscon sysfs "/devices/platform/power-monitor/power_supply" (u object_r sysfs_batteryinfo ((s0) (s0))))'
        base = dummy + b"\n" + parent + b"\n"
        fs = Mock()
        fs.read.return_value = b""
        fs.contents.return_value = b"ro.build.type=userdebug\n"

        def run(data):
            with patch.object(policy, "inputs", return_value={path: data}):
                return policy.wakeup_changes(fs)

        changes = run(base)
        self.assertEqual(list(changes), [path])
        self.assertTrue(changes[path].startswith(base))
        self.assertEqual(changes[path].count(b"sysfs_wakeup"), 4)
        for bad in (changes[path], parent, dummy + b"\n" + base, base + parent):
            with self.assertRaises(ValueError):
                run(bad)
        fs.contents.return_value = b"ro.build.type=user\n"
        with self.assertRaisesRegex(ValueError, "userdebug"):
            run(base)
        fs.read.return_value = b"Inode: 10"
        with self.assertRaisesRegex(ValueError, "split policy"):
            run(base)
        with self.assertRaisesRegex(ValueError, "incompatible"):
            prepare(None, None, vm_codec_memfd=True, vm_wakeup_labels=True)

    def test_split_memfd_only_updates_platform_and_digests(self):
        with self.assertRaisesRegex(ValueError, "incompatible"):
            prepare(None, None, vm_codec_memfd=True, vm_split_memfd=Path("unused"))
        fs = Mock()
        fs.read.return_value = b""
        fs.contents.return_value = b"ro.build.type=userdebug\n"
        plat = policy.PLAT + "plat_sepolicy.cil"
        vendor = policy.VENDOR + "vendor_sepolicy.cil"
        sources = {plat: b"(class memfd_file (read write))\n", vendor: policy.DUMMY_UDC + b"\n",
                   policy.PLAT + "mapping/202604.cil": b"mapping"}
        original = bytes(16) + (30).to_bytes(4, "little") + bytes(60)
        changed = original[:49] + b"\x20" + original[50:]

        def run(candidate=changed):
            with patch.object(policy, "inputs", return_value=sources.copy()), \
                    patch.object(policy, "compile_policy", side_effect=[original, candidate]):
                return policy.changes(fs, None, None, split=True)

        updated = run()
        self.assertEqual(set(updated), {plat, policy.PLAT + policy.DIGEST, policy.BINARY + "." + policy.DIGEST})
        self.assertEqual(updated[plat], sources[plat] + policy.CAP + b"\n")
        self.assertEqual(updated[policy.PLAT + policy.DIGEST], updated[policy.BINARY + "." + policy.DIGEST])
        with self.assertRaisesRegex(ValueError, "unexpected policy changes"):
            run(changed[:-1] + b"x")
        sources[plat] = updated[plat]
        self.assertEqual(run(), {})
        sources[vendor] = b""
        with self.assertRaisesRegex(ValueError, "dummy USB"):
            run()
        fs.contents.return_value = b"ro.build.type=user\n"
        with self.assertRaisesRegex(ValueError, "userdebug"):
            run()
        fs.read.return_value = b"Inode: 10"
        with self.assertRaisesRegex(ValueError, "split policy"):
            run()

    def test_exact_delta(self):
        original = bytes(16) + (30).to_bytes(4, "little") + bytes(60)
        candidate = bytearray(original)
        candidate[49] = 32
        fs = Mock()
        fs.contents.return_value = original
        plat = policy.PLAT + "plat_sepolicy.cil"
        sources = {plat: b"(class memfd_file (read write))\n", policy.PLAT + "mapping/202604.cil": b"mapping"}

        def run(base, compiled):
            with patch.object(policy, "inputs", return_value=sources.copy()), \
                    patch.object(policy, "compile_policy", side_effect=[base, compiled]):
                return policy.changes(fs, None, None)

        changes = run(original, bytes(candidate))
        self.assertEqual(changes[plat], sources[plat] + policy.CAP + b"\n")
        self.assertEqual(changes[policy.PLAT + policy.DIGEST], changes[policy.BINARY + "." + policy.DIGEST])
        with self.assertRaisesRegex(ValueError, "reproduce"):
            run(original[:-1], bytes(candidate))
        for bad in (original, candidate[:-1], candidate + b"x", candidate[:-1] + b"x"):
            with self.assertRaisesRegex(ValueError, "unexpected policy changes"):
                run(original, bad)

    @unittest.skipUnless(os.getenv("DW_INSTALL_MEMFD"), "needs the installed AVC app on the SD guest")
    def test_installed_decode(self):
        self._check_installed_decode(Path(os.environ["DW_INSTALL_MEMFD"]), surface=False)

    @unittest.skipUnless(os.getenv("DW_INSTALL_SURFACE"), "needs the installed SurfaceView trial")
    def test_installed_surface(self):
        self._check_installed_decode(Path(os.environ["DW_INSTALL_SURFACE"]), surface=True)

    def _check_installed_decode(self, root, *, surface):
        from audit_image import CODEC2_AIDL, codec2_properties
        from board_sd import check_vm_crashes, vm_logcat
        from check_codec_probe import check_install
        from prepare_vm_copy import CODEC_PATH
        fs = software_guest(root / "system.raw")
        data = root / "data.raw"
        check_vm_crashes(data)
        log = vm_logcat(data)
        self.assertEqual(codec2_properties(fs), [CODEC2_AIDL])
        self.assertIn(policy.CAP, policy.inputs(fs)[policy.PLAT + "plat_sepolicy.cil"].splitlines())
        self.assertIn(b"SELinux policy capability memfd_class=1", (root / "board.log").read_bytes())
        fixture = fs.contents(CODEC_PATH)
        check_install(data, fixture, log, surface=surface)
        with self.assertRaisesRegex(ValueError, "installation or launch"):
            check_install(data, fixture, log, surface=not surface)

    @unittest.skipUnless(os.getenv("DW_INSTALL_AIDL"), "needs the failed MessageQueue trial")
    def test_input_denial(self):
        from board_sd import vm_logcat
        from check_codec_probe import check_package, passed
        from prepare_vm_copy import CODEC_PATH
        root = Path(os.environ["DW_INSTALL_AIDL"])
        fs = software_guest(root / "system.raw")
        data = root / "data.raw"
        log = vm_logcat(data)
        check_package(data, fs.contents(CODEC_PATH), log)
        self.assertNotIn(policy.CAP, policy.inputs(fs)[policy.PLAT + "plat_sepolicy.cil"])
        self.assertIn(b"MidCodecProbe: DECODER c2.android.avc.decoder", log)
        self.assertIn(b"queueCSDInputBuffer failed w/ error 14", log)
        path = b"/memfd:MessageQueue (deleted)".hex().upper().encode()
        self.assertTrue(any(b"path=" + path in line and b"scontext=u:r:mediaswcodec:s0" in line
                            and b"tcontext=u:object_r:appdomain_tmpfs:" in line
                            and b"permissive=0 app=org.mid4x10.codecprobe" in line
                            for line in log.splitlines()))
        self.assertIn(b"MidCodecProbe: FAIL input CodecException", log)
        self.assertFalse(passed(log))

    @unittest.skipUnless(os.getenv("DW_INSTALL_AIDL") and os.getenv("DW_VM_OUT"),
                         "needs the archived AIDL userdebug VM and its host tools")
    def test_policy_rebuild(self):
        root = Path(os.environ["DW_INSTALL_AIDL"])
        fs = software_guest(root / "system.raw")
        tools = Path(os.environ["DW_VM_OUT"]) / "host/linux-x86/bin"
        with tempfile.TemporaryDirectory() as tmp:
            changes = policy.changes(fs, Path(tmp), tools)
        self.assertEqual(len(changes), 4)
        self.assertIn(policy.CAP, changes[policy.PLAT + "plat_sepolicy.cil"])
