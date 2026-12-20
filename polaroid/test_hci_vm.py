"""Synthetic tests for the paired console and HCI logcat check."""
import unittest
from pathlib import Path
import os

from check_hci_vm import check_h5_android, check_h5_client, check_hci_vm


CONSOLE = b"""Kernel command line: test
init: Loaded kernel module /lib/modules/hci_vhci.ko
init: Switching root
init: ... started service 'vendor.bluetooth-default' has pid 71
servicemanager: Caller(pid=71,uid=1002,sid=u:r:hal_bluetooth_default:s0) Found android.hardware.bluetooth.IBluetoothHci/default in device VINTF manifest.
init: ... started service 'vendor.mid4x10-vm-hci' has pid 93
servicemanager: Caller(pid=93,uid=1002,sid=u:r:vendor_mid4x10_hci:s0) Found android.hardware.bluetooth.IBluetoothHci/default in device VINTF manifest.
init: Service 'vendor.mid4x10-vm-hci' (pid 93) exited with status 0 oneshot service took 2 seconds in background
init: Sending SIGKILL to service 'vendor.mid4x10-vm-hci' (pid 93) process group...
"""
LOG = b"""01-01 10:00:00 1002 71 71 I aidl.android.hardware.bluetooth.service.default: Bluetooth HAL starting
01-01 10:00:01 1002 93 93 I MID4X10Hci: AIDL remote service verified version=1
01-01 10:00:02 1002 93 93 I MID4X10Hci: VHCI controller 0 created
01-01 10:00:03 1002 71 72 I android.hardware.bluetooth.service.default: initialize
01-01 10:00:04 1002 71 72 I android.hardware.bluetooth.service.default: opening hci interface 0
01-01 10:00:05 1002 71 72 I android.hardware.bluetooth.service.default: hci interface 0 ready
01-01 10:00:06 1002 71 72 I android.hardware.bluetooth.service.default: initialization complete
01-01 10:00:07 1002 71 72 I android.hardware.bluetooth.service.default: close
01-01 10:00:08 1002 93 93 I MID4X10Hci: PASS remote AIDL HCI v1 reset and ACL echo via VHCI
"""


