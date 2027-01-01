"""Correlate Android 17 ARM32 Zygote, system_server and AIDL Power startup."""
import argparse
from pathlib import Path
import re

from check_stock import read_local, require


def service_pid(console, name):
    service = rb"'" + re.escape(name) + rb"'"
    starts = re.findall(rb"init: \.\.\. started service " + service + rb" has pid ([1-9]\d*)\b", console)
    require(len(starts) == 1, f"expected one {name.decode()} launch")
    require(not re.search(rb"init: (?:Service |Sending SIG\w+ to service )" + service + rb" \(pid ", console),
            f"{name.decode()} stopped")
    return starts[0]


def package_batch(log, result, main, count, vm_timings=False, preopt=False):
    """Check all primary ARMv7 containers between ART start and framework handoff."""
    finish = re.search(main + rb"UpdatePackagesIfNeeded took to complete: (\d+)ms\b", log, re.MULTILINE)
    require(finish, "package update did not return")
    batch = log[:finish.start()]
    marker = re.compile(result, re.MULTILINE)
    packages = {}
    for match in marker.finditer(batch):
        end = batch.find(b"\n", match.end())
        require(end >= 0, "truncated first-boot dexopt line")
        line = batch[match.end():end].rstrip(b"\r")
        record = re.fullmatch(
            rb"\[packageName = ([\w.]+)\] DexContainerFileDexoptResult\{dexContainerFile=([^,]+), "
            rb"primaryAbi=true, abi=armeabi-v7a, actualCompilerFilter=verify, status=(SKIPPED|PERFORMED), "
            rb"dex2oatWallTimeMillis=(\d+), [^{}]+\}", line)
        require(record, "unexpected, failed or truncated first-boot dexopt result")
        package, path, status, duration = record.groups()
        files = packages.setdefault(package, {})
        require(path not in files, "duplicate first-boot dexopt result")
        require(status == b"SKIPPED" or int(duration) > 0, "missing verification duration")
        files[path] = status
    require(len(packages) == count, "incomplete first-boot package list")
    performed = sum(b"PERFORMED" in files.values() for files in packages.values())
    if preopt:
        require(performed == 0, "unexpected verification in preoptimized batch")
    else:
        require(performed > 0, "no package verification performed in this batch")
    after = log[finish.end():]
    for stage in (b"UpdateMetricsIfNeeded", b"PerformFstrimIfNeeded"):
        timing = re.search(main + stage + rb" took to complete: \d+ms\b", after, re.MULTILINE)
        require(timing, f"missing {stage.decode()} after package processing")
        after = after[timing.end():]
    summary = count, performed, int(finish[1])
    if vm_timings:
        require(not re.search(rb"\bvold +: (?:Starting trim of|Trimmed \d+ bytes on) /(?:metadata|data)\b", log),
                "vold reported trim of a VM volume")
        for stage in (b"StartLockSettingsService", b"StartDeviceIdleController", b"OnBootPhase_480"):
            timing = re.search(main + stage + rb" took to complete: (\d+)ms\b", after, re.MULTILINE)
            require(timing, f"missing ordered {stage.decode()} timing")
            summary += (int(timing[1]),)
            after = after[timing.end():]
    return summary


def check_webview(log, prefix):
    """The child can finish after the parent socket has already timed out."""
    require(not re.search(rb"WebViewZygote: Error connecting|[EW] WebViewZygoteInit:|"
                          rb"FATAL EXCEPTION IN SYSTEM PROCESS", log),
            "WebView child or parent failure")
    children = list(re.finditer(prefix + rb"1053 +([1-9]\d*) +\1 I Zygote +: Process \1 created for webview_zygote\r?$",
                                log, re.MULTILINE))
    require(len(children) == 1, "expected one WebView child")
    pid = children[0][1]
    thread = prefix + b"1053 +" + pid + b" +" + pid + b" "
    offset = children[0].end()
    for event in (rb"I WebViewZygoteInit: Beginning application preload for com\.android\.webview",
                  rb"D nativeloader: Load /system/product/app/webview/webview\.apk!/lib/armeabi-v7a/"
                  rb"libwebviewchromium\.so .*: ok",
                  rb"I WebViewZygoteInit: Application preload done"):
        match = re.compile(thread + event + rb"\r?$", re.MULTILINE).search(log, offset)
        require(match, "missing or misordered ARM WebView preload evidence")
        offset = match.end()


