"""Report only relative times and event names from an SD guest storage trace."""
import argparse
import json
from pathlib import Path
import re


LINE = re.compile(rb" *([0-9]+)\.([0-9]{3}) +([0-9]+) +([0-9]+) [VDIEW] ([\w-]+) *: (.*)")
SPOOLER_START = re.compile(rb"\[0,\d+,\d+,com\.android\.printspooler,bound-service,.*\]")
ROTATION_WAIT = re.compile(
    rb"\[system_server,1,ActivityManager:procStart,([0-9]+),ActivityTaskManagerService\.java,\d+,"
    rb"void com\.android\.server\.wm\.ActivityTaskManagerService\$LocalService\.onProcessMapped"
    rb"\(int, com\.android\.server\.wm\.WindowProcessController\),WindowManagerService\.java,\d+,"
    rb"void com\.android\.server\.wm\.WindowManagerService\.updateRotationUnchecked\(boolean, boolean\),\d+\]"
)
# These messages also occur in other processes. Require the exact user 0
# process bound by ActivityManager and its main thread.
PROVIDER_PHASES = {
    (b"MediaProvider", b"Media cold app"): "media-app",
    (b"MediaProvider", b"Media cold jni"): "media-jni-loaded",
    (b"MediaProvider", b"Media cold class"): "media-class",
    (b"MediaProvider", b"Media cold instance"): "media-instance",
    (b"MediaProvider", b"Media cold ready"): "media-app-ready",
    (b"MediaProvider", b"Attached media from com.android.providers.media.module"): "provider-attach",
    (b"PickerSyncController", b"Cloud-Media-in-Photo-Picker feature is disabled during "
     b"PickerSyncController construction."): "picker-local",
    (b"MediaProvider", b"attachVolume() called for internal with state:null"): "internal-attach",
}
STARTUP_PHASES = ("services", "scanner", "databases", "picker", "helpers", "volumes", "appops", "finish")
STARTUP_TIMES = re.compile(b"Provider startup us" + b"".join(
    b" " + key.encode() + rb"=(\d{1,12})" for key in STARTUP_PHASES))
# Only these phases may run off the bound provider's main thread.
WORK_PHASES = {
    (b"WorkManagerInitializer", b"Work manager not initialised. Attempting to initialise."): "work-init",
    (b"WorkManagerInitializer", b"Using custom thread executor for WorkManager."): "work-executor",
    (b"WM-Schedulers", b"Created SystemJobScheduler and enabled SystemJobService"): "work-scheduler",
}
LEVELDB = {
    (b"FuseDaemon", b"Leveldb connection established for :" + db): "leveldb-" + db.decode()
    for db in (b"internal", b"external_primary", b"ownership")
}
STORE_TIMES = re.compile(
    rb"Leveldb connection (?:cpu|sync) us internal=(\d{1,12}) external=(\d{1,12}) ownership=(\d{1,12})"
)
OPEN_TIMES = re.compile(
    rb"Leveldb connection timing us batch=(\d{1,12}) internal=(\d{1,12}) "
    rb"external=(\d{1,12}) ownership=(\d{1,12})"
)
FUSE_FOUND = b"Received db backup Fuse Daemon for: external_primary"
RECOVERY = {
    b"Successfully set up backup and recovery for volume: external_primary": "recovery-primary-ready",
    b"Failure in setting up backup and recovery for volume: external_primary": "recovery-primary-failed",
}
REQUEST_PATTERN = rb"Creating and starting session with id: emulated;0(?:\[ *[0-9]+\.[0-9]{6}\] .+)?"
EVENTS = (
    (b"am_proc_start", rb"\[0,\d+,\d+,com\.android\.providers\.media\.module,.*\]", "process-start"),
    (b"am_proc_bound", rb"\[0,\d+,com\.android\.providers\.media\.module\]", "process-bound"),
    # PL011 can append a kernel line before the request's newline. This
    # marker only establishes the origin. Do not repair success events.
    (b"StorageSessionController",
     REQUEST_PATTERN, "request"),
    (b"StorageUserConnection", rb"Binding to the ExternalStorageService for user 0", "bind"),
    (b"StorageUserConnection", rb"Bound to the ExternalStorageService for user 0", "bound"),
    (b"StorageUserConnection", rb"Service: \[.*ExternalStorageServiceImpl\}\] connected\. User \[0\]", "connected"),
    (b"ExternalStorageServiceImpl", rb"Starting session for id: emulated;0", "start"),
    (b"FuseDaemonThread", rb"Starting thread for emulated;0 \.\.\.", "fuse"),
    (b"StorageSessionController", rb"Notifying volume state changed for session with id: emulated;0", "notify"),
    (b"StorageManagerService", rb"Failed to mount volume VolumeInfo\{emulated;0\}:?", "mount-failed"),
    (b"StorageManagerService", rb"Failed to notify volume state changed to the Storage Service", "notify-failed"),
)


