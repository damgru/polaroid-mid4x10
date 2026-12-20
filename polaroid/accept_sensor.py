"""SensorList::dump registration evidence, excluding client and event history."""
import re


def check(run) -> dict[str, bool]:
    output = run("dumpsys -t 10 sensorservice | grep -E '^[[:space:]]*0x[0-9a-f]+[)] +STK8312 '")
    entry = re.compile(r"\s*0x[0-9a-f]{8}\) +STK8312 +\| +Sensortek +\| ver: 1 \| type: +"
                       r"([^ ]+) \| perm: .+ \| flags: 0x[0-9a-f]{8}")
    types = [m[1] for line in (output or "").splitlines() if (m := entry.fullmatch(line))]
    return {
        "sensor_stk8312_enumerated": len(types) == 1,
        "sensor_stk8312_accelerometer": types == ["android.sensor.accelerometer(1)"],
    }
