"""One private ARM VM console followed by logcat files (all buffers, uid, oldest first).

Exit 0 = wlan0 station ready in this observation, 2 = incomplete or failed.
No proof of IP, internet access, or tablet hardware. Never print log payloads.
"""
import argparse
from pathlib import Path
import re

from check_stock import read_local

SUPPLICANT = re.compile(rb"init: \.\.\. started service 'wpa_supplicant' has pid ([1-9]\d*)\b")
STAMP = rb"^\d\d-\d\d \d\d:\d\d:\d\d\.\d+ +"
IFACE = rb"Iface:\{Name=wlan0,Id="
CONNECT = b"Successfully switched to connectivity mode on iface="
VENDOR = b"Initializing SupplicantStaIfaceHal using AIDL Vendor implementation."


def analyze(console, log):
    checks = {
        "one_enforcing_boot": (console.count(b"Kernel command line:") == 1
                               and b"init: Loading SELinux policy" in console
                               and not re.search(rb"permissive=1|enforcing=0|selinux=permissive|Kernel panic", console)),
        "hwsim": b"init: Loaded kernel module /lib/modules/mac80211_hwsim.ko" in console,
        "vendor_rc": b"init: Parsing file /vendor/etc/init/mid4x10-wifi.rc..." in console,
    }
    starts = SUPPLICANT.findall(console)
    checks["supplicant_started_no_exit"] = len(starts) == 1 and not re.search(
        rb"init: (?:Service |Sending SIG\w+ to service )'wpa_supplicant' \(pid ", console)
    servers = re.findall(STAMP + rb"(?:root|0) +\d+ +\d+ I Zygote +: System server process "
                         rb"([1-9]\d*) has been created\b", log, re.M)
    checks["one_system_server"] = len(servers) == 1 and not re.search(
        rb"FATAL EXCEPTION IN SYSTEM PROCESS|system_server_crash", log)
    if not checks["one_system_server"]:
        return checks
    prefix = STAMP + rb"1000 +" + servers[0] + rb" +\d+ I "
    rows = re.findall(prefix + rb"(WifiNative|SupplicantStaIfaceHal|Nl80211Native) *: ([^\r\n]*)", log, re.M)
    checks["vendor_aidl"] = (b"SupplicantStaIfaceHal", VENDOR) in rows
    checks["direct_nl80211"] = (b"Nl80211Native", b"useWificond: false") in rows
    states = [line for tag, line in rows if tag == b"Nl80211Native" and line.startswith(b"Initialization status:")]
    checks["netlink_ready"] = states[-1:] == [b"Initialization status: true"]
    native = [text for tag, text in rows if tag == b"WifiNative"]
    create = b"Vendor Hal not supported, ignoring createStaIface."
    checks["vendor_hal_bypassed"] = native.count(create) == 1
    native = native[native.index(create) + 1:] if checks["vendor_hal_bypassed"] else []
    scans = [(n, match[1]) for n, line in enumerate(native) if
             (match := re.fullmatch(b"Successfully setup " + IFACE + rb"(\d+),Type=STA_SCAN\}", line))]
    checks["scan_mode"] = len(scans) == 1
    if checks["scan_mode"]:
        index, ident = scans[0]
        iface = IFACE + ident + rb",Type=STA_(?:SCAN|CONNECTIVITY)\}"
        changes = [m[1] for line in native if (m := re.fullmatch(
            b"Interface state changed on " + iface + rb", isUp=(true|false)", line))]
        checks["wlan0_up"] = changes[-1:] == [b"true"]
        target = CONNECT + b"Iface:{Name=wlan0,Id=" + ident + b",Type=STA_CONNECTIVITY}"
        checks["sta_connectivity"] = target in native[index + 1:] and not any(
            re.search(rb"(?:torn down |switched to scan mode on iface=)" + iface, line)
            for line in native[index + 1:])
    return checks


def association(console, log):
    """Last observed supplicant link event. Does not imply DHCP or connectivity."""
    starts = SUPPLICANT.findall(console)
    if len(starts) != 1:
        return False
    events = re.findall(STAMP + rb"(?:wifi|1010) +" + starts[0] + rb" +\d+ I wpa_supplicant: "
                        rb"wlan0: CTRL-EVENT-(CONNECTED|DISCONNECTED) ", log, re.M)
    return events[-1:] == [b"CONNECTED"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("console", type=Path)
    parser.add_argument("logcat", nargs="+", type=Path)
    parser.add_argument("--associated", action="store_true", help="also require a live supplicant link event")
    args = parser.parse_args()
    console = read_local(args.console, 64 << 20)
    log = b"\n".join(read_local(p, 8 << 20) for p in args.logcat)
    checks = analyze(console, log)
    print("Confirmed:", ", ".join(key for key in checks if checks[key]) or "-")
    print("Missing or failed:", ", ".join(key for key in checks if not checks[key]) or "-")
    if not all(checks.values()):
        raise SystemExit(2)
    connected = association(console, log)
    print("Station ready. Association event:", connected)
    if args.associated and not connected:
        raise SystemExit(2)
