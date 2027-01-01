"""Aggregate LMKD Kill records around one Android WebView peer playback.

The anonymous RSS is a sum of reported victim sizes, not measured reclaimed
memory. Watchdog notices lack sizes and can refer to the same processes.
"""
import argparse
import json
from pathlib import Path
import re

from check_framework_boot import service_pid
from check_stock import read_local, require
from check_webview_probe import STAMP, video_passed


PHASES = ("boot_completed_to_provider", "provider_to_vp9_ready", "vp9_ready_to_pass")
BOUNDARY = re.compile(STAMP + rb"(?:1000 +\d+ +\d+ I UserController *: Finished processing BOOT_COMPLETED for u0"
                      rb"|\d+ +\d+ +\d+ I MidWebVideo *: (?:PROVIDER com\.android\.webview|VP9_READY|"
                      rb"PASS VP9_WEBM_WINDOW))\r?$", re.M)


def measure(console, log):
    """Use the peer playback validator to bind all boundaries to the same launch."""
    require(video_passed(log, peer=True), "expected one complete peer playback")
    edges = list(BOUNDARY.finditer(log))
    require(len(edges) == 4, "incomplete playback boundaries")
    pid = service_pid(console, b"lmkd")
    kill = re.compile(STAMP + rb"lmkd +" + pid + b" +" + pid + rb" I lowmemorykiller *: Kill "
                      rb"'[^'\r\n]+' \(([1-9]\d*)\), uid \d+, oom_score_adj -?\d+ to free "
                      rb"(\d+)kB rss, (\d+)kB anon rss, \d+kB swap, \d+kB dmabuf_pss, "
                      rb"\d+kB dmabuf_rss; reason: .+")
    victims = set()
    result = {}
    for phase, left, right in zip(PHASES, edges, edges[1:]):
        count = total = 0
        for line in log[left.end():right.start()].splitlines():
            if not re.search(rb"lowmemorykiller *: Kill\b", line):
                continue
            row = kill.fullmatch(line)
            require(row, "invalid LMKD Kill record or unexpected source")
            victim, rss, anon = map(int, row.groups())
            require(anon <= rss and victim not in victims, "inconsistent or repeated LMKD victim")
            victims.add(victim)
            count += 1
            total += anon
        result[phase] = {"kills": count, "anon_rss_kib": total}
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("console", type=Path)
    parser.add_argument("logcat", nargs="+", type=Path, help="uid logcat files, oldest first")
    args = parser.parse_args()
    try:
        print(json.dumps(measure(read_local(args.console, 64 << 20),
                                 b"\n".join(read_local(p, 8 << 20) for p in args.logcat)), indent=2))
    except (OSError, ValueError):
        parser.error("cannot validate private peer playback and LMKD logs")
