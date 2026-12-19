"""Check the first Android graphics HAL manifest lookups on a VKMS guest."""
import argparse
from pathlib import Path
import re

from check_stock import read_local, require


HALS = (
    (b"vendor.graphics.allocator", b"allocator", b"allocator.IAllocator"),
    (b"vendor.hwcomposer-3", b"composer", b"composer3.IComposer"),
)


def check_graphics_boot(log):
    log = log.replace(b"\r", b"")
    require(log.count(b"Kernel command line:") == 1, "expected one boot")
    policy = log.find(b"init: Loading SELinux policy")
    require(policy > 0 and b"[drm] Initialized vkms " in log[:policy],
            "missing VKMS or policy load")
    require(not re.search(rb"avc:\s+denied|permissive=1|enforcing=0|selinux=permissive|Kernel panic", log),
            "denial, permissive mode or kernel panic")
    pids = set()
    for name, role, interface in (*HALS, (b"surfaceflinger", None, None)):
        service = rb"service '" + re.escape(name) + rb"'"
        launches = list(re.finditer(rb"init: \.\.\. started " + service + rb" has pid ([1-9]\d*)\b", log))
        require(len(launches) == 1, f"expected one {name.decode()} launch")
        launch = launches[0]
        require(policy < launch.start(), "service start before policy load")
        pid = launch[1]
        require(pid not in pids, "reused service PID")
        pids.add(pid)
        require(not re.search(rb"init: (?:Service |Sending SIG\w+ to service )'" + re.escape(name)
                              + rb"' \(pid ", log), f"{name.decode()} stopped")
        if role:
            lookup = (b"servicemanager: Caller(pid=" + pid + b",uid=1000,sid=u:r:hal_graphics_"
                      + role + b"_default:s0) Found android.hardware.graphics." + interface
                      + b"/default in device VINTF manifest.")
            require(lookup in log[launch.end():], f"missing {role.decode()} VINTF lookup")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("console", type=Path)
    args = parser.parse_args()
    check_graphics_boot(read_local(args.console, 64 << 20))
    print("Both HAL manifest lookups and SurfaceFlinger launch observed. No frame verified.")
