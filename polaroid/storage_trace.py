"""Report only relative times and event names from an SD guest storage trace."""
import argparse
import json
from pathlib import Path
import re


LINE = re.compile(rb" *([0-9]+)\.([0-9]{3}) +([0-9]+) +([0-9]+) [VDIEW] ([\w-]+) *: (.*)")
ROTATION_WAIT = re.compile(
    rb"\[system_server,1,ActivityManager:procStart,([0-9]+),ActivityTaskManagerService\.java,\d+,"
    rb"void com\.android\.server\.wm\.ActivityTaskManagerService\$LocalService\.onProcessMapped"
    rb"\(int, com\.android\.server\.wm\.WindowProcessController\),WindowManagerService\.java,\d+,"
    rb"void com\.android\.server\.wm\.WindowManagerService\.updateRotationUnchecked\(boolean, boolean\),\d+\]"
)
# These messages also occur in other processes. Require the exact user 0
# process bound by ActivityManager and its main thread.
PROVIDER_PHASES = {
    (b"MediaProvider", b"Attached media from com.android.providers.media.module"): "provider-attach",
    (b"PickerSyncController", b"Cloud-Media-in-Photo-Picker feature is disabled during "
     b"PickerSyncController construction."): "picker-local",
    (b"MediaProvider", b"attachVolume() called for internal with state:null"): "internal-attach",
}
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
FUSE_FOUND = b"Received db backup Fuse Daemon for: external_primary"
RECOVERY = {
    b"Successfully set up backup and recovery for volume: external_primary": "recovery-primary-ready",
    b"Failure in setting up backup and recovery for volume: external_primary": "recovery-primary-failed",
}
EVENTS = (
    (b"am_proc_start", rb"\[0,\d+,\d+,com\.android\.providers\.media\.module,.*\]", "process-start"),
    (b"am_proc_bound", rb"\[0,\d+,com\.android\.providers\.media\.module\]", "process-bound"),
    (b"StorageSessionController", rb"Creating and starting session with id: emulated;0", "request"),
    (b"StorageUserConnection", rb"Binding to the ExternalStorageService for user 0", "bind"),
    (b"StorageUserConnection", rb"Bound to the ExternalStorageService for user 0", "bound"),
    (b"StorageUserConnection", rb"Service: \[.*ExternalStorageServiceImpl\}\] connected\. User \[0\]", "connected"),
    (b"ExternalStorageServiceImpl", rb"Starting session for id: emulated;0", "start"),
    (b"FuseDaemonThread", rb"Starting thread for emulated;0 \.\.\.", "fuse"),
    (b"StorageSessionController", rb"Notifying volume state changed for session with id: emulated;0", "notify"),
    (b"StorageManagerService", rb"Failed to mount volume VolumeInfo\{emulated;0\}:?", "mount-failed"),
    (b"StorageManagerService", rb"Failed to notify volume state changed to the Storage Service", "notify-failed"),
)


def timeline(console):
    events = []
    pending = {}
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
        if pid == provider and tag == b"DatabaseBackupAndRecovery":
            # The finally block also runs on failures and public volumes.
            # Its elapsed time alone says nothing about readiness or volume.
            elapsed = re.fullmatch(rb"Backup and recovery setup time taken in milliseconds:(\d{1,12})", message)
            if message == FUSE_FOUND:
                recovery = (thread, now, [], None)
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
                recovery = None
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
            events.append((now, phase))
            continue
        # The next process launch on the same thread invalidates the association.
        if tag == b"am_proc_start":
            pending.pop(thread, None)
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
                elif name == "process-bound":
                    recovery = None
                    provider = message.split(b",")[1]
                    pending.clear()
                events.append((now, name))
                break
    requests = [time for time, name in events if name == "request"]
    storage = (name for _, name in events
               if name not in PROVIDER_PHASES.values() and not name.startswith(("process-", "work-", "leveldb-", "recovery-")))
    if not requests or next(storage) != "request":
        raise ValueError("missing initial emulated storage request")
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


def report(console):
    for elapsed, event in timeline(console):
        print(f"SD storage {elapsed:+d} ms {event}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("console", type=Path)
    parser.add_argument("--snapshot", action="store_true", help="read the latest delimited storage replay")
    parser.add_argument("--summary", action="store_true", help="emit observed times and error counts as JSON")
    args = parser.parse_args()
    data = args.console.read_bytes()
    if args.snapshot:
        data = snapshot(data)
    if args.summary:
        print(json.dumps(summary(data), indent=2))
    else:
        report(data)
