"""Synthetic tests for the paired console and HCI logcat check."""
import unittest

from check_hci_vm import check_hci_vm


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
