"""Check Android UprobeStats loader evidence in one private QEMU console log."""
import argparse
from pathlib import Path
import re

from check_stock import read_local, require

SUCCESS = "PASS Android pinned two GenericInstrumentation maps and seven programs before Zygote and SurfaceFlinger"
OBJECT = b"/apex/com.android.uprobestats/etc/bpf/uprobestats/GenericInstrumentation.o"
LOADING = b"UprobeStatsBpfLoad loading optional ELF object " + OBJECT + b" with license GPL"
MAPS = {b"call_detail_buf", b"call_timestamp_buf"}
PROGRAMS = {b"uprobe_call_detail", b"uprobe_call_timestamp"} | {
    f"uprobe_call_timestamp_{i}".encode() for i in range(1, 6)}
PIN = re.compile(rb"(map|prog) /sys/fs/bpf/uprobestats/\1_GenericInstrumentation_(\w+) id ([1-9]\d*)")


ALL_SUCCESS = "PASS Android pinned all 15 UprobeStats maps and 25 programs before Zygote and SurfaceFlinger"
# Map and program basenames are part of the daemon/loader contract.
OBJECTS = {
    b"GenericInstrumentation": (MAPS, PROGRAMS),
    b"BitmapAllocation": ({b"output_buf", b"active_bitmaps", b"output"},
                          {b"uprobe_bitmap_constructor_heap", b"uprobe_bitmap_creation",
                           b"uprobe_bitmap_creation_for_snapshot", b"uprobe_apply_free_function",
                           b"uprobe_activity_perform_start", b"uprobe_create_scaled_bitmap"}),
    b"Binder": ({b"interfaces", b"output_buf"}, {b"uprobe_exec_transact_internal"}),
    b"Accessibility": ({b"output_buf"}, {b"uprobe_grant_runtime_permission", b"uprobe_dispatch_gesture"}),
    b"ArtTest": ({b"output_buf_aot", b"output_buf_jit"},
                 {b"uprobe_update_device_idle_temp_allowlist", b"uprobe_start_activity_as_user"}),
    b"ProcessManagement": ({b"output_buf", b"update_device_idle_temp_allowlist_records", b"process_change_output_buf"},
                           {b"uprobe_set_uid_temp_allowlist_state", b"uprobe_update_device_idle_temp_allowlist",
                            b"uprobe_set_pid", b"uprobe_make_active", b"uprobe_on_process_active"}),
    b"DisruptiveApp": ({b"BindServiceLocked_output_buf", b"ComponentEnabledSetting_output_buf"},
                       {b"uprobe_bind_service_locked", b"uprobe_set_component_enabled_setting"}),
}
LOAD = re.compile(rb"UprobeStatsBpfLoad loading optional ELF object "
                  rb"/apex/com.android.uprobestats/etc/bpf/uprobestats/(\w+)\.o with license GPL")
ANY_PIN = re.compile(rb"(map|prog) /sys/fs/bpf/uprobestats/\1_([A-Za-z]+)_(\w+) id ([1-9]\d*)")


def check(log, *, all_objects=False):
    lines = log.splitlines()

    def once(pattern):
        found = [(i, match) for i, line in enumerate(lines) if (match := re.search(pattern, line))]
        require(len(found) == 1, "expected one Android loader run and service startup")
        return found[0]

    start, match = once(rb"init: \.\.\. started service 'bpfloader' has pid ([1-9]\d*)$")
    end, _ = once(rb"init: Service 'bpfloader' \(pid " + match[1] + rb"\) exited with status 0\b")
    zygote, _ = once(rb"init: \.\.\. started service 'zygote' has pid [1-9]\d*$")
    display, _ = once(rb"init: \.\.\. started service 'surfaceflinger' has pid [1-9]\d*$")
    require(start < end < min(zygote, display), "unexpected Android service order")
    if all_objects:
        check_objects(lines, start, end)
        return
    seen = {b"map": {}, b"prog": {}}
    active = loaded = False
    for i, line in enumerate(lines):
        _, tag, msg = line.partition(b"UprobeStatsBpfLoad: ")
        if not tag:
            continue
        if msg == LOADING:
            require(not loaded and start < i < end, "repeated or misplaced generic object")
            active = loaded = True
        elif b"loading optional ELF object " in msg:
            active = False
        elif b"GenericInstrumentation" in msg:
            pin = PIN.fullmatch(msg)
            require(active and i < end and pin, "unexpected generic loader message")
            kind, name, ident = pin.groups()
            require(name not in seen[kind] and ident not in seen[kind].values(), "duplicate generic pin")
            seen[kind][name] = ident
        elif active:
            require(b"failed" not in msg.lower(), "generic program load failed")
    require(seen[b"map"].keys() == MAPS and seen[b"prog"].keys() == PROGRAMS,
            "incomplete generic pin set")


def check_objects(lines, start, end):
    pending = {name: {b"map": set(maps), b"prog": set(programs)}
               for name, (maps, programs) in OBJECTS.items()}
    active = None
    loaded = set()
    ids = {b"map": set(), b"prog": set()}
    for i, line in enumerate(lines):
        _, tag, msg = line.partition(b"UprobeStatsBpfLoad: ")
        if not tag:
            continue
        require(start < i < end, "UprobeStats outside bpfloader lifetime")
        if match := LOAD.fullmatch(msg):
            active = match[1]
            require(active in pending and active not in loaded, "unexpected or repeated object")
            loaded.add(active)
        else:
            pin = ANY_PIN.fullmatch(msg)
            require(pin, "unexpected UprobeStats message or load error")
            kind, obj, name, ident = pin.groups()
            require(obj == active and name in pending[obj][kind] and ident not in ids[kind],
                    "unexpected, misplaced or repeated UprobeStats pin")
            pending[obj][kind].remove(name)
            ids[kind].add(ident)
    require(not any(names for groups in pending.values() for names in groups.values()), "missing UprobeStats pins")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("console", type=Path)
    parser.add_argument("--all-objects", action="store_true")
    args = parser.parse_args()
    check(read_local(args.console, 128 << 20), all_objects=args.all_objects)
    print(ALL_SUCCESS if args.all_objects else SUCCESS)
