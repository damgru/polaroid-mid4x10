"""Storage diagnostics must exclude brief logcat duplicates and other users."""
import re
import shlex
import subprocess
import unittest
from pathlib import Path

from qemu_early import early
from ram import secure_guest
from storage_trace import snapshot, summary, timeline, transition_summary


REQUEST = b"  119.998   123   456 I StorageSessionController: Creating and starting session with id: emulated;0\r\n"
BIND = b"  120.005   123   456 I StorageUserConnection: Binding to the ExternalStorageService for user 0\r\n"
FAIL = b"  140.099   123   456 E StorageManagerService: Failed to mount volume VolumeInfo{emulated;0}:\r\n"
ROTATION_SAMPLE = (b"135.990  123  777 I dvm_lock_sample: [system_server,1,ActivityManager:procStart,15587,"
                   b"ActivityTaskManagerService.java,7223,void com.android.server.wm.ActivityTaskManagerService"
                   b"$LocalService.onProcessMapped(int, com.android.server.wm.WindowProcessController),"
                   b"WindowManagerService.java,5162,void com.android.server.wm.WindowManagerService."
                   b"updateRotationUnchecked(boolean, boolean),100]\n")


class StorageTraceTest(unittest.TestCase):
    def test_independent_transition_stream(self):
        marker = b"MID-sync-live=true\r\n"
        bound = b"119.000 123 666 I am_proc_bound: [0,80,com.android.providers.media.module]\n"
        ready = (b"121.000 80 82 I DatabaseBackupAndRecovery: "
                 b"Successfully set up backup and recovery for volume: external_primary\n")
        group = b"120.000 123 333 W BLASTSyncEngine: Sync group 4 timeout\n"
        commit = (b"120.007 123 333 E BLASTSyncEngine: WM sent Transaction (#4, Transition-CHANGE, "
                  b"tx=1123) to organizer, but never received commit callback. Application ANR likely to follow.\n")
        log = bound + REQUEST + ready
        replay = (commit + group + group + group.replace(b"123", b"888") +
                  group.replace(b"120.", b"119.") + commit.replace(b"120.", b"121.") +
                  group.replace(b"timeout", b"timeout extra") + commit.replace(b"never", b"already"))
        self.assertEqual(transition_summary(log + marker + replay), {
            "shell_transit_blast": "true", "recovery_ms": 1002,
            "observed_since_request_ms": {"group_timeout": [2], "commit_timeout": [9]}})
        self.assertEqual(summary(log), summary(log + marker + replay))
        self.assertEqual(transition_summary(log + b"MID-sync-live=\nMID-sync-replay\n")["shell_transit_blast"], "unset")
        with self.assertRaisesRegex(ValueError, "silent transition"):
            transition_summary(log + marker + b"echo MID-sync-replay\n")
        self.assertEqual(transition_summary(log + marker + replay + b"MID-sync-replay\n" + replay),
                         transition_summary(log + marker + replay))
        for bad in (log, log + b"echo " + marker, log + marker * 2, log + b"MID-sync-live=unknown\n",
                    REQUEST + marker, log + marker + REQUEST.replace(b"119.998", b"122.000").replace(b"123", b"234")):
            with self.assertRaises(ValueError):
                transition_summary(bad)

    def test_transition_command(self):
        command = secure_guest.TRANSITION_LOG
        self.assertLess(len(command), 1024)
        self.assertEqual(command.count(b"\n"), 1)
        self.assertIn(b"-v monotonic BLASTSyncEngine:W '*:S' &", command)
        self.assertIn(b"getprop persist.wm.debug.shell_transit_blast", command)
        subprocess.run(["sh", "-n"], input=command, check=True)

    def test_timing(self):
        console = (REQUEST + REQUEST.replace(b";0", b";10") + BIND +
                   b"E/StorageManagerService(  123): Failed to mount volume VolumeInfo{emulated;0}:\r\n" +
                   FAIL + REQUEST.replace(b"119.998", b"145.128") +
                   b"145.200  123   321 I StorageUserConnection: Service: [ComponentInfo{pkg/ExternalStorageServiceImpl}] connected. User [0]\n"
                   b"145.500  789   987 I ExternalStorageServiceImpl: Starting session for id: emulated;0\n"
                   b"145.600  789   986 I FuseDaemonThread: Starting thread for emulated;0 ...\n")
        self.assertEqual(timeline(console), [(0, "request"), (7, "bind"), (20101, "mount-failed"),
                                             (25130, "request"), (25202, "connected"),
                                             (25502, "start"), (25602, "fuse")])

    def test_summary_keeps_retries_and_does_not_infer_fuse_readiness(self):
        retry = REQUEST.replace(b"119.998", b"145.128")
        cause = b"140.099 123 456 E StorageManagerService: Caused by: java.util.concurrent.TimeoutException\n"
        data = summary(REQUEST + BIND + FAIL + cause + retry)
        times = data["since_first_request_ms"]
        self.assertEqual(times["request"], [0, 25130])
        self.assertEqual(times["bind"], [7])
        self.assertEqual(times["fuse"], [])
        self.assertEqual(data["observed_counts"]["mount-timeout"], 1)
        self.assertEqual(data["observed_counts"]["mount-failed"], 1)
        self.assertEqual(data["observed_counts"]["notify-timeout"], 0)
        self.assertEqual(data["recovery_durations_ms"], [])
        with self.assertRaises(ValueError):
            summary(retry + BIND)

    def test_fuse_failure_belongs_to_the_same_mount_record(self):
        cause = (b"140.099 123 456 E StorageManagerService: Caused by: android.os.ParcelableException: "
                 b"java.lang.IllegalStateException: Failed to start FUSE\n")
        expected = timeline(REQUEST + FAIL)
        self.assertEqual(timeline(REQUEST + FAIL + cause + cause),
                         expected + [(20101, "fuse-start-failed")])
        for other in (cause.replace(b"123", b"124"), cause.replace(b"456", b"455"),
                      cause.replace(b".099", b".100"), cause.replace(b"FUSE", b"FUSE error"),
                      FAIL.replace(b";0", b";10") + cause):
            self.assertEqual(timeline(REQUEST + FAIL + other), expected)
        self.assertEqual(timeline(REQUEST + cause), [(0, "request")])

    def test_storage_timeout_and_compact_replay(self):
        cause = b"140.099 123 456 E StorageManagerService: Caused by: java.util.concurrent.TimeoutException\n"
        stack = b"140.099 123 456 E StorageManagerService: \tat java.util.concurrent.CompletableFuture.get\n"
        notify = FAIL.split(b": ", 1)[0] + b": Failed to notify volume state changed to the Storage Service\n"
        script = secure_guest.STORAGE_SNAPSHOT
        self.assertLess(len(script), 1024)
        self.assertIn(b"logcat -d ", script)
        for header, event in ((FAIL, "mount"), (notify, "notify")):
            raw = REQUEST + header + stack + cause + cause
            expected = [(0, "request"), (20101, event + "-failed"), (20101, event + "-timeout")]
            self.assertEqual(timeline(raw), expected)
            output = subprocess.check_output(["sh", "-c", b"logcat() { cat; }; " + script], input=raw)
            self.assertNotIn(b"CompletableFuture", output)
            lines = output.splitlines()
            self.assertEqual((lines[0], lines[-1]), (b"MID-time-start", b"MID-time-end"))
            self.assertEqual(timeline(snapshot(output)), expected)
            self.assertEqual(timeline(snapshot(output + output.replace(b"MT ", REQUEST + b"MT "))), expected)
            for bad in (raw, output + b"MID-time-start\n", output.replace(b"MID-time-end", b"")):
                with self.assertRaises(ValueError):
                    snapshot(bad)
            for other in (cause.replace(b"123", b"888"), cause.replace(b"456", b"987"),
                          cause.replace(b".099", b".100"), FAIL.replace(b";0", b";9") + cause,
                          cause.replace(b"TimeoutException", b"TimeoutExceptionExtra")):
                self.assertEqual(timeline(REQUEST + header + other), expected[:-1])

    def test_kernel_console_interleaves_after_request(self):
        suffix = b"[  121.576891] init: service 'apexd' requested start\r\n"
        joined = REQUEST.rstrip() + suffix
        self.assertEqual(timeline(joined + BIND), [(0, "request"), (7, "bind")])
        self.assertEqual(timeline(REQUEST + joined.replace(b"119.998", b"132.001")),
                         [(0, "request"), (12003, "request")])
        for bad in (joined.replace(b";0", b";10"), joined.replace(b";0", b";"),
                    joined.replace(b"576891]", b"57689]"), REQUEST.rstrip() + b"extra" + suffix,
                    joined.replace(b";0", b";01"), REQUEST.rstrip() + b"[  121.576891] \n"):
            with self.assertRaises(ValueError):
                timeline(bad + BIND)

    def test_kernel_console_interleaves_after_complete_error(self):
        suffix = b"[  142.123456] apexd: Found a package\r\n"
        joined = FAIL.rstrip() + suffix
        self.assertEqual(timeline(REQUEST + joined), [(0, "request"), (20101, "mount-failed")])
        for bad in (joined.replace(b";0}", b";10}"), joined.replace(b";0}", b";0"),
                    joined.replace(b"123456]", b"12]"), FAIL.rstrip() + b"extra" + suffix,
                    BIND.rstrip() + suffix):
            self.assertEqual(timeline(REQUEST + bad), [(0, "request")])

    def test_process_before_session(self):
        start = b"119.000  123  777 I am_proc_start: [0,80,10093,com.android.providers.media.module,bound-service,{}]\n"
        bound = b"121.000  123  666 I am_proc_bound: [0,80,com.android.providers.media.module]\n"
        other = start.replace(b"media.module", b"media.module.other")
        self.assertEqual(timeline(other + start + REQUEST + bound),
                         [(-998, "process-start"), (0, "request"), (1002, "process-bound")])
        with self.assertRaises(ValueError):
            timeline(start + bound)

    def test_provider_phases_require_bound_main_thread(self):
        bound = b"119.000  123  666 I am_proc_bound: [0,80,com.android.providers.media.module]\n"
        attach = b"119.500  80  80 V MediaProvider: Attached media from com.android.providers.media.module\n"
        work = b"121.000  80  80 I WorkManagerInitializer: Using custom thread executor for WorkManager.\n"
        restart = b"120.000  123  777 I am_proc_start: [0,90,10093,com.android.providers.media.module,bound-service,{}]\n"
        self.assertEqual(timeline(bound + attach + REQUEST + work),
                         [(-998, "process-bound"), (-498, "provider-attach"), (0, "request"),
                          (1002, "work-executor")])
        for bad in (bound.replace(b"[0,", b"[1,"), bound.replace(b",80,", b",81,"), b""):
            self.assertEqual(timeline(bad + attach + REQUEST + work), timeline(bad + REQUEST))
        for bad in (work.replace(b"80  80", b"80  81"), work.replace(b".\n", b"\n"), restart + work):
            self.assertNotIn((1002, "work-executor"), timeline(bound + REQUEST + bad))

    def test_media_cold_markers_require_bound_main_thread_and_exact_message(self):
        bound = b"119.000 123 666 I am_proc_bound: [0,80,com.android.providers.media.module]\n"
        cold = b"".join(b"119.100 80 80 I MediaProvider: Media cold " + stage + b"\n"
                        for stage in (b"app", b"jni", b"class", b"instance", b"ready"))
        baseline = timeline(bound + REQUEST)
        self.assertEqual(timeline(cold + bound + REQUEST), baseline)
        for bad in (cold.replace(b"80 80", b"81 81"), cold.replace(b"80 80", b"80 81"),
                    cold.replace(b"MediaProvider:", b"Other:"), cold.replace(b"\n", b" extra\n")):
            self.assertEqual(timeline(bound + bad + REQUEST), baseline)

    def test_deferred_work_and_leveldb(self):
        bound = b"117.000  123 666 I am_proc_bound: [0,80,com.android.providers.media.module]\n"
        init = b"118.000  80 81 I WorkManagerInitializer: Work manager not initialised. Attempting to initialise.\n"
        scheduler = b"121.000 80 81 D WM-Schedulers: Created SystemJobScheduler and enabled SystemJobService\n"
        db = b"122.000 80 82 I FuseDaemon: Leveldb connection established for :ownership\n"
        trace = bound + init + REQUEST + scheduler + db
        self.assertEqual(timeline(trace), [(-2998, "process-bound"), (-1998, "work-init-worker"),
                                          (0, "request"), (1002, "work-scheduler-worker"),
                                          (2002, "leveldb-ownership")])
        self.assertIn((1002, "work-scheduler"), timeline(trace.replace(b"80 81", b"80 80")))
        self.assertEqual(timeline(trace.replace(b",80,", b",79,")), timeline(bound + REQUEST))
        self.assertEqual(timeline(bound + REQUEST + db.replace(b"ownership", b"unrelated")),
                         timeline(bound + REQUEST))
        died = b"120.000 123 666 I am_proc_died: [0,80,com.android.providers.media.module,905,19]\n"
        self.assertEqual(timeline(bound + REQUEST + died + scheduler + db),
                         timeline(bound + REQUEST) + [(2, "process-died")])
        self.assertEqual(timeline(bound + REQUEST + died.replace(b",80,", b",90,") + db),
                         timeline(bound + REQUEST + db))
        self.assertIn(b"WM-Schedulers:D", secure_guest.STORAGE_LOG)
        self.assertIn(b"FuseDaemon:I", secure_guest.STORAGE_LOG)
        self.assertTrue(secure_guest.STORAGE_LOG.endswith(b" &\n"))

    def test_provider_startup_reports_differences_in_log_order(self):
        bound = b"119.000 123 666 I am_proc_bound: [0,80,com.android.providers.media.module]\n"
        attach = b"119.500 80 80 V MediaProvider: Attached media from com.android.providers.media.module\n"
        marker = (b"119.501 80 80 I MediaProvider: Provider startup us services=100 scanner=200 "
                  b"databases=200 picker=400 helpers=500 volumes=620 appops=700 finish=1999\n")
        measurements = [(-497, f"provider-{key} {us} us") for key, us in (
            ("services", 100), ("scanner", 100), ("databases", 0), ("picker", 200),
            ("helpers", 100), ("volumes", 120), ("appops", 80), ("finish", 1299))]
        base = bound + attach
        expected = timeline(base + REQUEST)
        log = base + marker + REQUEST
        self.assertEqual(timeline(log), expected[:-1] + measurements + expected[-1:])
        self.assertEqual(summary(log), summary(base + REQUEST))
        cold = (b"119.100 80 80 I MediaProvider: Media cold app\n"
                b"119.200 80 80 I MediaProvider: Media cold jni\n"
                b"119.200 80 80 I MediaProvider: Media cold class\n"
                b"119.400 80 80 I MediaProvider: Media cold instance\n")
        ready = b"119.501 80 80 I MediaProvider: Media cold ready\n"
        instrumented = bound + cold + attach + marker + ready + REQUEST
        self.assertEqual(timeline(instrumented), [
            (-998, "process-bound"), (-898, "media-app"), (-798, "media-jni-loaded"),
            (-798, "media-class"), (-598, "media-instance"), (-498, "provider-attach"),
            *measurements, (-497, "media-app-ready"), (0, "request")])
        self.assertEqual(summary(instrumented), summary(log))
        worker = marker.replace(b"80 80", b"80 81")
        malformed = marker.replace(b"finish", b"extra")
        for bad in (worker, marker.replace(b"80 80", b"81 81"), marker.replace(b"MediaProvider", b"Other"),
                    marker.replace(b"1999", b"2000"), marker.replace(b"1999", b"1000000000000"),
                    marker.replace(b"620", b"701"), marker.replace(b"100", b"-1"),
                    marker.replace(b"scanner=200 databases=200", b"databases=200 scanner=200"),
                    malformed, marker[:-1] + b" extra\n", marker * 2, malformed + marker, marker + worker):
            self.assertEqual(timeline(base + bad + REQUEST), expected)
        for before, after in ((bound, b""), (bound, attach), (base, attach), (base + attach, b"")):
            self.assertEqual(timeline(before + marker + after + REQUEST), timeline(before + after + REQUEST))

    def test_provider_startup_resets_across_restart(self):
        bound = b"120.000 123 666 I am_proc_bound: [0,80,com.android.providers.media.module]\n"
        attach = b"120.000 80 80 V MediaProvider: Attached media from com.android.providers.media.module\n"
        marker = (b"120.000 80 80 I MediaProvider: Provider startup us services=100 scanner=200 "
                  b"databases=300 picker=400 helpers=500 volumes=600 appops=700 finish=800\n")
        died = b"120.000 123 666 I am_proc_died: [0,80,com.android.providers.media.module,905,19]\n"
        launch = b"120.000 123 666 I am_proc_start: [0,80,10093,com.android.providers.media.module,activity,{}]\n"
        base = REQUEST + bound + attach
        for reset in (died, launch, bound, died + bound):
            self.assertEqual(timeline(base + reset + marker), timeline(base + reset))
        first = timeline(base + marker)
        self.assertEqual(first[-1], (2, "provider-finish 100 us"))
        self.assertEqual(timeline(base + marker + died + bound + attach + marker),
                         first + [(2, "process-died")] + first[1:])

    def test_recovery_duration_is_not_a_success_marker(self):
        bound = b"119.000 123 666 I am_proc_bound: [0,80,com.android.providers.media.module]\n"
        prefix = b"121.000 80 82 I DatabaseBackupAndRecovery: "
        elapsed = prefix + b"Backup and recovery setup time taken in milliseconds:21345\n"
        ready = prefix + b"Successfully set up backup and recovery for volume: external_primary\n"
        failed = prefix + b"Failure in setting up backup and recovery for volume: external_primary\n"
        log = bound + REQUEST
        report = summary(log + failed + elapsed)
        self.assertEqual(report["recovery_durations_ms"], [21345])
        self.assertEqual(report["since_first_request_ms"]["recovery-primary-ready"], [])
        self.assertEqual(report["since_first_request_ms"]["recovery-primary-failed"], [1002])
        self.assertEqual(timeline(log + failed + elapsed)[-2:],
                         [(1002, "recovery-primary-failed"), (1002, "recovery-duration 21345 ms")])
        self.assertEqual(timeline(log + elapsed + ready)[-2:],
                         [(1002, "recovery-duration 21345 ms"), (1002, "recovery-primary-ready")])
        for bad in (ready.replace(b"external_primary", b"card"), ready.replace(b"80 82", b"90 82"),
                    elapsed.replace(b"21345", b"-1"), ready.rstrip() + b"[ 1.000000] init",
                    failed.replace(b"external_primary", b"external_primary_other")):
            self.assertEqual(timeline(log + bad), timeline(log))

    def test_measure_after_lookup_only_on_complete_primary_setup(self):
        bound = b"119.000 123 666 I am_proc_bound: [0,80,com.android.providers.media.module]\n"
        found = b"121.000 80 82 D DatabaseBackupAndRecovery: Received db backup Fuse Daemon for: external_primary\n"
        prefix = b"122.000 80 82 I FuseDaemon: Leveldb connection established for :"
        stores = b"".join(prefix + db + b"\n" for db in (b"internal", b"external_primary", b"ownership"))
        elapsed = b"122.100 80 82 I DatabaseBackupAndRecovery: Backup and recovery setup time taken in milliseconds:2100\n"
        ready = b"122.102 80 82 I DatabaseBackupAndRecovery: Successfully set up backup and recovery for volume: external_primary\n"
        log = bound + REQUEST + found + stores + elapsed + ready
        self.assertEqual(timeline(log)[-1], (2104, "recovery-after-fuse 1100 ms"))
        marker = (b"121.900 80 82 I FuseDaemon: Leveldb connection timing us batch=900321 "
                  b"internal=825000 external=900000 ownership=300100\n")
        measured = log.replace(stores, marker + stores)
        self.assertEqual(timeline(measured)[-4:], [
            (2104, "leveldb-open-batch 900321 us"), (2104, "leveldb-open-internal 825000 us"),
            (2104, "leveldb-open-external_primary 900000 us"), (2104, "leveldb-open-ownership 300100 us")])
        cpu = b"121.901 80 82 I FuseDaemon: Leveldb connection cpu us internal=11 external=0 ownership=29\n"
        profiled = measured.replace(stores, cpu + stores)
        self.assertEqual(timeline(profiled), timeline(measured) + [
            (2104, "leveldb-cpu-internal 11 us"), (2104, "leveldb-cpu-external_primary 0 us"),
            (2104, "leveldb-cpu-ownership 29 us")])
        self.assertEqual(summary(profiled), summary(measured))
        sync = b"121.902 80 82 I FuseDaemon: Leveldb connection sync us internal=11 external=22 ownership=33\n"
        synced = measured.replace(stores, sync + stores)
        both = profiled.replace(stores, sync + stores)
        expected = [(2104, "leveldb-sync-internal 11 us"), (2104, "leveldb-sync-external_primary 22 us"),
                    (2104, "leveldb-sync-ownership 33 us")]
        for base, data in ((measured, synced), (profiled, both)):
            self.assertEqual(timeline(data), timeline(base) + expected)
            self.assertEqual(summary(data), summary(base))
            for bad in (sync * 2, sync.replace(b"80 82", b"80 83"), sync.replace(b"80 82", b"81 82"),
                        sync.replace(b"=11", b"=-1"), sync.replace(b"=33", b"=300101"), sync[:-5] + b"\n"):
                self.assertEqual(timeline(data.replace(sync, bad)), timeline(base))
            for bad in (base.replace(marker, sync + marker), base.replace(stores, stores + sync)):
                self.assertEqual(timeline(bad), timeline(base))
        self.assertEqual(timeline(both.replace(cpu, cpu * 2)), timeline(synced))
        self.assertEqual(timeline(both.replace(sync, sync.replace(b"=11", b"=825000")))[-3],
                         (2104, "leveldb-sync-internal 825000 us"))
        self.assertEqual(timeline(synced.replace(marker, b"")), timeline(log))
        for bad in (cpu * 2, cpu.replace(b"80 82", b"80 83"), cpu.replace(b"80 82", b"81 82"),
                    cpu.replace(b"=11", b"=-1"), cpu.replace(b"=29", b"=300101"), cpu[:-5] + b"\n"):
            self.assertEqual(timeline(profiled.replace(cpu, bad)), timeline(measured))
        for bad in (measured.replace(marker, cpu + marker), measured.replace(stores, stores + cpu)):
            self.assertEqual(timeline(bad), timeline(measured))
        for bad in (marker * 2, marker.replace(b"80 82", b"80 83"), marker.replace(b"80 82", b"81 82"),
                    marker.replace(b"900321", b"901000"), marker.replace(b"900000", b"900322"),
                    marker.replace(b"300100", b"-1"), marker.replace(b"300100", b"card")):
            self.assertEqual(timeline(measured.replace(marker, bad)), timeline(log))
        self.assertEqual(timeline(log.replace(stores, stores + marker)), timeline(log))
        for old, new in ((found, b""), (found, found.replace(b"external_primary", b"private")),
                         (stores, stores.replace(b"80 82", b"80 83", 1)),
                         (stores, stores + stores), (b"ownership", b"internal"),
                         (elapsed, elapsed + elapsed), (b":2100", b":100"),
                         (ready, ready.replace(b"80 82", b"80 84")), (ready, b""),
                         (ready, ready.replace(b"Successfully set up", b"Failure in setting up"))):
            for data in (log, measured, profiled, synced, both):
                self.assertFalse(any(name.startswith(("recovery-after-fuse", "leveldb-open-", "leveldb-cpu-",
                                                     "leveldb-sync-"))
                                     for _, name in timeline(data.replace(old, new))))

    def test_serial_filter_keeps_storage_and_recovery_markers(self):
        self.assertLess(len(secure_guest.STORAGE_LOG), 1024)
        args = shlex.split(secure_guest.STORAGE_LOG.decode())
        self.assertIn("DatabaseBackupAndRecovery:D", args)
        self.assertIn("MediaProvider:V", args)
        pattern = re.compile(args[args.index("-e") + 1].replace("[[]", r"\["))
        for message in ("[0,33,org.mid4x10.camera2probe]", "[0,45,com.android.settings]",
                        "Media cold app", "Media cold jni", "Media cold class",
                        "Media cold instance", "Media cold ready",
                        "Provider startup us services=100 scanner=200 databases=300 picker=400 "
                        "helpers=500 volumes=600 appops=700 finish=800",
                        "Received db backup Fuse Daemon for: external_primary",
                        "Backup and recovery setup time taken in milliseconds:21345",
                        "Successfully set up backup and recovery for volume: external_primary",
                        "Failure in setting up backup and recovery for volume: external_primary",
                        "Bound to the ExternalStorageService for user 0",
                        "Starting thread for emulated;0 ...", "Starting session for id: emulated;0",
                        "Failed to notify volume state changed to the Storage Service",
                        "Leveldb connection cpu us internal=11 external=0 ownership=29",
                        "Leveldb connection sync us internal=11 external=22 ownership=33",
                        "Leveldb connection established for :internal", "attachVolume() called for internal"):
            self.assertRegex(message, pattern)
        for record in (REQUEST, BIND, FAIL):
            self.assertRegex(record.decode().split(": ", 1)[1], pattern)

    def test_rotation_wait_matches_only_the_pending_launch_thread(self):
        start = b"120.000  123  777 I am_proc_start: [0,80,10093,com.android.providers.media.module,bound-service,{}]\n"
        lock = ROTATION_SAMPLE
        expected = (15992, "process-rotation-wait 15587 ms")
        self.assertEqual(timeline(REQUEST + start + lock)[-1], expected)
        for bad in (lock.replace(b"123", b"124"), lock.replace(b"777", b"778"),
                    lock.replace(b"15587", b"16000"), lock.replace(b"updateRotationUnchecked", b"other"),
                    start.replace(b"media.module", b"other") + lock,
                    b"122.000  123  678 I am_proc_bound: [0,80,com.android.providers.media.module]\n" + lock):
            self.assertNotIn(expected, timeline(REQUEST + start + bad))
            self.assertFalse(any("rotation" in name for _, name in timeline(REQUEST + start + bad)))

    def test_spooler_rotation_wait_requires_matching_provider_binding(self):
        start = b"120.000 123 777 I am_proc_start: [0,80,10093,com.android.providers.media.module,bound-service,{}]\n"
        spool = b"120.200 123 777 I am_proc_start: [0,81,10036,com.android.printspooler,bound-service,{}]\n"
        bound = b"137.000 123 666 I am_proc_bound: [0,80,com.android.providers.media.module]\n"
        other = spool.replace(b"printspooler", b"other")
        lock = ROTATION_SAMPLE
        prefix = REQUEST + start
        after = BIND.replace(b"120.005", b"136.000")
        trace = prefix + spool + lock + after + bound
        self.assertEqual(timeline(trace), [(0, "request"), (2, "process-start"),
                                           (15992, "process-spooler-rotation-wait 15587 ms"),
                                           (16002, "bind"), (17002, "process-bound")])
        self.assertEqual(summary(trace), summary(prefix + after + bound))
        for bad in (spool + lock, spool + bound + lock, other + spool + lock + bound,
                    spool + other + lock + bound, spool + lock + other + bound,
                    spool.replace(b"[0,", b"[10,") + lock + bound,
                    spool.replace(b"bound-service", b"activity") + lock + bound,
                    spool.replace(b"777", b"778") + lock + bound,
                    spool.replace(b"123", b"124") + lock + bound,
                    spool + lock.replace(b"777", b"778") + bound,
                    spool + lock.replace(b"123", b"124") + bound,
                    spool + lock.replace(b"15587", b"15800") + bound,
                    spool + lock.replace(b"updateRotationUnchecked", b"other") + bound,
                    spool + lock + bound.replace(b"123", b"124"),
                    spool + lock + bound.replace(b",80,", b",82,")):
            with self.subTest(records=bad):
                self.assertFalse(any("spooler" in name for _, name in timeline(prefix + bad)))

    def test_refuse_unusable_timestamps(self):
        for log in (b"", BIND, REQUEST + FAIL + BIND, REQUEST.replace(b";0", b";10")):
            with self.assertRaises(ValueError):
                timeline(log)

    def test_reject_foreground_logcat_before_starting_guest(self):
        for config in (dict(framework=True), dict(health=True, framework=True), dict(desktop=True)):
            with self.assertRaisesRegex(ValueError, "storage trace needs"):
                secure_guest.boot(Path("unused"), None, None, None, None, storage_trace=True, **config)

    def test_require_desktop(self):
        with self.assertRaisesRegex(ValueError, "storage trace requires"):
            early(Path("unused"), qemu_storage_trace=True)