def add_startup_times(events, startups):
    # Wait until each binding is complete so a later duplicate invalidates
    # the whole sample. Insert backwards to retain the original log order.
    for records in reversed(startups):
        if len(records) != 2:
            continue
        (attached, _, first), (now, pos, message) = records
        if first is not None or not message:
            continue
        match = STARTUP_TIMES.fullmatch(message)
        if not match or events[pos - 1][0] > now or (pos < len(events) and now > events[pos][0]):
            continue
        cumulative = (0, *map(int, match.groups()))
        # Logcat timestamps have millisecond resolution.
        if cumulative[-1] >= (now - attached + 1) * 1000:
            continue
        durations = [end - start for start, end in zip(cumulative, cumulative[1:])]
        if min(durations) >= 0:
            events[pos:pos] = [(now, f"provider-{key} {us} us")
                               for key, us in zip(STARTUP_PHASES, durations)]


def timeline(console):
    events = []
    pending = {}
    media_launch = spooler_start = spooler_wait = None
    startups = []
    provider = None
    recovery = None
    failure = None
    for line in console.splitlines():
        record = LINE.fullmatch(line)
        if not record:
            continue
        seconds, millis, pid, tid, tag, message = record.groups()
        now = int(seconds) * 1000 + int(millis)
        thread = pid, tid
        if tag == b"am_proc_died" and provider and re.fullmatch(
                rb"\[0," + provider + rb",com\.android\.providers\.media\.module,-?\d+,-?\d+\]", message):
            events.append((now, "process-died"))
            provider = recovery = None
            continue
        if pid == provider and tag == b"MediaProvider" and message.startswith(b"Provider startup"):
            startups[-1].append((now, len(events), message if tid == pid else b""))
            continue
        if pid == provider and tag == b"DatabaseBackupAndRecovery":
            # The finally block also runs on failures and public volumes.
            # Its elapsed time alone says nothing about readiness or volume.
            elapsed = re.fullmatch(rb"Backup and recovery setup time taken in milliseconds:(\d{1,12})", message)
            if message == FUSE_FOUND:
                recovery = (thread, now, [], None)
                timings = []
                store_times = {"cpu": [], "sync": []}
                events.append((now, "recovery-primary-fuse-found"))
            elif elapsed:
                events.append((now, f"recovery-duration {int(elapsed[1])} ms"))
                if recovery:
                    owner, found, opens, done = recovery
                    if (owner == thread and done is None and opens == list(LEVELDB.values())
                            and now - found <= int(elapsed[1])):
                        recovery = (owner, found, opens, now)
                    else:
                        recovery = None
            elif message in RECOVERY:
                events.append((now, RECOVERY[message]))
                if recovery and RECOVERY[message] == "recovery-primary-ready":
                    owner, found, _, done = recovery
                    if owner == thread and done is not None:
                        events.append((now, f"recovery-after-fuse {done - found} ms"))
                        if len(timings) == 1 and timings[0]:
                            for key, us in zip(("batch", "internal", "external_primary", "ownership"), timings[0]):
                                events.append((now, f"leveldb-open-{key} {us} us"))
                            for kind, samples in store_times.items():
                                if len(samples) == 1 and samples[0]:
                                    for key, us in zip(("internal", "external_primary", "ownership"), samples[0]):
                                        events.append((now, f"leveldb-{kind}-{key} {us} us"))
                recovery = None
            continue
        if recovery and pid == provider and tag == b"FuseDaemon" and message.startswith(
                (b"Leveldb connection cpu", b"Leveldb connection sync")):
            owner, _, opens, done = recovery
            kind = "cpu" if message.startswith(b"Leveldb connection cpu") else "sync"
            match = STORE_TIMES.fullmatch(message)
            values = tuple(map(int, match.groups())) if match else ()
            # Sync can consume CPU. Bound each measurement independently.
            if (owner != thread or opens or done is not None or len(timings) != 1 or not timings[0]
                    or any(us > wall for us, wall in zip(values, timings[0][1:]))):
                values = ()
            store_times[kind].append(values)
            continue
        if recovery and pid == provider and tag == b"FuseDaemon" and message.startswith(b"Leveldb connection timing"):
            owner, found, opens, done = recovery
            match = OPEN_TIMES.fullmatch(message)
            values = tuple(map(int, match.groups())) if match else ()
            # The log clock truncates to milliseconds. Reject cached slots,
            # duplicates and measurements outside the observed lookup window.
            if (owner != thread or opens or done is not None or not values
                    or max(values[1:]) > values[0] or values[0] >= (now - found + 1) * 1000):
                values = ()
            timings.append(values)
            continue
        phase = PROVIDER_PHASES.get((tag, message))
        if pid == provider and (tag, message) in WORK_PHASES:
            phase = WORK_PHASES[tag, message]
            events.append((now, phase if pid == tid else phase + "-worker"))
            continue
        if pid == provider and (tag, message) in LEVELDB:
            events.append((now, LEVELDB[tag, message]))
            if recovery:
                owner, _, opens, done = recovery
                if owner != thread or done is not None:
                    recovery = None
                else:
                    opens.append(LEVELDB[tag, message])
            continue
        if phase and pid == tid == provider:
            if phase == "provider-attach":
                startups[-1].append((now, len(events), None))
            events.append((now, phase))
            continue
        # The next process launch on the same thread invalidates the association.
        if tag == b"am_proc_start":
            pending.pop(thread, None)
            if media_launch and media_launch[0] == thread:
                if spooler_start is None and SPOOLER_START.fullmatch(message) and now >= media_launch[2]:
                    spooler_start = now
                else:
                    media_launch = spooler_start = spooler_wait = None
        elif tag == b"dvm_lock_sample" and spooler_start is not None and thread == media_launch[0]:
            wait = ROTATION_WAIT.fullmatch(message)
            if wait and spooler_wait is None and 0 < int(wait[1]) <= now - spooler_start:
                # Reserve the log position until we can confirm the provider binding.
                spooler_wait = len(events), now, int(wait[1])
        elif tag == b"dvm_lock_sample" and thread in pending:
            wait = ROTATION_WAIT.fullmatch(message)
            if not wait:
                continue
            launch = pending.pop(thread)
            if 0 < int(wait[1]) <= now - launch:
                events.append((now, f"process-rotation-wait {int(wait[1])} ms"))
        # PL011 can append a kernel record before logcat's newline.
        # Only recover a complete failure marker, never a partial success.
        if tag == b"StorageManagerService":
            message = re.split(rb"\[ *[0-9]+\.[0-9]{6}\] ", message, maxsplit=1)[0]
            # logcat repeats the timestamp on every line of a single error.
            # Ignore the outer ExecutionException and unrelated volumes.
            if message.startswith((b"Failed to mount volume", b"Failed to notify volume")):
                failure = None
            if failure and failure[:2] == (now, thread):
                if message == b"Caused by: java.util.concurrent.TimeoutException":
                    events.append((now, failure[2] + "-timeout"))
                    failure = None
                elif (failure[2] == "mount" and message ==
                      b"Caused by: android.os.ParcelableException: java.lang.IllegalStateException: Failed to start FUSE"):
                    events.append((now, "fuse-start-failed"))
                    failure = None
        for source, pattern, name in EVENTS:
            if source == tag and re.fullmatch(pattern, message):
                if name in ("mount-failed", "notify-failed"):
                    failure = now, thread, name.split("-")[0]
                elif name == "process-start":
                    provider = recovery = None
                    pending[thread] = now
                    media_launch = thread, message.split(b",")[1], now
                    spooler_start = spooler_wait = None
                elif name == "process-bound":
                    recovery = None
                    provider = message.split(b",")[1]
                    if spooler_wait and (pid, provider) == (media_launch[0][0], media_launch[1]):
                        pos, end, duration = spooler_wait
                        if end <= now:
                            events.insert(pos, (end, f"process-spooler-rotation-wait {duration} ms"))
                    media_launch = spooler_start = spooler_wait = None
                    startups.append([])
                    pending.clear()
                events.append((now, name))
                break
    requests = [time for time, name in events if name == "request"]
    storage = (name for _, name in events
               if name not in PROVIDER_PHASES.values() and not name.startswith(("process-", "work-", "leveldb-", "recovery-")))
    if not requests or next(storage) != "request":
        raise ValueError("missing initial emulated storage request")
    add_startup_times(events, startups)
    start = requests[0]
    if any(b[0] < a[0] for a, b in zip(events, events[1:])):
        raise ValueError("out-of-order storage timestamps")
    return [(time - start, event) for time, event in events]


