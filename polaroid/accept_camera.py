"""Check Android CameraProviderManager static device rows, excluding client history."""
import re


def check(run) -> dict[str, bool]:
    output = run("dumpsys -t 15 media.camera | grep -E '^(== Camera HAL device |    Facing: )'")
    header = re.compile(r"== Camera HAL device device@\d+\.\d+/internal/([0-9]+) "
                        r"\(v\d+\.\d+\) static information: ==")
    devices = {}
    current = None
    for line in (output or "").splitlines():
        if line.startswith("== Camera HAL device "):
            match = header.fullmatch(line)
            current = match[1] if match else None
            if current is not None:
                devices.setdefault(current, []).append([])
        elif current is not None and line.startswith("    Facing: "):
            devices[current][-1].append(line.removeprefix("    Facing: "))
    # Duplicate IDs or conflicting descriptions are not positive evidence.
    front = [["Front"]] in devices.values()
    rear = [["Back"]] in devices.values()
    return {
        "camera_front_enumerated": front,
        "camera_rear_enumerated": rear,
        "camera_distinct_front_rear": front and rear,
    }
