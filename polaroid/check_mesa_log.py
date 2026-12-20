"""Diagnose Mesa client messages during one QEMU boot, independently of the full VKMS check."""
import argparse
from pathlib import Path
import re

from check_framework_boot import service_pid
from check_stock import read_local, require


STAMP = rb"^\d\d-\d\d \d\d:\d\d:\d\d\.\d+ +"


def diagnostics(console, log):
    require(console.count(b"Kernel command line:") == 1 and b"init: Loading SELinux policy" in console
            and not re.search(rb"permissive=1|enforcing=0|selinux=permissive|Kernel panic", console),
            "expected one enforcing guest boot")
    sf = service_pid(console, b"surfaceflinger")
    starts = re.findall(rb"init: \.\.\. started service 'bootanim' has pid (\d+)\b", console)
    exits = re.findall(rb"init: Service 'bootanim' \(pid (\d+)\) exited with status 0 ", console)
    require(len(starts) == 1 and starts == exits and
            console.index(b"init: ... started service 'bootanim'") < console.index(b"init: Service 'bootanim'"),
            "missing clean bootanim exit")
    servers = re.findall(STAMP + rb"(?:root|0) +\d+ +\d+ I Zygote +: System server process "
                         rb"([1-9]\d*) has been created\b", log, re.M)
    require(len(servers) == 1 and len({servers[0], sf, starts[0]}) == 3, "missing or reused process identity")
    flinger = STAMP + rb"1000 +" + sf + rb" +\d+ I "
    animation = STAMP + rb"1003 +" + starts[0] + rb" +\d+ D BootAnimation: BootAnimationShownTiming "
    end = 0
    for event in (flinger + rb"SurfaceFlinger: vendor +: Mesa",
                  flinger + rb"SurfaceFlinger: renderer +: softpipe",
                  animation + rb"start time: \d+ms", animation + rb"End time: \d+ms",
                  flinger + rb"sf_stop_bootanim: \d+",
                  STAMP + rb"1000 +" + servers[0] + rb" +\d+ I wm_boot_animation_done: \d+"):
        found = re.compile(event + rb"\r?$", re.M).search(log, end)
        require(found, "missing or misordered Softpipe startup and animation evidence")
        end = found.end()

    return {
        "Mesa property denials": log.count(b'Access denied finding property "vendor.mesa.'),
        "minigbm property denials": log.count(b'Access denied finding property "vendor.minigbm.debug"'),
        "bootanim GL errors": len(re.findall(STAMP + rb"1003 +" + starts[0]
                                             + rb" +\d+ E Mesa +: GL_", log, re.M)),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("console", type=Path)
    parser.add_argument("logs", nargs="+", type=Path, help="complete uid logcat rotations, oldest first")
    args = parser.parse_args()
    try:
        counts = diagnostics(read_local(args.console, 64 << 20),
                             b"\n".join(read_local(path, 8 << 20) for path in args.logs))
    except (OSError, ValueError) as error:
        parser.error(str(error))
    for label, count in counts.items():
        print(f"{label}: {count}")
    raise SystemExit(1 if any(counts.values()) else 0)
