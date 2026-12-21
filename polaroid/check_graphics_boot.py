"""Check the first Android graphics HAL manifest lookups on a VKMS guest."""
import argparse
from pathlib import Path
import re

from check_stock import read_local, require


HALS = (
    (b"vendor.graphics.allocator", b"allocator", b"allocator.IAllocator"),
    (b"vendor.hwcomposer-3", b"composer", b"composer3.IComposer"),
)


def check_services(log, policy, *, require_composer):
    """Match service launches and VINTF lookups within a single guest boot."""
    pids = set()
    checkpoint = policy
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
        else:
            lookup = (b"servicemanager: Caller(pid=" + pid + b",uid=1000,sid=u:r:surfaceflinger:s0) Found "
                      b"android.hardware.graphics.composer3.IComposer/default in device VINTF manifest.")
        if role or require_composer:
            position = log.find(lookup, launch.end())
            require(position >= 0, f"missing {name.decode()} VINTF lookup")
            checkpoint = max(checkpoint, position + len(lookup))
    return checkpoint


def check_graphics_boot(log, *, frames=False, after_bootanim=False):
    frames = frames or after_bootanim
    log = log.replace(b"\r", b"")
    require(log.count(b"Kernel command line:") == 1, "expected one boot")
    policy = log.find(b"init: Loading SELinux policy")
    require(policy > 0 and b"[drm] Initialized vkms " in log[:policy],
            "missing VKMS or policy load")
    require(not re.search(rb"avc:\s+denied|permissive=1|enforcing=0|selinux=permissive|Kernel panic", log),
            "denial, permissive mode or kernel panic")
    checkpoint = check_services(log, policy, require_composer=frames)
    if frames:
        pattern = re.compile(rb"MID4X10 VKMS 1024x600 planes=[1-9]\d* varied=1 crc=([0-9a-f]{8})$", re.MULTILINE)
        samples = set(pattern.findall(log, checkpoint))
        require(len(samples) >= 2, "expected two different nonuniform VKMS frame checksums")
        if after_bootanim:
            starts = re.findall(rb"init: \.\.\. started service 'bootanim' has pid ([1-9]\d*)\b", log)
            exits = list(re.finditer(rb"init: Service 'bootanim' \(pid (\d+)\) exited with status 0 ", log))
            require(len(starts) == len(exits) == 1 and starts[0] == exits[0][1],
                    "expected one successful boot animation exit")
            end = exits[0].start()
            start = log.index(b"init: ... started service 'bootanim' has pid ")
            require(start < end and checkpoint < end, "misordered boot animation exit")
            before = set(pattern.findall(log, checkpoint, end))
            after = set(pattern.findall(log, exits[0].end()))
            require(before and after - before, "no new nonuniform frame after boot animation")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("console", type=Path)
    parser.add_argument("--frames", action="store_true", help="require changing 1024x600 VKMS output")
    parser.add_argument("--after-bootanim", action="store_true", help="also require a new frame after bootanim exits")
    args = parser.parse_args()
    check_graphics_boot(read_local(args.console, 64 << 20), frames=args.frames, after_bootanim=args.after_bootanim)
    if args.after_bootanim:
        print("New nonuniform VKMS output after boot animation. Window identity unchecked.")
    elif args.frames:
        print("Changing 1024x600 VKMS output after SurfaceFlinger composer lookup. Physical display unchecked.")
    else:
        print("Both HAL manifest lookups and SurfaceFlinger launch observed. No frame verified.")
