#!/usr/bin/env python3
"""Check one Android 17 boot using threadtime/usec/uid logcat and one dumpsys window -a.

Order logcat files oldest first. Supply a final dump from the same observation.
Never print trace contents. Missing or contradictory evidence fails closed.
"""
import argparse
from datetime import datetime
from pathlib import Path
import re

from check_framework_boot import service_pid
from check_stock import read_local, require


UI = b"com.android.systemui"
HOME = b"com.android.launcher3"
CLASS = HOME + b".uioverrides.QuickstepLauncher"
SHORT = HOME + b"/.uioverrides.QuickstepLauncher"
STAMP = rb"^\d\d-\d\d \d\d:\d\d:\d\d\.\d+ +"
PID = rb"[1-9]\d*"


def fork(console, log):
    require(console.count(b"Kernel command line:") == 1 and b"Kernel panic" not in console,
            "expected one kernel boot")
    zygote = service_pid(console, b"zygote")
    return server_fork(zygote, log)


def server_fork(zygote, log):
    require(re.fullmatch(PID, zygote), "invalid zygote PID")
    starts = list(re.finditer(STAMP + rb"(?:root|0) +" + zygote + rb" +" + zygote
                              + rb" I Zygote +: System server process ("
                              + PID + rb") has been created\r?$", log, re.M))
    require(len(starts) == 1 and starts[0][1] != zygote, "expected one system_server fork")
    return starts[0][1], log[starts[0].end():]


def stamp(match):
    date, time = match[0].split()[:2]
    return datetime.strptime((b"2000-" + date + b" " + time).decode(), "%Y-%m-%d %H:%M:%S.%f")


def dismissal_timing(log, server, *, startup=False):
    """Diagnose the specific VM timeout race without accepting a launcher boot."""
    def one(pattern, label):
        matches = list(re.finditer(STAMP + pattern + rb"\r?$", log, re.M))
        require(len(matches) == 1, "expected one " + label)
        return matches[0]

    system = rb"1000 +" + server + rb" +" + PID + rb" I "
    start = one(system + rb"am_proc_start: \[0,(" + PID + rb"),(\d+),"
                + re.escape(UI) + rb",[^,]+,[^\n]*\]", "SystemUI service start")
    pid, uid = start.groups()
    request = one(rb"shell +(" + PID + rb") +\1 I VMcheck +: single nonsecure keyguard dismissal requested",
                  "VM request")
    invoke = one(uid + rb" +" + pid + rb" +" + pid +
                 rb" I LegacyActivityStarterInternalImpl: Invoking dismissKeyguardThenExecute, "
                 rb"afterKeyguardGone: false", "SystemUI invocation")
    def elapsed(event):
        value = (stamp(event) - stamp(request)).total_seconds()
        require(0 <= value < 3600, "discontinuous VM clock")
        return value

    if startup:
        check_processes(log, server)
        early = one(uid + rb" +" + pid + rb" +" + pid +
                    rb" D PrimaryBouncerInteractor: PrimaryBouncerInteractor#show is being called "
                    rb"before the primaryBouncerDelegate is set\. [^\n]*", "early bouncer request")
        ready = one(uid + rb" +" + pid + rb" +" + PID +
                    rb" I KeyguardTransitionRepository: FINISHED transition: TransitionStep\("
                    rb"from=OFF, to=LOCKSCREEN, value=1\.0, transitionState=FINISHED, "
                    rb"ownerName=KeyguardTransitionRepository\(boot\)\)", "lock screen transition")
        require(start.start() < request.start() < invoke.start() < early.start() < ready.start()
                and elapsed(invoke) <= elapsed(early) < elapsed(ready), "unexpected startup order")
        return elapsed(early), elapsed(ready)

    sleep = one(system + rb"PowerManagerService: Going to sleep due to timeout "
                rb"\(uid 1000, screenOffTimeout=3600000, activityTimeoutWM=10000, [^\n]*",
                "WindowManager timeout")
    require(start.start() < request.start() < min(invoke.start(), sleep.start()), "unexpected VM event order")

    return elapsed(invoke), elapsed(sleep)


