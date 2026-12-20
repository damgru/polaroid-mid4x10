"""Measure one private Launcher3 to WebView transition without printing guest identifiers."""
import argparse
from pathlib import Path
import re

from check_framework_boot import service_pid
from check_launch import CLASS, HOME, STAMP, check_processes, fork
from check_stock import read_local, require
from check_webview_probe import PACKAGE, passed


def transition(console, trace):
    server, log = fork(console, trace)
    killer = service_pid(console, b"lmkd")
    swaps = re.findall(rb"Adding (\d+)k swap on ([^ .\r\n]+)", console)
    require(len(swaps) == 1 and swaps[0][1] == b"/dev/block/zram0", "expected zRAM only")
    size = int(swaps[0][0])
    require(size in (524284, 786428), "unexpected usable zRAM size")
    system = STAMP + rb"1000 +" + server + rb" +\d+ I "

    def one(pattern, name, start=0):
        found = list(re.compile(pattern, re.M).finditer(log, start))
        require(len(found) == 1, "expected one " + name)
        return found[0]

    boot = one(system + rb"UserController: Finished processing BOOT_COMPLETED for u0\r?$", "boot completion")
    probe = one(system + rb"am_proc_start: \[0,([1-9]\d*),(1\d{4})," + PACKAGE + b",", "probe start")
    home = re.escape(HOME)
    launches = list(re.finditer(system + rb"am_proc_start: \[0,([1-9]\d*),(1\d{4})," + home + b",", log, re.M))
    require(len(launches) >= 1 and launches[0].end() < probe.start(), "missing initial desktop")
    pid, uid = launches[0].groups()
    require(len({server, killer, pid, probe[1]}) == 4, "ambiguous process IDs")
    main = STAMP + uid + b" +" + pid + b" +" + pid + b" I "
    top = main + rb"wm_on_top_resumed_gained_called: \[\d+," + re.escape(CLASS) + b","
    require(re.compile(top, re.M).search(log, launches[0].end(), probe.start()), "desktop never resumed")
    page = STAMP + probe[2] + b" +" + probe[1] + b" +" + probe[1] + rb" I MidWebProbe *: "
    start = one(page + rb"START\r?$", "page request", probe.end())
    result = one(page + rb"(PASS DOM_PIXELCOPY|FAIL [^\r\n]+)\r?$", "page result", start.end())
    kill = STAMP + rb"lmkd +" + killer + b" +" + killer + rb" I lowmemorykiller: Kill '" + home + rb"' \("
    killed = re.compile(kill, re.M).search(log)
    print(f"Usable zRAM {size} KiB. Probe process started " +
          ("after" if boot.end() < probe.start() else "before") + " broadcast completion.")
    if killed:
        victim = one(kill + pid + rb"\), uid " + uid + rb", oom_score_adj -?\d+ to free (\d+)kB rss, "
                     rb"(\d+)kB anon rss, (\d+)kB swap,", "matching launcher kill", start.end())
        require(victim.start() == killed.start() < result.start(), "kill outside page test")
        one(system + rb"am_proc_died: \[0," + pid + b"," + home + b",", "launcher death", victim.end())
        rss, anon, swap = map(int, victim.groups())
        raise ValueError(f"LMKD killed Launcher3 during the probe. RSS {rss}, anonymous {anon}, swap {swap} KiB")
    check_processes(log, server)
    require(boot.end() < probe.start(), "probe started before broadcast completion")
    require(len(launches) == 1 and passed(log), "launcher restarted or page check failed")
    require(re.compile(top, re.M).search(log, result.end()), "original launcher has not returned to top state")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("console", type=Path)
    parser.add_argument("logcat", nargs="+", type=Path)
    args = parser.parse_args()
    try:
        transition(read_local(args.console, 64 << 20), b"\n".join(read_local(p, 8 << 20) for p in args.logcat))
    except (OSError, ValueError) as error:
        parser.error(str(error) if isinstance(error, ValueError) else "cannot read logs")
    print("Page pixels matched and the same Launcher3 returned to top state. Window visibility requires a separate check.")
