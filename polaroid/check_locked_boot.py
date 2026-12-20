#!/usr/bin/env python3
"""Check an ARM32 logcat milestone. No claim about focus, user unlock or hardware."""
import argparse
from pathlib import Path
import re

from check_launch import HOME, PID, STAMP, UI, check_processes
from check_stock import read_local, require


def locked_boot(log, *, through_broadcast=False):
    def one(pattern, label):
        matches = list(re.finditer(pattern + rb"\r?$", log, re.M))
        require(len(matches) == 1, "expected one " + label)
        return matches[0]

    root = STAMP + rb"(?:root|0) +"
    fork = one(root + rb"(" + PID + rb") +\1 I Zygote +: System server process ("
               + PID + rb") has been created", "system server fork")
    zygote, server = fork.groups()
    preload = one(root + zygote + rb" +" + zygote +
                  rb" V Zygote32Timing: ZygotePreload took to complete: \d+ms", "32-bit preload")
    system = check_processes(log, server)
    main = STAMP + rb"1000 +" + server + rb" +" + server
    ready = one(main + rb" I boot_progress_ams_ready: (\d+)", "AMS ready")
    ui = one(main + rb" V SystemServerTiming: StartSystemUI took to complete: \d+ms", "SystemUI setup")
    screen = one(system + rb"boot_progress_enable_screen: (\d+)", "screen enable request")
    done = one(system + rb"wm_boot_animation_done: (\d+)", "animation end")
    sent = one(system + rb"uc_send_user_broadcast: \[0,android\.intent\.action\.LOCKED_BOOT_COMPLETED\]",
               "locked boot broadcast for user zero")
    milestones = [preload, fork, ready, ui, screen, done, sent]
    if through_broadcast:
        milestones.extend([
            one(system + rb"UserController: Posting BOOT_COMPLETED user #0", "broadcast post"),
            one(system + rb"uc_send_user_broadcast: \[0,android\.intent\.action\.BOOT_COMPLETED\]",
                "boot broadcast for user zero"),
            one(system + rb"UserController: Finished processing BOOT_COMPLETED for u0",
                "broadcast completion"),
        ])
    require(all(a.end() < b.start() for a, b in zip(milestones, milestones[1:])),
            "unexpected framework order")
    require(0 < int(ready[1]) < int(screen[1]) < int(done[1]), "unexpected boot uptime")
    processes = {zygote, server}
    for package in (UI, HOME):
        name = re.escape(package)
        start = one(system + rb"am_proc_start: \[0,(" + PID + rb"),1\d{4}," + name +
                    rb",[^\r\n]+\]", "UI process start")
        bound = one(system + rb"am_proc_bound: \[0," + start[1] + rb"," + name + rb"\]",
                    "matching UI process binding")
        require(fork.end() < start.start() < bound.start() < sent.start(), "unexpected binding order")
        processes.add(start[1])
    require(len(processes) == 4, "overlapping process identities")
    return int(done[1])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logs", nargs="+", type=Path)
    parser.add_argument("--through-broadcast", action="store_true",
                        help="Also require ordered BOOT_COMPLETED delivery for user zero")
    args = parser.parse_args()
    try:
        uptime = locked_boot(b"\n".join(read_local(p, 16 << 20) for p in args.logs),
                             through_broadcast=args.through_broadcast)
    except (ValueError, OSError):
        parser.error("Incomplete or inconsistent locked boot evidence")
    print(f"SystemUI and Launcher3 bound. Animation ended at {uptime} ms uptime.")
    if args.through_broadcast:
        print("BOOT_COMPLETED finished for user zero. Desktop focus unverified.")
    else:
        print("LOCKED_BOOT_COMPLETED sent to user zero. Desktop and unlock remain unverified.")