def check_widgets(log, server):
    require(re.fullmatch(PID, server), "invalid system_server PID")
    main = STAMP + rb"1000 +" + server + rb" +" + server + b" "
    offset = 0
    for marker in (rb"D SystemServerTiming: StartAppWidgetService",
                   rb"I SystemServiceManager: Starting com\.android\.server\.appwidget\.AppWidgetService",
                   rb"V SystemServerTiming: StartAppWidgetService took to complete: \d+ms"):
        match = re.compile(main + marker + rb"\r?$", re.M).search(log, offset)
        require(match, "AppWidgetService startup unconfirmed")
        offset = match.end()
    require(not re.search(rb"FATAL EXCEPTION IN SYSTEM PROCESS|system_server_crash|"
                          rb"Failed to (?:create|start) service com\.android\.server\.appwidget\.",
                          log), "framework startup failure")


def check_processes(log, server):
    require(re.fullmatch(PID, server), "invalid system_server PID")
    system = STAMP + rb"1000 +" + server + rb" +\d+ I "
    # ActivityManagerService.writeAmCrash passes PID first despite the logtags field names.
    for package in (HOME, UI):
        error = (rb"(?:am_crash *: \[\d+,0,|am_(?:crash|proc_died|anr) *: \[0,\d+,)"
                 + re.escape(package) + rb"(?=,|\])")
        require(not re.search(system + error, log, re.M), package.decode() + " crashed or stopped")
    return system


def check_wake_transition(log, server, owners, *, repeat=False):
    """Distinguish a post-broadcast wake from an already awake desktop."""
    system = check_processes(log, server)
    _, (pid, uid), token, _ = owners
    events = list(re.finditer(system + rb"(screen_toggled: [01]|UserController: Finished processing "
                              rb"BOOT_COMPLETED for u0)\r?$", log, re.M))
    expected = [b"screen_toggled: 1", b"screen_toggled: 0",
                b"UserController: Finished processing BOOT_COMPLETED for u0", b"screen_toggled: 1"]
    if repeat:
        expected.extend([b"screen_toggled: 0", b"screen_toggled: 1"])
    require([m[1] for m in events] == expected, "unexpected sleep and post-broadcast wake sequence")
    launcher = STAMP + uid + rb" +" + pid + rb" +" + pid + rb" I "
    lifecycle = re.compile(launcher + rb"wm_on_(resume|top_resumed_gained|top_resumed_lost|paused|stop|destroy)"
                           rb"_called: \[" + token + b"," + re.escape(CLASS) + rb",[^\n]*\]\r?$", re.M)
    # A slow first launch can happen after screen-off. Its callbacks must
    # still be distinct from those used to prove the post-wake resume.
    before = [state for state in lifecycle.findall(log, 0, events[3].start())
              if state in (b"top_resumed_gained", b"top_resumed_lost")]
    require(before[-2:] == [b"top_resumed_gained", b"top_resumed_lost"],
            "missing Launcher3 gain and loss before wake")
    if repeat:
        # Activity focus can change before the panel confirms OFF.
        sleep = list(re.finditer(system + rb"PowerManagerService: Going to sleep due to sleep_button "
                                 rb"\(uid 1000,", log, re.M))
        require(len(sleep) == 1 and events[3].end() < sleep[0].start() < events[4].start(),
                "missing or misplaced second sleep request")
        first = lifecycle.findall(log, events[3].end(), sleep[0].start())
        require(first[-2:] == [b"resume", b"top_resumed_gained"], "missing first desktop before second sleep")
        asleep = lifecycle.findall(log, sleep[0].end(), events[5].start())
        require([state for state in asleep if state.startswith(b"top_resumed")] == [b"top_resumed_lost"],
                "missing Launcher3 loss during second sleep")
    after = lifecycle.findall(log, events[-1].end())
    require(after[-2:] == [b"resume", b"top_resumed_gained"],
            "Launcher3 did not resume and regain top state after wake")


def check_repeat_input(log, server, owners):
    """Time the Launcher window callback separately from the top activity."""
    system = check_processes(log, server)
    _, (pid, uid), _, _ = owners
    component = re.escape(HOME + b"/" + CLASS)
    wakes = list(re.finditer(system + rb"screen_toggled: 1\r?$", log, re.M))
    require(len(wakes) == 3, "missing two wake events")
    enter = re.compile(system + rb"input_focus: \[Focus entering [0-9a-f]+ " + component + rb",reason=", re.M)
    callback = re.compile(STAMP + uid + rb" +" + pid + rb" +" + pid
                          + rb" I input_focus: ViewRootImpl focus=(true|false) for " + component + rb"\r?$", re.M)
    sleep = re.search(system + rb"PowerManagerService: Going to sleep due to sleep_button ", log, re.M)
    require(sleep and wakes[1].end() < sleep.start() < wakes[2].start(), "missing second sleep")
    timings = []
    for wake, end in ((wakes[1], sleep.start()), (wakes[2], len(log))):
        entries = list(enter.finditer(log, wake.end(), end))
        states = list(callback.finditer(log, wake.end(), end))
        require(entries and states and states[-1][1] == b"true" and entries[-1].start() < states[-1].start(),
                "missing Launcher3 input focus confirmation")
        elapsed = (stamp(states[-1]) - stamp(wake)).total_seconds()
        require(0 <= elapsed < 3600, "discontinuous VM input clock")
        timings.append(elapsed)
    return tuple(timings)