def snapshot(console):
    """Extract the last complete replay without mixing live logcat records."""
    current = None
    result = None
    for line in console.splitlines():
        if line == b"MID-time-start":
            current = []
        elif current is not None:
            if line == b"MID-time-end":
                result = b"\n".join(current)
                current = None
            elif line.startswith(b"MT "):
                current.append(line[3:])
    if current is not None or not result:
        raise ValueError("missing or incomplete storage snapshot")
    return result


def summary(console):
    """Report observed milestones only, including retries and incomplete boots."""
    events = timeline(console)
    milestones = ("request", "bind", "bound", "connected", "start", "fuse", "notify",
                  "recovery-primary-ready", "recovery-primary-failed")
    failures = ("mount-failed", "mount-timeout", "fuse-start-failed", "notify-failed",
                "notify-timeout", "process-died")
    return {
        "since_first_request_ms": {name: [ms for ms, event in events if event == name]
                                   for name in milestones},
        "observed_counts": {name: sum(event == name for _, event in events) for name in failures},
        "recovery_durations_ms": [int(event.split()[1]) for _, event in events
                                  if event.startswith("recovery-duration ")],
    }


def transition_summary(console):
    """Match the independent, possibly delayed logcat stream by monotonic time."""
    events = timeline(console)
    end = next((ms for ms, name in events if ms >= 0 and name == "recovery-primary-ready"), None)
    if end is None:
        raise ValueError("no completed primary recovery")
    settings = [line.partition(b"=")[2] for line in console.splitlines()
                if line.startswith(b"MID-sync-live=")]
    if settings not in ([b""], [b"false"], [b"true"]):
        raise ValueError("missing, ambiguous or unknown transition property")
    requests = []
    failures = {"group_timeout": set(), "commit_timeout": set()}
    for line in console.splitlines():
        match = LINE.fullmatch(line)
        if not match:
            continue
        seconds, millis, pid, _, tag, message = match.groups()
        now = int(seconds) * 1000 + int(millis)
        if tag == b"StorageSessionController" and re.fullmatch(REQUEST_PATTERN, message):
            requests.append((now, pid))
        if tag != b"BLASTSyncEngine":
            continue
        if re.fullmatch(rb"Sync group \d+ timeout", message):
            failures["group_timeout"].add((now, pid, message))
        elif re.fullmatch(rb"WM sent Transaction \(#\d+, [^,]+, tx=\d+\) to organizer, but never "
                          rb"received commit callback\. Application ANR likely to follow\.", message):
            failures["commit_timeout"].add((now, pid, message))
    start, server = requests[0]
    if any(pid != server for _, pid in requests):
        raise ValueError("multiple storage service processes")
    replayed = b"MID-sync-replay" in console.splitlines()
    if not replayed and not any(pid == server and start <= t <= start + end
                                for records in failures.values() for t, pid, _ in records):
        raise ValueError("silent transition stream without completed replay")
    return {"shell_transit_blast": settings[0].decode() or "unset",
            "recovery_ms": end,
            "observed_since_request_ms": {
                key: sorted(t - start for t, pid, _ in records
                            if pid == server and start <= t <= start + end)
                for key, records in failures.items()}}


def report(console):
    for elapsed, event in timeline(console):
        print(f"SD storage {elapsed:+d} ms {event}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("console", type=Path)
    parser.add_argument("--snapshot", action="store_true", help="read the latest delimited storage replay")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--transitions", action="store_true", help="show window sync failures through primary recovery")
    mode.add_argument("--summary", action="store_true", help="emit observed times and error counts as JSON")
    args = parser.parse_args()
    data = args.console.read_bytes()
    if args.snapshot and args.transitions:
        parser.error("transition records require the live console")
    if args.snapshot:
        data = snapshot(data)
    if args.transitions:
        print(json.dumps(transition_summary(data), indent=2))
    elif args.summary:
        print(json.dumps(summary(data), indent=2))
    else:
        report(data)
