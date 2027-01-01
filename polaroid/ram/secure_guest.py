"""Boot a Cortex-A7 virt machine with TF-A or the virtual Rockchip monitor and OP-TEE on a private snapshot."""
from contextlib import ExitStack
import re
import tempfile
import subprocess
import time


# The virtual PL011 can be enabled with zero baud divisors at TF-A handoff.
# Explicit options keep Linux from dividing by zero during console detection.
BOOTARGS = "console=ttyAMA0,115200n8 rdinit=/init loglevel=8 panic=1 clk_ignore_unused pd_ignore_unused"


# QEMU userdebug serial shell only. Binder registration can precede
# a usable display and package permission checks by several minutes.
# Separate filtered stream for the two disposable desktop consoles.
_STORAGE_LOG = (
    b"logcat -b events -b system -b main -v threadtime -v monotonic "
    b"-e '^([[]([0-9]+,[0-9]+,([0-9]+,|com[.]android[.]providers[.]media[.]module)|"
    b"system_server,1,ActivityManager:procStart,)|"
    b"Attached media from |Cloud-Media-in-Photo-Picker|"
    b"Created SystemJob|Leveldb connection|"
    b"Work manager not|Using custom thread|"
    b"attachVolume[(]|Backup and recovery setup|Successfully set up backup|Failure in setting up backup|"
    b"Creating and starting|Notifying volume|"
    b"B(inding|ound) to the ExternalStorage|"
    b"Service: |Starting (session|thread)|"
    b"Failed to (mount|notify) volume)' "
    b"DatabaseBackupAndRecovery:I WM-Schedulers:D FuseDaemon:I MediaProvider:V PickerSyncController:D WorkManagerInitializer:I "
    b"StorageUserConnection:I StorageSessionController:I "
    b"ExternalStorageServiceImpl:I FuseDaemonThread:I "
    b"StorageManagerService:I am_proc_start:I am_proc_bound:I am_proc_died:I dvm_lock_sample:I '*:S' &\n")

# Keep the longer live filters out of the one-shot shell line (1024 bytes).
STORAGE_LOG = (_STORAGE_LOG
               .replace(b"|Attached media", b"|Provider startup us |Media cold |Attached media")
               .replace(b"|com[.]android", b"|org[.]mid4x10[.]camera2probe|com[.]android[.]settings|com[.]android")
               .replace(b"|Backup and recovery", b"|Received db backup Fuse Daemon for: external_primary|Backup and recovery")
               .replace(b"DatabaseBackupAndRecovery:I", b"DatabaseBackupAndRecovery:D"))

# Keep transition errors on a separate line. The storage command already
# occupies almost all of the serial shell's 1024-byte input buffer.
TRANSITION_LOG = (
    b"logcat -b system -b main -v threadtime -v monotonic BLASTSyncEngine:W '*:S' & "
    b'sync_mode=$(getprop persist.wm.debug.shell_transit_blast) && echo "MID-sync-live=$sync_mode"\n'
)

# A live logcat reader can be killed before unlock. Replay retained
# warnings once before the picker, even when the live reader was silent.
TRANSITION_REPLAY = (
    b"logcat -d -b system -b main -v threadtime -v monotonic BLASTSyncEngine:W '*:S' "
    b"&& echo MID-sync-replay\n"
)

# One-shot replay for an idle guest shell. Keep exception causes, discard
# stack frames before PL011 and distinguish the replay from live logcat.
STORAGE_SNAPSHOT = (
    b"echo MID-time-start; " + _STORAGE_LOG.removesuffix(b" &\n").replace(b"logcat ", b"logcat -d ") +
    b" | sed -E '/StorageManagerService: (Failed to |Caused by: )/!{ /StorageManagerService: /d; };s/^/MT /' && "
    b"echo MID-time-end\n")

BRIGHTNESS_LOG = (
    b"logcat -b events -b main -b system -b crash -v brief "
    b"SystemServer:I AndroidRuntime:E Watchdog:W DisplayPowerController:D "
    b"Zygote:I boot_progress_preload_start:I boot_progress_preload_end:I "
    b"boot_progress_pms_ready:I BootAnimation:D ArtService:I artd:I PackageManager:I "
    # Native aborts during class preload can precede both the Zygote
    # process rename and a usable crash_dump. Retain fatal tags too.
    b"DisplayManagerService:I boot_progress_system_run:I boot_progress_ams_ready:I "
    b"boot_progress_enable_screen:I UserController:I ActivityManager:W PowerManagerService:I "
    b"main:W art:W zygote:W ZygoteInit:W crash_dump32:E '*:F' &\n"
)
# PackageManager readiness can precede publication of the activity
# Binder service. Bound the wait and never block the later battery probe.
PRELOAD_TIMEOUT = (
    b"for i in $(seq 1 30); do "
    b"if service check activity | grep -q '^Service activity: found$'; then "
    b"cmd activity set-app-zygote-preload-timeout 90000 && break; fi; sleep 1; done\n"
)