def gesture_times(log, server, owners):
    """Correlate the last focused Launcher window with both input dispatches."""
    system = check_processes(log, server)
    _, (pid, uid), _, _ = owners
    app = STAMP + uid + rb" +" + pid + rb" +" + pid + rb" D "
    component = re.escape(HOME + b"/" + CLASS)
    entries = list(re.finditer(system + rb"input_focus: \[Focus entering ([0-9a-f]+) "
                               + component + rb",reason=", log, re.M))
    require(entries, "missing Launcher input window")
    target = entries[-1][1] + b" " + component
    interactions = list(re.compile(system + rb"input_interaction: Interaction with: \[" + target
                                   + rb"(?:,[^\n]*)?\], on displayId 0\r?$", re.M)
                        .finditer(log, entries[-1].end()))
    require(len(interactions) == 2, "expected swipe and Back on the focused window")
    require(not re.compile(app + rb"StatsLog: LAUNCHER_WORKSPACE_LONGPRESS\r?$", re.M)
            .search(log, interactions[0].end(), interactions[1].start()),
            "Launcher received workspace long press instead of swipe")
    result = []
    for event, end, state, action in ((interactions[0], interactions[1].start(), b"AllApps", b"OPEN_UP"),
                                      (interactions[1], len(log), b"Normal", b"EXIT")):
        transitions = list(re.compile(app + rb"LauncherStateManager: StateManager\.onStateTransitionEnd: "
                                      rb"state: (\w+)\r?$", re.M).finditer(log, event.end(), end))
        require(len(transitions) == 1 and transitions[0][1] == state
                and re.compile(app + rb"StatsLog: LAUNCHER_ALLAPPS_" + action + rb"\r?$", re.M)
                .search(log, event.end(), end), "missing Launcher gesture confirmation")
        elapsed = (stamp(transitions[0]) - stamp(event)).total_seconds()
        require(0 <= elapsed < 3600, "discontinuous gesture clock")
        result.append(elapsed)
    return tuple(result)


def check_gesture(report, dumps, owners):
    """Match three stable Launcher3 states to the original task on display zero."""
    _, (pid, uid), token, task = owners
    require(len(dumps) == 3, "missing gesture dumps")
    activity = (b"  ACTIVITY " + SHORT + b" " + format(int(token), "x").encode()
                + b" pid=" + pid + b" userId=0 uid=" + uid)
    summary = []
    for dump, expected, marker in zip(dumps, (b"Normal", b"AllApps", b"Normal"),
                                      (b"swipe", b"back", b"done")):
        task_line = rb"TASK [^\n]+ id=" + task + rb" userId=0"
        display = rb" displayId=0\(type=[A-Z_]+\)"
        require(len(re.findall(rb"^TASK ", dump, re.M)) == 1
                and len(re.findall(rb"^  ACTIVITY ", dump, re.M)) == 1
                and re.search(rb"^" + task_line + display + rb"\n" + re.escape(activity)
                              + display + rb"$", dump, re.M), "gesture task or activity mismatch")
        require(not re.search(rb"TIMEOUT|Permission Denial|Permission denied|Failure while dumping", dump),
                "failed gesture dump")
        rows = [line.strip() for line in dump.splitlines()]
        require(rows.count(b"StateManager:") == 1 and rows.count(b"mWorkspaceLoading=false") == 1,
                "Launcher not ready")
        index = rows.index(b"StateManager:")
        fields = rows[index + 1:index + 6]
        require(len(fields) == 5 and fields[1:3] == [b"mCurrentStableState:" + expected, b"mState:" + expected]
                and fields[4] == b"isInTransition:false", "unexpected Launcher gesture state")
        summary.extend(line for line in dump.splitlines()
                       if re.search(rb"ACTIVITY |mCurrentStableState:|mState:|isInTransition:|mWorkspaceLoading=", line))
        summary.append(marker)
    require(report.splitlines() == summary, "gesture report or command order mismatch")


