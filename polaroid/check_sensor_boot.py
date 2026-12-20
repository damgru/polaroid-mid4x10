"""Check ARM VM sensor discovery and queue access diagnostics, not samples."""
import argparse
from pathlib import Path
import re

from check_stock import read_local, require


def check_sensor_boot(console):
    data = console.replace(b"\r", b"")
    require(data.count(b"Kernel command line:") == 1, "expected one kernel boot")
    require(not re.search(rb"permissive=1|enforcing=0|selinux=permissive|Kernel panic", data),
            "permissive or failed boot")
    require(not re.search(rb"avc:\s+denied.*(?:hal_sensors_default|memfd_file|MessageQueue|"
                          rb"4[Dd]6573736167655175657565)", data), "sensor or queue denial")
    require(data.count(b"init: ... started service 'vendor.sensors-mid4x10' has pid ") == 1,
            "expected one sensor service launch")
    require(not re.search(rb"init: (?:Service |Sending SIG\w+ to service )'vendor.sensors-mid4x10'", data),
            "sensor service stopped")
    require(re.findall(rb"SELinux: +policy capability memfd_class=(\d+)", data) == [b"1"],
            "expected one enabled memfd_class policy")
    server = rb"servicemanager: Caller\(pid=([1-9]\d*),uid=1000,sid=u:r:"
    device = rb":s0\) Found android\.hardware\.sensors\.ISensors/default in device VINTF manifest\."
    manager = (rb"system_server:s0\) Found android\.frameworks\.sensorservice\.ISensorManager/default "
               rb"in framework VINTF manifest\.")
    position = data.index(b"Kernel command line:")
    pids = []
    for pattern in (rb"init: Loading SELinux policy", rb"SELinux: +policy capability memfd_class=1",
                    rb"init: \.\.\. started service 'vendor.sensors-mid4x10' has pid ([1-9]\d*)",
                    server + b"hal_sensors_default" + device, server + b"system_server" + device,
                    server + manager, rb"init: processing action \(sys.boot_completed=1\)"):
        match = re.compile(pattern).search(data, position)
        require(match, "incomplete sensor discovery or boot sequence")
        pids.extend(match.groups())
        position = match.end()
    require(pids[0] == pids[1] and pids[2] == pids[3] and pids[0] != pids[2],
            "inconsistent sensor service or system server PID")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("console", type=Path)
    try:
        check_sensor_boot(read_local(parser.parse_args().console, 64 << 20))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print("Sensor lookups with memfd_class enabled and no observed queue denials. Samples unverified.")