BRIGHTNESS_SWEEP = (
    # PowerManager overrides brightness until PHASE_BOOT_COMPLETED, even
    # when DisplayManager reports ON and echoes the requested setting.
    # Keep waiting for the boot property without spending the Binder budget.
    # Cap all post-property probes at 30, including at most 12 failed ones.
    b'ready=0; probes=0; failures=0; for i in $(seq 1 300); do '
    b'if [ "$(getprop sys.boot_completed)" = 1 ]; then '
    b'probes=$((probes+1)); '
    b'power=$({ dumpsys -t 20 power 2>&1 && echo ok; } | '
    # BatterySaverStateMachine prints another mBootCompleted later in the dump.
    # Require the PowerManagerService section and keep errors from the whole dump.
    b"""sed -n -e '/^Power Manager State:$/,/^  mSystemReady=/p' """
    b"""-e '/^ok$/p' -e '/DUMP TIMEOUT/p' -e '/Permission Denial/p' -e '/Permission denied/p' | """
    b'grep -E "^Power Manager State:$|^  mBootCompleted=|^  mSystemReady=|^ok$|DUMP TIMEOUT|Permission Denial|Permission denied"); '
    b'if [ "$power" != "$(printf "Power Manager State:\\n  mBootCompleted=true\\n  mSystemReady=true\\nok")" ]; then '
    b'case "$power" in *"DUMP TIMEOUT"*) reason=power-timeout;; '
    b'"$(printf "Power Manager State:\\n  mBootCompleted=false\\n  mSystemReady=true\\nok")") reason=power-pending;; '
    b'*) reason=power-dump;; esac; '
    b'elif ! settings put system screen_off_timeout 600000; then reason=settings; '
    b'elif ! input keyevent WAKEUP; then reason=input; else '
    b'state=$({ dumpsys -t 20 display 2>&1 && echo ok; } | '
    b'grep -E "^  mScreenState=|^ok$|DUMP TIMEOUT|Permission Denial|Permission denied"); '
    b'[ "$state" = "$(printf "  mScreenState=ON\\nok")" ] && { ready=1; break; }; '
    b'case "$state" in *"DUMP TIMEOUT"*) reason=display-timeout;; '
    b'*"mScreenState=OFF"*) reason=screen-off;; *) reason=display-dump;; esac; fi; '
    b'echo MID4X10-panel-wait=$reason; [ "$reason" = power-pending ] || failures=$((failures+1)); '
    b'[ "$failures" -lt 12 ] && [ "$probes" -lt 30 ] || break; fi; sleep 8; done; '
    b"if [ $ready = 1 ]; then echo MID4X10-power-boot-complete; "
    b"echo MID4X10-brightness-start; "
    b"for v in 0.25 0.75 0.5; do echo MID4X10-request=$v; "
    # The setting can change before DisplayPowerController applies it.
    # Do not advance to the next level on a stale or failed display dump.
    b'cmd display set-brightness "$v" || break; applied=0; retried=0; '
    # Only a complete dump at the target with a busy modulator earns
    # another read. Never send a new request during these last two probes.
    b'settling=0; for wait_s in 8 3 3 3 6 6; do '
    b'if [ "$wait_s" = 6 ]; then [ "$settling" = 1 ] || break; '
    b'echo MID4X10-brightness-settling=$v; fi; settling=0; sleep "$wait_s"; '
    b'reason=readback; level=$(cmd display get-brightness) || continue; reason=setting; '
    b'case "$v:$level" in 0.25:0.25|0.25:0.2519685|0.75:0.75|0.75:0.7519685|0.5:0.5) ;; '
    # A late update may restore the previous step, including its rounded
    # value. Retry only that case once, within the original polling budget.
    b'0.75:0.25|0.75:0.2519685|0.5:0.75|0.5:0.7519685) '
    b'if [ "$retried" = 0 ] && [ "$wait_s" != 6 ]; then retried=1; echo MID4X10-reapply=$v; '
    b'cmd display set-brightness "$v" || break; fi; continue;; '
    b'*) continue;; esac; '
    b'state=$({ dumpsys -t 20 display 2>&1 && echo ok; } | '
    # DisplayPowerState publishes mActualBacklight before requestDisplayState
    # returns. Wait for the modulator to finish that call as well.
    b'grep -E "^  m(ScreenState|ScreenBrightness|ScreenUpdatePending|ActualBacklight|'
    b'BacklightChangeInProgress)=|^ok$|DUMP TIMEOUT|Permission Denial|Permission denied"); '
    # Report only fixed categories on timeout. Never print raw display dumps.
    b'case "$state" in *"DUMP TIMEOUT"*) reason=dump-timeout;; '
    b'*"Permission Denial"*|*"Permission denied"*) reason=permission;; '
    b'*"mScreenState=OFF"*) reason=off;; '
    b'*"mScreenUpdatePending=true"*) reason=pending;; '
    b'*"mBacklightChangeInProgress=true"*) reason=changing;; '
    b'*"mScreenBrightness=$level"[[:space:]]*"mActualBacklight=$level"[[:space:]]*) reason=dump;; '
    b'*"mScreenBrightness=$level"[[:space:]]*) reason=backlight;; '
    b'*"mScreenBrightness="*) reason=display-level;; *) reason=dump;; esac; '
    b'expected=$(printf "  mScreenState=ON\\n  mScreenBrightness=%s\\n  mScreenUpdatePending=false'
    b'\\n  mActualBacklight=%s\\n  mBacklightChangeInProgress=" "$level" "$level"); '
    b'if [ "$state" = "$expected$(printf "true\\nok")" ]; then settling=1; continue; fi; '
    b'[ "$state" = "$expected$(printf "false\\nok")" ] || continue; '
    b'applied=1; echo MID4X10-result=$level; break; done; '
    b'[ "$applied" = 1 ] || { echo MID4X10-brightness-timeout; echo MID4X10-brightness-wait=$reason; break; }; done; '
    b"dumpsys -t 20 display | grep -iE 'BrightnessReason|mScreenBrightness=|mScreenState='; "
    b"else echo MID4X10-display-timeout; fi; echo MID4X10-brightness-end\n"
)


