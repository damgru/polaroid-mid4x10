"""Protect the HintManager checkpoint against mixed PIDs and exception timings."""
import unittest

from check_framework_boot import check_framework_boot


CONSOLE = b"""Kernel command line: console=ttyAMA0
init: Loading SELinux policy
init: ... started service 'vendor.power-default' has pid 330
init: ... started service 'zygote' has pid 360
servicemanager: Caller(pid=680,uid=1000,sid=u:r:system_server:s0) Found android.hardware.power.IPower/default in device VINTF manifest.
servicemanager: Caller(pid=680,uid=1000,sid=u:r:system_server:s0) Found android.hardware.health.IHealth/default in device VINTF manifest.
"""
LOG = b"""01-01 01:02:03.456 root 360 360 V Zygote32Timing: ZygoteInit took to complete: 120ms
01-01 01:02:04.456 root 360 360 I Zygote  : System server process 680 has been created
01-01 01:02:05.456 1000 680 680 V SystemServerTiming: StartPackageManagerService took to complete: 100ms
01-01 01:02:06.456 1000 680 680 V SystemServerTiming: StartBatteryService took to complete: 100ms
01-01 01:02:07.456 1000 680 680 V SystemServerTiming: StartHintManager took to complete: 60ms
01-01 01:02:08.456 1000 680 680 V SystemServerTiming: StartRoleManagerService took to complete: 60ms
"""


