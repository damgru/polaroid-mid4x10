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


# Ordered HCI opcodes and H4 event lengths during this kernel's initial setup.
# Android may issue further commands after taking over the user channel.
LINUX_INIT = (
    (0x0c03, 7), (0x1003, 15), (0x1001, 15), (0x1009, 13), (0x1002, 71),
    (0x0c52, 7), (0x1004, 17), (0x1005, 14), (0x0c23, 10), (0x0c14, 255),
    (0x0c25, 9), (0x0c38, 8), (0x0c39, 11), (0x0c16, 7), (0x2003, 15),
    (0x2002, 10), (0x201c, 15), (0x0c01, 7), (0x080f, 7), (0x0c1b, 11),
    (0x0c46, 8), (0x2001, 7), (0x2007, 8), (0x200f, 8), (0x2010, 7), (0x0c12, 9),
)


def check_android(console, logcat, server, client, target):
    """Follow a single framework startup, distinct from the kernel's earlier reset."""
    require(target in ("ble", "on", "scan"), "unknown adapter target")
    require(not re.search(rb"FATAL EXCEPTION IN SYSTEM PROCESS|TIMEOUT_BIND: Impossible"
                          rb"|am_(?:crash|proc_died|anr): [^\n]*,com\.android\.bluetooth,"
                          rb"|BluetoothAdapterState: (?:BLE_)?TURNING_OFF : State entered"
                          rb"|android\.hardware\.bluetooth\.service\.default: close\b", logcat),
            "Bluetooth service failed or stopped")
    systems = re.findall(rb"^\S+ +\S+ +(?:root|0) +\d+ +\d+ I Zygote +: System server process "
                         rb"([1-9]\d*) has been created$", logcat, re.M)
    require(len(systems) == 1, "expected one system server")
    system = systems[0]
    starts = re.findall(rb"^\S+ +\S+ +1000 +" + system + rb" +\d+ I am_proc_start: "
                        rb"\[0,([1-9]\d*),1002,com\.android\.bluetooth,bound-service,"
                        rb"\{com\.android\.bluetooth/com\.android\.bluetooth\.btservice\."
                        rb"AdapterService\}\]$", logcat, re.M)
    require(len(starts) == 1, "missing or repeated AdapterService process")
    app = starts[0]
    require(len({server, client, system, app}) == 4, "overlapping process identities")
    lookup = (b"servicemanager: Caller(pid=" + app + b",uid=1002,sid=u:r:bluetooth:s0) Found "
              + SERVICE + b" in device VINTF manifest.")
    require(lookup in console, "missing Bluetooth app HAL lookup")
    # Linux resets once, then the real Android stack issues its own reset.
    resets = re.findall(rb"^\S+ +\S+ +1002 +" + client
                        + rb" +\d+ I MID4X10VHCI: command=0c03 status=(\w+) bytes=7$", logcat, re.M)
    require(resets == [b"00", b"00"], "missing or repeated HCI reset")

    records = re.finditer(rb"^\S+ +\S+ +(\d+) +(\d+) +\d+ +([A-Z] [^\n]+)$", logcat, re.M)

    def step(pid, text, label):
        uid = b"1000" if pid == system else b"1002"
        for row in records:
            if row[1] == uid and row[2] == pid and row[3] == text:
                return
        raise ValueError("missing or out-of-order " + label)

    step(system, b"I BluetoothSystemServer: BluetoothHciInstance: Service manager declared "
         b"bluetooth hci instances: [default]", "Bluetooth HCI declaration")
    step(system, b"I am_proc_start: [0," + app + b",1002,com.android.bluetooth,bound-service,"
         b"{com.android.bluetooth/com.android.bluetooth.btservice.AdapterService}]", "app launch")
    step(system, b"I am_proc_bound: [0," + app + b",com.android.bluetooth]", "app binding")
    step(app, b"D BluetoothAdapterService: onBind()", "AdapterService binding")
    step(app, b"D BluetoothAdapterService: init(instance=default)", "adapter initialization")
    for marker in (b"initialize", b"opening hci interface 0", b"hci interface 0 ready",
                   b"initialization complete"):
        step(server, b"I " + TAG + marker, "AIDL initialization")
    step(client, b"I MID4X10VHCI: command=0c03 status=00 bytes=7", "Android HCI reset")
    require(any(row[1] == b"1002" and row[2] == app and re.fullmatch(
        rb"I bluetooth: system/gd/hci/hci_layer\.cc:\d+ fail_if_reset_complete_not_success: "
        rb"HciLayer::reset is completed", row[3]) for row in records), "missing HCI reset callback")
    step(client, b"I MID4X10VHCI: command=1009 status=00 bytes=13", "controller address read")
    state = b"D BluetoothSystemServer: BluetoothManagerService: broadcastIntentStateChange: action="
    step(app, b"I BluetoothAdapterState: BLE_ON : State entered", "app BLE_ON")
    step(system, state + b"BLE_STATE_CHANGED prevState=BLE_TURNING_ON newState=BLE_ON",
         "framework BLE_ON")
    if target in ("on", "scan"):
        step(app, b"I BluetoothAdapterState: TURNING_ON : State entered", "app TURNING_ON")
        step(app, b"I BluetoothAdapterState: ON : State entered", "app ON")
        step(system, state + b"STATE_CHANGED prevState=TURNING_ON newState=ON", "framework ON")
    if target == "scan":
        check_scan(logcat, system, client)