BRIGHTNESS = BRIGHTNESS_LOG + BRIGHTNESS_SWEEP
LVDS_DESKTOP_LOG = BRIGHTNESS_LOG.replace(
    b"ActivityManager:W", b"ActivityManager:I MidBt:I MidRotation:I AudioPolicyInterfaceImpl:I LockSettingsService:I uc_send_user_broadcast:I HWUI:W MidRenderDelete:I MidRenderRetire:I libEGL:W "
    b"minigbm:I gralloc4:W WebViewZygoteInit:I WebViewZygote:W ZygoteProcess:I "
    b"am_proc_start:I am_proc_bound:I am_proc_died:I am_kill:I lowmemorykiller:I wm_restart_activity:I "
    b"ApkAssetsTime:W AssetManagerTime:W wm_resume_activity:I wm_set_resumed_activity:I wm_on_top_resumed_gained_called:I "
    b"wm_activity_launch_time:I KeyguardTransitionRepository:I"
)

# Serial shell in a fresh QEMU snapshot only. The keyguard's own display
# timeout can expire before SystemUI finishes its first transition.
BOOT_LOCK = (
    b'logcat -b main -d -s KeyguardTransitionRepository:I "*:S" | '
    b'grep -qF "FINISHED transition: TransitionStep(from=OFF, to=LOCKSCREEN, value=1.0, transitionState=FINISHED" '
)
REPEAT_LOCK = (
    b'logcat -b main -d -v raw -s KeyguardTransitionRepository:I "*:S" | '
    b'grep -F "FINISHED transition: TransitionStep(" | '
    b'sed -n "/from=LOCKSCREEN, to=GONE,/,\\$p" | tail -n 1 | '
    b'grep -Eq "^FINISHED transition: TransitionStep[(]from=(DOZING|AOD|OFF), '
    b'to=LOCKSCREEN, value=1[.]0, transitionState=FINISHED," '
)

DISMISS_NONE = (
    # A partial dump can already contain the expected two lines. Preserve
    # dumpsys status through grep and report only a fixed diagnostic tag.
    b'kind=$({ dumpsys -t %d lock_settings 2>&1; echo "rc=$?"; } | '
    b'grep -E "^  User [0-9]+$|^    CredentialType: |DUMP TIMEOUT|Permission Denial|Permission denied|^rc=") && '
    b'(case "$kind" in '
    b'*"DUMP TIMEOUT"*) echo MID4X10-lock-check=timeout; exit 1;; '
    b'*"Permission Denial"*|*"Permission denied"*) echo MID4X10-lock-check=denied; exit 1;; '
    b'*"rc=0") [ "$kind" = "$(printf "  User 0\\n    CredentialType: NONE\\nrc=0")" ] || '
    b'{ echo MID4X10-lock-check=mismatch; exit 1; };; '
    b'*) echo MID4X10-lock-check=failed; exit 1;; esac; echo MID4X10-lock-check=ready) && '
    b'cmd window dismiss-keyguard && echo MID4X10-requested && '
)

_WAKE_TEMPLATE = (
    b'[ "$(getprop sys.boot_completed)" = 1 ] && '
    b'settings put global stay_on_while_plugged_in 7 && '
    b'input keyevent WAKEUP && '
    b'(for i in 1 2 3 4 5 6 7 8; do sleep 10; '
    b'dumpsys -t 25 power | grep -qx "  mStayOn=true" || continue; '
    b'dumpsys -t 35 window displays | grep -qx "    mAwake=true mScreenOnEarly=true mScreenOnFully=true" || continue; '
    + BOOT_LOCK +
    b'&& exit 0; done; exit 1) && '
    b'echo MID4X10-awake && '
    + DISMISS_NONE
)


def focus_probe(attempts, *, immediate=False):
    first = 0 if immediate else 1
    delay = b'[ "$i" = 0 ] || sleep 15; ' if immediate else b'sleep 15; '
    return (
        b'(for i in ' + b' '.join(str(i).encode() for i in range(first, attempts + 1)) + b'; do ' + delay +
        b'dumpsys -t 35 window displays | grep -F "  mCurrentFocus=Window{" | '
        b'grep -qF " u0 com.android.launcher3/" && exit 0; done; exit 1)'
    )


