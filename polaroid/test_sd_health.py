"""Synthetic console tests for the QEMU AXP192 scenario-zero milestone."""
import os
from pathlib import Path
import unittest

from check_sd_health import (DISCHARGE_SAMPLE, SAMPLE, verify_pmic_cycle, verify_pmic_snapshots,
                             verify_sd_health, verify_wakeup_stats)


LOG = b"""[    2.135000] init: Loaded kernel module /lib/modules/mid4x10_power_test.ko
[   51.446000] init: ... started service 'vendor.health-default' has pid 123
[   52.100000] servicemanager: Caller(pid=123,uid=1000,sid=u:r:hal_health_default:s0) Found android.hardware.health.IHealth/default in device VINTF manifest.
[   52.170000] healthd: battery l=97 v=4127 t=0.0 h=1 st=2 c=434000 chg=au
[   98.401333] servicemanager: Caller(pid=456,uid=1000,sid=u:r:system_server:s0) Found android.hardware.health.IHealth/default in device VINTF manifest.
[   98.406111] healthd: battery l=97 v=4127 t=0.0 h=1 st=2 c=434000 chg=au
[  110.010000] servicemanager: Caller(pid=456,uid=1000,sid=u:r:system_server:s0) Found android.hardware.health.IHealth/default in device VINTF manifest.
I/boot_progress_ams_ready(  456): 111000
echo MID4X10-battery-start; dumpsys battery && echo MID4X10-battery-end
MID4X10-battery-start
Current Battery Service state:
  AC powered: true
  USB powered: true
  Wireless powered: false
  Dock powered: false
  Max charging current: 0
  Max charging voltage: 0
  Charge counter: 0
  status: 2
  health: 1
  present: true
  level: 97
  scale: 100
  voltage: 4127
 Time when the latest updated value of the voltage was sent via battery changed broadcast: +5s
  temperature: 0
  technology: Li-ion
  Charging state: 0
  Charging policy: 1
  Capacity level: -1
MID4X10-battery-end
"""


