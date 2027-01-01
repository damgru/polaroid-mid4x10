"""Compare Settings process binds and FallbackHome drawing in a DW guest."""
import argparse
from pathlib import Path
import re

from check_stock import require
from monitor_slot import fallback_home_ms
from ram.secure_guest import boot_callbacks
from storage_trace import LINE


ODEX = re.compile(
    rb"^I/artd *\( *\d+\): GetBestInfo: odex next to the dex file "
    rb"\(/system/system_ext/priv-app/Settings/oat/arm/Settings\.odex\) "
    rb"is kOatUpToDate with filter '(verify|speed)' executable '(?:true|false)'\r*$", re.M)
START = re.compile(rb"\[0,(\d+),1000,com\.android\.settings,(?:top-activity|broadcast),"
                   rb"\{com\.android\.settings/com\.android\.settings\.([\w.$]+)\}\]")
BOUND = re.compile(rb"\[0,(\d+),com\.android\.settings\]")


def measure(log, *, art_dump=False):
    servers = re.findall(rb"^I/boot_progress_ams_ready\( *(\d+)\): \d+\r*$", log, re.M)
    require(len(servers) == 1, "expected one system server")
    filters = set(ODEX.findall(log))
    require(len(filters) == 1, "missing or conflicting Settings ODEX status")
    launches = []
    pending = None
    seen = set()
    live = []
    brief = [match[1] for match in re.finditer(
        rb"^I/am_proc_start\( *" + servers[0] + rb"\): (\[0,\d+,1000,com\.android\.settings,[^\r\n]+\])\r*$",
        log, re.M)]
    for line in log.splitlines():
        record = LINE.fullmatch(line)
        if not record:
            continue
        sec, ms, server, _, tag, body = record.groups()
        now = int(sec) * 1000 + int(ms)
        if tag == b"am_proc_start" and (start := START.fullmatch(body)):
            require(server == servers[0] and not pending and start[1] not in seen,
                    "ambiguous Settings launch")
            seen.add(start[1])
            live.append(body)
            pending = start[1], start[2], now
        elif tag == b"am_proc_bound" and (bound := BOUND.fullmatch(body)):
            require(pending and server == servers[0] and pending[0] == bound[1] and pending[2] <= now,
                    "unmatched Settings bind")
            launches.append((pending[1].decode(), now - pending[2]))
            pending = None
        elif tag == b"am_proc_died" and pending and body.startswith(b"[0," + pending[0] + b","):
            raise ValueError("Settings exited before binding")
    require(not pending and launches and launches[0][0] == "FallbackHome", "incomplete Settings launches")
    require(live == brief, "Settings launch records disagree")
    compiler = filters.pop()
    callbacks = list(boot_callbacks(log, servers[0]))
    if art_dump:
        markers = list(re.finditer(rb"^MID-art-([^\r\n]+)\r*$", log, re.M))
        require([m[1] for m in markers] == [b"start", b"ok", b"end"] and len(callbacks) == 1
                and callbacks[0].end() < markers[0].start(), "missing post-boot ART dump")
        dump = log[markers[0].end():markers[1].start()].splitlines()
        details = [line.strip() for line in dump if line.strip().startswith((b"path:", b"arm:"))]
        require(details == [b"path: /system/system_ext/priv-app/Settings/Settings.apk",
                            b"arm: [status=" + compiler + b"] [reason=prebuilt] [primary-abi]"],
                "unexpected Settings artifact after boot")
    return compiler.decode(), fallback_home_ms(log), launches, bool(callbacks)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    parser.add_argument("--art-dump", action="store_true", help="require matching post-boot ART dump")
    args = parser.parse_args()
    try:
        compiler, draw, launches, complete = measure(args.log.read_bytes(), art_dump=args.art_dump)
    except ValueError as exc:
        parser.error(str(exc))
    print(f"Settings ODEX {compiler}, FallbackHome {draw} ms, user 0 boot callback {complete}")
    for component, elapsed in launches:
        print(f"{component} bind {elapsed} ms")
