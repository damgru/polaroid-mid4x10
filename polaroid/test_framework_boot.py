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
    def test_role_manager_follows_hint_manager(self):
        check_framework_boot(CONSOLE, LOG)
        lines = LOG.splitlines(keepends=True)
        for log in (b"".join(lines[:-1]), b"".join(lines[:4] + lines[4:][::-1]),
                    LOG.replace(b" 680 680 ", b" 680 690 "), LOG.replace(b"Zygote32", b"Zygote64"),
                    LOG.replace(b"root 360", b"root 361"), LOG.replace(b"1000 680", b"1001 680"),
                    LOG + b"FATAL EXCEPTION IN SYSTEM PROCESS: main", LOG + b"Sending signal. PID: 680 SIG: 9"):
            with self.assertRaises(ValueError):
                check_framework_boot(CONSOLE, log)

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