WAKE_REQUEST = _WAKE_TEMPLATE % 30
WAKE = WAKE_REQUEST + focus_probe(8)
# The first DW dismissal took ~267 guest seconds to reach GONE.
# Keep one dismissal, then allow the original home activity to resume.
# The first user broadcast can overlap a slow lock_settings dump.
# Give that single read more time. Partial dumps still fail closed.
EARLY_WAKE = (_WAKE_TEMPLATE % 90) + focus_probe(16)
WINDOWS = (
    b"dumpsys window -a | grep -E '^(WINDOW MANAGER |  Display: |  mSleeping=|"
    b"  mFocusedApp=|  mCurrentFocus=|    mAwake=|  Window #|    mDisplayId=|"
    b"    mOwnerUid=|    mHasSurface=|      Surface: shown=|    isOnScreen=|"
    b"    isVisible=|  mSystemBooted=)|DUMP TIMEOUT|Permission Denial|Permission denied' "
)
START_INFO = (b"echo MID4X10-start-info; dumpsys -t 45 activity start-info com.android.launcher3 "
              b"&& echo MID4X10-end-info; ")
WINDOW_SAMPLE = (b"echo MID4X10-window-start; " + WINDOWS
                 + b"&& echo MID4X10-window-end || echo MID4X10-window-error\n")
WAKE_REPORT = b"; ready=$?; echo MID4X10-wake-result=$ready; " + START_INFO
DESKTOP = WAKE + WAKE_REPORT + WINDOW_SAMPLE
# A full window dump exceeded dumpsys' default ten seconds on one vCPU.
DW_WINDOW_SAMPLE = WINDOW_SAMPLE.replace(b"dumpsys window -a", b"dumpsys -t 90 window -a")
DW_DESKTOP = WAKE + WAKE_REPORT + DW_WINDOW_SAMPLE
# Focus can precede the first presented Launcher or StatusBar surface.
# Use the short windows section for scheduling only. The independent
# full dump still has to pass check_windows with matching owners and task.
DRAW_WAIT = (
    b'for draw_try in 1 2 3; do '
    b'drawn=$(dumpsys -t 45 window windows | '
    b"""sed -n '/^  Window #/h; /^      Surface: shown=true .*mDrawState=HAS_DRAWN /{x;p;x;}' ); """
    b'case "$drawn" in *" u0 StatusBar}:"*) case "$drawn" in '
    b'*" u0 com.android.launcher3/com.android.launcher3.uioverrides.QuickstepLauncher}:"*) break;; '
    b'esac;; esac; echo MID4X10-draw-wait=$draw_try; sleep 10; done; '
)
EARLY_HOME = (EARLY_WAKE + WAKE_REPORT + DRAW_WAIT
              + DW_WINDOW_SAMPLE.replace(b"MID4X10-window-", b"MID4X10-early-window-"))


# Only in disposable LVDS guests. On battery, the lock screen can time
# out before SystemUI completes the very first OFF -> LOCKSCREEN transition.
HOLD_SCREEN = (b"cmd power set-wakelock acquire SCREEN_BRIGHT_WAKE_LOCK "
               b"&& echo MID4X10-screen-hold\n")
RELEASE_SCREEN = (b"cmd power set-wakelock release SCREEN_BRIGHT_WAKE_LOCK "
                  b"&& echo MID4X10-screen-released; ")


def lvds_wake_command(*, early, discharging):
    """Match PowerManager's effective stay-on state for this guest."""
    command = EARLY_HOME if early else DW_DESKTOP
    if discharging:
        # The global setting only takes effect when a charger is connected.
        command = command.replace(b"mStayOn=true", b"mStayOn=false")
        # Save the wake result before releasing, including on a failed probe.
        return command.replace(START_INFO, RELEASE_SCREEN + START_INFO)
    return command


def user_unlock(log, pid, *, live=False):
    """Match one AMS event even when logcat shares the shell prompt's line."""
    end = rb"\r*\n" if live else rb"\r*$"
    return re.search(rb"^(?:console:/ \$ )?I/uc_send_user_broadcast\( *" + re.escape(pid)
                     + rb"\): \[0,android\.intent\.action\.USER_UNLOCKED\]" + end, log, re.M)


def boot_callbacks(log, pid=None, *, live=False):
    """Match complete user 0 callbacks, including an idle serial prompt."""
    server = rb"\d+" if pid is None else re.escape(pid)
    end = rb"\r*\n" if live else rb"\r*$"
    return re.finditer(rb"^(?:console:/ \$ )?I/UserController *\( *(" + server
                       + rb")\): Finished processing BOOT_COMPLETED for u0" + end, log, re.M)