def check_keyguard(windows):
    require(re.findall(rb"^    isKeyguardShowing=(\w+)\r?$", windows, re.M) == [b"false"],
            "lock screen visibility unconfirmed")


def check_windows(raw, ui, launcher, token, task):
    windows = raw.replace(b"\r\n", b"\n")
    require(not re.search(rb"DUMP TIMEOUT|Permission Denial|Permission denied", windows),
            "window dump failed")

    def section(title):
        blocks = re.split(rb"^WINDOW MANAGER ", windows, flags=re.M)
        found = [part for part in blocks if part.startswith(title + b" (dumpsys window ")]
        require(len(found) == 1, "missing or repeated window dump section")
        return found[0]

    display = section(b"DISPLAY CONTENTS")
    entries = section(b"WINDOWS")
    require(re.findall(rb"^  Display: mDisplayId=(\d+)", display, re.M) == [b"0"],
            "expected one primary display")
    require(re.findall(rb"^  mSleeping=(\w+)", display, re.M) == [b"false"] and
            re.findall(rb"^    mAwake=(\w+) mScreenOnEarly=(\w+) mScreenOnFully=(\w+)",
                       display, re.M) == [(b"true",) * 3], "display asleep or not fully on")
    require(re.findall(rb"^  mSystemBooted=(\w+) mDisplayEnabled=(\w+)$", entries, re.M)
            == [(b"true", b"true")], "display not enabled")
    activity = b"ActivityRecord{" + token + b" u0 " + SHORT + b" t" + task + b"}"
    require(re.findall(rb"^  mFocusedApp=(.*)$", display, re.M) == [activity],
            "focused activity changed")
    blocks = re.split(rb"^  Window #\d+ ", entries, flags=re.M)[1:]
    for package, title, process in ((UI, b"StatusBar", ui), (HOME, HOME + b"/" + CLASS, launcher)):
        pid, uid = process[:2]
        header = rb"(Window\{[a-f0-9]+ u0 " + re.escape(title) + rb"\}):\n"
        found = [(m[1], block) for block in blocks if (m := re.match(header, block))]
        require(len(found) == 1, "missing or ambiguous window for " + package.decode())
        window, block = found[0]
        if package == HOME:
            require(re.findall(rb"^  mCurrentFocus=(.*)$", display, re.M) == [window],
                    "QuickstepLauncher lacks focus")
        task_field = b" taskId=" + task if package == HOME else b""
        require(re.search(rb"^    mDisplayId=0" + task_field + rb" mSession=Session\{[a-f0-9]+ "
                          + pid + rb":", block, re.M)
                and re.search(rb"^    mOwnerUid=" + uid + rb" .* package=" + re.escape(package)
                              + rb" ", block, re.M), "window owner or task changed")
        for field, value in ((b"mHasSurface", b"true"), (b"Surface: shown", b"true"),
                             (b"mDrawState", b"HAS_DRAWN"), (b"isOnScreen", b"true"),
                             (b"isVisible", b"true")):
            require(re.findall(rb"\b" + field + rb"=(\w+)", block) == [value],
                    "unverified surface for " + package.decode())