def check_scan(log, system, client):
    """Correlate the single test Activity, the advertising event and scan stop."""
    stamp = rb"^\d\d-\d\d +\d\d:\d\d:\d\d(?:\.\d+)? +"
    manager = stamp + rb"1000 +" + system + rb" +\d+ I "
    package = rb"org\.mid4x10\.bleprobe"

    def unique(pattern):
        rows = list(re.finditer(pattern, log, re.M))
        require(len(rows) == 1, "missing or repeated BLE scan milestone")
        return rows[0]

    boot = unique(manager + rb"UserController *: Finished processing BOOT_COMPLETED for u0$")
    request = unique(stamp + rb"(?:shell|2000) +\d+ +\d+ I VMcheck *: starting BLE probe after BOOT_COMPLETED$")
    start = unique(manager + rb"am_proc_start *: \[0,([1-9]\d*),(1\d{4})," + package
                   + rb",(?:next-)?(?:top-)?activity,\{" + package + rb"/(?:" + package + rb")?\.Probe\}\]$")
    pid, uid = start.groups()
    require(boot.end() < request.start() < start.start() and pid not in (system, client)
            and not re.search(rb"am_(?:crash|anr) *: \[\d+,\d+," + package + rb",", log),
            "invalid BLE Activity launch")
    expected = [b"START", b"PERMISSIONS", b"ADAPTER_ON", b"SCAN_STARTED", b"MATCH",
                b"SCAN_STOPPED", b"PASS BLE_SCAN_FILTER"]
    rows = list(re.finditer(stamp + rb"(\S+) +(\d+) +(\d+) (\w) MidBleProbe *: (.*)$", log, re.M))
    require([m[5] for m in rows] == expected and rows[0].start() > start.end()
            and all(m.groups()[:4] == (uid, pid, pid, b"I") for m in rows),
            "incomplete BLE scan callback sequence")
    # The Binder call can return after the controller starts scanning.
    # stopScan has no status return. Require the actual HCI disable too.
    commands = list(re.finditer(stamp + rb"(\S+) +(\d+) +(\d+) (\w) MID4X10VHCI: "
                                rb"(command=200c .*|ble176 .*|fixture=ble176 .*)$", log, re.M))
    ok = b"command=200c status=00 bytes=7"
    enable = [ok, b"ble176 scan=1"]
    disable = [ok, b"ble176 scan=0"]
    report = b"ble176 report=MIDBLE176 bytes=39 rssi=-48"
    # Android can pause and resume before the first advertisement.
    # Require complete cancelled cycles, one report, then a confirmed stop.
    cancelled = max(0, (len(commands) - 6) // 4)
    expected_hci = ([b"fixture=ble176 ready"] + (enable + disable) * cancelled
                    + enable + [report] + disable)
    require([m[5] for m in commands] == expected_hci
            and all(m.groups()[:4] == (b"1002", client, client, b"I") for m in commands),
            "missing or inconsistent synthetic advertisement or HCI stop")
    require(rows[2].end() < commands[1].start() < commands[-3].start() < rows[4].start()
            < commands[-2].start(), "wrong order of BLE commands and callback")


def _check_services(console, logcat, controller, transport, driver):
    require(console.count(b"Kernel command line:") == 1, "expected exactly one kernel boot")
    failure = (rb"avc:\s+denied.*(?:bluetooth|mid4x10_hci|vhci|rfkill)|permissive=1|enforcing=0"
               rb"|selinux=permissive|selinux=0|Kernel panic|hci_backend_hidl\.cc:.*assert failed"
               rb"|MID4X10(?:Hci|VHCI): FAIL|Bluetooth AIDL HAL service not declared")
    require(not any(re.search(failure, log) for log in (console, logcat)),
            "HCI failure, denial, disabled enforcement or kernel panic")

    def launch(name):
        starts = list(re.finditer(rb"init: \.\.\. started service '" + re.escape(name)
                                  + rb"' has pid ([1-9]\d*)\b", console))
        require(len(starts) == 1, "missing or repeated " + name.decode())
        start = starts[0].start()
        if transport == "H5":
            # The child can query VINTF before init logs the PID after fork.
            marker = b"init: starting service '" + name + b"'..."
            require(console.count(marker) == 1 and console.index(marker) < start,
                    "missing or ambiguous H5 service start")
            start = console.index(marker)
        return start, starts[0][1]

    server_start, server = launch(HAL)
    client_start, client = launch(CLIENT)
    module = console.find(b"init: Loaded kernel module /lib/modules/" + driver + b".ko\n")
    root = console.find(b"init: Switching root")
    require(0 <= module < root < server_start < client_start and server != client,
            f"wrong {transport} startup order or duplicate PID")
    require(b"init: Service '" + HAL + b"' (pid " not in console, "HCI service stopped")
    exits = re.findall(rb"init: Service 'vendor\.mid4x10-vm-hci' \(pid (\d+)\) ([^\n]*)", console)
    lookups = [(server, b"hal_bluetooth_default", server_start)]
    if controller:
        require(not exits and PROBE not in logcat, "controller stopped or mixed with probe")
        end = len(console)
    else:
        require(len(exits) == 1 and exits[0][0] == client
                and exits[0][1].startswith(b"exited with status 0 oneshot service "),
                "missing or unsuccessful HCI client exit")
        end = console.index(b"init: Service '" + CLIENT + b"' (pid ")
        lookups.append((client, b"vendor_mid4x10_hci", client_start))
    for pid, domain, start in lookups:
        lookup = (b"servicemanager: Caller(pid=" + pid + b",uid=1002,sid=u:r:" + domain
                  + b":s0) Found " + SERVICE + b" in device VINTF manifest.")
        require(lookup in console[start:end], "HCI VINTF lookup missing for " + domain.decode())

    return server, client, client_start, end


def check_h5_client(console):
    console = console.replace(b"\r", b"")
    _, _, start, end = _check_services(console, b"", False, "H5", b"mid4x10_h5_test")
    echo = b"MID4X10: H5 Android reset and ACL echo verified"
    require(console.count(echo) == 1 and echo in console[start:end] and
            b"/lib/modules/hci_vhci.ko" not in console, "missing or ambiguous H5 Android exchange")


def check_h5_android(console):
    """Match the H5 probe and the later framework session on the same guest."""
    log = console.replace(b"\r\n", b"\n")
    check_h5_client(log)
    require(not re.search(rb"VQ0 mismatch|HCI timeout|Cmdline: com\.android\.bluetooth\b"
                          rb"|am_(?:crash|proc_died|anr).*?,com\.android\.bluetooth[,\]]", log),
            "Bluetooth process failed or controller rejected a command")

    def one(pattern):
        hits = list(re.finditer(pattern, log, re.M))
        require(len(hits) == 1, "missing or repeated H5 framework event " + pattern.decode())
        return hits[0]

    run = one(rb"^I/boot_progress_system_run\( *([1-9]\d*)\): \d+$")
    server = rb"\( *" + run[1] + rb"\): "
    start = one(rb"^I/am_proc_start" + server + rb"\[0,([1-9]\d*),1002,com\.android\.bluetooth,"
                rb"bound-service,\{com\.android\.bluetooth/com\.android\.bluetooth\.btservice\.AdapterService\}\]$")
    bound = one(rb"^I/am_proc_bound" + server + rb"\[0," + start[1] + rb",com\.android\.bluetooth\]$")
    lookup = (b"servicemanager: Caller(pid=" + start[1] + b",uid=1002,sid=u:r:bluetooth:s0) Found "
              + SERVICE + b" in device VINTF manifest.")
    mask = one(rb"MID4X10: H5 framework event mask accepted$")
    done = one(rb"^I/UserController *" + server + rb"Finished processing BOOT_COMPLETED for u0$")
    begin = one(rb"^MID4X10-bt-start$")
    end = one(rb"^MID4X10-bt-end$")
    require(log.index(b"init: Service '" + CLIENT + b"' (pid ") < run.start() < start.start() <
            bound.start() < mask.start() < begin.start() < end.start() and
            lookup in log[bound.end():mask.start()] and run.end() < done.start() < begin.start(),
            "H5 application, controller or boot events out of order")
    report = log[begin.end():end.start()]
    require(re.findall(rb"^  State: +(.+)$", report, re.M) == [b"ON"] and
            re.findall(rb"^Bluetooth crashed (.+)$", report, re.M) == [b"0 times"],
            "Bluetooth manager did not report ON with zero crashes")


def check_hci_vm(console, logcat, *, controller=False, android=None):
    controller = controller or android is not None
    logcat = logcat.replace(b"\r\n", b"\n")
    console = console.replace(b"\r", b"")
    server, client, _, _ = _check_services(console, logcat, controller, "VHCI", b"hci_vhci")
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
    if controller:
        expected = [expected[0], (client, b"MID4X10VHCI: controller 0 created for framework")]
        if android == "scan":
            expected.append((client, b"MID4X10VHCI: fixture=ble176 ready"))
        expected.extend((client, b"MID4X10VHCI: command=%04x status=00 bytes=%d" % (op, size))
                        for op, size in LINUX_INIT)
    messages = {message for _, message in expected}
    seen = []
    for line in logcat.splitlines():
        record = re.fullmatch(rb"\S+ +\S+ +(\S+) +(\d+) +\d+ +([A-Z]) +(.+)", line)
        if controller and len(seen) == len(expected):
            break
        if record and (record[4] in messages or record[4].startswith((PROBE, b"MID4X10VHCI: "))):
            require(record[1] == b"1002" and record[3] == b"I", "unexpected HCI UID or priority")
            seen.append((record[2], record[4]))
    require(seen == expected, "missing, repeated, reordered or mismatched HCI records")
    if android is not None:
        check_android(console, logcat, server, client, android)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--h5-on", action="store_true", help="check the SD guest H5 desktop console alone")
    parser.add_argument("--controller", action="store_true", help="check Linux initialization only")
    parser.add_argument("--android", choices=("ble", "on", "scan"),
                        help="also check Android BLE_ON, ON or an app scan, implies --controller")
    parser.add_argument("console", type=Path)
    parser.add_argument("logcat", nargs="?", type=Path)
    args = parser.parse_args()
    if args.h5_on and (args.logcat or args.android or args.controller):
        parser.error("--h5-on takes only a console")
    if not args.h5_on and not args.logcat:
        parser.error("logcat is required for VHCI")
    try:
        if args.h5_on:
            check_h5_android(read_local(args.console, 64 << 20))
            print("PASS Android adapter ON after BOOT_COMPLETED over simulated H5. No physical RF test.")
            raise SystemExit(0)
        check_hci_vm(read_local(args.console, 64 << 20), read_local(args.logcat, 64 << 20),
                     controller=args.controller, android=args.android)
    except (OSError, ValueError) as error:
        parser.error(str(error) if isinstance(error, ValueError) else "cannot read logs")
    if args.android == "scan":
        print("PASS QEMU BLE scan, advertisement callback and HCI scan stop. No physical RF test.")
    elif args.android:
        state = "ON" if args.android == "on" else "BLE_ON"
        print(f"PASS Android adapter {state} via QEMU VHCI. Pairing and hardware unverified.")
    elif args.controller:
        print("PASS Linux VHCI initialization in QEMU (26 commands). Android stack unverified.")
    else:
        print("PASS remote AIDL HCI v1 reset and ACL echo via Linux VHCI in QEMU only")