def check_systemui(log, prefix, server):
    """Match one launch to the main thread through GPU query and service startup."""
    worker = prefix + rb"1000 +" + server + rb" +[1-9]\d* I "
    name = rb"com\.android\.systemui"
    starts = list(re.finditer(worker + rb"am_proc_start: \[0,([1-9]\d*),([1-9]\d*)," + name + b",",
                              log, re.MULTILINE))
    require(len(starts) == 1, "expected one SystemUI start")
    pid, uid = starts[0].groups()
    main = prefix + uid + b" +" + pid + b" +" + pid + b" "
    offset = starts[0].end()
    for event in (rb"I Zygote +: Process " + pid + b" created for " + name,
                  rb"I SystemUIService: Found SurfaceFlinger's GPU Priority: [1-9]\d*",
                  rb"V SystemUIBootTiming: StartServices took to complete: \d+ms"):
        match = re.compile(main + event + rb"\r?$", re.MULTILINE).search(log, offset)
        require(match, "missing or misordered SystemUI milestone: " + event.decode())
        offset = match.end()
    require(not re.search(rb"(?:am_(?:anr|crash|proc_died) *: \[[^\n]*,|ANR in )" + name + rb"(?=[,\]\s]|$)",
                          log), "SystemUI crash, ANR or process death")


