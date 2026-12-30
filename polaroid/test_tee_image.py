"""Reject partial secure and normal world traces from the product VM."""
import hashlib
import json
import sys
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tee_image import (AUDIO_HASHES, AUDIO_PATH, audio_package, compact_heap, verify_audio, verify_audio_wake,
                       LAUNCHER, PRIORITY_LAUNCHER, frames, framework_start, launcher_files, poll_cpu_report, verify,
                       verify_boot_completed, verify_desktop, verify_dropbox, verify_first_user, verify_hmac, verify_idle_poll, verify_odsign)


class ProductTest(unittest.TestCase):
    def test_vm_udc_label_only(self):
        from tee_image import usb_guest_policy
        board = b'(genfscon sysfs "/devices/platform/10180000.usb/udc/10180000.usb/state" (u object_r sysfs_udc ((s0) (s0))))'
        original = b"; unchanged\n" + board + b"\n"
        result = usb_guest_policy(original)
        self.assertEqual(result, original + b"\n" + board.replace(b"10180000.usb", b"dummy_udc.0") + b"\n")
        for bad in (b"", result, original * 2, original.replace(b"sysfs_udc", b"sysfs")):
            with self.assertRaises(ValueError):
                usb_guest_policy(bad)

    def test_idle_poll_host_affinity(self):
        with patch("tee_image.os.sched_getaffinity", return_value={16}):
            self.assertIn("WARNING", poll_cpu_report(True))
            self.assertNotIn("WARNING", poll_cpu_report(False))
        with patch("tee_image.os.sched_getaffinity", return_value={16, 17}):
            self.assertNotIn("WARNING", poll_cpu_report(True))

    def test_compact_heap_preserves_go_limits(self):
        base = b"dalvik.vm.heapgrowthlimit=128m\ndalvik.vm.heapsize=256m\n"
        result = compact_heap(base)
        self.assertEqual(result.splitlines(), base.splitlines() + [
            b"", b"dalvik.vm.heapminfree=512k", b"dalvik.vm.heapmaxfree=8m",
            b"dalvik.vm.heaptargetutilization=0.75"])
        for bad in (base.replace(b"128m", b"96m"), base.replace(b"256m", b"384m"),
                    base + base, b"", result, base + b" dalvik.vm.heapminfree =4m"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                compact_heap(bad)

    def test_audio_package_requires_both_pins(self):
        class Image:
            def contents(self, path, *, limit):
                self.path = path
                return b"base"

        image = Image()
        hashes = {key: hashlib.sha256(key.encode()).hexdigest() for key in AUDIO_HASHES}
        with tempfile.TemporaryDirectory() as tmp, patch.dict(AUDIO_HASHES, hashes):
            source = Path(tmp) / "candidate"
            source.write_bytes(b"routed")
            self.assertEqual(audio_package(image, source), b"routed")
            source.write_bytes(b"duplex")
            self.assertEqual(audio_package(image, source), b"duplex")
            self.assertEqual(image.path, "/system/vendor/" + AUDIO_PATH)
            source.write_bytes(b"other")
            with self.assertRaisesRegex(ValueError, "routed"):
                audio_package(image, source)
            AUDIO_HASHES["base"] = ""
            with self.assertRaisesRegex(ValueError, "base"):
                audio_package(image, source)

    def test_wrong_audio_base_stops_before_preopt(self):
        from tee_image import stage
        with tempfile.TemporaryDirectory() as work, patch("tee_image.prepare"), \
                patch("tee_image.shared", return_value=False), patch("audit_image.Ext4") as fs, \
                patch("android.build_apex_preopt.generate") as generate:
            tmp = Path(work)
            (tmp / "system.img").touch()
            (tmp / "expanded.raw").touch()
            fs.return_value.contents.return_value = b"wrong base"
            with self.assertRaisesRegex(ValueError, "unexpected base audio APEX"):
                stage(tmp, tmp, tmp, tmp, graphics=tmp, preopt=True, vm_audio=tmp / "candidate")
            generate.assert_not_called()

    def audio_lines(self):
        core = "core.IModule/default"
        effects = "effect.IFactory/default"
        lines = []
        for pid, name, interfaces in ((50, "vendor.audio-hal-aidl", [core]),
                                      (51, "vendor.audio-effect-hal-aidl", [effects]),
                                      (52, "audioserver", [core, effects])):
            domain = "audioserver" if pid == 52 else "hal_audio_default"
            lines.append(f"init: ... started service '{name}' has pid {pid}")
            for interface in interfaces:
                lines.append(f"servicemanager: Caller(pid={pid},uid=1041,sid=u:r:{domain}:s0) "
                             f"Found android.hardware.audio.{interface} in device VINTF manifest.")
        return lines + ["MID4X10-window-start", "MID4X10-window-end"]

    def test_audio_continuity(self):
        lines = self.audio_lines()
        log = "\n".join(lines).encode()
        verify_audio(log)
        for invalid in [log.replace(line.encode(), b"") for line in lines] + [
                log.replace(b"hal_audio_default", b"audioserver", 1),
                log + b"\n" + lines[0].encode(),
                log + b"\ninit: Service 'audioserver' (pid 52) received signal 6"]:
            with self.assertRaises(ValueError):
                verify_audio(invalid)

    def test_audio_through_video_frame(self):
        from check_audio_port_timeout import first_frame_report, report

        video = "12-20 04:01:02.345678 10047  321  321 I MidWebVideo: "
        audio = "I/AudioPolicyInterfaceImpl(  52): MidPorts"
        total = audio + " tid=55 start=21 wall=1,2,3,10 cpu=1,1,1,4 major=3 switches=0,2"
        tail = audio + "Tail tid=55 start=21 wall=1,2,3,4 cpu=1,1,1,1 major=1,0,0,1"
        wait = audio + "Wait tid=55 start=21 ns=1,2,3,4,5,6,7"
        rows = [*self.audio_lines(), video + "START", video + "PROVIDER com.android.webview",
                total, tail, wait, video + "VP9_READY", video + "FRAME_FIRST", video + "FAIL pixels"]
        data = "\r\n".join(rows).encode()
        # A failed pixel test and uninterrupted service are independent.
        self.assertEqual(first_frame_report(data)["wait_ns"], 28)
        with tempfile.TemporaryDirectory() as tmp:
            guest = Path(tmp) / "guest.log"
            guest.write_bytes(data)
            script = Path(__file__).with_name("check_audio_port_timeout.py")
            output = subprocess.check_output([sys.executable, "-B", script, guest, "--through-first-frame"])
            self.assertEqual(json.loads(output), first_frame_report(data))
        with self.assertRaises(ValueError):
            report(data)
        for old, new in ((b"FRAME_FIRST", b"OTHER"), (b"(  52)", b"(  50)"),
                         (b"321 I MidWebVideo: VP9", b"322 I MidWebVideo: VP9"),
                         (b"FAIL pixels", b"TimeCheck timeout for IAudioPolicyService::listAudioPorts"),
                         (b"FAIL pixels", b"Fatal signal 6 (SIGABRT) in pid 52 (audioserver)"),
                         (b"FAIL pixels", b"init: Service 'audioserver' (pid 52) received signal 6"),
                         (total.encode(), (total + "\n" + total).encode())):
            with self.subTest(field=old), self.assertRaises(ValueError):
                first_frame_report(data.replace(old, new))

    def test_audio_wake(self):
        def dispatch(state):
            return [f'   980.123   354   916 D DeviceHalAidl: [{name}] setParameters: parameters: "screen_state={state}"'
                    for name in ("default", "r_submix", "bluetooth")]

        rows = ["init: ... started service 'audioserver' has pid 354", *dispatch("off"),
                "I/UserController(  570): Finished processing BOOT_COMPLETED for u0",
                *dispatch("on"), "MID4X10-awake"]
        trace = "\r\n".join(rows).encode()
        verify_audio_wake(trace)
        for row in rows:
            with self.subTest(row=row), self.assertRaises(ValueError):
                verify_audio_wake(trace.replace(row.encode(), b""))
        for bad in (trace.replace(b" 354 ", b" 353 ", 1), trace.replace(b" 916 ", b" 917 ", 1),
                    trace.replace(b"bluetooth", b"default"), trace.replace(b"off", b"on"),
                    trace.replace(b"u0", b"u10"), trace.replace(b"MID4X10-awake", rows[-2].encode() + b"\nMID4X10-awake")):
            with self.assertRaises(ValueError):
                verify_audio_wake(bad)

    def test_launcher_requires_matching_package_and_art_pair(self):
        class Image:
            broken = None

            def regular(self, path):
                return len(path)

            def read(self, command, path):
                return b"mismatch" if self.broken and path.endswith(self.broken) else path.encode()

        image = Image()
        prefix = "/system/system_ext/priv-app/Launcher3QuickStep/"
        fixture = {name: hashlib.sha256((prefix + name).encode()).hexdigest() for name in LAUNCHER}
        for priority, pins in ((False, LAUNCHER), (True, PRIORITY_LAUNCHER)):
            with patch.dict(pins, fixture):
                image.broken = None
                self.assertEqual(len(list(launcher_files(image, priority=priority))), 3)
                with self.assertRaises(ValueError):
                    list(launcher_files(image, priority=not priority))
                for name in fixture:
                    image.broken = name
                    with self.subTest(name=name, priority=priority), self.assertRaises(ValueError):
                        list(launcher_files(image, priority=priority))

    @unittest.skipUnless(os.getenv("TEE_PRODUCT") and os.getenv("TEE_VM_RAW"),
                         "needs tablet product and the patched VM launcher")
    def test_launcher_art_matches_tablet_image(self):
        from android.build_apex_preopt import tag
        from audit_image import Ext4
        from tee_image import rebuild_launcher_art

        product = Path(os.environ["TEE_PRODUCT"]).resolve()
        source = Ext4(Path(os.environ["TEE_VM_RAW"]))
        original = dict(launcher_files(source))
        files = original.copy()
        with tempfile.TemporaryDirectory() as work:
            rebuild_launcher_art(Path(work), product, files)
        for name, data in files.items():
            if name.endswith(".odex"):
                reference = (product / "system" / name).read_bytes()
                for key in ("classpath", "bootclasspath-checksums", "compiler-filter"):
                    self.assertEqual(tag(data, key), tag(reference, key))
            else:
                self.assertEqual(data, original[name])

    @unittest.skipUnless(os.getenv("TEE_PRODUCT") and os.getenv("TEE_STAGED_RAW"),
                         "needs a private staged product copy")
    def test_framework_odex_unchanged(self):
        from android.build_apex_preopt import read_ext4
        from prepare_vm_copy import shared
        disk = Path(os.environ["TEE_STAGED_RAW"])
        product = Path(os.environ["TEE_PRODUCT"])
        self.assertFalse(shared(disk))
        originals = list((product / "system/framework/oat/arm").glob("*.odex"))
        self.assertIn("apex@com.android.wifi@javalib@service-wifi.jar@classes.odex",
                      {p.name for p in originals})
        for original in originals:
            with self.subTest(name=original.name):
                location = "/" + str(original.relative_to(product))
                self.assertEqual(hashlib.sha256(read_ext4(disk, location)).digest(),
                                 hashlib.sha256(original.read_bytes()).digest())

    @unittest.skipUnless(all(os.getenv(key) for key in
                             ("TEE_PRODUCT", "TEE_AOSP", "TEE_VIRT_KERNEL", "TEE_VIRT_BIOS")),
                         "needs ARM32 Android product, QEMU virt kernel and firmware")
    def test_pl011_boot_with_android_client(self):
        # qemu_tee is a standalone CLI with sibling imports.
        from ram.secure_guest import BOOTARGS, boot
        import sys
        with patch.object(sys, "path", [str(Path(__file__).parent / "ram"), *sys.path]):
            from qemu_tee import initrd, verify as verify_client

        with tempfile.TemporaryDirectory() as work:
            tmp = Path(work)
            ram = tmp / "ram.gz"
            ram.write_bytes(initrd(Path(os.environ["TEE_AOSP"]), Path(os.environ["TEE_PRODUCT"]), tmp))
            log, secure = boot(tmp, Path(os.environ["TEE_VIRT_BIOS"]),
                               Path(os.environ["TEE_VIRT_KERNEL"]), ram, BOOTARGS)
            self.assertIn(b"console [ttyAMA0] enabled", log)
            self.assertNotIn(b"Division by zero in kernel.", log)
            self.assertNotIn(b"Ldiv0 from pl011_console_setup", log)
            verify_client(secure, log)

    def test_wake_waits_for_screen_and_refuses_credentials(self):
        from ram.secure_guest import EARLY_WAKE, RELEASE_SCREEN, WAKE, lvds_wake_command

        mock = b"""
getprop() { echo 1; }
settings() { test "$*" = "put global stay_on_while_plugged_in 7"; }
input() { test "$*" = "keyevent WAKEUP"; }
sleep() { :; }
dumpsys() {
    case "$*" in
        *power) echo "  mStayOn=$POWER";;
        *displays) echo "    mAwake=true mScreenOnEarly=true mScreenOnFully=true"
                   echo "  mCurrentFocus=Window{f7 u0 $FOCUS/Activity}";;
        *lock_settings) echo "  User 0"; echo "    CredentialType: $KIND";;
        *) return 1;;
    esac
}
logcat() { echo "FINISHED transition: TransitionStep(from=OFF, to=$STATE, value=1.0, transitionState=FINISHED"; }
cmd() { test "$*" = "window dismiss-keyguard" && echo request; }
"""
        env = dict(POWER="true", KIND="NONE", STATE="LOCKSCREEN", FOCUS="com.android.launcher3")
        for change in ({}, {"KIND": "PIN"}, {"POWER": "false"}, {"STATE": "OFF"}, {"FOCUS": "other"}):
            with self.subTest(change=change):
                run = subprocess.run(["sh"], input=mock + WAKE, env={**env, **change}, capture_output=True)
                self.assertEqual(run.returncode == 0, not change, run.stderr)
                self.assertEqual(run.stdout.splitlines().count(b"request"), int(not change or "FOCUS" in change))

        for early, wake in ((False, WAKE), (True, EARLY_WAKE)):
            self.assertTrue(lvds_wake_command(early=early, discharging=False).startswith(wake))
            command = lvds_wake_command(early=early, discharging=True)
            self.assertEqual(command.count(b"mStayOn=false"), 1)
            self.assertNotIn(b"mStayOn=true", command)
            self.assertEqual(command.count(RELEASE_SCREEN), 1)
            self.assertLess(command.index(b"ready=$?"), command.index(RELEASE_SCREEN))
            probe = command.split(b"; ready=$?", 1)[0]
            for power, kind, expected in (("false", "NONE", True), ("true", "NONE", False),
                                          ("false", "PIN", False)):
                run = subprocess.run(["sh"], input=mock + probe,
                                     env=dict(env, POWER=power, KIND=kind), capture_output=True)
                self.assertEqual(run.returncode == 0, expected, run.stderr)
                self.assertEqual(run.stdout.splitlines().count(b"request"), int(expected))

        for command, seconds in ((WAKE, b"30"), (EARLY_WAKE, b"90")):
            self.assertEqual(command.count(b" lock_settings "), 1)
            self.assertIn(b"dumpsys -t " + seconds + b" lock_settings ", command)
            self.assertEqual(command.count(b"cmd window dismiss-keyguard"), 1)

        # Even two correct-looking lines cannot authorize a partial dump.
        for extra, tag in ((b"return 1", b"failed"), (b"echo 'DUMP TIMEOUT' >&2", b"timeout"),
                           (b"echo 'Permission Denial' >&2", b"denied"),
                           (b"echo '  User 10'", b"mismatch"), (b":", b"ready")):
            with self.subTest(tag=tag):
                script = mock.replace(b'CredentialType: $KIND";;', b'CredentialType: $KIND"; ' + extra + b';;')
                run = subprocess.run(["sh"], input=script + EARLY_WAKE, env=env, capture_output=True)
                self.assertIn(b"MID4X10-lock-check=" + tag, run.stdout.splitlines())
                self.assertNotIn(b"CredentialType", run.stdout + run.stderr)
                self.assertEqual(run.returncode == 0, tag == b"ready")
                self.assertEqual(run.stdout.splitlines().count(b"request"), int(tag == b"ready"))

        # A late focus change must not require a second dismissal.
        delayed = mock.replace(b'echo "  mCurrentFocus=', b'[ "$i" = 12 ] && echo "  mCurrentFocus=')
        for command, expected in ((WAKE, False), (EARLY_WAKE, True)):
            run = subprocess.run(["sh"], input=delayed + command, env=env, capture_output=True)
            self.assertEqual(run.returncode == 0, expected, run.stderr)
            self.assertEqual(run.stdout.splitlines().count(b"request"), 1)

    def test_boot_callback_prompt(self):
        from ram.secure_guest import boot_callbacks
        event = b"I/UserController(  546): Finished processing BOOT_COMPLETED for u0"
        for prefix in (b"", b"console:/ $ "):
            line = prefix + event
            self.assertEqual(next(boot_callbacks(line))[1], b"546")
            self.assertFalse(list(boot_callbacks(line, live=True)))
            self.assertTrue(list(boot_callbacks(line + b"\r\n", b"546", live=True)))
            self.assertFalse(list(boot_callbacks(line + b"\n", b"547")))
        for bad in (b"echo " + event, b"console:/ $ echo " + event, event + b"1", event + b" extra"):
            self.assertFalse(list(boot_callbacks(bad + b"\n")))

    def test_desktop_requires_original_processes_and_focused_drawn_windows(self):
        from test_launch import WINDOWS
        from tee_image import verify_early_home
        from ram.secure_guest import DESKTOP

        pattern = DESKTOP.split(b"grep -E '", 1)[1].split(b"'", 1)[0]
        filtered = subprocess.check_output(["grep", "-E", pattern], input=WINDOWS)


        events = (b"I/am_proc_start(  680): [0,701,10030,com.android.systemui,service,UI]\n"
                  b"I/am_proc_bound(  680): [0,701,com.android.systemui]\n"
                  b"I/am_proc_start(  680): [0,703,10044,com.android.launcher3,bound-service,Home]\n"
                  b"I/am_proc_bound(  680): [0,703,com.android.launcher3]\n"
                  b"I/wm_restart_activity(  680): [0,143,3,com.android.launcher3/.uioverrides.QuickstepLauncher]\n"
                  b"I/wm_on_top_resumed_gained_called(  703): [143,com.android.launcher3.uioverrides.QuickstepLauncher,top]\n"
                  b"I/UserController(  680): Finished processing BOOT_COMPLETED for u0\n")
        dump = b"MID4X10-window-start\n" + filtered + b"MID4X10-window-end\n"
        log = events + dump
        self.assertIsNone(verify_desktop(log.replace(b"\n", b"\r\n")))
        late = b"MID4X10-wake-result=1\n" + log
        with self.assertRaisesRegex(ValueError, "despite a valid final desktop"):
            verify_desktop(late.replace(b"\n", b"\r\n"))
        for bad in (late.replace(b"mCurrentFocus", b"missingFocus"),
                    late.replace(b"com.android.systemui,service", b"other,service"),
                    b"MID4X10-wake-result=0\n" + late):
            with self.assertRaises(ValueError) as error:
                verify_desktop(bad)
            self.assertNotIn("valid final desktop", str(error.exception))
        audit = (b"[ 1809.133032] audit: audit_lost=22 audit_rate_limit=5 audit_backlog_limit=64\n"
                 b"[ 1809.133551] audit: rate limit exceeded\n")
        home = b"com.android.launcher3/.uioverrides.QuickstepLauncher]"
        interrupted = log.replace(home, home + audit, 1)
        self.assertIsNone(verify_desktop(interrupted.replace(b"\n", b"\r\n")))
        for bad in (audit.rstrip(), audit.splitlines(keepends=True)[0], audit + b"extra",
                    audit.replace(b"exceeded", b"unrelated")):
            with self.assertRaisesRegex(ValueError, "missing home activity"):
                verify_desktop(interrupted.replace(audit, bad))
        zygote = b"I/boot_progress_preload_start(  350): 1000\n"
        death = b"I/Zygote  (  350): Process 808 exited due to signal 9 (Killed)\n"
        cached = (b"I/ActivityManager(  680): Process com.example (pid 808) has died: cch  +75 CEM \n"
                  b"I/am_proc_died(  680): [0,808,com.example,975,19]\n")
        focus = b"QuickstepLauncher}"
        mixed = zygote + log.replace(focus + b"\n", focus + death + b"\n", 1)
        mixed = mixed.replace(b"isVisible=true\n", b"isVisible=true" + cached + b"\n", 1)
        self.assertIn(death, mixed)
        self.assertIsNone(verify_desktop(mixed.replace(b"\n", b"\r\n")))
        for bad in (mixed.replace(b"808", b"701"), mixed.replace(b"808", b"703"),
                    mixed.replace(b"0,808", b"0,809"), mixed.replace(b"com.example", b"com.android.systemui"),
                    mixed.replace(cached, cached.rstrip()), mixed.replace(death, death.rstrip()),
                    mixed.replace(b"975,19", b"100,19"), mixed.replace(b"350): Process", b"351): Process"),
                    mixed.replace(cached, cached + b"\n    isVisible=false\n"),
                    mixed.replace(b"isVisible=true", b"isVisible=false")):
            with self.assertRaises(ValueError):
                verify_desktop(bad)
        draw = b"I/wm_activity_launch_time(  680): [0,143,com.android.launcher3/.uioverrides.QuickstepLauncher,1305]\n"
        ready = (b"I/boot_progress_ams_ready(  680): 300000\n"
                 b"[  500.123456] init: processing action (sys.boot_completed=1) from (init.rc:1237)\n"
                 b"I/uc_send_user_broadcast(  680): [0,android.intent.action.USER_UNLOCKED]\n"
                 b"MID4X10-brightness-end\n"
                 b"I/KeyguardTransitionRepository(  701): FINISHED transition: TransitionStep("
                 b"from=OFF, to=LOCKSCREEN, value=1.0, transitionState=FINISHED, ownerName=test)\n")
        before, callback = events.split(b"I/UserController")
        callback = b"I/UserController" + callback
        first = (ready + before + draw + b"MID4X10-wake-result=0\n"
                 + dump.replace(b"MID4X10-window-", b"MID4X10-early-window-"))
        self.assertEqual(verify_early_home(first.replace(b"\n", b"\r\n")), 1305)
        field = b"    isOnScreen=true"
        warning = (b"W/ActivityManager(  680): Slow operation: 150ms so far, now at "
                   b"attachApplicationLocked: after updateLruProcessLocked\n")
        mixed = first.replace(field, field + warning, 1)
        self.assertEqual(verify_early_home(mixed), 1305)
        self.assertEqual(verify_early_home(mixed.replace(b"\n", b"\r\n")), 1305)
        for bad in (warning.replace(b"680", b"681"), warning.rstrip(),
                    warning.replace(b"Locked\n", b"Locked extra\n"),
                    warning + b"\n" + field,
                    warning + b"\n    isOnScreen=false"):
            with self.assertRaisesRegex(ValueError, "unverified surface"):
                verify_early_home(first.replace(field, field + bad, 1))
        restart = b"I/wm_restart_activity(  680): "
        prompt = b"console:/ $ "
        prompted = first.replace(b"I/wm_", prompt + b"I/wm_", 2)
        self.assertEqual(verify_early_home(prompted.replace(b"\n", b"\r\n")), 1305)
        self.assertEqual(verify_desktop(prompted + callback + dump), 1305)
        for prefix in (prompt + b"echo " + restart, prompt + prompt + restart,
                       b"console:/ # " + restart, prompt + restart.replace(b"680", b"681")):
            invalid = first.replace(restart, prefix)
            with self.subTest(prefix=prefix):
                with self.assertRaisesRegex(ValueError, "missing home activity"):
                    verify_early_home(invalid)
                with self.assertRaisesRegex(ValueError, "missing home activity"):
                    verify_desktop(invalid + callback + dump)
        marker = b"MID4X10-early-window-end"
        usb = b"[ 2590.369940] read descriptors"
        self.assertEqual(verify_early_home(first.replace(marker, marker + usb)), 1305)
        for malformed in (marker[:-1] + usb, marker + b"oops" + usb, marker + usb + b" error",
                          marker + b"[invalid] read descriptors", marker + b"[ 2590.369940] DUMP TIMEOUT"):
            with self.assertRaises(ValueError):
                verify_early_home(first.replace(marker, malformed))
        self.assertEqual(verify_desktop(first + callback + dump), 1305)
        for pid in (b"701", b"703"):
            error = b"E/AndroidRuntime( " + pid + b"): FATAL EXCEPTION: FinalizerWatchdogDaemon\r\n"
            with self.assertRaisesRegex(ValueError, "fatal desktop exception"):
                verify_early_home(first + error)
            with self.assertRaisesRegex(ValueError, "fatal desktop exception"):
                verify_desktop(first + error + callback + dump)
            self.assertEqual(verify_early_home(first + error.replace(pid, pid + b"0")), 1305)
        with self.assertRaises(ValueError):
            verify_desktop(first + callback)
        for bad in (first.replace(b"MID4X10-early-window-end", b"DUMP TIMEOUT\nMID4X10-early-window-end"),
                    callback + first, first + first, first.replace(b"[  500.", b"echo [  500."),
                    first.replace(b"  680", b"  681", 1),
                    first.replace(b"USER_UNLOCKED", b"USER_STARTED"), first.replace(b"=LOCKSCREEN", b"=OFF"),
                    first.replace(b"wake-result=0", b"wake-result=1"), first.replace(b"HAS_DRAWN", b"DRAW_PENDING"),
                    first.replace(b"sys.boot_completed=1", b"sys.boot_completed=0"),
                    first.replace(b"brightness-end", b"brightness-start"), first.replace(b"early-window", b"window")):
            with self.assertRaises(ValueError):
                verify_early_home(bad + dump)
        self.assertEqual(verify_desktop((events + draw + dump).replace(b"\n", b"\r\n")), 1305)
        info = b"""MID4X10-start-info
        ApplicationStartInfo #0:
 pid=703 realUid=10044 packageUid=10044 definingUid=10044 user=0
 package=com.android.launcher3 process=com.android.launcher3 startupState=2 reason=START ACTIVITY startType=WARM launchMode=0 wasForceStopped=false startComponent=ACTIVITY
 intent=Intent { act=android.intent.action.MAIN cat=[android.intent.category.HOME] cmp=com.android.launcher3/.uioverrides.QuickstepLauncher }
 timestamps: 0=500000001 4=1805500000
        ApplicationStartInfo #1:
 package=com.android.launcher3 process=com.android.launcher3 startupState=0 reason=SERVICE
 timestamps: 0=20000000 1=21000000
MID4X10-end-info
"""
        self.assertEqual(verify_desktop((events + info + dump).replace(b"\n", b"\r\n")), 1305)
        self.assertEqual(verify_desktop(events + draw + info + dump), 1305)
        self.assertIsNone(verify_desktop(events + draw.replace(b"1305", b"1306") + info + dump))
        for bad in (info * 2, info.replace(b"pid=703", b"pid=704"), info.replace(b"user=0", b"user=1"),
                    info.replace(b"realUid=10044", b"realUid=10045"), info.replace(b"State=2", b"State=0"),
                    info.replace(b"START ACTIVITY", b"SERVICE"), info.replace(b"SERVICE", b"START ACTIVITY"),
                    info.replace(b"State=2", b"State=1"), info.replace(b"4=1805500000", b""),
                    info.replace(b"4=", b"3="), info.replace(b"4=", b"4=5 4="),
                    info.replace(b"1805500000", b"15"), info.replace(b"QuickstepLauncher", b"FallbackHome"),
                    info.replace(b"MID4X10-end-info", b"DUMP TIMEOUT")):
            self.assertIsNone(verify_desktop(events + bad + dump))
        for missing in (events + draw * 2 + dump, draw + log, log + draw,
                        events + draw.replace(b"680", b"681") + dump,
                        events + draw.replace(b"143", b"144") + dump,
                        events + draw.replace(b"launcher3", b"settings") + dump):
            self.assertIsNone(verify_desktop(missing))
        self.assertIsNone(verify_desktop(events + b"MID4X10-wake-result=0\r\n" + dump))
        for bad in (dump + events, events, events + b"MID4X10-wake-result=1\n" + dump, log + b"I/am_proc_died(  680): [0,701,com.android.systemui,0,0]\n",
                    log.replace(b"(  703)", b"(  704)"), log.replace(b"[0,143,3,", b"[0,143,7,"),
                    log.replace(b"mDrawState=HAS_DRAWN", b"mDrawState=DRAW_PENDING", 1),
                    log.replace(b"mCurrentFocus=Window{f7", b"mCurrentFocus=Window{12"),
                    log.replace(b"am_proc_bound(  680)", b"am_proc_bound(  681)"),
                    log + events.splitlines(keepends=True)[2]):
            with self.assertRaises(ValueError):
                verify_desktop(bad)

    def test_scanout_after_service_start(self):
        first = b"MID4X10 VKMS 1024x600 planes=1 varied=1 crc=1000abcd\r\n"
        second = first.replace(b"1000abcd", b"cafefeed")
        start = b"init: ... started service 'surfaceflinger' has pid 222\n"
        self.assertFalse(frames(first + second + start))
        self.assertEqual(frames(start + first * 2 + second.replace(b"varied=1", b"varied=0")
                                + second.replace(b"1024x600", b"800x600")), {b"1000abcd"})
        self.assertEqual(len(frames(start + first + second)), 2)

    def framework_log(self):
        rows = [b"init: ... started service 'zygote' has pid 303",
                b"I/boot_progress_preload_start(  303): 202712",
                b"I/boot_progress_preload_end(  303): 270980",
                b"I/Zygote  (  303): System server process 512 has been created",
                b"I/SystemServer(  512): Entered the Android system server!",
                b"I/boot_progress_system_run(  512): 300000"]
        log = b"\r\n".join(rows)
        ready = log + (b"\r\nI/boot_progress_pms_ready(  512): 350000\r\n"
                       b"I/ActivityManager(  512): System now ready\r\n"
                       b"I/boot_progress_ams_ready(  512): 400000\r\n")
        return log, ready

    def test_skipped_boot_animation(self):
        from unittest.mock import patch
        from tee_webvideo import check_skipped_pulse
        _, ready = self.framework_log()
        sf = b"init: ... started service 'surfaceflinger' has pid 304\r\n"
        screen = b"I/boot_progress_enable_screen(  512): 411000\r\n"
        log = sf + ready + screen
        with patch("prepare_vm_copy.pulse_properties") as props:
            system = Path(__file__)
            check_skipped_pulse(log, system)
            props.assert_called_once_with(system, skipped=True)
            for bad in (ready + screen, sf + log, sf + ready, log + screen, sf + screen + ready,
                        log.replace(b"411000", b"399999"), log.replace(b"512): 411", b"513): 411"),
                        log + b"init: starting service 'bootanim'...\r\n",
                        log + b"init: ... started service 'bootanim' has pid 440\r\n",
                        log + b"D/BootAnimation(  440): Playing files = /system/media/bootanimation.zip/pulse\n"):
                with self.subTest(tail=bad[-80:]), self.assertRaises(ValueError):
                    check_skipped_pulse(bad, system)
            props.side_effect = ValueError("wrong VM")
            with self.assertRaisesRegex(ValueError, "wrong VM"):
                check_skipped_pulse(log, system)

    def test_idle_poll_trace(self):
        cmd = b"[    0.000000] Kernel command line: console=ttyAMA0 nohlt rdinit=/init\r\n"
        verify_idle_poll(cmd + b"[ 1.0] rcu: Hierarchical SRCU implementation.\n")
        for bad in (cmd * 2, cmd.replace(b"nohlt", b"nohlt=1"), cmd.replace(b"nohlt", b"nohlt hlt"),
                    cmd + b'Unknown kernel command line parameters "nohlt", will be passed to user space.',
                    cmd + b"rcu: INFO: rcu_sched detected stalls on CPUs/tasks:",
                    cmd + b"rcu: INFO: rcu_sched detected expedited stalls on CPUs/tasks:",
                    cmd + b"rcu: INFO: rcu_sched self-detected stall on CPU",
                    cmd + b"rcu: rcu_sched kthread timer wakeup didn't happen for 7979 jiffies!",
                    cmd + b"rcu: rcu_sched kthread starved for 29314 jiffies!"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                verify_idle_poll(bad)

    def test_early_dropbox(self):
        log, ready = self.framework_log()
        events = [b"I/SystemServiceManager(  512): Starting com.android.server.cpu.CpuMonitorService",
                  b"E/CpuMonitorService(  512): Failed to initialize CPU info reader. No CPU stats",
                  b"I/am_wtf  (  512): [0,512,system_server,-1,CpuMonitorService,Failed to initialize CPU info reader.]",
                  b"I/SystemServiceManager(  512): Starting com.android.server.DropBoxManagerService"]
        trace = ready.replace(log, log + b"\r\n" + b"\r\n".join(events))
        verify_dropbox(trace)
        for event in events:
            for replacement in (b"", event.replace(b"  512", b"  777"), event + b"\n" + event):
                with self.subTest(event=event, replacement=replacement), self.assertRaises(ValueError):
                    verify_dropbox(trace.replace(event, replacement))
        for error in (b"No service published for: dropbox", b"Manager wrapper not available: dropbox"):
            with self.assertRaises(ValueError):
                verify_dropbox(trace.replace(events[3], b"E/SystemServiceRegistry(  512): " + error + b"\n" + events[3]))
        with self.assertRaises(ValueError):
            verify_dropbox(trace.replace(b"[0,512,", b"[0,515,"))
        with self.assertRaises(ValueError):
            verify_dropbox(trace.replace(events[3], b"").replace(events[0], events[3] + b"\n" + events[0]))

    def test_framework_child_and_timing(self):
        log, ready = self.framework_log()
        self.assertEqual(framework_start(log), 300000)
        self.assertEqual(framework_start(ready, ams_ready=True), 400000)
        user = ready + (b"I/LockSettingsService(  512): Initializing synthetic password for user 0\r\n"
                        b"I/LockSettingsService(  512): Successfully initialized synthetic password for user 0\r\n")
        imported = b"I/TA: MID4X10 AES protector imported\n"
        verify_first_user(user, imported)
        completed = user + (b"I/boot_progress_enable_screen(  512): 500000\n"
                            b"I/am_proc_bound(  512): [0,810,com.android.launcher3]\n"
                            b"init: processing action (sys.boot_completed=1) from (/system/etc/init/hw/init.rc:1)\n"
                            b"I/uc_send_user_broadcast(  512): [0,android.intent.action.USER_UNLOCKED]\n"
                            b"I/UserController(  512): Finished processing BOOT_COMPLETED for u0\n")
        self.assertEqual(verify_boot_completed(completed, imported), 500000)
        for bad in (completed.replace(b"u0\n", b"u0, package: test\n"),
                    completed.replace(b"u0\n", b"u10\n"),
                    completed.replace(b"USER_UNLOCKED", b"LOCKED_BOOT_COMPLETED"),
                    completed.replace(b"sys.boot_completed=1", b"sys.boot_completed=0"),
                    completed.replace(b"am_proc_bound(  512", b"am_proc_bound(  999"),
                    completed + b"I/am_proc_died(  512): [0,810,com.android.launcher3,0,0]\n"):
            with self.assertRaises(ValueError):
                verify_boot_completed(bad, imported)
        for bad in (ready, user.replace(b"(  512): Successfully", b"(  513): Successfully"),
                    user.replace(b"user 0", b"user 1"), user + b"FATAL EXCEPTION IN SYSTEM PROCESS"):
            with self.assertRaises(ValueError):
                verify_first_user(bad, imported)
        with self.assertRaises(ValueError):
            verify_first_user(user, b"")
        for bad in (log, ready.replace(b"System now ready", b"starting"),
                    ready.replace(b"ams_ready(  512", b"ams_ready(  513"),
                    ready.replace(b"350000", b"410000"),
                    ready + b"E/Watchdog: WATCHDOG KILLING SYSTEM PROCESS"):
            with self.assertRaises(ValueError):
                framework_start(bad, ams_ready=True)
        for row in log.splitlines():
            with self.subTest(row=row), self.assertRaises(ValueError):
                framework_start(log.replace(row, b""))
        for bad in (log.replace(b"  512", b"  513"), log.replace(b"512", b"303"),
                    log.replace(b"300000", b"260000"), log + b"\n" + log.splitlines()[-1],
                    log + b"\nFATAL EXCEPTION IN SYSTEM PROCESS"):
            with self.assertRaises(ValueError):
                framework_start(bad)

    def test_hmac_requires_both_profiles(self):
        normal = b"\n".join([
            b"init: ... started service 'keystore2' has pid 232",
            b"init: ... started service 'odsign' has pid 307",
            b"I/keystore2(  232): security_level=r#SOFTWARE, deny_later_strategy=EarlyBootOnly",
            b"I/keystore2(  232): Read keystore.boot_level value BootLevel(30)",
            b"I/odsign  (  307): Existing HMAC key not found or invalid, creating new key",
            b"I/odsign  (  307): Trying to retrieve existing keystore key...",
        ])
        hmac = b"I/TA: MID4X10 boot HMAC "
        secure = b"\n".join([hmac + b"generated", hmac + b"begin", hmac + b"finish",
                             b"I/TA: MID4X10 KeyMint confirmed early boot ended", hmac + b"generated"])
        verify_hmac(normal, secure)
        complete = normal + (b"\nI/odsign  (  307): Initialized Keystore key.\n"
                             b"I/odsign  (  307): On-device signing done.\n"
                             b"[   30.123456] MID4X10-odsign-verified\r\n")
        signed = (secure + b"\nI/TA: MID4X10 odsign RSA certificate generated\n"
                  + (b"I/TA: MID4X10 boot signing begin\nI/TA: MID4X10 boot signing finish\n" * 2))
        verify_odsign(complete, signed)
        for marker in (b"Initialized Keystore key.", b"On-device signing done.", b"MID4X10-odsign-verified"):
            with self.assertRaises(ValueError):
                verify_odsign(complete.replace(marker, b"odsign.key.done=1"), signed)
        for bad in (secure, signed.replace(b"RSA certificate", b"unknown"),
                    signed.replace(b"signing finish", b"signing begin", 1)):
            with self.assertRaises(ValueError):
                verify_odsign(complete, bad)
        for line in normal.splitlines():
            with self.subTest(line=line), self.assertRaises(ValueError):
                verify_hmac(normal.replace(line, b""), secure)
        for bad in (secure.rsplit(b"\n", 1)[0], secure.replace(b"finish", b"begin"), secure[::-1]):
            with self.assertRaises(ValueError):
                verify_hmac(normal, bad)
        with self.assertRaises(ValueError):
            verify_hmac(normal.replace(b"(  307)", b"(  308)"), secure)

    def test_evidence(self):
        services = ("vendor.mid4x10-keymint", "keystore2", "zygote", "surfaceflinger")
        events = [f"init: ... started service '{name}' has pid {pid}".encode()
                  for pid, name in enumerate(services, 220)]
        events.extend([
            b"optee: initialized driver",
            b"apexd: Marking APEXd as activated",
            b"init: Service 'exec 5 (/system/bin/vdc keymaster earlyBootEnded)' (pid 228) exited with status 0 waiting",
        ])
        for name in (b"keymint.IKeyMintDevice", b"sharedsecret.ISharedSecret"):
            events.append(b"servicemanager: Caller(pid=220,uid=9999,sid=u:r:hal_keymint_default:s0) Found "
                          b"android.hardware.security." + name + b"/default in device VINTF manifest.")
        normal = b"\n".join(events)
        secure = (b"I/TA: MID4X10 SharedSecret single-participant check returned\n"
                  b"I/TA: MID4X10 KeyMint confirmed early boot ended\n"
                  b"I/TA: MID4X10 KeyMint accepted MODULE_HASH\n")
        verify(normal, secure)
        for reason in ("received SIGKILL", "received signal 6", "exited with status 1"):
            line = "[  347.014211] init: Service 'zygote' (pid 222) " + reason
            with self.subTest(reason=reason), self.assertRaises(ValueError) as error:
                verify(normal + b"\n" + line.encode() + b" private suffix\r\n", secure)
            self.assertEqual(str(error.exception), line)
        with self.assertRaisesRegex(ValueError, "^unstable zygote$"):
            verify(normal + b"\ninit: Service 'zygote' (pid 222) unknown", secure)
        for event in events:
            with self.subTest(event=event), self.assertRaises(ValueError):
                verify(normal.replace(event, b""), secure)
        for bad in (secure * 2, secure.replace(b"MODULE_HASH", b""), secure + b"Panic"):
            with self.assertRaises(ValueError):
                verify(normal, bad)
        for bad in (normal + b"\ninit: Service 'keystore2' (pid 221) received signal 6",
                    normal.replace(b"Caller(pid=220", b"Caller(pid=222"), normal + events[0]):
            with self.assertRaises(ValueError):
                verify(bad, secure)