class FrameworkBootTest(unittest.TestCase):
    def test_power_queue_requires_a_real_request_and_clean_fallback(self):
        sample = (b"01-01 01:02:09.456 1000 680 691 W libbinder.Binder: Binder transaction to "
                  b"android.os.IHintManager, function: UNKNOWN_FUNCTION_NAME, code: 4, took 1100ms. "
                  b"Data bytes: 92 Reply bytes: 8 Flags: 16\n")
        check_framework_boot(CONSOLE, LOG + sample, power_queue=True)
        for invalid in (b"", sample.replace(b" 680 ", b" 681 "), sample.replace(b"code: 4", b"code: 1"),
                        sample + sample.replace(b"bytes: 8", b"bytes: 844"),
                        sample + b"01-01 01:02:10.456 9999 330 331 E FMQ : mmap failed: 9",
                        sample + b"perf_hint: FMQ channel initialization failed"):
            with self.assertRaises(ValueError):
                check_framework_boot(CONSOLE, LOG + invalid, power_queue=True)
        for denial in (b"avc:  denied { write } name=memfd:MessageQueue",
                       b"avc: denied { read } tcontext=u:object_r:hal_power_default_tmpfs:s0"):
            with self.assertRaises(ValueError):
                check_framework_boot(CONSOLE + denial, LOG + sample, power_queue=True)

    def test_role_manager_follows_hint_manager(self):
        check_framework_boot(CONSOLE, LOG)
        lines = LOG.splitlines(keepends=True)
        for log in (b"".join(lines[:-1]), b"".join(lines[:4] + lines[4:][::-1]),
                    LOG.replace(b" 680 680 ", b" 680 690 "), LOG.replace(b"Zygote32", b"Zygote64"),
                    LOG.replace(b"root 360", b"root 361"), LOG.replace(b"1000 680", b"1001 680"),
                    LOG + b"FATAL EXCEPTION IN SYSTEM PROCESS: main", LOG + b"Sending signal. PID: 680 SIG: 9"):
            with self.assertRaises(ValueError):
                check_framework_boot(CONSOLE, log)

    def test_systemui(self):
        stamp = b"01-01 01:02:09.456 "
        start = stamp + b"1000 680 731 I am_proc_start: [0,1063,10064,com.android.systemui,bound-service,{}]\n"
        child = stamp + b"10064 1063 1063 "
        fork = child + b"I Zygote  : Process 1063 created for com.android.systemui\n"
        reply = child + b"I SystemUIService: Found SurfaceFlinger's GPU Priority: 12546\n"
        done = child + b"V SystemUIBootTiming: StartServices took to complete: 258912ms\n"
        log = start + fork + reply + done
        check_framework_boot(CONSOLE, LOG + log, systemui=True)
        for bad in (start + log, log.replace(fork, b""), log.replace(reply, b""), log.replace(done, b""),
                    start + fork + done + reply, log.replace(b"1063 1063", b"1063 1064", 1),
                    log.replace(b"10064", b"10065", 1), log.replace(b"680 731", b"681 731"),
                    log + b"I am_anr  : [0,1063,com.android.systemui,1,ContentProvider not responding]",
                    log + b"I am_anr: [0,1063,com.android.systemui,1,timeout]",
                    log + b"I am_crash: [1063,0,com.android.systemui,1,error]",
                    log + b"I am_proc_died: [0,1063,com.android.systemui,1]"):
            with self.assertRaises(ValueError):
                check_framework_boot(CONSOLE, LOG + bad, systemui=True)

    def test_start_apps(self):
        main = b"01-01 01:02:09.456 1000 680 680 V SystemServerTiming: "
        worker = b"01-01 01:02:09.456 1000 680 731 I "
        stages = (b"OnBootPhase_550", b"MakeConnectivityServiceReady", b"OnBootPhase_600",
                  b"StartNetworkStack", b"startHomeOnAllDisplays", b"ActivityManagerStartApps",
                  b"componentAlias")
        lines = [main + name + b" took to complete: 2ms\n" for name in stages]
        for pid, proc in ((b"1234", b"com.android.systemui"), (b"1461", b"com.android.networkstack.process")):
            lines += [worker + b"am_proc_start: [0," + pid + b",1001," + proc + b",bound-service,{}]\n",
                      worker + b"am_proc_bound: [0," + pid + b"," + proc + b"]\n"]
        log = LOG + b"".join(lines)
        check_framework_boot(CONSOLE, log, start_apps=True)
        child = b"01-01 01:02:09.456 1053 913 913 "
        web = b"".join(child + msg + b"\n" for msg in (
            b"I Zygote  : Process 913 created for webview_zygote",
            b"I WebViewZygoteInit: Beginning application preload for com.android.webview",
            b"D nativeloader: Load /system/product/app/webview/webview.apk!/lib/armeabi-v7a/libwebviewchromium.so test: ok",
            b"I WebViewZygoteInit: Application preload done"))
        check_framework_boot(CONSOLE, log + web, webview_preload=True)
        for bad in (web + web, web.replace(b"913 913", b"913 914", 1),
                    web.replace(b": ok", b": failed"), web.replace(b"armeabi-v7a", b"arm64-v8a"),
                    web + b"E WebViewZygote: Error connecting to webview zygote",
                    web.replace(b"Application preload done", b"not done")):
            with self.assertRaises(ValueError):
                check_framework_boot(CONSOLE, log + bad, webview_preload=True)
        for line in lines:
            with self.assertRaises(ValueError):
                check_framework_boot(CONSOLE, log.replace(line, b""), start_apps=True)
        for bad in (log.replace(b"1234,com", b"1235,com"), log + b"synchronizeKernelRCU failed: -97",
                    log.replace(b"680 731", b"681 731"), LOG + b"".join(reversed(lines))):
            with self.assertRaises(ValueError):
                check_framework_boot(CONSOLE, bad, start_apps=True)

    def test_wifi_services(self):
        console = CONSOLE + CONSOLE.splitlines(keepends=True)[-1].replace(
            b"health.IHealth", b"wifi.supplicant.ISupplicant")
        events = (b"D SystemServerTiming: StartWifi", b"I Nl80211Native: useWificond: false",
                  b"I WifiService: Registering wifi", b"V SystemServerTiming: StartWifi took to complete: 3ms",
                  b"V SystemServerTiming: StartWifiScanning took to complete: 2ms",
                  b"V SystemServerTiming: StartConnectivityService took to complete: 7ms")
        lines = [b"01-01 01:02:09.456 1000 680 680 " + event + b"\n" for event in events]
        lines.append(b"01-01 01:02:11.456 1000 680 811 I Nl80211Native: Initialization status: true\n")
        log = LOG + b"".join(lines)
        check_framework_boot(console, log, wifi_services=True)
        for line in lines:
            with self.assertRaises(ValueError):
                check_framework_boot(console, log.replace(line, b""), wifi_services=True)
        for bad in (log.replace(b"680 811", b"681 811"), log + lines[-1].replace(b"true", b"false"),
                    log.replace(b"false", b"true"), log.replace(b"680 680 I Wifi", b"680 681 I Wifi"),
                    LOG + b"".join(reversed(lines))):
            with self.assertRaises(ValueError):
                check_framework_boot(console, bad, wifi_services=True)
        with self.assertRaises(ValueError):
            check_framework_boot(CONSOLE, log, wifi_services=True)

    def test_reject_stale_or_unrelated_services(self):
        for console in (CONSOLE * 2, CONSOLE.replace(b"pid=680", b"pid=681"),
                        CONSOLE.replace(b"sid=u:r:system_server", b"sid=u:r:audioserver"),
                        CONSOLE.replace(b"power.IPower", b"power.stats.IPowerStats"),
                        CONSOLE.replace(b"vendor.power-default", b"power.default"),
                        CONSOLE + b"init: Service 'zygote' (pid 360) received SIGKILL",
                        CONSOLE + b"init: ... started service 'vendor.power-default' has pid 650",
                        CONSOLE + b"enforcing=0"):
            with self.assertRaises(ValueError):
                check_framework_boot(console, LOG)

    def test_first_boot_verification_on_worker(self):
        stages = (b"StartInputManagerService", b"StartWindowManagerService", b"StartInputManager",
                  b"MakeDisplayReady", b"ArtManagerLocal")
        main = b"01-01 01:02:09.456 1000 680 680 "
        log = LOG + b"".join(main + b"V SystemServerTiming: " + stage + b" took to complete: 1ms\n"
                             for stage in stages)
        batch = main + b"I ArtService: Dexopting 97 packages with reason=first-boot\n"
        result = (b"01-01 01:02:10.456 1000 680 903 I ArtService: Dexopt result: [packageName = a.b] "
                  b"DexContainerFileDexoptResult{dexContainerFile=/system/app/Test.apk, primaryAbi=true, "
                  b"abi=armeabi-v7a, actualCompilerFilter=verify, status=PERFORMED, dex2oatWallTimeMillis=5, "
                  b"sizeBytes=32}\n")
        complete = log + batch + result
        check_framework_boot(CONSOLE, complete, first_boot=True)
        for invalid in (LOG, log + result + batch, complete.replace(b"MakeDisplayReady", b"Other"),
                        complete.replace(b"first-boot", b"bg-dexopt"), complete.replace(b"680 903", b"681 903"),
                        complete.replace(b"armeabi-v7a", b"arm64-v8a"), complete.replace(b"PERFORMED", b"SKIPPED")):
            with self.assertRaises(ValueError):
                check_framework_boot(CONSOLE, invalid, first_boot=True)

        done = b"".join(main + b"V SystemServerTiming: " + name + b" took to complete: 42ms\n"
                        for name in (b"UpdatePackagesIfNeeded", b"UpdateMetricsIfNeeded", b"PerformFstrimIfNeeded"))
        from test_preopt import fixture
        rows = [line.replace("697", "680").replace("1019", "680") for line in fixture(True)]
        optimized = log + ("\n".join(rows) + "\n").encode() + done
        self.assertEqual(check_framework_boot(CONSOLE, optimized, preopt=True), (97, 0, 42))
        with self.assertRaises(ValueError):
            check_framework_boot(CONSOLE, optimized, complete_batch=True)
        with self.assertRaises(ValueError):
            check_framework_boot(CONSOLE, optimized.replace(b"kOatUpToDate", b"unusable"), preopt=True)
        second = result.replace(b"a.b]", b"c.d]").replace(b"Test.apk", b"Other.apk").replace(
            b"PERFORMED", b"SKIPPED").replace(b"Millis=5", b"Millis=0")
        whole = complete.replace(b"97 packages", b"2 packages") + second + done
        self.assertEqual(check_framework_boot(CONSOLE, whole, complete_batch=True), (2, 1, 42))
        for invalid in (complete + done, whole.replace(b"SKIPPED", b"FAILED"),
                        whole.replace(b"c.d]", b"a.b]"), whole.replace(b"Other.apk", b"Test.apk").replace(
                            b"c.d]", b"a.b]"), whole.replace(b"PerformFstrimIfNeeded", b"Other"),
                        whole.replace(second, second[:-6] + b"\n"), whole.replace(second, b"") + second):
            with self.assertRaises(ValueError):
                check_framework_boot(CONSOLE, invalid, complete_batch=True)

        later = b"".join(main + b"V SystemServerTiming: " + name + b" took to complete: 21ms\n"
                         for name in (b"StartLockSettingsService", b"StartDeviceIdleController", b"OnBootPhase_480"))
        self.assertEqual(check_framework_boot(CONSOLE, whole + later, vm_timings=True),
                         (2, 1, 42, 21, 21, 21))
        for bad in (b"", later.replace(b"680 ", b"681 "), later.replace(b"OnBootPhase_480", b"Other"),
                    b"vold    : Starting trim of /metadata\n" + later,
                    later + b"vold    : Trimmed 40 bytes on /data in 37ms\n"):
            with self.assertRaises(ValueError):
                check_framework_boot(CONSOLE, whole + bad, vm_timings=True)