def early_home_server(log):
    """Match the unlocked user and virtual lockscreen before background boot finishes."""
    if b"to=LOCKSCREEN, value=1.0, transitionState=FINISHED" not in log:
        return None
    ams = re.search(rb"^I/boot_progress_ams_ready\( *(\d+)\): \d+\r*\n", log, re.M)
    if not ams:
        return None
    pid = ams[1]
    after = log[ams.end():]
    if (not re.search(rb"^\[ *\d+\.\d+\] init: processing action \(sys\.boot_completed=1\) from ", after, re.M)
            or not re.search(rb"^MID4X10-brightness-end\r*\n", after, re.M)
            or not user_unlock(after, pid, live=True)
            or not re.search(rb"^I/KeyguardTransitionRepository *\( *\d+\): FINISHED transition: "
                             rb"TransitionStep\(from=OFF, to=LOCKSCREEN, value=1\.0, transitionState=FINISHED,",
                             after, re.M)):
        return None
    return pid


def bound_receivers(log):
    """Progress hint only. A broadcast process binding does not prove delivery."""
    ams = re.search(rb"^I/boot_progress_ams_ready\( *(\d+)\): \d+\r*\n", log, re.M)
    if not ams:
        return set()
    server = rb"\( *" + ams[1] + rb"\): "
    dispatch = re.compile(rb"^I/uc_send_user_broadcast" + server +
                          rb"\[0,android\.intent\.action\.BOOT_COMPLETED\]\r*\n", re.M).search(log, ams.end())
    if not dispatch:
        return set()
    event = re.compile(rb"^I/am_proc_(?:start" + server + rb"\[0,(\d+),\d+,([^,\r\n]+),broadcast,\{[^\r\n]+\}"
                       rb"|bound" + server + rb"\[0,(\d+),([^,\r\n]+))\]\r*\n", re.M)
    started, bound = set(), set()
    for match in event.finditer(log, dispatch.end()):
        if match[1]:
            started.add((match[1], match[2]))
        elif (match[3], match[4]) in started:
            bound.add(match[4])
    return bound


def check_sd_io(log, scanned=0):
    """QEMU logs failed host I/O even when the emulated card reports success."""
    for marker in (b"sd_blk_read: read error", b"sd_blk_write: write error"):
        if log.find(marker, max(0, scanned - len(marker) + 1)) >= 0:
            raise ValueError("QEMU SD host I/O error, discard snapshot")
    return len(log)


class ClasspathConsole:
    """Refresh only the disposable serial shell before starting live logcat."""
    CHECK = (b'if [ -n "$BOOTCLASSPATH" ] && [ -n "$DEX2OATBOOTCLASSPATH" ]; then '
             b'echo MID4X10-classpath-ready; else echo MID4X10-classpath-missing; exit; fi\n')

    def __init__(self):
        self.offset = None
        self.retried = False

    def ready(self, log, stream):
        if self.offset is not None:
            tail = log[self.offset:]
            if re.search(rb"^MID4X10-classpath-ready\r*\n", tail, re.M):
                return True
            missing = re.search(rb"^MID4X10-classpath-missing\r*\n", tail, re.M)
            if not missing:
                return False
            if self.retried:
                raise ValueError("VM console still missing Android classpaths after restart")
            if not re.search(rb"init: \.\.\. started service 'console' has pid [1-9]\d*\r*\n",
                             tail[missing.end():]):
                return False
            self.retried = True
        self.offset = len(log)
        stream.write(self.CHECK)
        stream.flush()
        return False


