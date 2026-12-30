"""Correlate the simulated AXP192, Health HAL and BatteryService in one QEMU serial log."""
import re
import struct

from check_stock import require


# power.h does not expose a temperature or health sensor. BatteryMonitor
# reports zero and UNKNOWN respectively, not a physical temperature reading.
SAMPLE = b"healthd: battery l=97 v=4127 t=0.0 h=1 st=2 c=434000 chg=au"
DISCHARGE_SAMPLE = b"healthd: battery l=56 v=3850 t=0.0 h=1 st=3 c=-251000 chg="
FIELDS = (
    (b"AC powered", b"true"),
    (b"USB powered", b"true"),
    (b"Wireless powered", b"false"),
    (b"Dock powered", b"false"),
    (b"status", b"2"),
    (b"health", b"1"),
    (b"present", b"true"),
    (b"level", b"97"),
    (b"scale", b"100"),
    (b"voltage", b"4127"),
    (b"temperature", b"0"),
    (b"technology", b"Li-ion"),
)


def verify_pmic_snapshots(log, size, *, discharge=False):
    expected = DISCHARGE_SAMPLE if discharge else SAMPLE
    _pmic_reports(log, size, expected, cycle=False)


def _pmic_reports(log, size, expected, *, cycle):
    """Match the AXP192 Health HAL within one Android kernel ring snapshot."""
    require(size > 0 and log and len(log) % (size + 1) == 0, "incomplete Health sample")
    service = rb"init: \.\.\. started service 'vendor\.health-default' has pid ([1-9]\d*)\n"
    caller = (rb"servicemanager: Caller\(pid=([1-9]\d*),uid=1000,sid=u:r:hal_health_default:s0\) "
              rb"Found android\.hardware\.health\.IHealth/default in device VINTF manifest\.\n")
    starts = set(re.findall(service, log))
    require(len(starts) == 1 and set(re.findall(caller, log)) == starts, "missing or inconsistent Health PID")
    require(not re.search(rb"init: (?:Service |Sending SIG\w+ to service )'vendor\.health-default'", log),
            "Health service stopped")
    require(b"healthd: No battery devices found" not in log and b"MID4X10 PMIC write" not in log
            and b"MID4X10 PMIC invalid transfer" not in log and b"mid4x10_power_test.ko" not in log,
            "unexpected PMIC activity or battery source")
    # ARM Linux 7.3.9 prefixes each aligned printk text block with a
    # 30-bit descriptor ID. Text and ID wrap independently. Use one
    # snapshot, and never infer chronology from physical buffer offsets.
    mask = (1 << 30) - 1

    def record_id(match):
        pos = match.start()
        require(pos >= 4 and pos % 4 == 0, "unaligned Health record")
        ident, = struct.unpack_from("<I", sample, pos - 4)
        require(ident <= mask, "invalid Health descriptor")
        return ident

    complete = False
    launches = set()
    events = {}

    def remember(match, event):
        ident = record_id(match)
        require(events.setdefault(ident, event) == event, "inconsistent PMIC record across samples")

    for offset in range(0, len(log), size + 1):
        require(log[offset] == 0, "missing Health sample delimiter")
        sample = log[offset + 1:offset + 1 + size]
        readings = list(re.finditer(rb"healthd: battery [^\n\0]*\n", sample))
        if cycle:
            # printk text can retain digits after the final byte of a record.
            for marker in re.finditer(rb"MID4X10 PMIC cycle (reader [1-9]\d*|unplug|reconnect)\.", sample):
                remember(marker, marker[1])
            for reading in readings:
                remember(reading, reading[0][:-1])
        else:
            require(all(m[0] == expected + b"\n" for m in readings), "unexpected AXP192 Health reading")
        launch = list(re.finditer(service, sample))
        require(len(launch) <= 1, "duplicate Health start")
        if launch:
            first = record_id(launch[0])
            launches.add(first)
            require(len(launches) == 1, "repeated Health service launch")
            lookups = [(record_id(m) - first) & mask for m in re.finditer(caller, sample)]
            for reading in readings:
                distance = (record_id(reading) - first) & mask
                if reading[0] == expected + b"\n" and any(0 < lookup < distance < size // 4 for lookup in lookups):
                    complete = True
    require(complete, "missing ordered Health start, lookup and reading in one sample")

    return launches.pop(), starts.pop(), events


def verify_pmic_cycle(log, size):
    """Match both edges to new reports in the original Health process."""
    first, pid, events = _pmic_reports(log, size, SAMPLE, cycle=True)
    mask = (1 << 30) - 1
    # A repeated snapshot of the first measurement cannot prove reconnect.
    ordered = sorted(((ident - first) & mask, event) for ident, event in events.items())
    require(all(0 < distance < (1 << 29) for distance, _ in ordered), "PMIC event outside Health lifetime")
    steps = []
    for _, event in ordered:
        if event in (SAMPLE, DISCHARGE_SAMPLE) and steps and event == steps[-1]:
            continue
        steps.append(event)
    require(steps == [b"reader " + pid, SAMPLE, b"unplug", DISCHARGE_SAMPLE, b"reconnect", SAMPLE],
            "missing or out-of-order PMIC cycle events")


def verify_sd_health(log: bytes, *, pmic_state=None) -> None:
    """Check a live BatteryService dump against the selected supply source."""
    require(pmic_state in (None, "charge", "discharge"), "unknown desktop PMIC state")
    discharge = pmic_state == "discharge"
    expected = DISCHARGE_SAMPLE if discharge else SAMPLE
    fields = dict(FIELDS)
    if discharge:
        fields.update({b"AC powered": b"false", b"USB powered": b"false", b"status": b"3",
                       b"level": b"56", b"voltage": b"3850"})
    # Do not let an echoed shell command or a partial last line count.
    log = re.sub(rb"\r+\n", b"\n", log)
    timestamp = rb"\[ *\d+\.\d+\] "
    kernel = rb"^" + timestamp

    # mksh can redraw a long logcat command on the serial console while
    # printk emits a VINTF lookup. Only split after terminal backspaces,
    # never on a plain command echo or before a shell success marker.
    log = re.sub(rb"(?<=\x08)(?=" + timestamp + rb"servicemanager: Caller\()", b"\n", log)

    # printk can also land between the tag and priority of a logcat filter.
    # Require the matching tag fragments, then a terminal redraw repeating
    # the complete filter pair. Keep every byte and only add a line break.
    record = timestamp + rb"[^\r\n]*\n"
    split = (rb"^(drmhw" + record + rb"(?:" + record + rb"){0,32}c" + record +
             rb"(?:" + record + rb"){0,8}:D)(?=" + timestamp + rb"servicemanager: Caller\([^\r\n]*\n"
             rb"(?:" + record + rb"){0,8} libEGL:D \r[^\r\n]* drmhwc:D libEGL:D +<\x08)")
    log = re.sub(split, rb"\1\n", log, flags=re.M)

    def one(pattern, label):
        matches = list(re.finditer(pattern + rb"\n", log, re.M))
        require(len(matches) == 1, "expected exactly one " + label)
        return matches[0]

    if pmic_state is None:
        module = one(kernel + rb"init: Loaded kernel module /lib/modules/mid4x10_power_test\.ko",
                     "AXP192 test module load")
    else:
        require(b"mid4x10_power_test.ko" not in log and b"MID4X10 PMIC write" not in log and
                b"MID4X10 PMIC invalid transfer" not in log, "unexpected supply fixture or PMIC transfer")
        options = b"discharge=1" if discharge else b""
        bus = one(kernel + rb"init: Loading module /lib/modules/mid4x10_bus_test\.ko with args '" +
                  options + b"'", "AXP192 bus setup")
        found = one(kernel + rb"axp20x-i2c (\d+-0034): AXP20x variant AXP192 found", "AXP192 detection")
        bound = one(kernel + rb"axp20x-i2c " + found[1] + rb": AXP20X driver loaded", "AXP192 binding")
        loaded = one(kernel + rb"init: Loaded kernel module /lib/modules/mid4x10_bus_test\.ko", "virtual bus")
        module = one(kernel + rb"init: Loaded kernel module /lib/modules/mid4x10_power\.ko", "board monitor")
        require(bus.end() <= found.start() < bound.start() < loaded.start() < module.start(),
                "unexpected AXP192 probe order")
    service = one(kernel + rb"init: \.\.\. started service 'vendor\.health-default' has pid ([1-9]\d*)",
                  "Health service launch")
    require(not re.search(kernel + rb"init: (?:Service |Sending SIG\w+ to service )'vendor\.health-default'",
                          log, re.M), "Health service stopped")
    ready = one(rb"^I/boot_progress_ams_ready\( *([1-9]\d*)\): [1-9]\d*", "AMS ready event")
    require(service[1] != ready[1], "Health and system_server share a PID")

    def lookup(domain, pid):
        # BatteryService and other system_server clients can both query IHealth.
        calls = list(re.finditer(
            kernel + rb"servicemanager: Caller\(pid=([1-9]\d*),uid=(\d+),sid=u:r:" + domain +
            rb":s0\) Found android\.hardware\.health\.IHealth/default in device VINTF manifest\.\n",
            log, re.M))
        require(calls and all(m.groups() == (pid, b"1000") for m in calls),
                "missing or inconsistent IHealth caller " + domain.decode())
        return calls[0]

    hal = lookup(b"hal_health_default", service[1])
    server = lookup(b"system_server", ready[1])
    samples = list(re.finditer(kernel + rb"(healthd: battery [^\n]*)\n", log, re.M))
    require(samples and all(m[1] == expected for m in samples)
            and b"healthd: No battery devices found" not in log, "unexpected healthd battery state")

    if pmic_state is not None:
        for channel in (b"voltage", b"charge", b"discharge"):
            read = one(kernel + rb"MID4X10 PMIC " + channel + rb" read", channel.decode() + " read")
            require(loaded.end() <= read.start() < samples[0].start(), "ADC read outside initial probe")
    require(not re.search(rb"^MID4X10-battery-error$", log, re.M), "battery dump command failed")
    start = one(rb"^MID4X10-battery-start", "battery start marker")
    end = one(rb"^MID4X10-battery-end", "battery end marker")
    stages = (module, service, hal, samples[0], server, ready, start, end)
    require(all(a.end() <= b.start() for a, b in zip(stages, stages[1:])), "unexpected Health event order")
    dump = log[start.end():end.start()].splitlines()
    heading = b"Current Battery Service state:"
    require(dump.count(heading) == 1 and not any(b"UPDATES STOPPED" in line for line in dump),
            "missing or overridden BatteryService report")
    # Ignore AOSP's dynamic broadcast timings and unrelated console records.
    index = dump.index(heading)
    for name, value in fields.items():
        prefix = b"  " + name + b":"
        lines = [i for i, line in enumerate(dump) if line.startswith(prefix)]
        require(len(lines) == 1 and lines[0] > index and dump[lines[0]] == prefix + b" " + value,
                "unexpected BatteryService " + name.decode())
        index = lines[0]


def verify_wakeup_stats(log: bytes, *, power_key=False) -> None:
    """Check current AOSP checkin-format timers, not historical or shell output."""
    lines = re.sub(rb"\r+\n", b"\n", log).split(b"\n")[:-1]
    markers = [b"MID4X10-wakeup-start", b"MID4X10-wakeup-end", b"MID4X10-battery-start"]
    require(all(lines.count(marker) == 1 for marker in markers), "incomplete wakeup statistics")
    start, end, battery = map(lines.index, markers)
    require(start < end < battery, "unexpected wakeup marker order")
    row = re.compile(rb'9,0,l,kwl,"([^"]+)",\d+,\d+,-?\d+,-?\d+')
    expected = [b"ac", b"battery", b"usb"]
    if power_key:
        expected.append(b"gpio-keys")
        fields = re.compile(rb'name="(name|active_count|last_change_ms|max_time_ms|total_time_ms|'
                            rb'active_time_ms|event_count|expire_count|prevent_suspend_time_ms|wakeup_count)"')
        require(not any(b"denied" in line and b"scontext=u:r:system_suspend:s0" in line
                        and b"tcontext=u:object_r:sysfs:s0" in line and fields.search(line)
                        for line in lines), "unlabelled wakeup timer")
    names = [m[1] for line in lines[start + 1:end] if (m := row.fullmatch(line)) and m[1] in expected]
    require(sorted(names) == sorted(expected), "missing or duplicate wakeup timer")
    require(not any(b"denied" in line and b"scontext=u:r:system_suspend:s0" in line
                    and (b"tcontext=u:object_r:sysfs_batteryinfo:s0" in line
                         or b"tcontext=u:object_r:sysfs_wakeup:s0" in line) for line in lines),
            "system_suspend denied access to power supply statistics")
