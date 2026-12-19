"""Verify the Android 17 ARM32 Tethering loader and netd startup sequence."""
import argparse
from pathlib import Path
import re

from check_stock import read_local, require


def check_network_boot(log, *, loader_only=False, self_test_only=False):
    require(not (loader_only and self_test_only), "choose a single checkpoint")
    log = log.replace(b"\r", b"")
    position = 0

    def expect(pattern, message):
        nonlocal position
        match = re.compile(pattern).search(log, position)
        require(match, message)
        position = match.end()
        return match

    def start(name):
        service = rb"init: \.\.\. started service '" + name + rb"' has pid (\d+)\b"
        require(len(re.findall(service, log)) == 1, f"expected one {name.decode()} start")
        return expect(service, f"{name.decode()} started out of order")[1]

    def success(name, pid):
        expect(rb"init: Service '" + name + rb"' \(pid " + pid + rb"\) exited with status 0 waiting\b",
               f"{name.decode()} did not exit successfully")

    expect(rb"init: processing action \(load-bpf-programs\) from \(/system/etc/init/netbpfload\.rc:",
           "missing platform load-bpf-programs action")
    loader = start(b"bpfloader")
    expect(rb"NetBpfLoad: /apex/com\.android\.tethering/bin/netbpfload api:37/\d+ "
           rb"kver:703[0-9a-f]+ \(32-on-arm32:4k\)", "expected ARM32 Android 17 APEX loader")
    expect(rb"NetBpfLoad: Experimental MID4X10 ARMv7 networking\n", "missing MID4X10 loader")
    for obj in ("offload", "test", "clatd", "dscpPolicy", "netd"):
        expect(rb"NetBpfLoad: Loaded object: /apex/com\.android\.tethering/etc/bpf/mainline/"
               + obj.encode() + rb"\.o, libbpf: [01]\b", f"missing loaded Tethering object {obj}")
    expect(rb"NetBpfLoad: success\.\n", "missing bpf.progs_loaded publication")
    success(b"bpfloader", loader)
    if not loader_only:
        probe = start(b"netd1shot")
        success(b"netd1shot", probe)
        require(probe != loader, "service PID reused")
    if not (loader_only or self_test_only):
        daemon = start(b"netd")
        require(len({loader, probe, daemon}) == 3, "service PID reused")
    for failure in (b"reboot,bpfloader-failed", b"reboot,netd1shot-fail", b"disabling mainline use of eBPF",
                    b"CRITICAL FAILURE LOADING BPF PROGRAMS", b"MID4X10 BPF map ABI check failed",
                    b"avc: denied", b"avc:  denied", b"permissive=1"):
        require(failure not in log[:position], "network startup error: " + failure.decode())


def check_first_registration(console, logcat):
    """Match the first netd PID, even if a later service restart killed it."""
    launch = re.search(rb"init: \.\.\. started service 'netd' has pid (\d+)\b", console)
    require(launch, "missing netd launch")
    check_network_boot(console[:launch.end()])
    pid = launch[1]
    prefix = rb"(?m)^\S+ +\S+ +(?:root|0) +" + pid + rb" +" + pid + rb" I netd +: "
    messages = re.findall(prefix + rb"([^\r\n]+)", logcat)
    stages = iter(messages)
    for pattern in (rb"netd starting", rb"libnetd_updatable_init success",
                    rb"Registering NetdNativeService: \d+us", rb"Registering MDnsService: \d+us",
                    rb"Netd started in \d+us"):
        require(any(re.fullmatch(pattern, line) for line in stages), "missing netd stage: " + pattern.decode())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("console", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--self-test-only", action="store_true", help="stop checks at successful netd1shot exit")
    mode.add_argument("--loader-only", action="store_true", help="stop checks at successful bpfloader exit")
    mode.add_argument("--first-registration", type=Path, metavar="LOGCAT",
                      help="verify initial daemon registration even if it later restarted")
    args = parser.parse_args()
    if args.first_registration:
        check_first_registration(read_local(args.console, 64 << 20), read_local(args.first_registration, 64 << 20))
        print("First netd registration passed. Later restarts and connectivity are unchecked.")
        raise SystemExit(0)
    check_network_boot(read_local(args.console, 64 << 20), loader_only=args.loader_only,
                       self_test_only=args.self_test_only)
    if args.loader_only:
        print("Tethering objects and BPF publication passed. netd and other platform probes are unchecked.")
    elif args.self_test_only:
        print("BPF publication and netd1shot passed. Daemon launch and connectivity remain unchecked.")
    else:
        print("BPF publication and netd self-test passed. Daemon readiness and connectivity remain unverified.")
