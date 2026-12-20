"""Read-only acceptance checks for BatteryService and the authorized USB input."""

import re


def check(run) -> dict[str, bool]:
    """Return independent evidence from the unmodified Android battery service."""
    output = run("dumpsys -t 10 battery")
    has_service = (output or "").splitlines().count("Current Battery Service state:") == 1
    stopped = output is None or "UPDATES STOPPED" in output

    def value(label):
        if output is None:
            return None
        matches = re.findall(r"(?m)^\s*" + re.escape(label) + r":\s*(\S+)\s*$", output)
        return matches[0] if len(matches) == 1 else None

    def number(label, minimum, maximum):
        raw = value(label) or ""
        return bool(re.fullmatch(r"[0-9]{1,4}", raw)) and minimum <= int(raw) <= maximum

    service = has_service and not stopped and value("present") == "true"
    sources = (value("AC powered"), value("USB powered"))
    return {
        "power_battery_service": service,
        "power_battery_level": service and value("scale") == "100" and number("level", 0, 100),
        "power_battery_voltage": service and number("voltage", 2500, 5000),
        "power_external_input": service and "true" in sources and set(sources) <= {"true", "false"},
    }
