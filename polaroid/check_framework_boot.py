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


def check_framework_boot(console, logcat, *, first_boot=False):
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
    if first_boot:
        start = re.search(prefix + rb"1000 +" + server + rb" +" + server +
                          rb" I ArtService: Dexopting [1-9]\d* packages with reason=first-boot\b",
                          logcat[offset:], re.MULTILINE)
        require(start, "missing first-boot dexopt batch")
        # ART reports per-container results on system_server worker threads.
        result = prefix + rb"1000 +" + server + rb" +[1-9]\d* I ArtService: Dexopt result: "
        require(re.search(result + rb"\[packageName = [\w.]+\] DexContainerFileDexoptResult\{"
                          rb"[^\n]*?, primaryAbi=true, abi=armeabi-v7a, actualCompilerFilter=verify, "
                          rb"status=PERFORMED, dex2oatWallTimeMillis=[1-9]\d*,",
                          logcat[offset + start.end():], re.MULTILINE),
                "missing completed ARMv7 package verification")
    require(not re.search(rb"FATAL EXCEPTION IN SYSTEM PROCESS|system_server_crash|"
                          rb"Failed to create service com\.android\.server\.power\.hint\.HintManagerService|"
                          rb"Sending signal\. PID: " + server + rb" SIG: 9\b", logcat),
            "system_server failure in observation")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("console", type=Path)
    parser.add_argument("logcat", nargs="+", type=Path, help="private logcat files, oldest first")
    parser.add_argument("--first-boot", action="store_true",
                        help="also check display readiness and at least one ARMv7 dexopt result")
    args = parser.parse_args()
    check_framework_boot(read_local(args.console, 64 << 20),
                         b"\n".join(read_local(path, 8 << 20) for path in args.logcat), first_boot=args.first_boot)
    if args.first_boot:
        print("Display setup reached. ART verified at least one ARMv7 package during first boot.")
    print("SystemServer reached RoleManager after HintManager. Framework boot completion unverified.")