class HciVmTests(unittest.TestCase):
    @staticmethod
    def h5_probe():
        echo = b"MID4X10: H5 Android reset and ACL echo verified\n"
        console = CONSOLE.replace(b"hci_vhci.ko", b"mid4x10_h5_test.ko")
        for name in (b"vendor.bluetooth-default", b"vendor.mid4x10-vm-hci"):
            pid = b"init: ... started service '" + name + b"'"
            console = console.replace(pid, b"init: starting service '" + name + b"'...\n" + pid)
        return console.replace(b"init: Service", echo + b"init: Service")

    def test_h5_client(self):
        run = self.h5_probe()
        echo = b"MID4X10: H5 Android reset and ACL echo verified\n"
        console = run.replace(echo, b"")
        check_h5_client(run)
        lines = run.splitlines(keepends=True)
        index = next(i for i, line in enumerate(lines) if b"has pid 93" in line)
        lines[index], lines[index+1] = lines[index+1], lines[index]
        check_h5_client(b"".join(lines))
        lines[index], lines[index-1] = lines[index-1], lines[index]
        for bad in (b"".join(lines), console, echo + console, console + echo, run + echo, run + b"/lib/modules/hci_vhci.ko",
                    run.replace(b"uid=1002", b"uid=0"), run.replace(b"status 0", b"status 1"),
                    run.replace(b"pid=93", b"pid=92"), run + b"avc: denied vendor_mid4x10_hci"):
            with self.subTest(console=bad), self.assertRaises(ValueError):
                check_h5_client(bad)

    @unittest.skipUnless(os.getenv("H5_ANDROID_CONSOLE"), "requires a full private H5 desktop log")
    def test_h5_android_guest(self):
        check_h5_android(Path(os.environ["H5_ANDROID_CONSOLE"]).read_bytes())

    def test_h5_android(self):
        probe = self.h5_probe()
        events = b"""I/boot_progress_system_run(  508): 210057
I/am_proc_start(  508): [0,980,1002,com.android.bluetooth,bound-service,{com.android.bluetooth/com.android.bluetooth.btservice.AdapterService}]
I/am_proc_bound(  508): [0,980,com.android.bluetooth]
servicemanager: Caller(pid=980,uid=1002,sid=u:r:bluetooth:s0) Found android.hardware.bluetooth.IBluetoothHci/default in device VINTF manifest.
[  469.401234] MID4X10: H5 framework event mask accepted
I/UserController(  508): Finished processing BOOT_COMPLETED for u0
MID4X10-bt-start
  State:         ON
Bluetooth crashed 0 times
MID4X10-bt-end
"""
        log = probe + events
        check_h5_android(log.replace(b"\n", b"\r\n"))
        for line in events.splitlines(keepends=True):
            with self.subTest(line=line), self.assertRaises(ValueError):
                check_h5_android(log.replace(line, b""))
        for bad in (events + probe, log + events, log.replace(b"pid=980", b"pid=981"),
                    log.replace(b"0 times", b"1 time"), log.replace(b" ON", b" BLE_ON"),
                    log + b"I/am_proc_died(  508): [0,980,com.android.bluetooth,-700,0]\n",
                    log + b"VQ0 mismatch", log + b"F/DEBUG: Cmdline: com.android.bluetooth"):
            with self.assertRaises(ValueError):
                check_h5_android(bad)

    def test_paired(self):
        check_hci_vm(CONSOLE.replace(b"\n", b"\r\n"), LOG)

    def test_incomplete(self):
        for line in LOG.splitlines(keepends=True):
            with self.subTest(line=line), self.assertRaises(ValueError):
                check_hci_vm(CONSOLE, LOG.replace(line, b""))

    def test_wrong_boot(self):
        for console in (CONSOLE * 2, CONSOLE.replace(b"hci_vhci.ko", b"other.ko"),
                        CONSOLE.replace(b"hal_bluetooth_default", b"wrong"),
                        CONSOLE.replace(b"pid=93", b"pid=94"),
                        CONSOLE.replace(b"IBluetoothHci/default", b"IBluetoothHci/hci1"),
                        CONSOLE.replace(b"status 0", b"status 1"),
                        CONSOLE + b"init: Service 'vendor.bluetooth-default' (pid 71) died",
                        CONSOLE + b"avc: denied { open } name=vhci", CONSOLE + b"permissive=1"):
            with self.subTest(console=console), self.assertRaises(ValueError):
                check_hci_vm(console, LOG)

    def test_wrong_logcat(self):
        for log in (LOG * 2, LOG.replace(b"1002 71", b"1002 70"),
                    LOG.replace(b"1002 93", b"1002 94"), LOG.replace(b"1002 ", b"1000 "),
                    LOG.replace(b"version=1", b"version=2"), LOG.replace(b"0 ready", b"1 ready"),
                    LOG + b"MID4X10Hci: FAIL", LOG + b"avc: denied { call } hal_bluetooth_default",
                    b"\n".join(reversed(LOG.splitlines()))):
            with self.subTest(log=log), self.assertRaises(ValueError):
                check_hci_vm(CONSOLE, log)

    def test_controller(self):
        from check_hci_vm import LINUX_INIT
        console = CONSOLE.split(b"servicemanager: Caller(pid=93")[0]
        prefix = b"01-01 10:00:01 1002 93 93 I MID4X10VHCI: "
        log = LOG.splitlines(keepends=True)[0] + prefix + b"controller 0 created for framework\n"
        log += b"".join(prefix + b"command=%04x status=00 bytes=%d\n" % pair for pair in LINUX_INIT)
        self.assertEqual(len(LINUX_INIT), 26)
        check_hci_vm(console, log + prefix + b"command=0c03 status=00 bytes=7\n", controller=True)
        for bad in (log.replace(b"1002 93", b"1002 71"), log.replace(b"status=00", b"status=01", 1),
                    log.replace(b"bytes=255", b"bytes=254"), log.replace(b"0c12", b"1009"),
                    log.replace(b"1003", b"1001", 1), log + b"MID4X10VHCI: FAIL", LOG):
            with self.assertRaises(ValueError):
                check_hci_vm(console, bad, controller=True)
        with self.assertRaises(ValueError):
            check_hci_vm(CONSOLE, log, controller=True)
        with self.assertRaises(ValueError):
            check_hci_vm(console, log)


def android_run():
    from check_hci_vm import LINUX_INIT
    console = CONSOLE.split(b"servicemanager: Caller(pid=93")[0]
    console += (b"servicemanager: Caller(pid=95,uid=1002,sid=u:r:bluetooth:s0) Found "
                b"android.hardware.bluetooth.IBluetoothHci/default in device VINTF manifest.\n")
    prefix = b"01-01 10:00:01 "
    vhci = prefix + b"1002 93 93 I MID4X10VHCI: "
    log = LOG.splitlines(keepends=True)[0] + vhci + b"controller 0 created for framework\n"
    log += b"".join(vhci + b"command=%04x status=00 bytes=%d\n" % pair for pair in LINUX_INIT)
    manager = b"1000 94 99 D BluetoothSystemServer: BluetoothManagerService: "
    log += b"".join(prefix + line + b"\n" for line in (
        b"root 11 11 I Zygote  : System server process 94 has been created",
        b"1000 94 99 I BluetoothSystemServer: BluetoothHciInstance: Service manager declared "
        b"bluetooth hci instances: [default]",
        b"1000 94 99 I am_proc_start: [0,95,1002,com.android.bluetooth,bound-service,"
        b"{com.android.bluetooth/com.android.bluetooth.btservice.AdapterService}]",
        b"1000 94 99 I am_proc_bound: [0,95,com.android.bluetooth]",
        b"1002 95 95 D BluetoothAdapterService: onBind()",
        b"1002 95 95 D BluetoothAdapterService: init(instance=default)",
    ))
    log += b"".join(LOG.splitlines(keepends=True)[3:7])
    log += vhci + b"command=0c03 status=00 bytes=7\n"
    log += prefix + (b"1002 95 96 I bluetooth: system/gd/hci/hci_layer.cc:90 "
                     b"fail_if_reset_complete_not_success: HciLayer::reset is completed\n")
    log += vhci + b"command=fd53 status=01 bytes=7\n"
    log += vhci + b"command=1009 status=00 bytes=13\n"
    log += prefix + b"1002 95 95 I BluetoothAdapterState: BLE_ON : State entered\n"
    log += prefix + manager + (b"broadcastIntentStateChange: action=BLE_STATE_CHANGED "
                               b"prevState=BLE_TURNING_ON newState=BLE_ON\n")
    classic = prefix + b"1002 95 95 I BluetoothAdapterState: TURNING_ON : State entered\n"
    classic += prefix + b"1002 95 95 I BluetoothAdapterState: ON : State entered\n"
    classic += prefix + manager + (b"broadcastIntentStateChange: action=STATE_CHANGED "
                                   b"prevState=TURNING_ON newState=ON\n")
    return console, log, classic