def check_launch(console, log, server, windows, *, search_widget=False, resumed_window=False,
                 retained=False, recreated=False, user_boot=False):
    require(sum((search_widget, resumed_window, retained, recreated, user_boot)) <= 1, "choose a single diagnostic")
    require((windows is None) == (search_widget or user_boot), "expected window dump or explicit diagnostic")
    system = check_processes(log, server)
    check_widgets(log, server)

    def event(pattern, offset=0):
        match = re.compile(system + pattern + rb"\r?$", re.M).search(log, offset)
        require(match, "missing system_server event " + pattern.split(b":")[0].decode())
        return match

    require(re.search(rb"init: processing action \(sys\.boot_completed=1\) from "
                      rb"\(/system/etc/init/hw/init\.rc:\d+\)\r?$", console, re.M),
            "missing init sys.boot_completed trigger")
    unlocked = event(rb"am_user_state_changed: \[0,3\]")

    def process(package):
        name = re.escape(package)
        starts = list(re.finditer(system + rb"am_proc_start: \[0,(" + PID + rb"),(\d+),"
                                  + name + rb",[^,]*,[^\n]*\]\r?$", log, re.M))
        require(len(starts) == 1, "expected one start of " + package.decode())
        pid, uid = starts[0].groups()
        bound = event(rb"am_proc_bound: \[0," + pid + b"," + name + rb"\]", starts[0].end())
        owner = b"u0_a%d" % (int(uid) - 10000) if 10000 <= int(uid) < 10010 else uid
        main = STAMP + owner + rb" +" + pid + rb" +" + pid + rb" I "
        return pid, uid, main, bound.end()

    launcher = process(HOME)
    if search_widget or user_boot:
        # Fresh user 0 and AOSP's default search provider. This checks the
        # widget crash regression independently of display or input state.
        provider = rb"ComponentInfo\{com\.android\.quicksearchbox/com\.android\.quicksearchbox\.SearchWidgetProvider\}"
        binding = event(rb"AppWidgetServiceImpl: Bound widget [1-9]\d* to provider "
                        rb"ProviderId\{uid:(\d+), app:\1, cmp:" + provider +
                        rb", profile:UserHandle\{0\}\}", max(unlocked.end(), launcher[3]))
        view = (launcher[2] + rb"OseWidgetView: setAppWidget providerInfo="
                rb"AppWidgetProviderInfo\(UserHandle\{0\}/" + provider + rb"\)\r?$")
        require(re.compile(view, re.M).search(log, binding.end()),
                "Launcher did not attach the search provider")
        if search_widget:
            return

    post = event(rb"UserController: Posting BOOT_COMPLETED user #0", unlocked.end())
    if not resumed_window:
        finished = event(rb"UserController: Finished processing BOOT_COMPLETED for u0", post.end())

    ui = process(UI)
    require(len({server, ui[0], launcher[0]}) == 3, "reused PID")
    require(re.compile(ui[2] + rb"SystemUIService: Topological CoreStartables completed in "
                       rb"[1-9]\d* iterations\r?$", re.M).search(log, ui[3]),
            "missing SystemUIService startup")
    restart = event(rb"wm_restart_activity: \[0,(\d+),(\d+)," + re.escape(SHORT) + rb"\]",
                    unlocked.end())
    token, task = restart.groups()
    after = max(launcher[3], restart.end())
    if user_boot:
        # A sleeping VM may stop Launcher before broadcast delivery completes.
        # Check the initial transition only. Never infer visibility from it.
        fallback = event(rb"wm_activity_launch_time: \[0,\d+,com\.android\.settings/\.FallbackHome,[1-9]\d*\]")
        require(fallback.end() < restart.start(), "expected FallbackHome before Launcher3")
        activity = rb"_called: \[" + token + b"," + re.escape(CLASS) + rb",[^\n]*\]\r?$"
        callbacks = re.compile(launcher[2] + rb"wm_on_(resume|top_resumed_gained|paused|stop|destroy)"
                               + activity, re.M)
        states = [m[1] for m in callbacks.finditer(log, after)]
        require(states[:2] == [b"resume", b"top_resumed_gained"], "missing initial Launcher3 resume")
        return ui[:2], launcher[:2], token, task
    if resumed_window or retained or recreated:
        # A stopped launch may have no cold-start timing. Require direct
        # evidence of the later wakeup instead, only in this diagnostic.
        stopped = event(rb"wm_stop_activity: \[0," + token + b"," + re.escape(SHORT) + rb"\]", after)
        gone = re.compile(ui[2] + rb"KeyguardTransitionRepository: FINISHED transition: "
                          rb"TransitionStep\(from=LOCKSCREEN, to=GONE, value=1\.0, "
                          rb"transitionState=FINISHED,", re.M).search(log, max(post.end(), stopped.end(), ui[3]))
        require(gone, "missing completed lock screen transition")
        check_keyguard(windows)
        if recreated:
            relaunch = event(rb"wm_relaunch_resume_activity: \[0," + token + b"," + task + b","
                             + re.escape(SHORT) + rb",[0-9a-fA-F]+\]", max(post.end(), stopped.end()))
            after = relaunch.end()
        elif retained:
            # Android can resume the same task while SystemUI is still animating.
            resumed = event(rb"wm_resume_activity: \[0," + token + b"," + task + b","
                            + re.escape(SHORT) + rb"\]", max(post.end(), stopped.end()))
            after = resumed.end()
        else:
            after = gone.end()
    else:
        event(rb"wm_activity_launch_time: \[0," + token + b"," + re.escape(SHORT) + rb",\d+\]",
              restart.end())
    lifecycle = re.compile(launcher[2] + rb"wm_on_(resume|top_resumed_gained|top_resumed_lost|"
                           rb"paused|stop|destroy)_called: \[" + token + b"," + re.escape(CLASS)
                           + rb",[^\n]*\]\r?$", re.M)
    states = list(lifecycle.finditer(log, after))
    require(len(states) >= 2 and [s[1] for s in states[-2:]] == [b"resume", b"top_resumed_gained"],
            "QuickstepLauncher did not retain top-resumed state")
    if recreated:
        callbacks = re.compile(launcher[2] + rb"wm_on_(\w+)_called: \[" + token + b","
                               + re.escape(CLASS) + rb",[^\n]*\]\r?$", re.M)
        sequence = [m[1] for m in callbacks.finditer(log, after)]
        require(sequence == [b"destroy", b"create", b"start", b"resume", b"top_resumed_gained"],
                "incomplete Launcher3 recreation")
    if retained or recreated:
        require(states[-1].end() < gone.start() < finished.start(),
                "expected top-resumed Launcher3 before keyguard exit and broadcast completion")
    later = log[states[-1].end():]
    require(not re.search(system + rb"wm_set_resumed_activity: \[0,(?!"
                          + re.escape(SHORT) + rb",)", later, re.M),
            "different resumed activity")
    require(not re.search(launcher[2] + rb"wm_on_top_resumed_gained_called: \[(?!"
                          + token + b"," + re.escape(CLASS) + rb",)", later, re.M),
            "different top-resumed activity")
    require(not re.search(system + rb"(?:wm_(?:pause|stop|destroy)_activity: \[0," + token
                          + rb",|screen_toggled: 0\b|wm_(?:restart|resume)_activity: \[0,)", later, re.M),
            "activity changed or display went to sleep")
    check_windows(windows, ui, launcher, token, task)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("console", type=Path)
    parser.add_argument("logcat", nargs="+", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--resumed-window", type=Path, help="check the visible desktop after a lock screen transition only")
    mode.add_argument("--recreated-window", type=Path,
                      help="check the focused desktop after Launcher3 activity recreation")
    mode.add_argument("--retained-window", type=Path,
                      help="check a task resumed during keyguard exit through broadcast completion")
    mode.add_argument("--window", type=Path, help="final dumpsys window -a")
    mode.add_argument("--search-widget", action="store_true", help="check the fresh user search widget binding")
    mode.add_argument("--widgets-only", action="store_true", help="check service startup only")
    mode.add_argument("--dismiss-timing", action="store_true", help="diagnose the VM screen timeout race only")
    mode.add_argument("--dismiss-startup", action="store_true", help="diagnose premature VM dismissal only")
    args = parser.parse_args()
    try:
        console = read_local(args.console, 64 << 20)
        # Empty rotation slots contain no observations. Missing files must still fail.
        traces = [read_local(p, 8 << 20) for p in args.logcat if not p.is_file() or p.stat().st_size]
        server, log = fork(console, b"\n".join(traces))
        if args.dismiss_startup:
            early, ready = dismissal_timing(log, server, startup=True)
            print(f"VM request to missing delegate {early:.3f}s, to lock screen {ready:.3f}s. Focus unverified.")
        elif args.dismiss_timing:
            invoke, sleep = dismissal_timing(log, server)
            print(f"VM request to SystemUI {invoke:.3f}s, to screen timeout {sleep:.3f}s. Focus unverified.")
        elif args.widgets_only:
            check_widgets(log, server)
            print("PASS AppWidgetService started. Launcher and boot completion unverified.")
        elif args.recreated_window:
            check_launch(console, log, server, read_local(args.recreated_window, 8 << 20), recreated=True)
            print("PASS focused Launcher3 after activity recreation and BOOT_COMPLETED. Cold launch unverified.")
        elif args.retained_window:
            check_launch(console, log, server, read_local(args.retained_window, 8 << 20), retained=True)
            print("PASS Launcher3 retained top state through BOOT_COMPLETED and has focus. Cold launch unverified.")
        elif args.resumed_window:
            check_launch(console, log, server, read_local(args.resumed_window, 8 << 20), resumed_window=True)
            print("PASS visible SystemUI and focused Launcher3 after wakeup. Broadcast completion and cold launch unverified.")
        elif args.search_widget:
            check_launch(console, log, server, None, search_widget=True)
            print("PASS Launcher3 attached the search widget. Screen visibility unverified.")
        else:
            check_launch(console, log, server, read_local(args.window, 8 << 20))
            print("PASS AppWidgetService, BOOT_COMPLETED, visible SystemUI and focused Launcher3.")
    except (OSError, ValueError) as error:
        parser.error(str(error) if isinstance(error, ValueError) else "cannot read logs")