def check_framework_boot(console, logcat, *, first_boot=False, complete_batch=False, vm_timings=False,
                         wifi_services=False, start_apps=False, preopt=False, webview_preload=False,
                         systemui=False, power_queue=False):
    start_apps = start_apps or webview_preload
    complete_batch = complete_batch or vm_timings or preopt
    first_boot = first_boot or complete_batch
    summary = None
    require(console.count(b"Kernel command line:") == 1, "expected one boot")
    require(b"init: Loading SELinux policy" in console and
            not re.search(rb"permissive=1|enforcing=0|selinux=permissive|Kernel panic", console),
            "missing enforced policy or kernel panic")
    zygote = service_pid(console, b"zygote")
    power = service_pid(console, b"vendor.power-default")
    prefix = rb"^\d\d-\d\d \d\d:\d\d:\d\d\.\d+ +"
    parent = prefix + rb"(?:root|0) +" + zygote + rb" +" + zygote + rb" "
    fork = re.search(parent + rb"I Zygote +: System server process ([1-9]\d*) has been created\b",
                     logcat, re.MULTILINE)
    require(fork and re.search(parent + rb"V Zygote32Timing: ZygoteInit took to complete: \d+ms\b",
                               logcat[:fork.start()], re.MULTILINE), "missing ARM32 ZygoteInit or fork")
    server = fork[1]
    require(len({zygote, power, server}) == 3, "reused service PID")
    caller = b"servicemanager: Caller(pid=" + server + b",uid=1000,sid=u:r:system_server:s0) Found "
    for interface in (b"power.IPower", b"health.IHealth"):
        require(caller + b"android.hardware." + interface + b"/default in device VINTF manifest." in console,
                f"missing system_server lookup for {interface.decode()}")

    # A traceEnd also runs on exceptions. Require the next unconditional service.
    main = prefix + rb"1000 +" + server + rb" +" + server + rb" V SystemServerTiming: "
    offset = fork.end()
    stages = (b"StartPackageManagerService", b"StartBatteryService", b"StartHintManager",
              b"StartRoleManagerService")
    if first_boot:
        stages += (b"StartInputManagerService", b"StartWindowManagerService", b"StartInputManager",
                   b"MakeDisplayReady", b"ArtManagerLocal")
    for stage in stages:
        match = re.compile(main + stage + rb" took to complete: \d+ms\b", re.MULTILINE).search(logcat, offset)
        require(match, f"missing ordered {stage.decode()} timing")
        offset = match.end()
    if power_queue:
        # Android 17 IHintManager transaction 4 is getSessionChannel. The
        # default HAL uses an integrated flag, so the framework returns null.
        # Only slow calls are logged. Absence of a sample proves nothing.
        transaction = (prefix + rb"1000 +" + server + rb" +[1-9]\d* W libbinder\.Binder: "
                       rb"Binder transaction to android\.os\.IHintManager, function: "
                       rb"(?:UNKNOWN_FUNCTION_NAME|getSessionChannel), code: 4, took \d+ms\. "
                       rb"Data bytes: \d+ Reply bytes: (\d+) Flags: \d+\r?$")
        replies = re.findall(transaction, logcat[offset:], re.M)
        require(replies and set(replies) == {b"8"}, "missing or unexpected IHintManager channel reply")
        require(not re.search(rb"avc: +denied[^\n]*(?:hal_power_default|MessageQueue)", console + b"\n" + logcat),
                "Power HAL or MessageQueue access denied")
        require(not re.search(prefix + rb"9999 +" + power + rb" +\d+ [EF] (?:ashmem|FMQ) *:", logcat, re.M)
                and b"FMQ channel initialization failed" not in logcat, "power queue initialization error")
    if first_boot:
        start = re.search(prefix + rb"1000 +" + server + rb" +" + server +
                          rb" I ArtService: Dexopting ([1-9]\d*) packages with reason=first-boot\b",
                          logcat[offset:], re.MULTILINE)
        require(start, "missing first-boot dexopt batch")
        # ART reports per-container results on system_server worker threads.
        result = prefix + rb"1000 +" + server + rb" +[1-9]\d* I ArtService: Dexopt result: "
        if preopt:
            from check_preopt import audit
            audit(logcat.decode(errors="replace").splitlines(), candidate=True)
        else:
            require(re.search(result + rb"\[packageName = [\w.]+\] DexContainerFileDexoptResult\{"
                              rb"[^\n]*?, primaryAbi=true, abi=armeabi-v7a, actualCompilerFilter=verify, "
                              rb"status=PERFORMED, dex2oatWallTimeMillis=[1-9]\d*,",
                              logcat[offset + start.end():], re.MULTILINE),
                    "missing completed ARMv7 package verification")
        if complete_batch:
            summary = package_batch(logcat[offset + start.end():], result, main, int(start[1]), vm_timings, preopt)
    if wifi_services:
        require(caller + b"android.hardware.wifi.supplicant.ISupplicant/default in device VINTF manifest." in console,
                "missing supplicant manifest lookup by system_server")
        thread = prefix + rb"1000 +" + server + rb" +" + server + rb" "
        for event in (rb"D SystemServerTiming: StartWifi", rb"I Nl80211Native: useWificond: false",
                      rb"I WifiService: Registering wifi",
                      rb"V SystemServerTiming: StartWifi took to complete: \d+ms",
                      rb"V SystemServerTiming: StartWifiScanning took to complete: \d+ms",
                      rb"V SystemServerTiming: StartConnectivityService took to complete: \d+ms"):
            match = re.compile(thread + event + rb"\r?$", re.MULTILINE).search(logcat, offset)
            require(match, "missing or out-of-order Wi-Fi framework milestone: " + event.decode())
            offset = match.end()
        # Native initialization runs on a Wi-Fi worker, not the main thread.
        native = prefix + rb"1000 +" + server + rb" +[1-9]\d* I Nl80211Native: Initialization status: "
        states = re.findall(native + rb"(true|false)\r?$", logcat[offset:], re.MULTILINE)
        require(states and states[-1] == b"true", "missing successful native Wi-Fi initialization")
    if systemui:
        check_systemui(logcat[fork.end():], prefix, server)
    if webview_preload:
        check_webview(logcat[fork.end():], prefix)
    if start_apps:
        require(b"synchronizeKernelRCU failed" not in logcat, "NetworkStats RCU synchronization failed")
        for stage in (b"OnBootPhase_550", b"MakeConnectivityServiceReady", b"OnBootPhase_600",
                      b"StartNetworkStack", b"startHomeOnAllDisplays", b"ActivityManagerStartApps",
                      b"componentAlias"):
            timing = re.compile(main + stage + rb" took to complete: \d+ms\b", re.MULTILINE).search(logcat, offset)
            require(timing, f"missing ordered {stage.decode()} timing")
            offset = timing.end()
        worker = prefix + rb"1000 +" + server + rb" +[1-9]\d* I "
        for name in (b"com.android.systemui", b"com.android.networkstack.process"):
            start = re.search(worker + rb"am_proc_start: \[0,([1-9]\d*),\d+," + re.escape(name) + b",",
                              logcat[fork.end():], re.MULTILINE)
            require(start, f"missing {name.decode()} process start")
            bound = worker + rb"am_proc_bound: \[0," + start[1] + b"," + re.escape(name) + rb"\]"
            require(re.search(bound, logcat[fork.end() + start.end():], re.MULTILINE),
                    f"missing matching {name.decode()} process binding")
    require(not re.search(rb"FATAL EXCEPTION IN SYSTEM PROCESS|system_server_crash|"
                          rb"Failed to create service com\.android\.server\.power\.hint\.HintManagerService|"
                          rb"Sending signal\. PID: " + server + rb" SIG: 9\b", logcat),
            "system_server failure in observation")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("console", type=Path)
    parser.add_argument("logcat", nargs="+", type=Path, help="private logcat files, oldest first")
    parser.add_argument("--first-boot", action="store_true",
                        help="also check display readiness and at least one ARMv7 dexopt result")
    parser.add_argument("--complete-batch", action="store_true",
                        help="also require all first-boot package results and subsequent framework timings")
    parser.add_argument("--vm-timings", action="store_true",
                        help="require a complete batch through phase 480 without logged VM data or metadata trim")
    parser.add_argument("--preopt", action="store_true",
                        help="require the 97-package VM profile with 21 matching preoptimized APEX APKs")
    parser.add_argument("--wifi-services", action="store_true",
                        help="also check WifiService registration and native nl80211 selection")
    parser.add_argument("--start-apps", action="store_true",
                        help="also check phase 600, SystemUI and NetworkStack bindings and home startup request")
    parser.add_argument("--webview-preload", action="store_true",
                        help="also require app startup and a clean ARM WebView child preload")
    parser.add_argument("--power-queue", action="store_true",
                        help="require a logged Android 17 hint channel request without queue errors")
    parser.add_argument("--systemui", action="store_true",
                        help="check the SystemUI GPU priority reply and StartServices completion")
    args = parser.parse_args()
    logcat = b"\n".join(read_local(path, 8 << 20) for path in args.logcat)
    stats = check_framework_boot(read_local(args.console, 64 << 20), logcat,
                                 first_boot=args.first_boot, complete_batch=args.complete_batch,
                                 vm_timings=args.vm_timings, wifi_services=args.wifi_services,
                                 start_apps=args.start_apps, preopt=args.preopt, webview_preload=args.webview_preload,
                                 systemui=args.systemui, power_queue=args.power_queue)
    if stats:
        count, performed, duration = stats[:3]
        print(f"First boot: {count} packages, {performed} verified, {count - performed} skipped, "
              f"UpdatePackagesIfNeeded {duration} ms.")
    if args.vm_timings:
        print(f"LockSettings {stats[3]} ms, DeviceIdleController {stats[4]} ms, "
              f"phase 480 {stats[5]} ms. No VM volume trim logged in the observed batch.")
    if args.wifi_services:
        print("WifiService registration, native nl80211 initialization and connectivity startup observed. Association unverified.")
    if args.power_queue:
        print("IHintManager channel request observed without logged queue errors. FMQ use unverified.")
    if args.systemui:
        print("SystemUI received the GPU priority and started its services. Launcher focus unverified.")
    if args.webview_preload:
        print("ARM WebView preload observed. Page rendering unverified.")
    if args.start_apps or args.webview_preload:
        print("SystemUI and NetworkStack bound. ActivityManager returned from home startup. Focus unverified.")
    if args.preopt:
        print("ART reused all 21 preoptimized ARM APEX APKs.")
    elif args.first_boot:
        print("Display setup reached. ART verified at least one ARMv7 package during first boot.")
    print("SystemServer reached RoleManager after HintManager. Framework boot completion unverified.")