class ClasspathConsoleTest(unittest.TestCase):
    def test_check_runs_in_shell_without_echoing_classpaths(self):
        for boot, dex in (("x", "y"), ("", "y"), ("x", ""), ("", "")):
            output = subprocess.check_output(["sh", "-c", secure_guest.ClasspathConsole.CHECK],
                                             env={"BOOTCLASSPATH": boot, "DEX2OATBOOTCLASSPATH": dex})
            self.assertEqual(output, b"MID4X10-classpath-ready\n" if boot and dex else
                             b"MID4X10-classpath-missing\n")

    def test_wait_for_new_console_before_retry(self):
        from io import BytesIO
        stream = BytesIO()
        state = secure_guest.ClasspathConsole()
        started = b"[ 39.19] init: ... started service 'console' has pid 238\r\n"
        ready = b"MID4X10-classpath-ready\r\n"
        missing = b"MID4X10-classpath-missing\r\n"
        log = started + ready
        self.assertFalse(state.ready(log, stream))
        log += b"console:/ $ " + state.CHECK + missing
        for extra in (b"", started.replace(b"console", b"zygote"), started[:-1]):
            self.assertFalse(state.ready(log + extra, stream))
            self.assertEqual(stream.getvalue(), state.CHECK)
        log += started.replace(b"238", b"410")
        self.assertFalse(state.ready(log, stream))
        self.assertEqual(stream.getvalue(), state.CHECK * 2)
        self.assertFalse(state.ready(log + state.CHECK, stream))
        with self.assertRaisesRegex(ValueError, "still missing"):
            state.ready(log + missing, stream)
        self.assertTrue(state.ready(log + ready, stream))
        self.assertEqual(stream.getvalue(), state.CHECK * 2)

    def test_refresh_requires_shared_guest(self):
        with self.assertRaisesRegex(ValueError, "classpath refresh"):
            secure_guest.boot(Path("unused"), None, None, None, None, classpath_console=True)