class SdHealthTest(unittest.TestCase):
    def test_pmic_snapshots(self):
        def snapshot(data):
            return b"\0" + data.ljust(1024, b"\0")

        start, caller, value = (row.split(b"] ", 1)[1] for row in LOG.splitlines(keepends=True)[1:4])
        self.assertEqual(value, SAMPLE + b"\n")
        def record(ident, text):
            return ident.to_bytes(4, "little") + text + b"\0" * (-len(text) % 4)

        launch = record(5, start)
        lookup = record(7, caller)
        reading = record(9, value)
        good = snapshot(launch + lookup + reading)
        unplugged = snapshot(launch + lookup + record(9, DISCHARGE_SAMPLE + b"\n"))
        verify_pmic_snapshots(unplugged, 1024, discharge=True)
        with self.assertRaises(ValueError):
            verify_pmic_snapshots(good, 1024, discharge=True)
        with self.assertRaises(ValueError):
            verify_pmic_snapshots(unplugged, 1024)
        verify_pmic_snapshots(snapshot(launch) + good + good, 1024)
        verify_pmic_snapshots(good + snapshot(reading), 1024)
        # Ring wrapped after the launch. The 30-bit ID can wrap independently.
        verify_pmic_snapshots(snapshot(lookup + reading + launch), 1024)
        verify_pmic_snapshots(snapshot(record((1 << 30) - 1, start) + lookup + reading), 1024)
        for bad in (good[:-1], b"x" + good[1:], snapshot(launch + lookup) + snapshot(reading),
                    snapshot(launch + launch + lookup + reading), snapshot(b"x" + launch + lookup + reading),
                    snapshot(record(1 << 30, start) + lookup + reading), good + snapshot(record(6, start)),
                    snapshot(launch + lookup + record(6, value)), snapshot(launch + lookup + record(7, value)),
                    snapshot(launch + lookup + record(400, value)),
                    good.replace(b"uid=1000", b"uid=1001"), good.replace(b"pid=123", b"pid=321"),
                    good.replace(b"v=4127", b"v=4128"), good.replace(b"chg=au", b"chg=a "),
                    good + snapshot(reading.replace(b"434000", b"434001")),
                    good + snapshot(launch.replace(b"123", b"124")),
                    good + snapshot(b"init: Service 'vendor.health-default' (pid 123) exited"),
                    good + snapshot(b"init: Sending SIGKILL to service 'vendor.health-default'"),
                    good + snapshot(b"healthd: No battery devices found"),
                    good + snapshot(b"MID4X10 PMIC write 96=0e"),
                    good + snapshot(b"mid4x10_power_test.ko")):
            with self.assertRaises(ValueError):
                verify_pmic_snapshots(bad, 1024)

    def test_pmic_cycle(self):
        def snapshot(*records):
            data = bytearray()
            for ident, text in records:
                data.extend((ident % (1 << 30)).to_bytes(4, "little"))
                data.extend(text + b"\n")
                data.extend(bytes(-len(data) % 4))
            return b"\0" + data.ljust(1024, b"\0")

        start, caller = (row.split(b"] ", 1)[1] for row in LOG.splitlines()[1:3])
        reader = b"MID4X10 PMIC cycle reader 123.23"
        unplug = b"MID4X10 PMIC cycle unplug."
        reconnect = b"MID4X10 PMIC cycle reconnect."
        initial = snapshot((-2, reader), (-1, SAMPLE), (-5, start), (-4, caller))
        offline = snapshot((-1, SAMPLE), (1, unplug), (3, DISCHARGE_SAMPLE), (4, DISCHARGE_SAMPLE))
        online = snapshot((9, SAMPLE), (4, DISCHARGE_SAMPLE), (6, reconnect))
        verify_pmic_cycle(initial * 2 + offline * 2 + online * 2, 1024)
        for bad in (initial + offline + initial, initial + online,
                    initial.replace(b"123.23", b"123123") + offline + online,
                    initial.replace(b"reader 123", b"reader 124") + offline + online,
                    initial + offline + snapshot((3, SAMPLE)) + online,
                    initial + offline + snapshot((5, SAMPLE)) + online,
                    initial + offline + online.replace(b"434000", b"435000"),
                    initial + offline + online + snapshot((10, unplug)),
                    initial + offline + online + snapshot((10, b"MID4X10 PMIC write 96=0e"))):
            with self.assertRaises(ValueError):
                verify_pmic_cycle(bad, 1024)

    @unittest.skipUnless(os.getenv("DW_PMIC_CYCLE_LOG"), "requires live PMIC transition snapshots")
    def test_pmic_cycle_guest(self):
        log = Path(os.environ["DW_PMIC_CYCLE_LOG"]).read_bytes()
        verify_pmic_cycle(log, 1 << 17)
        for discharge in (False, True):
            with self.assertRaises(ValueError):
                verify_pmic_snapshots(log, 1 << 17, discharge=discharge)

    @unittest.skipUnless(os.getenv("DW_PMIC_HEALTH_LOG"), "requires private kernel ring snapshots")
    def test_pmic_guest(self):
        verify_pmic_snapshots(Path(os.environ["DW_PMIC_HEALTH_LOG"]).read_bytes(), 1 << 17)

    @unittest.skipUnless(os.getenv("DW_PMIC_DISCHARGE_LOG"), "requires unplugged kernel ring snapshots")
    def test_pmic_discharge_guest(self):
        log = Path(os.environ["DW_PMIC_DISCHARGE_LOG"]).read_bytes()
        verify_pmic_snapshots(log, 1 << 17, discharge=True)
        with self.assertRaises(ValueError):
            verify_pmic_snapshots(log, 1 << 17)

    @unittest.skipUnless(os.getenv("SD_WAKEUP_LOG"), "requires SD guest wakeup log")
    def test_sd_wakeup_log(self):
        log = Path(os.environ["SD_WAKEUP_LOG"]).read_bytes()
        verify_sd_health(log)
        verify_wakeup_stats(log)

    @unittest.skipUnless(os.getenv("DW_WAKEUP_LOG"), "requires DW guest wakeup log")
    def test_dw_wakeup_log(self):
        log = Path(os.environ["DW_WAKEUP_LOG"]).read_bytes()
        verify_sd_health(log)
        verify_wakeup_stats(log, power_key=True)

    def test_supply_timer_evidence(self):
        rows = [b'9,0,l,kwl,"' + name + b'",0,0,-1,-1\n' for name in (b"usb", b"battery", b"ac")]
        start = b"MID4X10-wakeup-start\n"
        end = b"MID4X10-wakeup-end\nMID4X10-battery-start\n"
        valid = start + b"".join(rows) + end
        verify_wakeup_stats(valid.replace(b"\n", b"\r\n"))
        denial = (b"avc: denied { read } scontext=u:r:system_suspend:s0 "
                  b"tcontext=u:object_r:sysfs_batteryinfo:s0\n")
        for bad in (valid + denial, valid + denial.replace(b"sysfs_batteryinfo", b"sysfs_wakeup"),
                    valid[:-1], valid.replace(start, b"echo " + start),
                    valid.replace(b'"ac"', b'"acme"'), valid.replace(b"9,0,l", b"9,1,l"),
                    valid.replace(rows[0], rows[0] * 2), rows[0] + valid.replace(rows[0], b""),
                    valid.replace(b",0,0,-1,-1", b",0,0")):
            with self.assertRaises(ValueError):
                verify_wakeup_stats(bad)

    def test_dw_power_key_timer(self):
        supply = (b'MID4X10-wakeup-start\n9,0,l,kwl,"battery",0,0,-1,-1\n'
                  b'9,0,l,kwl,"ac",0,0,-1,-1\n9,0,l,kwl,"usb",0,0,-1,-1\n')
        key = b'9,0,l,kwl,"gpio-keys",0,0,-1,-1\n'
        end = b"MID4X10-wakeup-end\nMID4X10-battery-start\n"
        denial = (b'avc: denied { read } name="total_time_ms" scontext=u:r:system_suspend:s0 '
                  b'tcontext=u:object_r:sysfs:s0\n')
        verify_wakeup_stats(supply + key + end, power_key=True)
        for log in (supply + end, supply + key * 2 + end, supply + key + end + denial,
                    supply + key.replace(b"gpio-keys", b"gpio") + end):
            with self.assertRaises(ValueError):
                verify_wakeup_stats(log, power_key=True)

    def test_wakeup_probe_requires_health(self):
        from qemu_early import early
        from ram import secure_guest
        with self.assertRaisesRegex(ValueError, "require --qemu-monitor-health"):
            early(Path("unused"), qemu_wakeup_stats=True)
        with self.assertRaisesRegex(ValueError, "need the SD Health guest"):
            secure_guest.boot(Path("unused"), None, None, None, None, wakeup_stats=True)

    def test_wakeup_policy_upgrade(self):
        from tee_image import wakeup_guest_policy
        board = Path(__file__).parent / "android/mid4x10/sepolicy/vendor/genfs_contexts"
        expected = set()
        for line in board.read_text().splitlines():
            if line.startswith("genfscon sysfs /devices/platform/power-monitor/power_supply"):
                _, _, path, label = line.split()
                kind = label.split(":")[2]
                expected.add(f'(genfscon sysfs "{path}" (u object_r {kind} ((s0) (s0))))'.encode())
        base, = [rule for rule in expected if b"sysfs_batteryinfo" in rule]
        updated = wakeup_guest_policy(base)
        self.assertEqual(set(updated.splitlines()), expected)
        self.assertEqual(wakeup_guest_policy(updated), updated)
        key = b'(genfscon sysfs "/devices/platform/gpio-keys/wakeup" (u object_r sysfs_wakeup ((s0) (s0))))'
        self.assertIn("genfscon sysfs /devices/platform/gpio-keys/wakeup u:object_r:sysfs_wakeup:s0",
                      board.read_text().splitlines())
        dw = wakeup_guest_policy(base, power_key=True)
        self.assertEqual(dw, updated + key + b"\n")
        self.assertEqual(wakeup_guest_policy(dw, power_key=True), dw)
        self.assertEqual(wakeup_guest_policy(updated, power_key=True), dw)
        for bad in (dw + key, dw.replace(key, key.replace(b"sysfs_wakeup", b"sysfs"))):
            with self.assertRaisesRegex(ValueError, "power key"):
                wakeup_guest_policy(bad, power_key=True)
        for bad in (b"", base + b"\n" + base, updated.replace(b"/ac/", b"/other/"),
                    updated.replace(b"sysfs_wakeup", b"sysfs"), updated.splitlines()[0] + b"\n" +
                    updated.splitlines()[1]):
            with self.assertRaises(ValueError):
                wakeup_guest_policy(bad)

    def test_board_monitor_framework(self):
        bus = b"""[    1.100000] init: Loading module /lib/modules/mid4x10_bus_test.ko with args ''
[    1.101000] axp20x-i2c 4-0034: AXP20x variant AXP192 found
[    1.102000] axp20x-i2c 4-0034: AXP20X driver loaded
[    1.103000] init: Loaded kernel module /lib/modules/mid4x10_bus_test.ko
[    1.104000] MID4X10 PMIC voltage read
[    1.105000] init: Loaded kernel module /lib/modules/mid4x10_power.ko
[    1.106000] MID4X10 PMIC charge read
[    1.107000] MID4X10 PMIC discharge read
"""
        charge = bus + LOG.split(b"\n", 1)[1]
        discharge = charge.replace(b"args ''", b"args 'discharge=1'").replace(SAMPLE, DISCHARGE_SAMPLE)
        for key, value in ((b"powered: true", b"powered: false"), (b"status: 2", b"status: 3"),
                           (b"level: 97", b"level: 56"), (b"voltage: 4127", b"voltage: 3850")):
            discharge = discharge.replace(key, value)
        verify_sd_health(charge, pmic_state="charge")
        verify_sd_health(discharge, pmic_state="discharge")
        adc = b"[    1.107000] MID4X10 PMIC discharge read\n"
        for bad in (charge, LOG, discharge.replace(adc, b"") + adc,
                    discharge.replace(b"args 'discharge=1'", b"args ''"),
                    discharge.replace(b"4-0034: AXP20X", b"7-0034: AXP20X"),
                    discharge.replace(b"PMIC voltage read", b"PMIC missing"),
                    discharge.replace(b"level: 56", b"level: 97"), discharge.replace(DISCHARGE_SAMPLE, SAMPLE),
                    discharge + b"MID4X10 PMIC write 96=0e", discharge + b"mid4x10_power_test.ko"):
            with self.assertRaises(ValueError):
                verify_sd_health(bad, pmic_state="discharge")
        with self.assertRaises(ValueError):
            verify_sd_health(charge)

    @unittest.skipUnless(os.getenv("DW_PMIC_FRAMEWORK"), "requires both private LVDS desktop logs")
    def test_board_monitor_framework_guest(self):
        root = Path(os.environ["DW_PMIC_FRAMEWORK"])
        for directory, state in (("online", "charge"), ("offline", "discharge")):
            with self.subTest(state=state):
                verify_sd_health((root / directory / "dummy/normal.log").read_bytes(), pmic_state=state)

    @unittest.skipUnless(os.getenv("SD_HEALTH_LOG"), "requires a private QEMU Health console")
    def test_framework_report(self):
        verify_sd_health(Path(os.environ["SD_HEALTH_LOG"]).read_bytes())

    def test_serial(self):
        for newline in (b"\n", b"\r\n", b"\r\r\n"):
            verify_sd_health(LOG.replace(b"\n", newline))

    def test_lookup_during_terminal_redraw(self):
        lookup = LOG.splitlines(keepends=True)[2]
        prefix = b"logcat -b main\rdisplay  <\x08\x08"
        mixed = LOG.replace(lookup, prefix + lookup)
        verify_sd_health(mixed)
        for bad in (mixed.replace(prefix, b"echo "), mixed.replace(b"pid=123", b"pid=999"),
                    LOG.replace(b"\nMID4X10-battery-end", b"\n" + prefix + b"MID4X10-battery-end")):
            with self.assertRaises(ValueError):
                verify_sd_health(bad)

    def test_lookup_inside_redrawn_log_filter(self):
        lookup, sample = LOG.splitlines(keepends=True)[2:4]
        msg = b"[   52.000012] healthd: batteryModelNamePath not found\n"
        prefix = b"drmhw" + msg * 2 + b"c" + msg * 2 + b":D"
        redraw = b" libEGL:D \rrief SurfaceFlinger:D HWComposer:D drmhwc:D libEGL:D   <\x08\x08\n"
        mixed = LOG.replace(lookup + sample, prefix + lookup + sample + redraw)
        verify_sd_health(mixed.replace(b"\n", b"\r\n"))
        for bad in (mixed.replace(redraw, b""), mixed.replace(b"drmhwc:D", b"drmhwc:I"),
                    mixed.replace(prefix, b"echo :D"), mixed.replace(b"pid=123", b"pid=999"),
                    mixed.replace(b"drmhw[", b"drmhwX["), mixed.replace(b"<\x08\x08", b"<"),
                    mixed.replace(b"uid=1000", b"uid=1200", 1)):
            with self.assertRaises(ValueError):
                verify_sd_health(bad)

    def test_wrong_identity_or_lifecycle(self):
        for key in (b"mid4x10_power_test.ko", b"pid 123", b"pid=123", b"pid=456", b"uid=1000",
                    b"system_server", b"IHealth/default", b"boot_progress_ams_ready", b"456):"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                verify_sd_health(LOG.replace(key, b"wrong"))
        for old, new in ((b"pid=456", b"pid=457"), (b"uid=1000", b"uid=1001"),
                         (b"pid=456,uid=1000", b"pid=456,uid=2000")):
            with self.subTest(old=old), self.assertRaises(ValueError):
                verify_sd_health(LOG.replace(old, new, 1))
        with self.assertRaises(ValueError):
            verify_sd_health(LOG + b"[  120.100000] init: Service 'vendor.health-default' (pid 123) exited\n")

    def test_wrong_battery_reading(self):
        for old, new in ((b"l=97 v=4127", b"none"), (b"c=434000", b"c=0"), (b"chg=au", b"chg=a"),
                         (b"AC powered: true", b"AC powered: false"), (b"status: 2", b"status: 3"),
                         (b"present: true", b"present: false"), (b"level: 97", b"level: 970"),
                         (b"voltage: 4127", b"voltage: 4127200"), (b"Li-ion", b"Unknown"),
                         (b"  scale: 100", b"  level: 16\n  scale: 100"),
                         (b"  health: 1", b"  (UPDATES STOPPED -- use 'reset' to restart)\n  health: 1")):
            with self.subTest(old=old), self.assertRaises(ValueError):
                verify_sd_health(LOG.replace(old, new, 1))

    def test_incomplete_or_reordered(self):
        lines = LOG.splitlines(keepends=True)
        for i in (0, 1, 2, 3, 7, 9, 10, -1):
            with self.subTest(line=i), self.assertRaises(ValueError):
                verify_sd_health(LOG.replace(lines[i], b"", 1))
        for bad in (LOG[:-1], LOG + b"MID4X10-battery-error\n", LOG + lines[-1], lines[9] + LOG, LOG + LOG,
                    lines[7] + LOG.replace(lines[7], b""), LOG.replace(lines[9], b"") + lines[9]):
            with self.assertRaises(ValueError):
                verify_sd_health(bad)