class AndroidHciTests(unittest.TestCase):
    def test_adapter_states(self):
        console, ble, classic = android_run()
        check_hci_vm(console, ble, android="ble")
        check_hci_vm(console, (ble + classic).replace(b"\n", b"\r\n"), android="on")
        with self.assertRaises(ValueError):
            check_hci_vm(console, ble, android="on")
        with self.assertRaises(ValueError):
            check_hci_vm(console.replace(b"pid=95", b"pid=96"), ble + classic, android="on")

    def test_adapter_rejects_mismatched_captures(self):
        console, ble, classic = android_run()
        valid = ble + classic
        for line in valid.splitlines(keepends=True):
            if b"command=fd53" not in line:
                with self.subTest(line=line), self.assertRaises(ValueError):
                    check_hci_vm(console, valid.replace(line, b"", 1), android="on")
        for bad in (valid.replace(b"1002 95", b"1002 96"),
                    valid.replace(b"1000 94", b"1002 94"),
                    valid.replace(b"1002 71 72", b"1002 93 72"),
                    valid.replace(b"action=STATE_CHANGED", b"action=BLE_STATE_CHANGED"),
                    classic + ble, valid + valid,
                    valid + b"01-01 10:00:02 1002 93 93 I MID4X10VHCI: command=0c03 status=00 bytes=7\n",
                    valid + b"am_proc_died: [0,95,com.android.bluetooth,123]\n",
                    valid + b"BluetoothAdapterState: TURNING_OFF : State entered\n"):
            with self.assertRaises(ValueError):
                check_hci_vm(console, bad, android="on")


class ScanTests(unittest.TestCase):
    def test_scan(self):
        console, ble, classic = android_run()
        vhci = b"1002 93 93 I MID4X10VHCI: "
        probe = b"10083 105 105 I MidBleProbe: "
        prefix = b"01-01 10:00:02.000001 "
        created = b"controller 0 created for framework\n"
        log = ble.replace(created, created + prefix + vhci + b"fixture=ble176 ready\n") + classic
        command = vhci + b"command=200c status=00 bytes=7"
        events = [
            b"1000 94 99 I UserController: Finished processing BOOT_COMPLETED for u0",
            b"shell 101 101 I VMcheck : starting BLE probe after BOOT_COMPLETED",
            b"1000 94 99 I am_proc_start: [0,105,10083,org.mid4x10.bleprobe,top-activity,"
            b"{org.mid4x10.bleprobe/.Probe}]",
            probe + b"START", probe + b"PERMISSIONS", probe + b"ADAPTER_ON",
            command, vhci + b"ble176 scan=1", probe + b"SCAN_STARTED",
            vhci + b"ble176 report=MIDBLE176 bytes=39 rssi=-48", probe + b"MATCH",
            probe + b"SCAN_STOPPED", probe + b"PASS BLE_SCAN_FILTER", command, vhci + b"ble176 scan=0",
        ]

        def check(rows):
            check_hci_vm(console, log + b"".join(prefix + item + b"\n" for item in rows), android="scan")

        check(events)
        check(events[:6] + events[6:8] + events[-2:] + events[6:])
        with self.assertRaises(ValueError):
            check(events[:6] + events[6:8] + events[6:])
        with self.assertRaises(ValueError):
            check(events[:9] + [events[9]] + events[9:])
        for i in range(len(events)):
            with self.subTest(missing=i), self.assertRaises(ValueError):
                check(events[:i] + events[i+1:])
        for index, wrong in ((9, events[9].replace(b"-48", b"-47")),
                             (9, events[9].replace(b"93 93", b"95 95")),
                             (10, events[10].replace(b"105 105", b"105 106")),
                             (2, events[2].replace(b"[0,", b"[1,"))):
            with self.assertRaises(ValueError):
                check(events[:index] + [wrong] + events[index+1:])
        with self.assertRaises(ValueError):
            check(events[:9] + [events[10], events[9]] + events[11:])
        with self.assertRaises(ValueError):
            check(events + [probe + b"FAIL stop"])
