"""Synthetic Android 17 records, not evidence that a guest booted."""
import unittest
from check_launch import check_gesture, check_wake_transition, check_launch, check_widgets, dismissal_timing, fork

CONSOLE = b"[ 1223.100000] init: processing action (sys.boot_completed=1) from (/system/etc/init/hw/init.rc:999)\r\n"
LOG = b"""1000 680 680 D SystemServerTiming: StartAppWidgetService
1000 680 680 I SystemServiceManager: Starting com.android.server.appwidget.AppWidgetService
1000 680 680 V SystemServerTiming: StartAppWidgetService took to complete: 51ms
1000 680 681 I am_proc_start: [0,701,10030,com.android.systemui,service,com.android.systemui/.SystemUIService]
1000 680 682 I am_proc_bound: [0,701,com.android.systemui]
10030 701 701 I SystemUIService: Topological CoreStartables completed in 5 iterations
1000 680 681 I am_proc_start: [0,703,10044,com.android.launcher3,activity,com.android.launcher3/.uioverrides.QuickstepLauncher]
1000 680 682 I am_proc_bound: [0,703,com.android.launcher3]
1000 680 681 I am_user_state_changed: [0,3]
1000 680 688 I wm_restart_activity: [0,143,3,com.android.launcher3/.uioverrides.QuickstepLauncher]
10044 703 703 I wm_on_resume_called: [143,com.android.launcher3.uioverrides.QuickstepLauncher,RESUME_ACTIVITY,12]
10044 703 703 I wm_on_top_resumed_gained_called: [143,com.android.launcher3.uioverrides.QuickstepLauncher,topStateChangedWhenResumed]
1000 680 695 I wm_activity_launch_time: [0,143,com.android.launcher3/.uioverrides.QuickstepLauncher,1305]
1000 680 696 I UserController: Posting BOOT_COMPLETED user #0
1000 680 696 I UserController: Finished processing BOOT_COMPLETED for u0
"""
STAMP = b"12-19 20:57:26.942098  "
LOG = b"".join(STAMP + row for row in LOG.splitlines(True))
WINDOWS = b"""WINDOW MANAGER DISPLAY CONTENTS (dumpsys window displays)
  Display: mDisplayId=0 (organized)
  mSleeping=false mAllSleepTokens=[]
  mFocusedApp=ActivityRecord{143 u0 com.android.launcher3/.uioverrides.QuickstepLauncher t3}
  mCurrentFocus=Window{f7 u0 com.android.launcher3/com.android.launcher3.uioverrides.QuickstepLauncher}
    mAwake=true mScreenOnEarly=true mScreenOnFully=true
WINDOW MANAGER WINDOWS (dumpsys window windows)
  Window #0 Window{7a u0 StatusBar}:
    mDisplayId=0 mSession=Session{abc 701:u0a10030}
    mOwnerUid=10030 showForAllUsers=true package=com.android.systemui appop=NONE
    mHasSurface=true isReadyForDisplay()=true
      Surface: shown=true      mDrawState=HAS_DRAWN
    isOnScreen=true
    isVisible=true
  Window #1 Window{f7 u0 com.android.launcher3/com.android.launcher3.uioverrides.QuickstepLauncher}:
    mDisplayId=0 taskId=3 mSession=Session{def 703:u0a10044}
    mOwnerUid=10044 showForAllUsers=false package=com.android.launcher3 appop=NONE
    mHasSurface=true isReadyForDisplay()=true
      Surface: shown=true      mDrawState=HAS_DRAWN
    isOnScreen=true
    isVisible=true
  mSystemBooted=true mDisplayEnabled=true
"""


