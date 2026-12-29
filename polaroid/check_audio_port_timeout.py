"""Measure a listAudioPorts timeout or a continuous WebView first-frame interval."""
import argparse
import json
from pathlib import Path
import re

from check_stock import read_local, require


def one(pattern, text, label):
    matches = list(re.finditer(pattern, text, re.M))
    require(len(matches) == 1, "expected exactly one " + label)
    return matches[0]


def first_frame_report(data):
    """Measure service continuity only. FRAME_FIRST does not verify window pixels."""
    from check_framework_boot import service_pid
    from tee_image import verify_audio

    verify_audio(data)
    pid = service_pid(data, b"audioserver").decode()
    text = data.decode(errors="replace").replace("\r", "")
    require("TimeCheck timeout for IAudio" not in text and
            not re.search(r"Fatal signal .*\(audioserver\)", text), "audio failure during guest run")
    window = one(r"^MID4X10-window-end$", text, "final window")
    pattern = r"^\d\d-\d\d \d\d:\d\d:\d\d\.\d+ +(\d+) +(\d+) +(\d+) I MidWebVideo: "
    events = [one(pattern + label + "$", text, label)
              for label in ("START", r"PROVIDER com\.android\.webview", "VP9_READY", "FRAME_FIRST")]
    require(window.end() < events[0].start() and
            all(a.end() < b.start() and a.groups() == b.groups() for a, b in zip(events, events[1:]))
            and events[0][2] == events[0][3], "wrong video process or event order")
    interval = text[events[1].end():events[-1].start()]
    call = one(r"^I/AudioPolicyInterfaceImpl\( *(\d+)\): MidPorts tid=(\d+) ", interval, "port query")
    require(call[1] == pid, "query from different audioserver")
    return counters(interval, pid, call[2])


def report(data):
    text = data.decode(errors="replace").replace("\r", "")
    window = one(r"^MID4X10-window-end$", text, "final window")
    provider = one(r"^\d\d-\d\d [\d:.]+ +\d+ +\d+ +\d+ I MidWebVideo: PROVIDER com\.android\.webview$",
                   text, "WebView provider")
    timeout = one(r"^F/TimeCheck\( *(\d+)\): TimeCheck timeout for IAudioPolicyService::listAudioPorts "
                  r"scheduled [\d:.]+ on thread (\d+)$", text, "listAudioPorts timeout")
    pid, tid = timeout.groups()
    require(window.end() < provider.start() < timeout.start(), "wrong observation order")
    abort = re.search(r"^F/libc +\( *" + pid + r"\): Fatal signal 6 \(SIGABRT\).* in tid " + tid
                      + r" \([^()]+\), pid " + pid + r" \(audioserver\)$", text[timeout.end():], re.M)
    require(abort, "missing matching audioserver abort")

    # The same Binder thread can also query ports much earlier during boot.
    return counters(text[provider.end():timeout.start()], pid, tid)


def counters(interval, pid, tid):
    prefix = r"^I/AudioPolicyInterfaceImpl\( *" + pid + r"\): MidPorts"
    stamps = r" tid=" + tid + r" start=(\d+) wall=(\d+,\d+,\d+,\d+) cpu=(\d+,\d+,\d+,\d+) major="
    total = one(prefix + stamps + r"(\d+) switches=\d+,\d+$", interval, "aggregate")
    tail = one(prefix + "Tail" + stamps + r"(\d+,\d+,\d+,\d+)$", interval, "breakdown")
    require(total.end() < tail.start() and total[1] == tail[1], "unpaired audio port measurements")

    def values(field):
        return list(map(int, field.split(",")))

    wall, cpu = values(total[2]), values(total[3])
    parts, work, faults = map(values, tail.groups()[1:])
    require(sum(parts) == wall[3] and sum(work) == cpu[3] and sum(faults) <= int(total[4]),
            "inconsistent audio port counters")
    result = {"wall_us": sum(wall), "cpu_us": sum(cpu), "major_faults": int(total[4]),
              "manager_wall_us": wall[2], "manager_cpu_us": cpu[2],
              "conversion_wall_us": parts[3], "conversion_cpu_us": work[3],
              "conversion_major_faults": faults[3]}
    wait = prefix + "Wait" + r" tid=" + tid + " "
    if re.search(wait, interval, re.M):
        record = one(wait + r"start=(\d+) ns=(\d+(?:,\d+){6})$", interval, "runnable delay")
        require(record.start() > tail.end() and record[1] == total[1], "unpaired runnable delay")
        delays = values(record[2])
        result.update(wait_ns=sum(delays), manager_wait_ns=delays[2], conversion_wait_ns=delays[6])
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("guest", type=Path)
    parser.add_argument("--through-first-frame", action="store_true",
                        help="require uninterrupted audio services and one query before FRAME_FIRST")
    args = parser.parse_args()
    measure = first_frame_report if args.through_first_frame else report
    print(json.dumps(measure(read_local(args.guest, 128 << 20)), indent=2))
