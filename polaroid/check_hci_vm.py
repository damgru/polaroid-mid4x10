#!/usr/bin/env python3
"""Check one QEMU Android HCI run without printing raw console or logcat content."""
import argparse
from pathlib import Path
import re

from check_stock import read_local, require


HAL = b"vendor.bluetooth-default"
CLIENT = b"vendor.mid4x10-vm-hci"
SERVICE = b"android.hardware.bluetooth.IBluetoothHci/default"
TAG = b"android.hardware.bluetooth.service.default: "
PROBE = b"MID4X10Hci: "


def check_hci_vm(console, logcat):
    console = console.replace(b"\r", b"")
    require(console.count(b"Kernel command line:") == 1, "expected exactly one kernel boot")
    failure = (rb"avc:\s+denied.*(?:bluetooth|mid4x10_hci|vhci|rfkill)|permissive=1|enforcing=0"
               rb"|selinux=permissive|selinux=0|Kernel panic|hci_backend_hidl\.cc:.*assert failed"
               rb"|MID4X10Hci: FAIL|Bluetooth AIDL HAL service not declared")
    require(not any(re.search(failure, log) for log in (console, logcat)),
            "HCI failure, denial, disabled enforcement or kernel panic")

    def launch(name):
        starts = list(re.finditer(rb"init: \.\.\. started service '" + re.escape(name)
                                  + rb"' has pid ([1-9]\d*)\b", console))
        require(len(starts) == 1, "missing or repeated " + name.decode())
        return starts[0].start(), starts[0][1]

    server_start, server = launch(HAL)
    client_start, client = launch(CLIENT)
    module = console.find(b"init: Loaded kernel module /lib/modules/hci_vhci.ko\n")
    root = console.find(b"init: Switching root")
    require(0 <= module < root < server_start < client_start and server != client,
            "wrong VHCI startup order or duplicate PID")
    require(b"init: Service '" + HAL + b"' (pid " not in console, "HCI service stopped")
    exits = re.findall(rb"init: Service 'vendor\.mid4x10-vm-hci' \(pid (\d+)\) ([^\n]*)", console)
    require(len(exits) == 1 and exits[0][0] == client
            and exits[0][1].startswith(b"exited with status 0 oneshot service "),
            "missing or unsuccessful HCI client exit")
    end = console.index(b"init: Service '" + CLIENT + b"' (pid ")
    for pid, domain, start in ((server, b"hal_bluetooth_default", server_start),
                                (client, b"vendor_mid4x10_hci", client_start)):
        lookup = (b"servicemanager: Caller(pid=" + pid + b",uid=1002,sid=u:r:" + domain
                  + b":s0) Found " + SERVICE + b" in device VINTF manifest.")
        require(lookup in console[start:end], "HCI VINTF lookup missing for " + domain.decode())

    expected = [
        (server, b"aidl." + TAG + b"Bluetooth HAL starting"),
        (client, PROBE + b"AIDL remote service verified version=1"),
        (client, PROBE + b"VHCI controller 0 created"),
        (server, TAG + b"initialize"),
        (server, TAG + b"opening hci interface 0"),
        (server, TAG + b"hci interface 0 ready"),
        (server, TAG + b"initialization complete"),
        (server, TAG + b"close"),
        (client, PROBE + b"PASS remote AIDL HCI v1 reset and ACL echo via VHCI"),
    ]
    messages = {message for _, message in expected}
    seen = []
    for line in logcat.splitlines():
        record = re.fullmatch(rb"\S+ +\S+ +(\S+) +(\d+) +\d+ +([A-Z]) +(.+)", line)
        if record and (record[4] in messages or record[4].startswith(PROBE)):
            require(record[1] == b"1002" and record[3] == b"I", "unexpected HCI UID or priority")
            seen.append((record[2], record[4]))
    require(seen == expected, "missing, repeated, reordered or mismatched HCI records")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("console", type=Path)
    parser.add_argument("logcat", type=Path)
    args = parser.parse_args()
    try:
        check_hci_vm(read_local(args.console, 64 << 20), read_local(args.logcat, 64 << 20))
    except (OSError, ValueError) as error:
        parser.error(str(error) if isinstance(error, ValueError) else "cannot read logs")
    print("PASS remote AIDL HCI v1 reset and ACL echo via Linux VHCI in QEMU only")