def boot(tmp, bios, kernel, ram, bootargs, *, card=None, timeout=45, rng=False, stop=None,
         framework=False, dual=False, desktop=False, touch=None, split_monitor=False, relocated_tree=None,
         trace_rng=False, trace_dropbox=False, audio_wake=False, health=False, low_rate=False, usb=False,
         single_queue=False, storage_trace=False, wakeup_stats=False, quad=False, loop_watch=None,
         loader_regs=None, shared=None, trust_nomap=False, dw_qemu=None, lvds=False, brightness=False, stock_preload=False,
         early_home=False, skip_idle=False, receiver_grace=False, video=None, discharging=False, classpath_console=False,
         picker=False):
    if picker:
        if not early_home or video or touch or stop is not None:
            raise ValueError("picker needs an exclusive early home guest")
        from .picker_session import PICKER_SESSION, picker_finished
        stop = picker_finished
    if classpath_console and not (lvds and shared is not None and storage_trace):
        raise ValueError("classpath refresh needs a shared LVDS storage guest")
    if trust_nomap and (not split_monitor or relocated_tree is None):
        raise ValueError("trust no-map requires a relocated monitor tree")
    if loader_regs is not None and relocated_tree is None:
        raise ValueError("bootrk registers require the relocated SD tree")
    if quad and (dual or not split_monitor or relocated_tree is None):
        raise ValueError("four CPUs require a matching SD monitor and relocated tree")
    if wakeup_stats and not health:
        raise ValueError("wakeup statistics need the SD Health guest")
    if storage_trace and not ((framework or lvds) and desktop and health):
        raise ValueError("storage trace needs the SD desktop console")
    if single_queue and not (health and desktop):
        raise ValueError("broadcast queue check needs the SD desktop")
    if usb and not health:
        raise ValueError("USB check needs the SD guest console")
    lvds_home = lvds and desktop
    if discharging and not (lvds_home and health):
        raise ValueError("discharge needs the LVDS Health desktop")
    if video and not early_home:
        raise ValueError("web video needs early home")
    if early_home and not lvds_home:
        raise ValueError("early home observation requires DW desktop")
    if stock_preload and not lvds_home:
        raise ValueError("stock preload comparison requires DW desktop")
    if lvds_home and not (shared is not None and brightness and health and not framework):
        raise ValueError("LVDS desktop requires shared brightness and Health guest")
    if health and (not (framework or lvds_home) or relocated_tree is None):
        raise ValueError("battery trace needs the SD framework console")
    secure = tmp / "secure.log"
    if audio_wake and not (framework and desktop):
        raise ValueError("audio wake needs the desktop serial shell")
    if trace_rng and relocated_tree is None:
        raise ValueError("RNG trace requires the relocated slot tree")
    if relocated_tree is not None and not split_monitor:
        raise ValueError("relocated tree requires the virtual monitor")
    if shared is not None and not split_monitor:
        raise ValueError("shared guest requires split monitor")
    if split_monitor:
        from . import rockchip_boot
        if dual and relocated_tree is None:
            raise ValueError("split monitor without a relocated SD tree supports a single CPU")
        if not rng:
            raise ValueError("split monitor requires virtual RNG")
        if shared is None:
            cmd, _ = rockchip_boot.command(bios, tmp, kernel, ram, bootargs, card,
                                            product_boot=True, touch=bool(touch), relocated_tree=relocated_tree,
                                            trace_rng=trace_rng, dual=dual, quad=quad, loader_regs=loader_regs, dw_qemu=dw_qemu)
        elif touch or loader_regs is None or shared.dual != dual or getattr(shared, "quad", False) != quad:
            raise ValueError("shared monitor needs a matching bootrk CPU profile")
    else:
        cmd = tfa_command(tmp, bios, kernel, ram, bootargs, card, rng, dual, touch)
    # The secure firmware can park the CPU on reboot. End observation at
    # the kernel restart marker without relying on QEMU reset behavior.
    console = tmp / "normal.log"
    if touch:
        cmd.extend(["-qmp", f"unix:{touch.path},server=on,wait=off"])
    with ExitStack() as resources:
        if shared is not None:
            vm = shared.vm
        else:
            if loader_regs is not None:
                # The build directory may exceed the Unix socket path limit.
                directory = resources.enter_context(tempfile.TemporaryDirectory(dir="/tmp"))
                cmd.extend(["-S", "-gdb", f"unix:{directory}/entry,server=on,wait=off"])
            stream = resources.enter_context(console.open("wb"))
            vm = resources.enter_context(subprocess.Popen(
                cmd, env=rockchip_boot.monitor_env(dw_qemu, lvds=lvds) if split_monitor else None,
                stdin=subprocess.PIPE if framework else subprocess.DEVNULL, stdout=stream))
        try:
            if shared is not None:
                shared.resume(loader_regs, relocated_tree, kernel, ram)
            elif loader_regs is not None:
                from qemu_handoff import observe_monitor_entry
                observe_monitor_entry(vm, directory + "/entry", loader_regs)
            deadline = time.monotonic() + timeout
            requested = False
            checking_battery = False
            checking_home = False
            video_started = False
            sampled_early = False
            preload_requested = False
            checking_usb = False
            previous = None
            scanned = 0
            shell = ClasspathConsole() if classpath_console else None

            # Extra time is specific to the single-core DW desktop. Sample
            # once a minute so a busy serial console cannot dominate the host.
            hard_limit = deadline + timeout
            next_sample = deadline - timeout
            receivers = set()

            def wait_for_poll():
                nonlocal deadline, next_sample
                now = time.monotonic()
                if now >= deadline:
                    raise TimeoutError("guest observation deadline reached")
                if lvds_home and receiver_grace and now >= next_sample:
                    next_sample = now + 60
                    new = bound_receivers(current) - receivers
                    if new:
                        receivers.update(new)
                        deadline = min(hard_limit, max(deadline, now + 600))
                time.sleep(0.1)

            while vm.poll() is None:
                if loop_watch is not None:
                    loop_watch.observe(vm.pid)
                current = console.read_bytes()
                if card is not None:
                    scanned = check_sd_io(current, scanned)
                # Only opt in with a log-only stop predicate. Timed input
                # probes must still run even if the guest console is silent.
                if skip_idle and touch is None:
                    if current == previous:
                        wait_for_poll()
                        continue
                    previous = current
                if lvds and shared is not None and not requested and b"started service 'surfaceflinger' has pid " in current:
                    if shell and not shell.ready(current, vm.stdin):
                        wait_for_poll()
                        continue
                    vm.stdin.write(
                        b"logcat -b main -b system -b crash -v brief SurfaceFlinger:D HWComposer:D "
                        b"drmhwc:D libEGL:D RenderEngine:D Gralloc4:D minigbm:D libc:F DEBUG:F '*:S' & "
                        b"echo MID4X10-panel-start; echo /sys/class/drm/card*-LVDS-*; "
                        b"for i in $(seq 1 36); do service check SurfaceFlinger | grep -q ': found' && break; "
                        b"sleep 4; done; dumpsys -t 10 SurfaceFlinger --display-id; "
                        b"dumpsys -t 10 SurfaceFlinger --displays; "
                        b"echo MID4X10-panel-end\n")
                    if brightness:
                        vm.stdin.write(LVDS_DESKTOP_LOG if lvds_home else BRIGHTNESS)
                        if storage_trace:
                            vm.stdin.write(STORAGE_LOG + TRANSITION_LOG)
                    vm.stdin.flush()
                    requested = True
                if framework and not requested and b"started service 'surfaceflinger' has pid " in current:
                    # Use only the disposable userdebug VM's serial shell.
                    command = (
                        b"logcat -b events -b system -b main -b crash -v brief "
                        b"boot_progress_preload_start:I boot_progress_preload_end:I "
                        b"boot_progress_pms_ready:I boot_progress_ams_ready:I ActivityManager:I Watchdog:W LockSettingsService:I "
                        b"boot_progress_enable_screen:I UserController:I uc_send_user_broadcast:I "
                        b"am_proc_bound:I am_proc_died:I artd:I ArtService:I PackageManager:I "
                        b"keystore2:I odsign:I boot_progress_system_run:I Zygote:I SystemServer:I AndroidRuntime:E "
                    )
                    if low_rate:
                        command += b"BootAnimation:D "
                    if desktop and health:
                        command += (b"lowmemorykiller:I ContentProviderClient:W ProvidersCache:W "
                                    b"MediaProvider:W StorageManagerService:W ")
                    if trace_dropbox:
                        command += (b"CpuMonitorService:W SystemServiceRegistry:W SystemServiceManager:I "
                                    b"DropBoxManagerService:I am_wtf:I ")
                    if desktop:
                        command += (b"am_proc_start:I wm_restart_activity:I "
                                    b"wm_on_top_resumed_gained_called:I wm_activity_launch_time:I "
                                    b"TimeCheck:E AudioFlinger:E PowerManagerService:I KeyguardTransitionRepository:I DEBUG:F ")
                    vm.stdin.write(command + (b"'*:S' &\n" if desktop or health else b"'*:S'\n"))
                    if storage_trace:
                        vm.stdin.write(STORAGE_LOG)
                    if touch:
                        vm.stdin.write(touch.trace)
                    if audio_wake:
                        vm.stdin.write(b"logcat -b main -b system -v monotonic DeviceHalAidl:D AHAL_Module:D "
                                       b"libbinder.Binder:W TimerThread:D lowmemorykiller:I '*:S' &\n")
                    vm.stdin.flush()
                    requested = True
                if usb and not checking_usb and re.search(rb"^MID4X10-battery-end\r*\n", current, re.M):
                    vm.stdin.write(b"echo MID4X10-usb-start; dumpsys -t 45 usb | "
                                   b"grep -E '^      (current_functions_applied|connected|configured)='; "
                                   b"echo MID4X10-usb=$(getprop sys.usb.state),"
                                   b"$(getprop init.svc.adbd),$(getprop ro.adb.secure)\n")
                    vm.stdin.flush()
                    checking_usb = True
                # The child socket timeout is independent of hw_timeout_multiplier.
                # Only tune the disposable extended-timeout DW desktop guest.
                if lvds_home and not stock_preload and requested and not preload_requested and re.search(
                        rb"^I/boot_progress_pms_ready\( *\d+\): \d+\r*\n", current, re.M):
                    vm.stdin.write(PRELOAD_TIMEOUT)
                    vm.stdin.flush()
                    preload_requested = True
                if health and requested and not checking_battery and re.search(
                        rb"^I/boot_progress_ams_ready\( *\d+\): \d+\r*\n", current, re.M):
                    if desktop:
                        vm.stdin.write(b"echo MID4X10-heap=$(getprop dalvik.vm.heapminfree),"
                                       b"$(getprop dalvik.vm.heapmaxfree),"
                                       b"$(getprop dalvik.vm.heaptargetutilization)\n")
                        # Keep the plugged-in SD guest awake before BOOT_COMPLETED.
                        # The virtual board has no physical key to exit s2idle.
                        vm.stdin.write(b"settings put global stay_on_while_plugged_in 7 && "
                                       b"echo MID4X10-stay-on=$(settings get global stay_on_while_plugged_in)\n")
                    if single_queue:
                        vm.stdin.write(b"dumpsys -t 45 activity broadcasts | "
                                       b"grep 'bcast_max_running_process_queues='\n")
                    if wakeup_stats:
                        sources = b"battery|ac|usb|gpio-keys" if lvds else b"battery|ac|usb"
                        vm.stdin.write(b"echo MID4X10-wakeup-start; dumpsys -t 90 batterystats -c | "
                                       b"grep -E '^[0-9]+,0,l,kwl,\"(" + sources + b")\",'; "
                                       b"echo MID4X10-wakeup-end\n")
                    vm.stdin.write(b"echo MID4X10-battery-start; dumpsys -t 45 battery && "
                                   b"echo MID4X10-battery-end || echo MID4X10-battery-error\n")
                    if lvds_home:
                        if discharging:
                            vm.stdin.write(HOLD_SCREEN)
                        vm.stdin.write(BRIGHTNESS_SWEEP)
                    vm.stdin.flush()
                    checking_battery = True
                home_ready = not lvds_home or re.search(rb"^MID4X10-brightness-end\r*\n", current, re.M)
                if (early_home and checking_battery and home_ready and not sampled_early
                        and early_home_server(current)):
                    vm.stdin.write(lvds_wake_command(early=True, discharging=discharging))
                    vm.stdin.flush()
                    sampled_early = True
                if (desktop and home_ready and requested and not checking_home
                        and next(boot_callbacks(current, live=True), None)):
                    if health and not lvds_home:
                        vm.stdin.write(b"echo MID4X10-bt-start; dumpsys -t 45 bluetooth_manager | "
                                       b"grep -E '^  State: |^Bluetooth crashed [0-9]+ times?$'; "
                                       b"echo MID4X10-bt-end\n")
                    if early_home:
                        if not sampled_early:
                            raise ValueError("boot finished before early home observation")
                        if storage_trace:
                            vm.stdin.write(TRANSITION_REPLAY)
                        vm.stdin.write(DW_WINDOW_SAMPLE)
                        if picker:
                            vm.stdin.write(PICKER_SESSION)
                    elif lvds_home:
                        vm.stdin.write(lvds_wake_command(early=False, discharging=discharging))
                    else:
                        vm.stdin.write((b"sleep 100 && " if audio_wake else b"") + DESKTOP)
                    vm.stdin.flush()
                    checking_home = True
                if touch and checking_home and touch.observe(current, vm.stdin):
                    break
                observed = stop(current) if callable(stop) else stop and stop in current
                if observed and lvds_home and b"FATAL EXCEPTION IN SYSTEM PROCESS" in current:
                    # Serial logcat can write the cause after the fatal header.
                    # Keep the original stop decision and send no more probes.
                    remaining = min(3.0, deadline - time.monotonic())
                    if remaining > 0 and b"reboot: Restarting system" not in current:
                        time.sleep(remaining)
                    break
                if observed and video and checking_home and b"reboot: Restarting system" not in current:
                    observed = video.observe(current, vm.stdin)
                    # Only the first successful desktop verification can start
                    # the probe. Repeated polls must not slide the deadline.
                    if not observed and not video_started:
                        video_started = True
                        now = time.monotonic()
                        if now < deadline:
                            deadline = min(hard_limit, max(deadline, now + 900))
                if b"reboot: Restarting system" in current or observed:
                    break
                wait_for_poll()
        finally:
            if split_monitor and card is not None:
                rockchip_boot.stop_snapshot(vm)
            else:
                if vm.poll() is None:
                    vm.kill()
                vm.wait()
        log = console.read_bytes()
        if card is not None:
            check_sd_io(log)
    if split_monitor:
        rockchip_boot.verify_handoff(log, split=True, ram_base=rockchip_boot.memory_base(bios),
                                     logo=relocated_tree is not None, trust_nomap=trust_nomap)
    return log, secure.read_bytes()