class LaunchTests(unittest.TestCase):
    def test_launcher_gesture(self):
        owners = ((b"701", b"10030"), (b"703", b"10044"), b"143", b"3")
        base = b"""TASK com.android.launcher3 id=3 userId=0 displayId=0(type=INTERNAL)
  ACTIVITY com.android.launcher3/.uioverrides.QuickstepLauncher 8f pid=703 userId=0 uid=10044 displayId=0(type=INTERNAL)
    mWorkspaceLoading=false
    StateManager:
        mLastStableState:Normal
        mCurrentStableState:Normal
        mState:Normal
        mRestState:null
        isInTransition:false
"""
        apps = base.replace(b"State:Normal", b"State:AllApps")
        dumps = [base, apps, base]
        report = b""
        for dump, marker in zip(dumps, (b"swipe", b"back", b"done")):
            rows = dump.splitlines()
            report += b"\n".join([rows[1], rows[2], rows[5], rows[6], rows[8], marker]) + b"\n"
        check_gesture(report, dumps, owners)
        for before, after in ((b"8f", b"90"), (b"id=3 ", b"id=4 "), (b"pid=703", b"pid=704"),
                              (b"uid=10044", b"uid=10045"), (b"AllApps", b"Normal"),
                              (b"displayId=0", b"displayId=1"), (b"false", b"true"),
                              (b"mState:AllApps", b"mState:Normal"), (b"StateManager:", b"DUMP TIMEOUT")):
            with self.subTest(field=before), self.assertRaises(ValueError):
                check_gesture(report.replace(before, after), [base, apps.replace(before, after), base], owners)
        with self.assertRaises(ValueError):
            check_gesture(report.replace(b"back", b"swipe"), dumps, owners)

    def test_post_broadcast_wake(self):
        owners = ((b"701", b"10030"), (b"703", b"10044"), b"143", b"3")
        system = STAMP + b"1000 680 691 I "
        on = system + b"screen_toggled: 1\n"
        off = system + b"screen_toggled: 0\n"
        gained = next(row for row in LOG.splitlines(True) if b"wm_on_top_resumed_gained" in row)
        resume = next(row for row in LOG.splitlines(True) if b"wm_on_resume_called" in row)
        lost = gained.replace(b"gained", b"lost")
        boot = on + off + LOG.replace(gained, gained + lost)
        wake = on + resume + gained
        check_wake_transition(boot + wake, b"680", owners)
        sleep = system + b"PowerManagerService: Going to sleep due to sleep_button (uid 1000, ...)\n"
        two = boot + wake + sleep + off + lost + wake
        check_wake_transition(boot + wake + sleep + lost + off + wake, b"680", owners, repeat=True)
        check_wake_transition(two, b"680", owners, repeat=True)
        for bad in (boot + wake, boot + on + sleep + off + lost + wake, boot + wake + sleep + off + wake,
                    two.replace(sleep, b""), two.replace(sleep, sleep * 2),
                    boot + wake + lost + sleep + off + wake,
                    boot + wake + sleep + off + lost + on, two + off,
                    boot + wake + sleep + off + lost + wake.replace(b"703", b"704")):
            with self.assertRaises(ValueError):
                check_wake_transition(bad, b"680", owners, repeat=True)
        for bad in (two, LOG + wake, on + off + on + LOG, boot + on,
                    boot.replace(lost, b"") + wake, boot.replace(gained, b"") + wake,
                    boot.replace(resume + gained + lost, b"") + wake,
                    boot + on + gained, boot + wake + resume,
                    boot + wake.replace(b"143", b"144"), boot + wake.replace(b"703", b"704"),
                    boot + wake + off, boot + wake + lost):
            with self.assertRaises(ValueError):
                check_wake_transition(bad, b"680", owners)

    def test_search_provider_is_bound_then_attached_by_launcher(self):
        provider = b"ComponentInfo{com.android.quicksearchbox/com.android.quicksearchbox.SearchWidgetProvider}"
        bind = (STAMP + b"1000 680 691 I AppWidgetServiceImpl: Bound widget 2 to provider "
                b"ProviderId{uid:10059, app:10059, cmp:" + provider + b", profile:UserHandle{0}}\n")
        attach = (STAMP + b"10044 703 703 I OseWidgetView: setAppWidget providerInfo="
                  b"AppWidgetProviderInfo(UserHandle{0}/" + provider + b")\n")
        check_launch(CONSOLE, LOG + bind + attach, b"680", None, search_widget=True)
        for invalid in (bind, attach, attach + bind, bind + attach.replace(b" 703 ", b" 705 "),
                        bind.replace(b" 680 ", b" 679 ") + attach, bind + attach.replace(b"{0}", b"{1}"),
                        bind + attach.replace(b"SearchWidgetProvider", b"OtherProvider"),
                        bind + attach + STAMP + b"1000 680 681 I am_crash: [703,0,com.android.launcher3,0]"):
            with self.assertRaises(ValueError):
                check_launch(CONSOLE, LOG + invalid, b"680", None, search_widget=True)

    def test_vm_sleep_during_dismissal(self):
        request = STAMP + b"shell 55 55 I VMcheck : single nonsecure keyguard dismissal requested\n"
        invoke = (b"12-19 20:59:18.942098 10030 701 701 I LegacyActivityStarterInternalImpl: "
                  b"Invoking dismissKeyguardThenExecute, afterKeyguardGone: false\n")
        sleep = (b"12-19 20:59:14.942098 1000 680 700 I PowerManagerService: Going to sleep due to timeout "
                 b"(uid 1000, screenOffTimeout=3600000, activityTimeoutWM=10000, maxDimRatio=0.2)...\n")
        trial = LOG + request + sleep + invoke
        self.assertEqual(dismissal_timing(trial, b"680"), (112, 108))
        for bad in (trial + request, trial + LOG, LOG + invoke + request + sleep,
                    trial.replace(b"701 701 I Legacy", b"701 709 I Legacy"),
                    trial.replace(b"680 700", b"681 700"), trial.replace(b"20:59:", b"19:59:"),
                    trial.replace(b"WM=10000", b"WM=60000"), LOG + request + sleep):
            with self.assertRaises(ValueError):
                dismissal_timing(bad, b"680")

    def test_dismiss_before_lockscreen_ready(self):
        request = STAMP + b"shell 55 55 I VMcheck : single nonsecure keyguard dismissal requested\n"
        invoke = (STAMP + b"10030 701 701 I LegacyActivityStarterInternalImpl: "
                  b"Invoking dismissKeyguardThenExecute, afterKeyguardGone: false\n")
        early = (STAMP + b"10030 701 701 D PrimaryBouncerInteractor: PrimaryBouncerInteractor#show "
                 b"is being called before the primaryBouncerDelegate is set. Exiting.\n")
        ready = (b"12-19 20:59:18.942098 10030 701 709 I KeyguardTransitionRepository: "
                 b"FINISHED transition: TransitionStep(from=OFF, to=LOCKSCREEN, value=1.0, "
                 b"transitionState=FINISHED, ownerName=KeyguardTransitionRepository(boot))\n")
        trial = LOG + request + invoke + early + ready
        self.assertEqual(dismissal_timing(trial, b"680", startup=True), (0, 112))
        for bad in (trial + request, trial + ready, LOG + request + invoke + ready + early,
                    trial.replace(b"701 701 D", b"701 709 D"), trial.replace(b"701 709 I", b"702 709 I"),
                    trial.replace(b"from=OFF", b"from=GONE"), trial.replace(early, b"")):
            with self.assertRaises(ValueError):
                dismissal_timing(bad, b"680", startup=True)

    def test_resumed_window_is_independent_of_cold_launch(self):
        rows = LOG.splitlines(keepends=True)
        stop = STAMP + b"1000 680 688 I wm_stop_activity: [0,143,com.android.launcher3/.uioverrides.QuickstepLauncher]\n"
        gone = (STAMP + b"10030 701 701 I KeyguardTransitionRepository: FINISHED transition: "
                b"TransitionStep(from=LOCKSCREEN, to=GONE, value=1.0, transitionState=FINISHED, ownerName=test)\n")
        log = b"".join(rows[:-5]) + stop + rows[-2] + gone + b"".join(rows[-5:-3])
        window = WINDOWS.replace(b"  mSleeping", b"    isKeyguardShowing=false\n  mSleeping")
        check_launch(CONSOLE, log, b"680", window, resumed_window=True)
        with self.assertRaises(ValueError):
            check_launch(CONSOLE, log, b"680", window)
        for bad in (log.replace(stop, b""), log.replace(gone, b""), log.replace(b"701 701 I Key", b"701 702 I Key"),
                    log.replace(b"to=GONE", b"to=OFF"), log + stop, log.replace(rows[-4], b"")):
            with self.assertRaises(ValueError):
                check_launch(CONSOLE, bad, b"680", window, resumed_window=True)
        for bad in (WINDOWS, window.replace(b"Showing=false", b"Showing=true"),
                    window.replace(b"HAS_DRAWN", b"DRAW_PENDING")):
            with self.assertRaises(ValueError):
                check_launch(CONSOLE, log, b"680", bad, resumed_window=True)

    def test_retained_through_broadcast(self):
        rows = LOG.splitlines(keepends=True)
        stop = STAMP + b"1000 680 688 I wm_stop_activity: [0,143,com.android.launcher3/.uioverrides.QuickstepLauncher]\n"
        resume = stop.replace(b"wm_stop", b"wm_resume").replace(b"143,", b"143,3,")
        gone = (STAMP + b"10030 701 701 I KeyguardTransitionRepository: FINISHED transition: "
                b"TransitionStep(from=LOCKSCREEN, to=GONE, value=1.0, transitionState=FINISHED, ownerName=test)\n")
        log = b"".join(rows[:-5]) + stop + rows[-2] + resume + b"".join(rows[-5:-3]) + gone + rows[-1]
        window = WINDOWS.replace(b"  mSleeping", b"    isKeyguardShowing=false\n  mSleeping")
        check_launch(CONSOLE, log, b"680", window, retained=True)
        for bad in (log.replace(resume, b""), log.replace(resume, resume.replace(b",3,", b",4,")),
                    log.replace(gone, b""), log.replace(rows[-1], b""), log + stop,
                    log.replace(gone + rows[-1], rows[-1] + gone),
                    log.replace(rows[-4] + gone, gone + rows[-4])):
            with self.assertRaises(ValueError):
                check_launch(CONSOLE, bad, b"680", window, retained=True)
        with self.assertRaises(ValueError):
            check_launch(CONSOLE, log, b"680", window)

    def test_recreated_before_broadcast_completion(self):
        rows = LOG.splitlines(keepends=True)
        stop = STAMP + b"1000 680 688 I wm_stop_activity: [0,143,com.android.launcher3/.uioverrides.QuickstepLauncher]\n"
        relaunch = (STAMP + b"1000 680 688 I wm_relaunch_resume_activity: "
                    b"[0,143,3,com.android.launcher3/.uioverrides.QuickstepLauncher,80000000]\n")
        gone = (STAMP + b"10030 701 701 I KeyguardTransitionRepository: FINISHED transition: "
                b"TransitionStep(from=LOCKSCREEN, to=GONE, value=1.0, transitionState=FINISHED, ownerName=test)\n")
        callbacks = [rows[-5].replace(b"_resume_", b"_" + action + b"_")
                     for action in (b"destroy", b"create", b"start")]
        events = [stop, rows[-2], relaunch, *callbacks, rows[-5], rows[-4], gone, rows[-1]]
        log = b"".join(rows[:-5] + events)
        window = WINDOWS.replace(b"  mSleeping", b"    isKeyguardShowing=false\n  mSleeping")
        check_launch(CONSOLE, log, b"680", window, recreated=True)
        for event in events:
            with self.assertRaises(ValueError):
                check_launch(CONSOLE, log.replace(event, b""), b"680", window, recreated=True)
        for bad in (log.replace(b",3,com.android.launcher3/.uioverrides.QuickstepLauncher,80000000",
                                b",4,com.android.launcher3/.uioverrides.QuickstepLauncher,80000000"),
                    log + callbacks[0], log.replace(callbacks[1], callbacks[1].replace(b"703", b"704"))):
            with self.assertRaises(ValueError):
                check_launch(CONSOLE, bad, b"680", window, recreated=True)
        with self.assertRaises(ValueError):
            check_launch(CONSOLE, log, b"680", window, retained=True)

    def test_complete(self):
        check_launch(CONSOLE, LOG, b"680", WINDOWS)

    def test_fork_and_widgets(self):
        console = (b"Kernel command line: test\n"
                   b"init: ... started service 'zygote' has pid 329\n" + CONSOLE)
        start = STAMP + b"root 329 329 I Zygote  : System server process 680 has been created\n"
        server, log = fork(console, start + LOG)
        check_widgets(log, server)
        check_launch(console, log, server, WINDOWS)
        with self.assertRaises(ValueError):
            fork(console, start + start + LOG)
        with self.assertRaises(ValueError):
            fork(console, start.replace(b"329 329", b"330 330") + LOG)
        with self.assertRaises(ValueError):
            check_widgets(LOG.replace(b"680 680 D", b"680 681 D"), server)
        with self.assertRaises(ValueError):
            check_widgets(b"\n".join(reversed(LOG.splitlines())), server)

    def test_missing_event(self):
        for row in LOG.splitlines(True):
            with self.subTest(row=row), self.assertRaises(ValueError):
                check_launch(CONSOLE, LOG.replace(row, b""), b"680", WINDOWS)
        with self.assertRaises(ValueError):
            check_launch(b"", LOG, b"680", WINDOWS)

    def test_unrelated_or_stale_log(self):
        for old, new in [(b"for u0", b"for u0, package: other"), (b"for u0", b"for u10"),
                         (b"680 695", b"681 695"), (b"701 701", b"701 702"),
                         (b"143,3", b"144,3"), (b"703 703", b"704 704"),
                         (b"QuickstepLauncher", b"OtherLauncher")]:
            with self.subTest(old=old), self.assertRaises(ValueError):
                check_launch(CONSOLE, LOG.replace(old, new), b"680", WINDOWS)
        for extra in [b"1000 680 685 I am_proc_died: [0,701,com.android.systemui,0,1]",
                      b"10044 703 703 I wm_on_top_resumed_lost_called: [143,com.android.launcher3.uioverrides.QuickstepLauncher,test]"]:
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                check_launch(CONSOLE, LOG + STAMP + extra, b"680", WINDOWS)

    def test_window_scope(self):
        for field in [b"StatusBar", b"mCurrentFocus", b"mDisplayId=0", b"701:", b"703:", b"mOwnerUid=10044",
                      b"mHasSurface=true", b"shown=true", b"HAS_DRAWN", b"isOnScreen=true", b"isVisible=true"]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                check_launch(CONSOLE, LOG, b"680", WINDOWS.replace(field, b"MISSING", 1))

    def test_crash_and_sleep(self):
        for event in (b"am_crash: [703,0,com.android.launcher3,0,java.lang.NullPointerException]",
                      b"am_crash: [701,0,com.android.systemui,0,Exception]",
                      b"am_crash: [0,703,com.android.launcher3,0,Exception]",
                      b"am_anr: [0,703,com.android.launcher3,0,timeout]",
                      b"wm_pause_activity: [0,143,com.android.launcher3/.uioverrides.QuickstepLauncher,userLeaving=false,sleep]",
                      b"wm_stop_activity: [0,143,com.android.launcher3/.uioverrides.QuickstepLauncher]",
                      b"wm_set_resumed_activity: [0,other/.Home,reason]", b"screen_toggled: 0"):
            with self.subTest(event=event), self.assertRaises(ValueError):
                check_launch(CONSOLE, LOG + STAMP + b"1000 680 710 I " + event, b"680", WINDOWS)
        check_launch(CONSOLE, LOG + STAMP + b"1000 680 710 I am_crash: [800,0,other,0]",
                     b"680", WINDOWS)

    def test_stale_focus(self):
        for old, new in [(b"mSleeping=false", b"mSleeping=true"),
                         (b"mScreenOnFully=true", b"mScreenOnFully=false"),
                         (b"mAwake=true", b"mAwake=false"), (b"mDisplayEnabled=true", b"mDisplayEnabled=false"),
                         (b"mCurrentFocus=Window{f7", b"mCurrentFocus=null\n  old=Window{f7"),
                         (b"Window #1 Window{f7", b"Window #1 Window{b2"),
                         (b"ActivityRecord{143", b"ActivityRecord{153"),
                         (b"taskId=3", b"taskId=1"), (b"isVisible=true", b"isVisible=false")]:
            with self.subTest(field=old), self.assertRaises(ValueError):
                check_launch(CONSOLE, LOG, b"680", WINDOWS.replace(old, new))
        for bad in (WINDOWS + WINDOWS, WINDOWS + b"DUMP TIMEOUT",
                    WINDOWS.replace(b"  mFocusedApp=", b"  mCurrentFocus=null\n  mFocusedApp=")):
            with self.assertRaises(ValueError):
                check_launch(CONSOLE, LOG, b"680", bad)
