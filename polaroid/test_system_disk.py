"""Keep the virtio test distinct from recovery and physical storage."""
from pathlib import Path
import tempfile
import unittest

from ram import second_stage, system_disk
from ram.smoke import run_guest
from test_ram_abi import files


class SystemDiskTest(unittest.TestCase):
    def test_ramdisk_requires_system(self):
        parts = dict(files(system_disk.first_stage(b"static-init")))
        self.assertEqual(parts["init"], b"static-init")
        self.assertEqual(parts["fstab.virt"].split(),
                         [b"/dev/block/vda", b"/system", b"ext4", b"ro,noatime",
                          b"wait,first_stage_mount"])
        self.assertFalse(any(name.startswith("system/") for name in parts))
        self.assertNotIn("sepolicy", parts)

    def test_hwsim_slow_guest_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for args in ({}, {"wifi_hwsim": True, "radio": root},
                         {"wifi_hwsim": True, "hwsim_long_probe": True}):
                with self.assertRaises(ValueError):
                    system_disk.input_modules(root, hwsim_slow_guest=True, **args)
            for path in ("lib/crypto/libarc4.ko", "crypto/ccm.ko", "net/mac80211/mac80211.ko",
                         "drivers/net/wireless/virtual/mac80211_hwsim.ko"):
                module = root / path
                module.parent.mkdir(parents=True)
                module.write_bytes(b"fixture")
            entries = system_disk.input_modules(root, wifi_hwsim=True, hwsim_slow_guest=True)
            opts = next(data for path, _, data in entries if path == "lib/modules/modules.options")
            self.assertEqual(opts.splitlines(), [
                b"options mac80211 beacon_loss_count=50 probe_wait_ms=15000",
                b"options mac80211_hwsim radios=2"])

    def test_no_devices_or_symlinks(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "raw"
            target.touch()
            link = Path(tmp) / "indirect"
            link.symlink_to(target)
            for path in (link, Path("/dev/null"), Path(tmp)):
                with self.subTest(path=path), self.assertRaises(ValueError):
                    run_guest(None, b"", 512, system_disk=path)

    def test_reject_recovery(self):
        with self.assertRaisesRegex(ValueError, "Unexpected recovery"):
            second_stage.verify(b"First stage mount skipped (recovery mode)", system_disk=True)


class SwapTest(unittest.TestCase):
    def test_require_page_out_and_only_ram_backed_swap(self):
        swap = b"Adding 524284k swap on /dev/block/zram0.  Priority:100 extents:1\n"
        log = (b"] MID4X10-coldboot-ready=true\n"
               b"processing action (post-fs) from (/system/etc/init/mid4x10-zram.rc:2)\n"
               + swap + b"Service 'exec 1 (/system/bin/mid4x10-swap-test)' "
               b"(pid 66) exited with status 0 waiting took 1 seconds\n"
               b"Received sys.powerctl='reboot'")
        system_disk.verify_zram(log)
        for bad in (log.replace(b"zram0", b"mmcblk0"), log.replace(b"524284", b"65532"),
                    log.replace(b"status 0", b"status 16"), log.replace(swap, b""),
                    log.replace(b"post-fs", b"early-boot"), log + swap.replace(b"zram0", b"vda")):
            with self.subTest(log=bad), self.assertRaises(ValueError):
                system_disk.verify_zram(bad)


class ManagerTest(unittest.TestCase):
    def test_require_remote_client_after_registration(self):
        lines = [b"Starting sm instance on /dev/binder",
                 b"MID4X10-manager-ready=true",
                 b"Service 'exec 2 (/system/bin/mid4x10-manager-test)' (pid 63) exited with status 0 waiting",
                 b"Received sys.powerctl='reboot'"]
        log = b"\n".join(lines)
        system_disk.verify_manager(log)
        for line in lines:
            with self.assertRaises(ValueError):
                system_disk.verify_manager(log.replace(line, b""))
        for bad in (log.replace(b"status 0", b"status 31"), b"Failed to apply ProcessCapacityHigh" + log,
                    b"Could not self register servicemanager" + log):
            with self.assertRaises(ValueError):
                system_disk.verify_manager(bad)

    def test_camera_discovery_requires_both_domains_and_matching_client(self):
        instance = b"android.hardware.camera.provider.ICameraProvider/internal/0 in device VINTF manifest."
        start = b"init: starting service 'vendor.camera-mid4x10'...\n"
        provider = b"Caller(pid=41,uid=1047,sid=u:r:hal_camera_default:s0) Found " + instance + b"\n"
        client = b"Caller(pid=42,uid=2000,sid=u:r:dumpstate:s0) Found " + instance + b"\n"
        end = (b"Service 'exec 3 (/system/bin/mid4x10-camera-discovery)' (pid 42) exited with status 0 waiting\n"
               b"Received sys.powerctl='reboot'")
        for middle in (provider + client, client + provider):
            system_disk.verify_camera_hal(start + middle + end)
        log = start + provider + client + end
        for before, after in ((b"hal_camera_default", b"dumpstate"), (b"internal/0", b"internal/1"),
                              (b"pid=42", b"pid=43"), (b"status 0", b"status 41"),
                              (start, b""), (provider, b""), (client, b"")):
            with self.subTest(before=before), self.assertRaises(ValueError):
                system_disk.verify_camera_hal(log.replace(before, after))

        graph = (b"GC0329 CIF graph verified\nGC0329 CIF vb2 queue verified\n"
                 b"SELinux:  policy capability memfd_class=1\n")
        cif = graph + log.replace(b"2000,sid=u:r:dumpstate", b"1047,sid=u:r:cameraserver").replace(
            b"discovery)", b"discovery --cif)")
        frames = cif.replace(b"--cif", b"--capture")
        system_disk.verify_camera_hal(cif, cif=True)
        system_disk.verify_camera_hal(frames, cif=True, capture=True)
        for bad in (log, cif, frames[len(graph):], frames.replace(b"class=1", b"class=0"),
                    frames.replace(b"cameraserver", b"dumpstate"), frames.replace(b"status 0", b"status 59"),
                    frames + b"\navc:  denied { write } scontext=u:r:hal_camera_default:s0"):
            with self.assertRaises(ValueError):
                system_disk.verify_camera_hal(bad, cif=True, capture=True)

    def test_cif_clock_only_for_frame_capture(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "camera").mkdir()
            for name in ("camera/mid4x10_gc0329.ko", "camera/mid4x10_camera_test.ko", "vkms.ko"):
                (root / name).write_bytes(b"fixture")
            with self.assertRaises(ValueError):
                system_disk.input_modules(root, camera_capture=root)
            for render in (None, root):
                entries = system_disk.input_modules(root, camera_cif=True, camera_capture=render)
                data = {path: buf for path, _, buf in entries}
                self.assertEqual(data["lib/modules/modules.load"], (b"vkms.ko\n" if render else b"") +
                                 b"mid4x10_gc0329.ko\nmid4x10_camera_test.ko\n")
                self.assertEqual(data["lib/modules/modules.options"], b"options mid4x10_camera_test live=1" +
                                 (b" autostream=1\n" if render else b"\n"))

    def test_require_sensor_domain_and_successful_aidl_client(self):
        log = (b"starting service 'vendor.sensors-mid4x10'\n"
               b"Caller(pid=64,uid=1000,sid=u:r:hal_sensors_default:s0) Found "
               b"android.hardware.sensors.ISensors/default in device VINTF manifest.\n"
               b"Service 'exec 3 (/system/bin/mid4x10-sensor-discovery)' (pid 65) exited with status 0 waiting\n"
               b"Received sys.powerctl='reboot'")
        system_disk.verify_sensor_hal(log)
        module = b"Loaded kernel module /lib/modules/mid4x10_input_test.ko\n"
        lookup = (b"Caller(pid=65,uid=2000,sid=u:r:mid4x10_sensor_client:s0) Found "
                  b"android.hardware.sensors.ISensors/default in device VINTF manifest.\n")
        stream = module + log.replace(b"Service 'exec", lookup + b"Service 'exec").replace(
            b"discovery)", b"discovery --stream)")
        system_disk.verify_sensor_hal(stream, stream=True)
        for bad in (log, stream.replace(module, b""), stream.replace(lookup, b""),
                    stream.replace(b"status 0", b"status 53"), stream.replace(b" --stream", b"")):
            with self.assertRaises(ValueError):
                system_disk.verify_sensor_hal(bad, stream=True)
        for bad in (log.replace(b"status 0", b"status 41"), log.replace(b"uid=1000", b"uid=2000"),
                    log.replace(b"hal_sensors_default", b"dumpstate"), log.replace(b"default in", b"other in")):
            with self.assertRaises(ValueError):
                system_disk.verify_sensor_hal(bad)