def tfa_command(tmp, bios, kernel, ram, bootargs, card, rng, dual, touch):
    tree = tmp / "virt.dtb"
    secure = tmp / "secure.log"
    machine = "virt,secure=on,highmem=off"
    cmd = ["qemu-system-arm", "-cpu", "cortex-a7", "-m", "1024", "-smp", "2" if dual else "1",
           "-nodefaults", "-nic", "none", "-nographic", "-no-reboot", "-serial", "stdio",
           "-serial", "file:" + str(secure)]
    if card is not None:
        cmd.extend(["-drive", f"if=none,id=sys,format=raw,snapshot=on,file={card}",
                    "-device", "sdhci-pci", "-device", "sd-card,drive=sys"])
    if rng:
        cmd.extend(["-device", "virtio-rng-device"])
    if touch:
        cmd.extend(["-global", "virtio-mmio.force-legacy=false",
                    "-device", "virtio-keyboard-device,id=touchgate"])
    subprocess.run([*cmd, "-M", f"{machine},dumpdtb={tree}"], check=True, timeout=10)
    # fdtput also removes the padding so TF-A can expand this DT in place.
    subprocess.run(["fdtput", "-ts", tree, "/chosen", "bootargs",
                    bootargs], check=True)
    for key, offset in (("start", 0), ("end", ram.stat().st_size)):
        subprocess.run(["fdtput", "-tu", tree, "/chosen", "linux,initrd-" + key,
                        str(0x48000000 + offset)], check=True)
    return [*cmd, "-M", machine, "-bios", bios, "-dtb", tree,
            "-device", f"loader,file={kernel},addr=0x44000000,force-raw=on",
            "-device", f"loader,file={ram},addr=0x48000000,force-raw=on"]
