#!/usr/bin/env python3
"""Exercise two simulated radios in diskless QEMU without an uplink."""
import argparse
from pathlib import Path
import re
import subprocess
import tempfile

if __package__:
    from .smoke import smoke
else:
    from smoke import smoke

SOURCE = Path(__file__).resolve().with_name("wifi")


def check_link(log):
    for marker in (b"wlan0: AP-ENABLED", b"wlan0: AP-STA-CONNECTED",
                   b"wlan1: CTRL-EVENT-CONNECTED", b"Separate network namespaces verified",
                   b"IPv4 UDP verified sta-to-ap from 192.0.2.2:3126",
                   b"IPv4 UDP verified ap-to-sta from 192.0.2.1:3126",
                   b"PASS hwsim", b"Android child exited cleanly"):
        if marker not in (log.splitlines() if marker.startswith(b"IPv4 UDP") else log):
            raise ValueError(f"Missing guest confirmation: {marker.decode()}")
    # Confirm the complete exchange on wlan0 plus both parsed client replies.
    ap = b"dnsmasq-dhcp: DHCP"
    previous = -1
    for marker in (ap + b"DISCOVER(wlan0) ", ap + b"OFFER(wlan0) 192.0.2.2 ",
                   ap + b"REQUEST(wlan0) 192.0.2.2 ", ap + b"ACK(wlan0) 192.0.2.2 "):
        previous = log.find(marker, previous + 1)
        if previous == -1:
            raise ValueError(f"Missing DHCP event: {marker.decode()}")
    for kind in (b"OFFER", b"ACK"):
        if b"DHCP " + kind + b" 192.0.2.2 from 192.0.2.1 lease 3600s" not in log.splitlines():
            raise ValueError("Unexpected DHCP lease")
    sent = re.findall(rb"RX verified station-to-access-point-(\d+) via (\d+)", log)
    received = re.findall(rb"RX verified access-point-to-station-(\d+) via (\d+)", log)
    # Interface numbers are scoped to a namespace and may coincide.
    if not received or not any(seq == received[-1][0] for seq, _ in sent):
        raise ValueError("Missing matching payloads on distinct interfaces")


def run(product, kernel, work):
    system = product / "system"
    files = [(name, 0o40755, b"") for name in ("system", "system/bin", "system/lib", "linkerconfig")]
    files.append(("linkerconfig/ld.config.txt", 0o100644,
                  b"dir.probe = /system/bin\n[probe]\nnamespace.default.isolated = true\n"
                  b"namespace.default.search.paths = /system/lib\n"))
    for name in ("libc", "libm", "libdl", "libnl", "libc++", "libbase", "liblog", "libcutils"):
        lib = system / "lib"
        if name in ("libc", "libm", "libdl"):
            lib /= "bootstrap"
        files.append((f"system/lib/{name}.so", 0o100644, (lib / f"{name}.so").read_bytes()))
    for name, path in (("dnsmasq", system / "bin/dnsmasq"), ("probe", work / "probe"),
                       ("wpa", work / "src/wpa_supplicant/wpa_supplicant"),
                       ("linker", system / "bin/bootstrap/linker")):
        files.append(("system/bin/" + name, 0o100755, path.read_bytes()))
    for path in (kernel / "lib/crypto/libarc4.ko", kernel / "net/mac80211/mac80211.ko",
                 kernel / "drivers/net/wireless/virtual/mac80211_hwsim.ko",
                 SOURCE / "ap.conf", SOURCE / "sta.conf"):
        files.append((path.name, 0o100400, path.read_bytes()))
    log = smoke(kernel / "arch/arm/boot/zImage", True, thumb=True, first_stage=True, extra=files)
    check_link(log)
    print("Open Wi-Fi association, DHCP lease and bidirectional frames and IPv4 UDP verified in QEMU.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("aosp", "out", "product", "kernel"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        subprocess.run(["bash", SOURCE / "build.sh", args.aosp.resolve(), args.out.resolve(),
                        args.product.resolve()], cwd=directory, check=True)
        run(args.product, args.kernel, Path(directory))
