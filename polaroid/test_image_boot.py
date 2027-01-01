"""Protect external boot input geometry, console privacy and milestone checks."""
from contextlib import nullcontext
from io import StringIO
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from check_metadata_boot import verify_pair
from ram.smoke import run_guest
from ram.system_disk import input_modules
from image_boot import main, STAGES, check_sensor_source, check_usb_dummy, check_rng, check_vhci, check_hwsim, check_loopback, check_handoff, check_metadata, private_log, raw_system, save_data


class ImageBootTest(unittest.TestCase):
    def test_touch_trigger_opt_in(self):
        with tempfile.TemporaryDirectory() as directory:
            build = Path(directory)
            for path in ("drivers/input/touchscreen/silead.ko", "touch-test/mid4x10_touch_test.ko"):
                module = build / path
                module.parent.mkdir(parents=True)
                module.write_bytes(b"fixture")
            table = build / "test.fw"
            table.write_bytes(b"invalid")
            with self.assertRaises(ValueError):
                input_modules(build, touch_once=True)
            with self.assertRaisesRegex(ValueError, "truncated firmware"):
                input_modules(build, touch=table, touch_once=True)
            with self.assertRaisesRegex(ValueError, "one-shot"):
                input_modules(build, touch=table, touch_resume=True)
            with self.assertRaisesRegex(ValueError, "requires resume"):
                input_modules(build, touch=table, touch_once=True, touch_fault=True)
            with patch("extract_touch.validate"):
                files = {path: data for path, _, data in
                         input_modules(build, touch=table, touch_once=True, touch_resume=True, touch_fault=True)}
                self.assertEqual(files["lib/modules/modules.options"],
                                 b"options mid4x10_touch_test qmp_once=1 resume_test=1 resume_fault=1\n")
            for once, resume, expected in ((True, False, b"qmp_once=1"), (False, False, b"replay=1"),
                                           (True, True, b"qmp_once=1 resume_test=1")):
                with patch("extract_touch.validate") as validate:
                    files = {path: data for path, _, data in
                             input_modules(build, touch=table, touch_once=once, touch_resume=resume)}
                validate.assert_called_once_with(b"invalid")
                self.assertEqual(files["lib/modules/modules.options"],
                                 b"options mid4x10_touch_test " + expected + b"\n")

    def test_private_touch_socket(self):
        proc = Mock(returncode=0)
        proc.communicate.return_value = (b"ok", None)
        with patch("ram.smoke.subprocess.Popen", return_value=nullcontext(proc)) as launch:
            run_guest("kernel", b"", 512)
            self.assertNotIn("-qmp", launch.call_args.args[0])
            run_guest("kernel", b"", 512, touch_once=True, virtio_rng=True)
            args = launch.call_args.args[0]
            self.assertIn("virtio-keyboard-device,id=touchgate", args)
            self.assertIn("virtio-rng-device,rng=entropy", args)
            self.assertIn("virtio-mmio.force-legacy=false", args)
            socket = Path(args[args.index("-initrd") + 1]).with_name("touch.qmp")
            self.assertEqual(args[args.index("-qmp") + 1], f"unix:{socket},server=on,wait=off")
            self.assertFalse(socket.parent.exists())

    def test_opt_in_sensor_source(self):
        with tempfile.TemporaryDirectory() as directory:
            build = Path(directory)
            (build / "input-test").mkdir()
            (build / "input-test/mid4x10_input_test.ko").write_bytes(b"fixture")
            self.assertEqual(input_modules(build), [])
            with patch("ram.input_params.ladder", return_value="ladder=1,2,3"):
                modules = input_modules(build, stream=True)
        load = b"Loading module /lib/modules/mid4x10_input_test.ko with args 'ladder=1,2,3 pose=5'\n"
        done = b"Loaded kernel module /lib/modules/mid4x10_input_test.ko\n"
        switch = b"init: Switching root\n"
        check_sensor_source(load + done + switch, modules)
        for log in (load + switch, done + load + switch, load + done + done + switch,
                    load.replace(b"pose=5", b"pose=4") + done + switch, switch + load + done):
            with self.assertRaises(ValueError):
                check_sensor_source(log, modules)

    def test_fixed_sensor_poses(self):
        with tempfile.TemporaryDirectory() as directory, patch("ram.input_params.ladder", return_value="ladder=1,2,3"):
            build = Path(directory)
            (build / "input-test").mkdir()
            (build / "input-test/mid4x10_input_test.ko").write_bytes(b"fixture")
            for pose in range(1, 7):
                modules = input_modules(build, stream=True, sensor_pose=pose)
                log = (b"Loading module /lib/modules/mid4x10_input_test.ko with args 'ladder=1,2,3 pose=%d'\n"
                       b"Loaded kernel module /lib/modules/mid4x10_input_test.ko\ninit: Switching root\n" % pose)
                check_sensor_source(log, modules, pose)
                with self.assertRaises(ValueError):
                    check_sensor_source(log, modules, pose % 6 + 1)
            for pose in (0, 7, True, 2.0, "2", "2 pose=1"):
                with self.assertRaises(ValueError):
                    input_modules(build, stream=True, sensor_pose=pose)
            with self.assertRaises(ValueError):
                input_modules(build, sensor_pose=2)

    def test_opt_in_rng(self):
        with tempfile.TemporaryDirectory() as directory:
            build = Path(directory)
            (build / "virt-rng").mkdir()
            for name in ("rng-core.ko", "virtio-rng.ko"):
                (build / "virt-rng" / name).write_bytes(name.encode())
            self.assertEqual(input_modules(build), [])
            files = {path: data for path, _, data in input_modules(build, virtio_rng=True)}
            self.assertEqual(files["lib/modules/modules.dep"],
                             b"rng-core.ko:\nvirtio-rng.ko: rng-core.ko\n")
            self.assertEqual(files["lib/modules/modules.load"], b"virtio-rng.ko\n")
        core = b"Loaded kernel module /lib/modules/rng-core.ko\n"
        rng = b"Loaded kernel module /lib/modules/virtio-rng.ko\n"
        root = b"init: Switching root\n"
        start = b"init: ... started service 'prng_seeder' has pid 222\n"
        good = core + rng + root + start
        check_rng(good)
        for bad in (rng + core + root + start, core + root + rng + start, good + start,
                    core + rng + root, good + b"prng_seeder: Hanging forever because setup failed",
                    good + b"init: Service 'prng_seeder' (pid 222) exited with status 1"):
            with self.assertRaises(ValueError):
                check_rng(bad)

    def test_opt_in_loopback(self):
        with tempfile.TemporaryDirectory() as directory:
            build = Path(directory)
            self.assertEqual(input_modules(build), [])
            for path in ("sound/core/snd-timer.ko", "sound/drivers/snd-aloop.ko"):
                module = build / path
                module.parent.mkdir(parents=True)
                module.write_bytes(module.name.encode())
            files = {path: data for path, _, data in input_modules(build, audio_loopback=True)}
            self.assertEqual(files["lib/modules/modules.dep"],
                             b"snd-timer.ko:\nsnd-aloop.ko: snd-timer.ko\n")
            self.assertEqual(files["lib/modules/modules.load"], b"snd-aloop.ko\n")
            self.assertEqual(files["lib/modules/modules.options"],
                             b"options snd-aloop index=0 pcm_substreams=1\n")

    def test_bluetooth_vhci(self):
        with tempfile.TemporaryDirectory() as directory:
            build = Path(directory)
            module = build / "drivers/bluetooth/hci_vhci.ko"
            module.parent.mkdir(parents=True)
            module.write_bytes(b"vhci")
            self.assertEqual(input_modules(build), [])
            with self.assertRaises(ValueError):
                input_modules(build, bluetooth_vhci=True, radio=build)
            files = {path: data for path, _, data in input_modules(build, bluetooth_vhci=True)}
            self.assertEqual(files["lib/modules/hci_vhci.ko"], b"vhci")
            self.assertEqual(files["lib/modules/modules.dep"], b"hci_vhci.ko:\n")
            self.assertEqual(files["lib/modules/modules.load"], b"hci_vhci.ko\n")
        loaded = b"Loaded kernel module /lib/modules/hci_vhci.ko\n"
        switch = b"init: Switching root"
        check_vhci(loaded + switch)
        for bad in (switch, loaded, switch + loaded):
            with self.assertRaises(ValueError):
                check_vhci(bad)

    def test_guest_local_usb_controller(self):
        with tempfile.TemporaryDirectory() as directory:
            build = Path(directory)
            module = build / "drivers/usb/gadget/udc/dummy_hcd.ko"
            module.parent.mkdir(parents=True)
            module.write_bytes(b"fixture")
            self.assertEqual(input_modules(build), [])
            files = {path: data for path, _, data in input_modules(build, usb_dummy=True)}
            self.assertEqual(files["lib/modules/dummy_hcd.ko"], b"fixture")
            self.assertEqual(files["lib/modules/modules.load"], b"dummy_hcd.ko\n")
            self.assertEqual(files["lib/modules/modules.dep"], b"dummy_hcd.ko:\n")
        loaded = b"Loaded kernel module /lib/modules/dummy_hcd.ko\n"
        switch = b"init: Switching root\n"
        check_usb_dummy(loaded + switch)
        for bad in (switch, loaded, switch + loaded, loaded.replace(b"Loaded", b"Loading") + switch):
            with self.assertRaises(ValueError):
                check_usb_dummy(bad)

    def test_simulated_radios(self):
        with tempfile.TemporaryDirectory() as directory:
            build = Path(directory)
            with self.assertRaises(ValueError):
                input_modules(build, wifi_hwsim=True, radio=build)
            for path in ("lib/crypto/libarc4.ko", "crypto/ccm.ko", "net/mac80211/mac80211.ko",
                         "drivers/net/wireless/virtual/mac80211_hwsim.ko",
                         "sound/core/snd-timer.ko", "sound/drivers/snd-aloop.ko"):
                module = build / path
                module.parent.mkdir(parents=True)
                module.write_bytes(module.name.encode())
            for audio in (False, True):
                files = {path: data for path, _, data in input_modules(
                    build, audio_loopback=audio, wifi_hwsim=True)}
                self.assertEqual(files["lib/modules/modules.load"].splitlines(),
                                 ([b"snd-aloop.ko"] if audio else []) + [b"ccm.ko", b"mac80211_hwsim.ko"])
                self.assertIn(b"options mac80211_hwsim radios=2", files["lib/modules/modules.options"])
                self.assertIn(b"mac80211_hwsim.ko: mac80211.ko", files["lib/modules/modules.dep"])

                self.assertNotIn(b"probe_wait_ms", files["lib/modules/modules.options"])
            with self.assertRaises(ValueError):
                input_modules(build, hwsim_long_probe=True)
            slow = {path: data for path, _, data in input_modules(build, wifi_hwsim=True, hwsim_long_probe=True)}
            self.assertIn(b"options mac80211 probe_wait_ms=3000", slow["lib/modules/modules.options"].splitlines())

    def test_hwsim_slow_guest_cli_guards(self):
        for flags, error in ((["--hwsim-slow-guest"], "requires --wifi-hwsim"),
                             (["--wifi-hwsim", "--hwsim-long-probe", "--hwsim-slow-guest"],
                              "not allowed with argument")):
            with self.subTest(flags=flags), patch("sys.argv", ["image_boot"] + ["unused"] * 7 + flags):
                with patch("sys.stderr", new_callable=StringIO) as stderr, self.assertRaises(SystemExit) as failure:
                    main()
                self.assertEqual(failure.exception.code, 2)
                self.assertIn(error, stderr.getvalue())

    def test_hwsim_first_stage_order(self):
        ccm, arc, mac, sim = [b"Loaded kernel module /lib/modules/" + name + b".ko\n"
                              for name in (b"ccm", b"libarc4", b"mac80211", b"mac80211_hwsim")]
        request = b"Loading module /lib/modules/mac80211_hwsim.ko with args 'radios=2'"
        switch = b"init: Switching root"
        log = ccm + arc + mac + request + sim + switch
        check_hwsim(log)
        option = b"Loading module /lib/modules/mac80211.ko with args 'probe_wait_ms=3000'\n"
        check_hwsim(log.replace(mac, option + mac), long_probe=True)
        slow = option.replace(b"probe_wait_ms=3000", b"beacon_loss_count=50 probe_wait_ms=15000")
        check_hwsim(log.replace(mac, slow + mac), slow_guest=True)
        for wrong in (log, log.replace(mac, option + mac), log.replace(mac, slow + option + mac),
                      log.replace(mac, slow.replace(b"=50", b"=7") + mac), slow + log):
            with self.assertRaises(ValueError):
                check_hwsim(wrong, slow_guest=True)
        for wrong in (log, option + log, log + option, log.replace(mac, option * 2 + mac)):
            with self.assertRaises(ValueError):
                check_hwsim(wrong, long_probe=True)
        for bad in (log.replace(ccm, b""), log.replace(b"=2", b"=1"), log.replace(arc + mac, mac + arc),
                    log.replace(sim + switch, switch + sim)):
            with self.assertRaises(ValueError):
                check_hwsim(bad)

    def test_loopback_first_stage_order(self):
        timer = b"init: Loaded kernel module /lib/modules/snd-timer.ko\n"
        loop = b"init: Loaded kernel module /lib/modules/snd-aloop.ko\n"
        switch = b"init: Switching root to '/system'\n"
        check_loopback(timer + loop + switch)
        for log in (loop + switch, timer + switch, timer + loop,
                    loop + timer + switch, timer + switch + loop):
            with self.assertRaises(ValueError):
                check_loopback(log)

    def test_sparse_bounds_before_conversion(self):
        def header(count=1):
            return struct.pack("<I4H4I", 0xed26ff3a, 1, 0, 28, 12, 4096, count, 1, 0)

        def chunk(kind=0xcac3, blocks=1, total=12):
            return struct.pack("<HHII", kind, 0, blocks, total)

        with tempfile.TemporaryDirectory() as directory, patch("image_boot.subprocess.run") as run:
            tmp = Path(directory)
            image = tmp / "system.img"
            for data in (header(524289) + chunk(blocks=524289), header() + chunk()[:-1],
                         header() + chunk(blocks=2), header() + chunk() + b"x",
                         header(2) + chunk(), header() + chunk(0xcac1, 1, 4108) + bytes(4095),
                         header() + chunk(0xcac2, 1, 15) + bytes(3), header() + chunk(0xcac5),
                         header() + chunk(0xcac4, 1, 16) + bytes(4), bytes(4096)):
                image.write_bytes(data)
                with self.assertRaises(ValueError):
                    raw_system(image, tmp)
            run.assert_not_called()

    def test_save_only_guest_data(self):
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            disk, output = tmp / "guest", tmp / "data"
            disk.write_bytes(b"system" + bytes(2**20) + b"test" + b"metadata")
            save_data(disk, output, 6, 2**20 + 4)
            self.assertEqual(output.read_bytes(), bytes(2**20) + b"test")
            self.assertEqual(output.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(FileExistsError):
                save_data(disk, output, 6, 4)
            with self.assertRaises(ValueError):
                save_data(disk, tmp / "bad", 6, disk.stat().st_size)
            self.assertFalse((tmp / "bad").exists())

    def test_timeout_exports_only_stopped_private_copy(self):
        real_popen = subprocess.Popen
        with tempfile.TemporaryDirectory() as directory:
            disk = Path(directory) / "original.raw"
            disk.write_bytes(b"fresh")
            clean, interrupted = Mock(), Mock()
            proc = Mock()
            proc.communicate.side_effect = [subprocess.TimeoutExpired("guest", 1), (b"", None)]

            def launch(argv, **kwargs):
                if argv[0] != "qemu-system-arm":
                    return real_popen(argv, **kwargs)
                drive = argv[argv.index("-drive") + 1]
                self.assertNotIn("snapshot=on", drive)
                copy = Path(drive.split("file=")[1])
                self.assertNotEqual(copy, disk)
                copy.write_bytes(b"dirty")
                return nullcontext(proc)

            def inspect(original, guest):
                proc.kill.assert_called_once()
                self.assertEqual(proc.communicate.call_count, 2)
                self.assertEqual(original.read_bytes(), b"fresh")
                self.assertEqual(guest.read_bytes(), b"dirty")

            interrupted.side_effect = inspect
            with patch("ram.smoke.subprocess.Popen", side_effect=launch):
                with self.assertRaisesRegex(SystemExit, "timed out"):
                    run_guest("kernel", b"", 512, system_disk=disk, sd=True, timeout=1,
                              inspect_card=clean, inspect_timeout=interrupted, capture=Mock())
            clean.assert_not_called()
            interrupted.assert_called_once()
            self.assertFalse(interrupted.call_args.args[1].exists())

            proc = Mock(returncode=0)
            proc.communicate.return_value = (b"reboot\n", None)
            interrupted.reset_mock()
            with patch("ram.smoke.subprocess.Popen", side_effect=launch):
                log = run_guest("kernel", b"", 512, system_disk=disk, sd=True,
                                inspect_card=clean, inspect_timeout=interrupted)
            self.assertEqual(log, b"reboot\n")
            clean.assert_called_once()
            interrupted.assert_not_called()
            proc.kill.assert_not_called()

    def test_timeout_inspection_requires_sd(self):
        with self.assertRaisesRegex(ValueError, "requires SD"):
            run_guest("kernel", b"", 512, inspect_timeout=Mock())

    def test_metadata_precedes_switch_root(self):
        log = (b"EXT4-fs (mmcblk0p4): mounted filesystem uuid r/w with ordered data mode.\n"
               b"__mount(source=/dev/block/by-name/mid4x10-meta,target=/metadata,type=ext4)=0: Success\n"
               b"Switching root to '/system'\nLoading SELinux policy\n")
        check_metadata(log)
        for bad in (log.replace(b" r/w ", b" ro "), log.replace(b"mmcblk0p4", b"mmcblk0p3"),
                    log.replace(b"mid4x10-meta", b"metadata"), log.replace(b"=0:", b"=-1:"),
                    log + b'Failed to create "/metadata/apex/config/mount_before_data"'):
            with self.assertRaises(ValueError):
                check_metadata(bad)

    def test_metadata_reboot_requires_persistence(self):
        prefix = (b"EXT4-fs (mmcblk0p4): mounted filesystem 11111111-2222-3333-4444-555555555555 r/w data\n"
                  b"__mount(source=/dev/block/by-name/mid4x10-meta,target=/metadata,type=ext4)=0: Success\n"
                  b"Switching root to '/system'\nLoading SELinux policy\n")
        suffix = (b"Service 'early_system_aconfigd_platform_init' (pid 1) exited with status 0 waiting\n"
                  b"apexd: Marking APEXd as activated\nService 'art_boot' (pid 2) exited with status 0 waiting\n"
                  b"Umounted /dev/block/mmcblk0p4:/metadata opts rw\nReboot ending, jumping to kernel\n")
        first = prefix + b"copy system storage files to persist and boot directories\n" + suffix
        second = prefix + b"".join(b"reuse boot storage files for container " + name + b"\r\n"
                                   for name in (b"system", b"system_ext", b"product", b"vendor")) + suffix
        verify_pair(first, second)
        for bad in (first, second.replace(b"system\r", b"other\r"), second.replace(b"1111", b"9999"),
                    second.replace(b"status 0", b"status 1"), second.replace(b"Umounted", b"Failed")):
            with self.assertRaises(ValueError):
                verify_pair(first, bad)

    def test_private_console_is_exclusive(self):
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "console"
            with private_log(log) as stream:
                stream.write(b"test")
            self.assertEqual(log.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(FileExistsError):
                private_log(log)
            self.assertEqual(log.read_bytes(), b"test")
            with self.assertRaises(ValueError):
                private_log(Path(__file__))

    def test_handoff_requires_ordered_stages_and_read_only_system(self):
        hardware = (b"smp: Brought up 1 node, 4 CPUs\n"
                    b"OF: reserved mem: 0x7dc00000..0x7fbfffff (32768 KiB) nomap non-reusable boot-logo@7dc00000\n"
                    b"Memory: 958960K/1048576K available (61524K reserved, 204800K highmem)\n")
        log = hardware + b"\n".join(s + (b"uuid ro without journal" if s.startswith(b"EXT4") else b"")
                                    for s in STAGES)
        check_handoff(log)
        stop = b"Got shutdown_command 'reboot' Calling HandlePowerctlMessage()"
        vold = b"Service vold has 'reboot_on_failure' option and failed"
        check_handoff(log + stop + vold)
        with self.assertRaises(ValueError):
            check_handoff(log + vold + stop)
        for stage in STAGES:
            with self.assertRaises(ValueError):
                check_handoff(log.replace(stage, b""))
        for bad in (log.replace(b" ro ", b" rw "), log + b"Kernel panic", log + b"avc:  denied",
                    log + b"received SIGABRT", log + b"reboot,bpfloader-failed",
                    log + b"Service bpfloader has 'reboot_on_failure' option and failed",
                    log + b"__vm_enough_memory: pid: 347, comm: dex2oat32", log.replace(STAGES[0], b"") + STAGES[0]):
            with self.assertRaises(ValueError):
                check_handoff(bad)
