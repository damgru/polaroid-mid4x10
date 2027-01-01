"""Validate the guarded Android SD system image and kernel arguments."""
from argparse import Namespace
import os
import re
import shutil
import subprocess
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import board_sd
import qemu_early
from check_sd_selector import headers
from recover_boot_regions import SLOT, STARTS


UID = "12345678-9abc-4def-8123-456789abcdef"
TOKENS = (
    "console=ttyGS0",
    "rdinit=/init",
    "maxcpus=0",
    "nr_cpus=1",
    "androidboot.hardware=mid4x10",
    f"androidboot.boot_part_uuid={UID}",
    "storagemedia=sd",
)


class BoardSdTest(unittest.TestCase):
    def test_animator_scale_readback(self):
        from board_sd import check_animator_scale
        for expected in ("1.0", "0.0"):
            check_animator_scale(expected.encode() + b"\n", expected)
        for report in (b"", b"null\n", b"1.0\n", b"0.0\n0.0\n", b"0.0"):
            with self.assertRaisesRegex(ValueError, "animator scale"):
                check_animator_scale(report, "0.0")

    def test_vm_wake_needs_user_boot(self):
        with self.assertRaisesRegex(ValueError, "VM wake needs"):
            board_sd.assemble(Namespace(store_uboot=False, dw_vm_wake=True), None)

    @unittest.skipUnless(os.getenv("DW_WAKE_CRASH") and os.getenv("DW_WAKE_SHADE"),
                         "needs early wake traces with Launcher crash and a locked display")
    def test_early_wake_rejected(self):
        for key, reason in (("DW_WAKE_CRASH", "launcher3 crashed"), ("DW_WAKE_SHADE", "UserController")):
            folder = Path(os.environ[key])
            samples = (folder / "private.log").read_bytes()
            data = folder / "data.raw"
            log = board_sd.vm_logcat(data)
            qemu_early.check_vm_audio(samples)
            with self.assertRaisesRegex(ValueError, reason):
                board_sd.check_vm_user_boot(samples, log)
            if key == "DW_WAKE_CRASH":
                with self.assertRaisesRegex(ValueError, "DropBox"):
                    board_sd.check_vm_crashes(data)
                self.assertTrue(b"XmlBlock$Parser.finalize() timed out" in log)
            else:
                board_sd.check_vm_crashes(data)
                from audit_image import Ext4
                self.assertTrue(b" u0 NotificationShade}" in Ext4(data).contents("/local/tmp/windows.txt"))

    @unittest.skipUnless(os.getenv("DW_WAKE_AUDIO"), "needs the late AudioFlinger timeout")
    def test_audio_abort_despite_focused_desktop(self):
        from audit_image import Ext4
        folder = Path(os.environ["DW_WAKE_AUDIO"])
        samples = (folder / "private.log").read_bytes()
        data = folder / "data.raw"
        log = board_sd.vm_logcat(data)
        identity = board_sd.check_vm_user_boot(samples, log, wake=True)
        fs = Ext4(data)
        board_sd.check_vm_wake(samples, fs.contents("/local/tmp/wake.txt"),
                               fs.contents("/local/tmp/windows.txt", limit=4 << 20), identity)
        # The screen update did reach all three modules before the fatal
        # report. The watchdog snapshot alone cannot establish HAL deadlock.
        start = log.index(b"screen_toggled: 1", log.index(b"screen_toggled: 0"))
        end = log.index(b"TimeCheck timeout for IAudioFlinger::setParameters", start)
        for module in (b"default", b"r_submix", b"bluetooth"):
            request = b'DeviceHalAidl: [' + module + b'] setParameters: parameters: "screen_state=on"'
            start = log.index(request, start, end)
            start = log.index(b"AHAL_Module: updateScreenState: " + module + b": 1", start, end)
        self.assertIn(b"Blocked directly due to HAL call: DeviceHalAidl::setParameters", log)
        with self.assertRaisesRegex(ValueError, "audioserver exited"):
            qemu_early.check_vm_audio(samples)
        with self.assertRaisesRegex(ValueError, "native crash"):
            board_sd.check_vm_crashes(data)

    @unittest.skipUnless(os.getenv("DW_WAKE_LATE"), "needs a first Launcher gain after wake")
    def test_late_first_focus_despite_unlocked_desktop(self):
        from audit_image import Ext4
        from check_launch import check_keyguard
        folder = Path(os.environ["DW_WAKE_LATE"])
        samples = (folder / "private.log").read_bytes()
        data = folder / "data.raw"
        log = board_sd.vm_logcat(data)
        qemu_early.check_vm_audio(samples)
        board_sd.check_vm_crashes(data)
        windows = Ext4(data).contents("/local/tmp/windows.txt", limit=4 << 20)
        check_keyguard(windows)
        self.assertRegex(windows, rb"mCurrentFocus=Window\{\w+ u0 com.android.launcher3/")
        gains = [line for line in log.splitlines()
                 if b"wm_on_top_resumed_gained_called:" in line and b"QuickstepLauncher" in line]
        self.assertEqual(len(gains), 1)
        wake = log.index(b"screen_toggled: 1", log.index(b"screen_toggled: 0"))
        self.assertGreater(log.index(gains[0]), wake)
        with self.assertRaisesRegex(ValueError, "missing initial Launcher3 resume"):
            board_sd.check_vm_user_boot(samples, log, wake=True)

    @unittest.skipUnless(os.getenv("DW_WAKE_DESKTOP"), "needs the private post-broadcast wake trial")
    def test_post_boot_desktop(self):
        self.replay_desktop("DW_WAKE_DESKTOP", repeat=False)

    @unittest.skipUnless(os.getenv("DW_WAKE_REPEAT"), "needs the private two-cycle wake trial")
    def test_repeated_desktop(self):
        self.replay_desktop("DW_WAKE_REPEAT", repeat=True)

    @unittest.skipUnless(os.getenv("DW_WAKE_GESTURE"), "needs the private post-wake gesture trial")
    def test_post_wake_gesture(self):
        self.replay_desktop("DW_WAKE_GESTURE", repeat=True, gesture=True)

    @unittest.skipUnless(os.getenv("DW_GESTURE_SEARCH"), "needs the private search misfire trial")
    def test_search_is_not_all_apps(self):
        from audit_image import Ext4
        from check_launch import check_gesture
        folder = Path(os.environ["DW_GESTURE_SEARCH"])
        data = folder / "data.raw"
        fs = Ext4(data)
        samples = (folder / "private.log").read_bytes()
        log = board_sd.vm_logcat(data)
        _, owners = board_sd.check_vm_user_boot(samples, log, wake=True)
        dumps = [fs.contents(f"/local/tmp/gesture-{stage}.txt", limit=4 << 20)
                 for stage in ("before", "apps", "return")]
        self.assertIn(b"ACTIVITY com.android.quicksearchbox/.SearchActivity ", dumps[1])
        with self.assertRaisesRegex(ValueError, "gesture task or activity mismatch"):
            check_gesture(fs.contents("/local/tmp/gesture.txt"), dumps, owners)

    @unittest.skipUnless(os.getenv("DW_SLEEP_AUDIO"), "needs the private screen-off audio abort")
    def test_audio_abort_before_wake(self):
        folder = Path(os.environ["DW_SLEEP_AUDIO"])
        samples = (folder / "private.log").read_bytes()
        log = board_sd.vm_logcat(folder / "data.raw")
        start = log.index(b"screen_toggled: 0")
        wake = log.index(b"screen_toggled: 1", start)
        timeout = log.index(b"TimeCheck timeout for IAudioFlinger::setParameters", start, wake)
        for module in (b"default", b"r_submix", b"bluetooth"):
            start = log.index(b"AHAL_Module: updateScreenState: " + module + b": 0", start, timeout)
        self.assertIn(b"Fatal signal 6 (SIGABRT)", log[timeout:wake])
        with self.assertRaisesRegex(ValueError, "audioserver exited"):
            qemu_early.check_vm_audio(samples)

    @unittest.skipUnless(os.getenv("DW_GESTURE_HOLD"), "needs the private workspace long press")
    def test_long_press_is_not_swipe(self):
        from audit_image import Ext4
        from check_launch import check_gesture, gesture_times
        folder = Path(os.environ["DW_GESTURE_HOLD"])
        data = folder / "data.raw"
        fs = Ext4(data)
        log = board_sd.vm_logcat(data)
        identity = board_sd.check_vm_user_boot((folder / "private.log").read_bytes(), log, wake=True)
        board_sd.check_animator_scale(fs.contents("/local/tmp/scale.txt"), "0.0")
        with self.assertRaisesRegex(ValueError, "workspace long press"):
            gesture_times(log, *identity)
        dumps = [fs.contents(f"/local/tmp/gesture-{stage}.txt", limit=4 << 20)
                 for stage in ("before", "apps", "return")]
        with self.assertRaisesRegex(ValueError, "gesture state"):
            check_gesture(fs.contents("/local/tmp/gesture.txt"), dumps, identity[1])

    def replay_desktop(self, key, *, repeat, gesture=False):
        from audit_image import Ext4
        from check_launch import check_wake_transition
        from monitor_slot import check_lvds_present
        folder = Path(os.environ[key])
        samples = (folder / "private.log").read_bytes()
        data = folder / "data.raw"
        fs = Ext4(data)
        log = board_sd.vm_logcat(data)
        qemu_early.check_vm_audio(samples)
        qemu_early.check_vm_dump_activity(samples)
        qemu_early.check_vm_boot_property(samples, 128 << 10)
        board_sd.check_vm_crashes(data)
        identity = board_sd.check_vm_user_boot(samples, log, wake=True)
        check_wake_transition(log, *identity, repeat=repeat)
        if repeat:
            from check_launch import check_repeat_input
            self.assertEqual(len(check_repeat_input(log, *identity)), 2)
            for marker in (rb"input_focus: \[Focus entering [0-9a-f]+ com\.android\.launcher3/",
                           rb"input_focus: ViewRootImpl focus=true for com\.android\.launcher3/"):
                matches = list(re.finditer(marker, log))
                self.assertGreaterEqual(len(matches), 2)
                for hit in (matches[0], matches[-1]):
                    with self.assertRaisesRegex(ValueError, "input focus"):
                        check_repeat_input(log[:hit.start()] + b"missing" + log[hit.end():], *identity)
            with self.assertRaisesRegex(ValueError, "wake sequence"):
                check_wake_transition(log, *identity)
            second = fs.contents("/local/tmp/repeat.txt")
            final = fs.contents("/local/tmp/repeat-windows.txt", limit=4 << 20)
            board_sd.check_vm_wake(samples, second, final, identity, second=True)
            with self.assertRaisesRegex(ValueError, "second sleep"):
                board_sd.check_vm_wake(samples, second.replace(b"asleep", b"unknown"), final,
                                       identity, second=True)
        if gesture:
            from check_launch import check_gesture, gesture_times
            self.assertEqual(len(gesture_times(log, *identity)), 2)
            for marker in (b"input_interaction: Interaction with:", b"LAUNCHER_ALLAPPS_OPEN_UP",
                           b"LAUNCHER_ALLAPPS_EXIT", b"StateManager.onStateTransitionEnd: state: Normal"):
                with self.assertRaises(ValueError):
                    gesture_times(log.replace(marker, b"missing"), *identity)
            dumps = [fs.contents(f"/local/tmp/gesture-{stage}.txt", limit=4 << 20)
                     for stage in ("before", "apps", "return")]
            commands = fs.contents("/local/tmp/gesture.txt")
            check_gesture(commands, dumps, identity[1])
            with self.assertRaisesRegex(ValueError, "gesture state"):
                check_gesture(commands, [dumps[0], dumps[0], dumps[2]], identity[1])
        check_lvds_present(log)
        report = fs.contents("/local/tmp/wake.txt")
        windows = fs.contents("/local/tmp/windows.txt", limit=4 << 20)
        board_sd.check_vm_wake(samples, report, windows, identity)
        with self.assertRaisesRegex(ValueError, "focus"):
            board_sd.check_vm_wake(samples, report, windows.replace(b"mCurrentFocus=", b"missing="), identity)
        with self.assertRaisesRegex(ValueError, "missing full VM sample window"):
            board_sd.check_vm_user_boot(samples[:-(128 * 1024 + 1)], log, wake=True)

    def test_vm_wake(self):
        from test_launch import WINDOWS
        owners = (b"680", ((b"701", b"10030"), (b"703", b"10044"), b"143", b"3"))
        samples = (b"init: ... started service 'vm-wake' has pid 222\n"
                   b"init: Service 'vm-wake' (pid 222) exited with status 0 oneshot\n")
        report = (b"waiting\nI/UserController(  680): Finished processing BOOT_COMPLETED for u0\n"
                  b"MID4X10-awake\nMID4X10-lock-check=ready\nMID4X10-requested\n"
                  b"MID4X10-wake-result=0\nMID4X10-early-window-start\n" + WINDOWS
                  + b"MID4X10-early-window-end\ndone\n")
        unlocked = b"    isKeyguardShowing=false\n"
        final = WINDOWS.replace(b"  mSleeping", unlocked + b"  mSleeping")
        board_sd.check_vm_wake(samples * 2, report, final, owners)
        second = b"sleeping\nasleep\n" + report.split(b"\n", 2)[2]
        board_sd.check_vm_wake(samples, second, final, owners, second=True)
        for bad in (report, second.replace(b"asleep", b"awake"), second.replace(b"done", b"")):
            with self.assertRaises(ValueError):
                board_sd.check_vm_wake(samples, bad, final, owners, second=True)
        for state in (b"", b"    isKeyguardShowing=true\n", unlocked * 2):
            with self.assertRaisesRegex(ValueError, "lock screen"):
                board_sd.check_vm_wake(samples, report, final.replace(unlocked, state), owners)
        for bad in (report.replace(b"680", b"681"), report.replace(b"ready", b"timeout"), report.replace(b"result=0", b"result=1"),
                    report.replace(b"done", b""), report.replace(b"HAS_DRAWN", b"NO_SURFACE")):
            with self.assertRaises(ValueError):
                board_sd.check_vm_wake(samples, bad, final, owners)
        for key in (b"taskId=3", b"mOwnerUid=10030", b"mCurrentFocus", b"mAwake=true"):
            with self.assertRaises(ValueError):
                board_sd.check_vm_wake(samples, report, final.replace(key, b"wrong"), owners)
        with self.assertRaises(ValueError):
            board_sd.check_vm_wake(samples.replace(b"(pid 222)", b"(pid 223)"), report, final, owners)

    def test_vm_logcat_rotations(self):
        for names in ([], [b"logcat.001"], [b"logcat", b"logcat.002"],
                      [b"logcat", b"logcat.001", b"logcat.001"], [b"logcat", b"../other"]):
            with patch.object(board_sd, "vm_entries", return_value=names):
                with self.assertRaisesRegex(ValueError, "rotation"):
                    board_sd.vm_logcat(None)

    def test_user_boot_needs_disk_and_render(self):
        for render, data in ((False, True), (True, False)):
            args = Namespace(store_uboot=False, dw_vm_user_boot=True, dw_vm_render=render,
                             dw_vm_check_data=data, dw_vm_boot_property=True, dw_vm_system_server=True)
            with self.assertRaisesRegex(ValueError, "user boot needs"):
                board_sd.assemble(args, None)

    @unittest.skipUnless(os.getenv("DW_VM_USER_LOGS"), "needs the private render guest snapshot")
    def test_vm_user_boot(self):
        folder = Path(os.environ["DW_VM_USER_LOGS"])
        samples = (folder / "private.log").read_bytes()
        log = board_sd.vm_logcat(folder / "data.raw")
        board_sd.check_vm_user_boot(samples, log)
        qemu_early.check_vm_audio(samples)
        for marker in (b"Finished processing BOOT_COMPLETED for u0", b"SystemUIService: Topological",
                       b"OseWidgetView: setAppWidget", b"com.android.settings/.FallbackHome,",
                       b"wm_on_top_resumed_gained_called: [", b"Zygote  : System server process"):
            with self.subTest(marker=marker):
                self.assertTrue(marker in log)
                with self.assertRaises(ValueError):
                    board_sd.check_vm_user_boot(samples, log.replace(marker, marker + b"X"))
        with self.assertRaisesRegex(ValueError, "sample window"):
            board_sd.check_vm_user_boot(samples[:-1], log)

    @unittest.skipUnless(os.getenv("DW_VM_BOOT_PROPERTY") and os.getenv("DW_VM_PREOPT"),
                         "needs matched PL330 control and preverified application runs")
    def test_preopt_data_comparison(self):
        from check_vm_keystore import check_vm_snapshots
        for key, expected, samples in (("DW_VM_BOOT_PROPERTY", 42, 246), ("DW_VM_PREOPT", 0, 153)):
            root = Path(os.environ[key])
            data = root / ("data.raw" if expected else "after/data.raw")
            self.assertEqual(board_sd.vm_art_cache(data), expected)
            log = (root / "private.log").read_bytes()
            size = 128 << 10
            self.assertEqual(len(log), samples * (size + 1))
            check_vm_snapshots(log, size)
            qemu_early.check_dw_seeder(log, jitter=True)
            qemu_early.check_graphics_services(log, animation=True)
            qemu_early.check_vm_system_server(log, size)
            qemu_early.check_vm_boot_property(log, size)
            self.assertTrue(b"crash_dump32" in (root / "tasks.log").read_bytes())
            with self.assertRaisesRegex(ValueError, "dump helper"):
                qemu_early.check_vm_dump_activity(log)

    def test_audio_continuity(self):
        start = b"init: ... started service 'audioserver' has pid 346\n"
        qemu_early.check_vm_audio(start * 3)
        for record in (b"", start.replace(b"audioserver", b"audioserver2"),
                       start + start.replace(b"346", b"982"),
                       start + b"init: Service 'audioserver' (pid 346) received SIGABRT",
                       start + b"init: Service 'audioserver' (pid 346) exited with status 0"):
            with self.assertRaisesRegex(ValueError, "audioserver"):
                qemu_early.check_vm_audio(record)

    @unittest.skipUnless(os.getenv("DW_VM_AUDIO_ABORT"), "needs the private PL330 audio restart trace")
    def test_audio_abort_before_user_completion(self):
        root = Path(os.environ["DW_VM_AUDIO_ABORT"])
        samples = (root / "private.log").read_bytes()
        log = board_sd.vm_logcat(root / "data.raw")
        board_sd.check_vm_user_boot(samples, log)
        self.assertTrue(b"TimeCheck timeout for IAudioFlinger::registerClient" in log)
        with self.assertRaisesRegex(ValueError, "audioserver exited"):
            qemu_early.check_vm_audio(samples)
        with self.assertRaisesRegex(ValueError, "repeated audioserver"):
            qemu_early.check_vm_audio(samples.replace(b"init: Service 'audioserver'", b""))

    def test_chain_requires_install_audit(self):
        for surface, error in ((False, "Chain needs --dw-vm-install-codec"), (True, "choose one codec")):
            with self.assertRaisesRegex(ValueError, error):
                board_sd.assemble(Namespace(store_uboot=None, dw_vm_codec_surface=surface,
                                            dw_vm_codec_chain=True), None)

    def test_surface_requires_install_audit(self):
        with self.assertRaisesRegex(ValueError, "Surface needs --dw-vm-install-codec"):
            board_sd.assemble(Namespace(store_uboot=None, dw_vm_codec_surface=True), None)

    def test_dump_activity(self):
        record = b"init: Untracked process (pid: 1550 name: (crash_dump32) ppid: 1 pgrp: 1544 state: Z) "
        for suffix in (b"received SIGKILL", b"exited with status 0"):
            for name in (b"crash_dump32", b"crash_dump64"):
                with self.assertRaisesRegex(ValueError, "dump helper"):
                    qemu_early.check_vm_dump_activity(record.replace(b"crash_dump32", name) + suffix)
        qemu_early.check_vm_dump_activity(record.replace(b"crash_dump32", b"crash_dump32x"))
        qemu_early.check_vm_dump_activity(b"init: starting service 'tombstoned'...")

    def test_check_data_needs_boot_property(self):
        with self.assertRaisesRegex(ValueError, "VM data check needs"):
            board_sd.assemble(Namespace(store_uboot=None, dw_vm_check_data=True), None)

    @unittest.skipUnless(shutil.which("debugfs") and shutil.which("mkfs.ext4"), "needs e2fsprogs")
    def test_vm_crash_directories(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "root"
            data = Path(tmp) / "test.raw"
            for name in ("tombstones", "anr", "system/dropbox"):
                (root / name).mkdir(parents=True)
            (root / "system/dropbox/storage_trim@1.txt").touch()

            def audit():
                subprocess.run(["mkfs.ext4", "-F", "-q", "-d", root, data, "16M"], check=True,
                               capture_output=True)
                board_sd.check_vm_crashes(data)

            audit()
            for name, reason in (("tombstones/tombstone_00.pb", "native crash"),
                                 ("anr/anr_1", "ANR files"),
                                 ("system/dropbox/system_app_native_crash@1.txt", "DropBox"),
                                 ("system/dropbox/system_server_watchdog@1.txt.gz", "DropBox"),
                                 ("system/dropbox/data_app_anr@1.txt", "DropBox")):
                record = root / name
                record.touch()
                with self.subTest(category=name), self.assertRaisesRegex(ValueError, reason):
                    audit()
                record.unlink()
            (root / "anr").rmdir()
            with self.assertRaisesRegex(ValueError, "guest diagnostic directory|missing guest directory"):
                audit()

    @unittest.skipUnless(os.getenv("DW_VM_BOOT_PROPERTY"), "needs private recovered VM data")
    def test_settings_crash_on_data(self):
        data = Path(os.environ["DW_VM_BOOT_PROPERTY"]) / "data.raw"
        with self.assertRaisesRegex(ValueError, "native crash"):
            board_sd.check_vm_crashes(data)

    def test_single_bank_memory_map(self):
        ram, start = qemu_early.RAM, qemu_early.TRUST_BASE
        end = start + qemu_early.TRUST_SIZE
        low = 0x90000000
        words = {"arm_lowmem_limit": low, "max_low_pfn": low >> 12, "max_pfn": 0xa0000}
        memory = [(ram, start, 0), (start, end, 4), (end, 0x9dc00000, 0),
                  (0x9dc00000, 0x9fc00000, 4), (0x9fc00000, 0xa0000000, 0)]
        args = (None, words.get, {"memblock": 0}, 1024, "test")
        with patch.object(qemu_early, "regions", side_effect=[memory, []]):
            free = qemu_early.snapshot(*args, trust_nomap=True)
            self.assertEqual(free, (1024 - 32 - 16) * 256)
        with self.assertRaisesRegex(ValueError, "conflicting"):
            qemu_early.snapshot(*args, trust_gap=True, trust_nomap=True)
        for wrong in (memory[:1] + memory[2:], memory[:1] + [(start, end, 0)] + memory[2:]):
            with patch.object(qemu_early, "regions", return_value=wrong), self.assertRaisesRegex(
                    ValueError, "wrong RAM map"):
                qemu_early.snapshot(*args, trust_nomap=True)
        with patch.object(qemu_early, "regions", side_effect=[memory, [(start, start + 4096, 0)]]):
            with self.assertRaisesRegex(ValueError, "inside no-map"):
                qemu_early.snapshot(*args, trust_nomap=True)

    def test_power_needs_guarded_radio_and_separate_test_bus(self):
        with self.assertRaisesRegex(ValueError, "power requires --dw-radio"):
            board_sd.assemble(Namespace(store_uboot=None, dw_power=True), None)
        with self.assertRaisesRegex(ValueError, "Power cycle requires"):
            board_sd.board_modules(Path("unused"), None, None, power_cycle=True)
        with self.assertRaisesRegex(ValueError, "Power cycle requires"):
            board_sd.board_modules(Path("unused"), None, None, pmic_test=Path("bus"), discharge=True, power_cycle=True)
        with self.assertRaisesRegex(ValueError, "Discharge simulation requires"):
            board_sd.board_modules(Path("unused"), None, None, power=True, discharge=True)
        with self.assertRaisesRegex(ValueError, "PMIC test requires"):
            board_sd.assemble(Namespace(store_uboot=None, dw_pmic_test=Path("unused")), None)
        with self.assertRaisesRegex(ValueError, "disposable"):
            board_sd.board_modules(Path("unused"), None, None, power=True, pmic_test=Path("bus"))

    def test_power_monitor_evidence(self):
        load = b"Loaded kernel module /lib/modules/"
        driver = load + b"mid4x10_power.ko\n"
        bus = load + b"mid4x10_bus_test.ko\n"
        events = [b"AXP20x variant AXP192 found", b"AXP20X driver loaded", bus,
                  b"MID4X10 PMIC voltage read", driver, b"MID4X10 PMIC charge read",
                  b"MID4X10 PMIC discharge read"]
        log = b"\n".join(events)
        qemu_early.check_dw_power(driver, "board")
        qemu_early.check_dw_power(log, "test")
        for bad in (log, bus + driver, driver * 2, driver + b"mid4x10_power_test.ko"):
            with self.assertRaises(ValueError):
                qemu_early.check_dw_power(bad, "board")
        for bad in [log.replace(event, b"") for event in events] + [
                log + driver, log + bus, log + b"MID4X10 PMIC write 96=0e",
                log + b"MID4X10 PMIC invalid transfer", driver + log.replace(driver, b"")]:
            with self.assertRaises(ValueError):
                qemu_early.check_dw_power(bad, "test")

    @unittest.skipUnless(all(os.getenv(k) for k in ("RADIO_KERNEL", "RADIO_PRIVATE", "SILEAD_BOARD_FW",
                                                    "PMIC_TEST_MODULES")), "requires private combined SD build")
    def test_power_payload_and_binding(self):
        from sd_boot import virtual_pmic
        build, folder, fw, modules = (Path(os.environ[k]) for k in
                                      ("RADIO_KERNEL", "RADIO_PRIVATE", "SILEAD_BOARD_FW", "PMIC_TEST_MODULES"))
        bus = modules / "mid4x10_bus_test.ko"
        board = board_sd.board_modules(build, None, folder, silead=fw, power=True)
        vm = board_sd.board_modules(build, fw, folder, power=True, pmic_test=bus)
        files = {path: data for path, _, data in board}
        simulated = {path: data for path, _, data in vm}
        self.assertFalse(any("test" in path for path in files))
        unplugged = board_sd.board_modules(build, fw, folder, power=True, pmic_test=bus, discharge=True)
        options = "lib/modules/modules.options"
        cycle = board_sd.board_modules(build, fw, folder, power=True, pmic_test=bus, power_cycle=True)
        self.assertEqual([path for path, _, data in cycle if simulated[path] != data], [options])
        self.assertIn(b"options mid4x10_bus_test cycle=1", next(data for path, _, data in cycle
                                                                if path == options).splitlines())
        self.assertNotIn(b"discharge=", simulated[options])
        self.assertEqual([path for path, _, data in unplugged if simulated[path] != data], [options])
        self.assertIn(b"options mid4x10_bus_test discharge=1", next(data for path, _, data in unplugged
                                                                    if path == options).splitlines())
        self.assertTrue(simulated["lib/modules/mid4x10_bus_test.ko"] == bus.read_bytes())
        for name in ("mid4x10_gpio.ko", "mid4x10_power.ko"):
            key = "lib/modules/" + name
            self.assertTrue(files[key] == simulated[key] == (modules / name).read_bytes())
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp) / "power.dtb"
            shutil.copyfile(build / "rk3126-midb147pce51-sd.dtb", tree)
            board_sd.check_power_tree(tree, False)
            virtual_pmic(tree)
            board_sd.check_power_tree(tree, True)
            with self.assertRaises(ValueError):
                board_sd.check_power_tree(tree, False)
            subprocess.run(["fdtput", "-tu", tree, "/power-monitor", "pmic", "0"], check=True)
            with self.assertRaises(ValueError):
                board_sd.check_power_tree(tree, True)

    def test_board_silead_requires_card_and_no_fixture(self):
        fw = Path("unused")
        with self.assertRaisesRegex(ValueError, "Silead requires --dw-card"):
            board_sd.assemble(Namespace(store_uboot=None, dw_silead=fw), None)
        with self.assertRaisesRegex(ValueError, "choose board Silead"):
            board_sd.board_modules(fw, fw, None, silead=fw)
        for kwargs in ({}, {"touch": fw, "touch_stock_cycle": True}, {"touch": fw, "touch_once": True}):
            with self.assertRaisesRegex(ValueError, "without simulated input"):
                board_sd.input_modules(fw, touch_driver_only=True, **kwargs)

    @unittest.skipUnless(os.getenv("RADIO_KERNEL") and os.getenv("SILEAD_BOARD_FW")
                         and os.getenv("RADIO_PRIVATE"), "requires combined Silead build")
    def test_board_silead_payload_and_tree(self):
        build, folder, fw = (Path(os.environ[key]) for key in ("RADIO_KERNEL", "RADIO_PRIVATE", "SILEAD_BOARD_FW"))
        files = {path: data for path, _, data in board_sd.board_modules(build, None, folder, silead=fw)}
        vm = {path: data for path, _, data in board_sd.board_modules(build, fw, folder)}
        self.assertIn("lib/modules/mid4x10_touch_test.ko", vm)
        self.assertFalse(any("test" in path for path in files))
        self.assertEqual(sum(path.endswith(".ko") for path in files), 7)
        self.assertEqual(files["lib/modules/modules.options"], b"")
        self.assertEqual(files["lib/modules/modules.load"].splitlines()[-1], b"silead.ko")
        self.assertTrue(files["lib/firmware/silead/midb147pce51.fw"] == fw.read_bytes())
        for path in files:
            if path.endswith((".fw", ".ko")):
                self.assertTrue(files[path] == vm[path], path)
                self.assertFalse(b".debug_info" in files[path])
        original = build / "rk3126-midb147pce51-sd.dtb"
        board_sd.check_silead_tree(original)
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "changed.fw"
            changed = bytearray(fw.read_bytes())
            changed[-1] ^= 1
            bad.write_bytes(changed)
            with self.assertRaisesRegex(ValueError, "unknown firmware"):
                board_sd.board_modules(build, None, folder, silead=bad)
            tree = Path(tmp) / "board.dtb"
            node = "/i2c@2005a000/touchscreen@40"
            for opt, prop, *args in (("-ts", "status", "okay"), ("-ts", "compatible", "silead,gsl3670"),
                                     ("-ti", "interrupts", "2", "1"), ("-ti", "touchscreen-size-x", "800"),
                                     ("-ts", "firmware-name", "other.fw"), ("-d", "polaroid,resume-power-word")):
                shutil.copyfile(original, tree)
                subprocess.run(["fdtput", opt, tree, node, prop, *args], check=True)
                with self.assertRaisesRegex(ValueError, "Silead"):
                    board_sd.check_silead_tree(tree)

    def test_radio_requires_dw_card(self):
        with self.assertRaisesRegex(ValueError, "DW radio requires --dw-card"):
            board_sd.assemble(Namespace(store_uboot=None, dw_radio=Path("unused")), None)
        self.assertEqual(board_sd.board_modules(Path("unused"), None, None), [])

    @unittest.skipUnless(os.getenv("RADIO_PRIVATE") and os.getenv("RADIO_KERNEL"), "requires radio staging")
    def test_radio_board_payload(self):
        build, folder = (Path(os.environ[key]) for key in ("RADIO_KERNEL", "RADIO_PRIVATE"))
        entries = board_sd.board_modules(build, None, folder)
        files = {path: data for path, _, data in entries}
        self.assertEqual(len(files), len(entries))
        self.assertFalse(any("test" in path for path in files))
        self.assertEqual(files["lib/modules/modules.load"].splitlines(),
                         [b"mid4x10_gpio.ko", b"hci_uart.ko", b"r8723bs.ko"])
        self.assertIn(b"r8723bs.ko: libarc4.ko", files["lib/modules/modules.dep"])
        self.assertEqual(files["lib/firmware/rtlwifi/rtl8723bs_nic.bin"],
                         (folder / "rtlwifi/rtl8723bs_nic.bin").read_bytes())
        wifi = build / "drivers/staging/rtl8723bs/r8723bs.ko"
        packed = files["lib/modules/r8723bs.ko"]
        self.assertNotIn(b".debug_info", packed)
        for section in (".text", ".modinfo"):
            command = ["llvm-objcopy", "-O", "binary", "-j", section]
            expected = subprocess.check_output([*command, wifi, "-"])
            self.assertTrue(expected)
            self.assertEqual(subprocess.check_output([*command, "-", "-"], input=packed), expected)

    def test_touch_requires_lvds_and_never_exports_an_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "card"
            args = Namespace(output=output, store_uboot=None, dw_touch=Path(tmp) / "private.fw")
            with self.assertRaisesRegex(ValueError, "DW touch requires --lvds"):
                board_sd.build(args)
            with patch.object(board_sd, "assemble") as assemble:
                board_sd.build(args)
                assemble.return_value.chmod.assert_not_called()
            self.assertFalse(output.exists())

    def test_touch_cycle_requires_complete_ordered_driver_evidence(self):
        records = [
            b"Loaded kernel module /lib/modules/silead.ko",
            b"mid4x10: firmware profile 0x3670, axes 800x480, 4884 writes",
            b"mid4x10: resume retained firmware, IRQ restored",
            b"mid4x10: resume reloaded firmware, IRQ restored",
            b"mid4x10: reset failed, IRQ masked",
            b"mid4x10: next resume restored IRQ after reset error",
            b"mid4x10: 5 four-byte resume writes at 0xbc",
            b"Loaded kernel module /lib/modules/mid4x10_touch_test.ko",
        ]
        qemu_early.check_dw_touch(b"\0".join(records))
        for i in range(len(records)):
            with self.subTest(missing=i), self.assertRaisesRegex(ValueError, "DW touch"):
                qemu_early.check_dw_touch(b"\0".join(records[:i] + records[i+1:]))
        records[4], records[5] = records[5], records[4]
        with self.assertRaisesRegex(ValueError, "DW touch"):
            qemu_early.check_dw_touch(b"\0".join(records))

    def test_stock_touch_excludes_replay(self):
        for options in ({}, dict(touch="file", touch_once=True), dict(touch="file", touch_resume=True),
                        dict(touch="file", touch_fault=True)):
            with self.assertRaisesRegex(ValueError, "Stock touch cycle"):
                board_sd.input_modules(None, touch_stock_cycle=True, **options)

    def test_jitter_never_exports_an_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "card"
            args = Namespace(output=output, system=output, dw_jitter=[output, output],
                             dw_services=False, dw_card=True, alias_qemu="qemu")
            with self.assertRaisesRegex(ValueError, "DW services"):
                board_sd.build(args)
            args.dw_services = True
            with patch.object(board_sd, "check_system"), patch.object(board_sd.subprocess, "run"), \
                    patch.object(board_sd, "assemble") as assemble:
                board_sd.build(args)
                self.assertEqual(assemble.call_args.args[0].system.name, "system.raw")
                assemble.return_value.chmod.assert_not_called()
            self.assertFalse(output.exists())

    def test_vm_health_requires_virtual_pmic(self):
        with self.assertRaisesRegex(ValueError, "VM Health needs"):
            board_sd.assemble(Namespace(store_uboot=None, dw_vm_health="charge"), None)

    def test_vm_keystore_needs_disposable_guest(self):
        with self.assertRaisesRegex(ValueError, "VM keystore needs disposable"):
            board_sd.assemble(Namespace(store_uboot=None, dw_vm_keystore=True, dw_card=True,
                                        dw_services=True, alias_qemu="qemu"), None)

    @unittest.skipUnless(os.getenv("DW_VM_SF_ABORT"), "requires private PL330 guest ring samples")
    def test_surfaceflinger_abort_after_bootanim(self):
        from check_vm_keystore import check_vm_snapshots
        log = Path(os.environ["DW_VM_SF_ABORT"]).read_bytes()
        size = 128 << 10
        self.assertEqual(len(log), 35 * (size + 1))
        check_vm_snapshots(log, size)
        qemu_early.check_dw_seeder(log, jitter=True)
        before = log[:34 * (size + 1)]
        qemu_early.check_graphics_services(before, animation=True)
        self.assertTrue(b"started service 'surfaceflinger' has pid 328" in before)
        self.assertTrue(b"Processed ctl.start for 'bootanim' from pid: 328 (/system/bin/surfaceflinger)" in before)
        self.assertTrue(b"init: Service 'surfaceflinger' (pid 328) received SIGABRT" in log[len(before):])
        with self.assertRaisesRegex(ValueError, "surfaceflinger exited"):
            qemu_early.check_graphics_services(log, animation=True)

    @unittest.skipUnless(os.getenv("DW_VM_RENDER_ABORT"), "requires private PL330 crash evidence")
    def test_vm_render_abort(self):
        root = Path(os.environ["DW_VM_RENDER_ABORT"])
        log = (root / "private.log").read_bytes()
        size = (128 << 10) + 1
        self.assertEqual(len(log), 55 * size)
        qemu_early.check_graphics_services(log[:-size], animation=True)
        self.assertTrue(b"started service 'surfaceflinger' has pid 332" in log[:-size])
        self.assertTrue(b"init: Service 'surfaceflinger' (pid 332) received SIGABRT" in log[-size:])
        self.assertTrue(b"started service 'surfaceflinger' has pid 549" in log[-size:])
        with self.assertRaisesRegex(ValueError, "surfaceflinger exited"):
            qemu_early.check_vm_process_exits(log[-size:])
        with self.assertRaisesRegex(ValueError, "missing or repeated surfaceflinger"):
            qemu_early.check_graphics_services(log, animation=True)
        # Match only the crashing thread. Do not print the private crash report.
        first = (root / "tombstone").read_bytes().split(b"Cmdline: ")[1]
        self.assertTrue(first.startswith(b"/system/bin/surfaceflinger\n"))
        for marker in (b"pid: 332, ppid: 1, tid: 452, name: RenderEngine ",
                       b"signal 6 (SIGABRT)", b"Failed to create a valid texture.",
                       b":[384,384] isProtected:0 isWriteable:1 format:1",
                       b"GaneshBackendTexture::GaneshBackendTexture", b"Cache::primeShaderCache"):
            self.assertTrue(marker in first, "missing RenderEngine abort evidence")

    @unittest.skipUnless(os.getenv("DW_VM_STALLED"), "requires private pre-timer1 kernel samples")
    def test_bootanim_without_system_server(self):
        from check_vm_keystore import check_vm_snapshots
        log = Path(os.environ["DW_VM_STALLED"]).read_bytes()
        size = 128 << 10
        self.assertEqual(len(log), 165 * (size + 1))
        check_vm_snapshots(log, size)
        qemu_early.check_dw_seeder(log, jitter=True)
        qemu_early.check_graphics_services(log, animation=True)
        with self.assertRaisesRegex(ValueError, "missing or repeated system_server"):
            qemu_early.check_vm_system_server(log, size)

    @unittest.skipUnless(os.getenv("DW_VM_POWER") and os.getenv("DW_VM_PIO_POWER"),
                         "requires private PL330 and PIO kernel samples")
    def test_power_without_health(self):
        from check_vm_keystore import check_vm_snapshots
        for key in ("DW_VM_POWER", "DW_VM_PIO_POWER"):
            with self.subTest(key=key):
                log = Path(os.environ[key]).read_bytes()
                size = 128 << 10
                self.assertEqual(len(log), 165 * (size + 1))
                check_vm_snapshots(log, size)
                qemu_early.check_dw_seeder(log, jitter=True)
                qemu_early.check_graphics_services(log, animation=True)
                self.assertTrue(b"uid=1000,sid=u:r:system_server:s0) Found android.hardware.power.IPower/default"
                                in log)
                self.assertTrue(b"sid=u:r:hal_health_default:s0) Found android.hardware.health.IHealth/default"
                                in log)
                with self.assertRaisesRegex(ValueError, "power and health lookups"):
                    qemu_early.check_vm_system_server(log, size)

    @unittest.skipUnless(os.getenv("DW_VM_SERVER"), "requires private PIO low-rate samples")
    def test_system_server_power_and_health(self):
        from check_vm_keystore import check_vm_snapshots
        log = Path(os.environ["DW_VM_SERVER"]).read_bytes()
        size = 128 << 10
        self.assertGreaterEqual(len(log), 111 * (size + 1))
        check_vm_snapshots(log, size)
        qemu_early.check_dw_seeder(log, jitter=True)
        qemu_early.check_graphics_services(log, animation=True)
        qemu_early.check_vm_system_server(log, size)
        self.assertTrue(b"uid=1000,sid=u:r:system_server:s0) Found android.hardware.sensors.ISensors/default"
                        in log)
        with self.assertRaisesRegex(ValueError, "power and health lookups"):
            qemu_early.check_vm_system_server(log[:109 * (size + 1)], size)
        qemu_early.check_vm_system_server(log[:110 * (size + 1)], size)

    def test_render_and_property_need_a_software_guest(self):
        for option, message in (("dw_vm_render", "VM render node needs"),
                                ("dw_vm_boot_property", "VM boot property needs")):
            with self.assertRaisesRegex(ValueError, message):
                board_sd.assemble(Namespace(store_uboot=None, **{option: True}), None)

    def test_boot_property_and_animation_exit_share_one_sample(self):
        start = b"started service 'bootanim' has pid 435"
        exit_ok = b"init: Service 'bootanim' (pid 435) exited with status 0 oneshot service took 100.0 seconds"
        action = b"init: processing action (sys.boot_completed=1) from (/system/etc/init/hw/init.rc:1237)"

        def sample(*parts):
            return b"\0" + b"\0".join(parts).ljust(256, b"\0")

        complete = sample(start) + sample(exit_ok, action)
        qemu_early.check_vm_boot_property(complete, 256)
        for bad in (complete[:-1], b"x" + complete[1:], sample(start, exit_ok) + sample(action),
                    complete.replace(b"435)", b"436)"), complete.replace(b"status 0", b"status 1"),
                    complete.replace(b"=1)", b"=0)"), complete.replace(b"hw/init", b"hw/test"),
                    complete + sample(start.replace(b"435", b"436"))):
            with self.assertRaises(ValueError):
                qemu_early.check_vm_boot_property(bad, 256)

    @unittest.skipUnless(os.getenv("DW_VM_BOOT_PROPERTY"), "needs the private PL330 property trace")
    def test_boot_property_despite_settings_failure(self):
        from check_vm_keystore import check_vm_snapshots
        root = Path(os.environ["DW_VM_BOOT_PROPERTY"])
        log = (root / "private.log").read_bytes()
        size = 128 << 10
        self.assertEqual(len(log), 246 * (size + 1))
        check_vm_snapshots(log, size)
        qemu_early.check_dw_seeder(log, jitter=True)
        qemu_early.check_graphics_services(log, animation=True)
        qemu_early.check_vm_system_server(log, size)
        qemu_early.check_vm_boot_property(log, size)
        with self.assertRaisesRegex(ValueError, "missing bootanim exit"):
            qemu_early.check_vm_boot_property(log[:-size - 1], size)
        report = (root / "tombstone").read_bytes()
        for item in (b"Cmdline: com.android.settings\n", b"name: RenderThread", b"signal 6 (SIGABRT)",
                     b"drawRenderNode called on a context with no surface!",
                     b"SkiaOpenGLPipeline::getFrame", b"VRI[FallbackHome]",
                     b"Failed to importBuffer. Driver is uninitialized.",
                     b"Failed to allocate (1024 x 600)", b'for  name="card0"'):
            self.assertTrue(item in report, "missing Settings render failure evidence")

    def test_system_server_needs_animation(self):
        with self.assertRaisesRegex(ValueError, "VM system server needs"):
            board_sd.assemble(Namespace(store_uboot=None, dw_vm_system_server=True), None)

    def test_server_lookups_share_a_snapshot(self):
        prefix = b"servicemanager: Caller(pid=680,uid=1000,sid=u:r:system_server:s0) Found android.hardware."
        suffix = b"/default in device VINTF manifest."
        power = prefix + b"power.IPower" + suffix
        health = prefix + b"health.IHealth" + suffix

        def sample(data):
            return b"\0" + data.ljust(512, b"\0")

        complete = sample(power + b"\0" + health)
        qemu_early.check_vm_system_server(sample(health) + complete * 2, 512)
        for bad in (sample(power) + sample(health), complete[:-1], b"x" + complete[1:],
                    complete.replace(b"1000", b"1001", 1), complete.replace(b"680", b"681", 1),
                    complete.replace(b"system_server", b"other", 1), complete.replace(b"default", b"other"),
                    complete + sample(b"started service 'zygote' has pid 680"),
                    complete + sample(health.replace(b"680", b"683"))):
            with self.assertRaises(ValueError):
                qemu_early.check_vm_system_server(bad, 512)

    def test_animation_needs_vm_graphics(self):
        with self.assertRaisesRegex(ValueError, "VM animation needs"):
            board_sd.assemble(Namespace(store_uboot=None, dw_vm_animation=True), None)

    @unittest.skipUnless(os.getenv("DW_VM_ANIMATION"), "requires private PL330 guest ring samples")
    def test_vm_animation(self):
        from check_vm_keystore import check_vm_snapshots
        log = Path(os.environ["DW_VM_ANIMATION"]).read_bytes()
        size = 128 << 10
        self.assertEqual(len(log), 105 * (size + 1))
        check_vm_snapshots(log, size)
        qemu_early.check_dw_seeder(log, jitter=True)
        qemu_early.check_graphics_services(log, animation=True)

    def test_vm_graphics_requires_lvds_and_software_keystore(self):
        for lvds, keys in ((False, True), (True, False)):
            args = Namespace(store_uboot=None, dw_vm_graphics=True, dw_vm_keystore=keys,
                             dw_card=True, alias_qemu="qemu", lvds=lvds, dw_jitter=["a", "b"])
            with self.assertRaisesRegex(ValueError, "VM graphics needs"):
                board_sd.assemble(args, None)

    def test_panel_requires_complete_sd_path(self):
        full = dict(lvds=True, single_bank=True, dw_card=True, alias_qemu=True,
                    store_uboot=True, sd_idblock=True, selector_record=True)
        for option in ("single_bank", "dw_card", "store_uboot", "sd_idblock"):
            with self.subTest(missing=option), self.assertRaisesRegex(ValueError, "LVDS requires"):
                board_sd.assemble(Namespace(**{**full, option: False}), None)

    def test_dma_requires_dw_card(self):
        with self.assertRaisesRegex(ValueError, "DW DMA requires --dw-card"):
            board_sd.assemble(Namespace(store_uboot=None, dw_dma=True), None)

    def test_dw_modes_are_exclusive(self):
        for card, empty, emulator in ((False, False, None), (True, True, "qemu"), (True, False, None)):
            args = Namespace(store_uboot=None, dw_services=True, dw_card=card,
                             empty_slot=empty, alias_qemu=emulator)
            with self.assertRaisesRegex(ValueError, "DW "):
                board_sd.assemble(args, None)

    def test_empty_slot_requires_private_emulator(self):
        with self.assertRaisesRegex(ValueError, "empty slot requires --alias-qemu"):
            board_sd.assemble(Namespace(store_uboot=None, empty_slot=True, alias_qemu=None), None)

    def test_stored_loader_requires_selector(self):
        with self.assertRaisesRegex(ValueError, "needs --selector-record"):
            board_sd.assemble(Namespace(store_uboot=Path("unused"), selector_record=False), None)

    @unittest.skipUnless(os.getenv("SD_SELECTOR"), "needs private U-Boot")
    def test_reject_unsafe_loader_layout(self):
        selector = Path(os.environ["SD_SELECTOR"])
        start = STARTS[0] * 512
        for offset, reason in ((64 * 512, "boot selector"), (8064 * 512, "metadata"),
                               (start + 3 * SLOT, "occupied")):
            with self.subTest(offset=offset), tempfile.TemporaryFile() as disk:
                disk.truncate(STARTS[1] * 512)
                disk.seek(64 * 512)
                disk.write(headers()[2])
                disk.seek(offset)
                disk.write(b"X")
                disk.seek(start)
                before = disk.read()
                with self.assertRaisesRegex(ValueError, reason):
                    board_sd.store_uboot(disk, selector, None)
                disk.seek(start)
                self.assertTrue(disk.read() == before)

    @unittest.skipUnless(os.getenv("SD_SELECTOR"), "needs private U-Boot")
    def test_reject_mismatched_reset_payload(self):
        with self.assertRaisesRegex(ValueError, "MiniLoader payload differs"):
            board_sd.run(None, Path(os.environ["SD_SELECTOR"]), sd_payload=b"bad")

    @unittest.skipUnless(os.getenv("SD_SELECTOR") and os.getenv("RKBIN_INPUTS"),
                         "needs factory U-Boot, pinned MiniLoader and Unicorn")
    def test_stored_loader_replay(self):
        selector = Path(os.environ["SD_SELECTOR"])
        inputs = Path(os.environ["RKBIN_INPUTS"])
        start, end = (sector * 512 for sector in STARTS[:2])
        with tempfile.TemporaryFile() as disk:
            disk.seek(64 * 512)
            disk.write(headers()[2])
            for offset in (start - 1, end):
                disk.seek(offset)
                disk.write(b"X")
            payload = board_sd.store_uboot(disk, selector, inputs)
            self.assertTrue(payload == board_sd.load(selector))
            disk.seek(start - 1)
            self.assertTrue(disk.read() == b"X" + selector.read_bytes() + b"X")

    def test_loader_refuses_nonregular_output(self):
        with open(os.devnull, "rb") as stream, self.assertRaisesRegex(ValueError, "regular diagnostic"):
            board_sd.store_uboot(stream, None, None)

    @unittest.skipUnless(os.getenv("SD_SELECTOR"), "needs private U-Boot")
    def test_wrong_miniloader_preserves_empty_extent(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryFile() as disk:
            (Path(tmp) / "rk312xminiloaderall.bin").write_bytes(b"wrong version")
            disk.truncate(STARTS[1] * 512)
            disk.seek(64 * 512)
            disk.write(headers()[2])
            with self.assertRaisesRegex(ValueError, "unexpected public input"):
                board_sd.store_uboot(disk, Path(os.environ["SD_SELECTOR"]), Path(tmp))
            disk.seek(STARTS[0] * 512)
            self.assertTrue(disk.read() == bytes(4 * SLOT))

    def test_system_rejects_wrong_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "system.raw"
            path.write_bytes(b"not a 2 GiB image")
            with self.assertRaises(ValueError):
                board_sd.check_system(path)

    def test_system_rejects_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "target.raw"
            with target.open("xb") as stream:
                stream.truncate(2 << 30)
            link = Path(tmp) / "system.raw"
            link.symlink_to(target)
            with self.assertRaises(ValueError):
                board_sd.check_system(link)

    def test_never_replace_an_output_or_follow_a_link(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(board_sd, "assemble") as assemble:
            image = Path(tmp) / "existing"
            image.write_bytes(b"keep")
            link = Path(tmp) / "dangling"
            link.symlink_to(Path(tmp) / "absent")
            for output in (image, link, Path(board_sd.__file__).parent / "unused.private"):
                with self.subTest(output=output), self.assertRaises(ValueError):
                    board_sd.build(Namespace(output=output))
            assemble.assert_not_called()
            self.assertEqual(image.read_bytes(), b"keep")
            self.assertTrue(link.is_symlink())

    def test_keep_incomplete_image_private(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "card"
            with patch.object(board_sd, "assemble", side_effect=ValueError("failed replay")):
                with self.assertRaisesRegex(ValueError, "failed replay"):
                    board_sd.build(Namespace(output=output))
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_valid_kernel_arguments(self):
        board_sd.check_args(" ".join(TOKENS), UID)

    def test_kernel_arguments_reject_duplicate_required_keys(self):
        for token in TOKENS:
            with self.subTest(token=token), self.assertRaises(ValueError):
                board_sd.check_args(" ".join((*TOKENS, token)), UID)

    def test_kernel_arguments_reject_wrong_values(self):
        bad = (
            "console=ttyS0",
            "rdinit=/sbin/init",
            "maxcpus=1",
            "nr_cpus=2",
            "androidboot.hardware=other",
            "androidboot.boot_part_uuid=12345678-9abc-4def-8123-456789abcdee",
            "storagemedia=emmc",
        )
        for expected, replacement in zip(TOKENS, bad):
            line = " ".join(TOKENS).replace(expected, replacement)
            with self.subTest(replacement=replacement), self.assertRaises(ValueError):
                board_sd.check_args(line, UID)

    def test_kernel_arguments_reject_forbidden_overrides(self):
        for token in ("mem=768M", "initrd=0x65bf0000,0x1000", "androidboot.selinux=permissive",
                      "panic=10", "panic=-1", 'panic="1"', '"panic=10"', "panic=0"):
            with self.subTest(token=token), self.assertRaises(ValueError):
                board_sd.check_args(" ".join((*TOKENS, token)), UID)

    @unittest.skipUnless(os.getenv("BOARD_SYSTEM"), "requires a private 2 GiB system.raw")
    def test_private_system_image(self):
        board_sd.check_system(Path(os.environ["BOARD_SYSTEM"]))


if __name__ == "__main__":
    unittest.main()
