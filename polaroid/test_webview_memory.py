"""Private VM diagnostics tested against synthetic events only."""
from contextlib import redirect_stdout
import io
import unittest

from check_webview_memory import transition
from test_webview_probe import LAUNCH, LOG, ROWS, STAMP

CONSOLE = (b"Kernel command line: test\ninit: ... started service 'zygote' has pid 329\n"
           b"init: ... started service 'lmkd' has pid 238\nAdding 524284k swap on /dev/block/zram0.\n")
START = (STAMP + b"root 329 329 I Zygote  : System server process 98 has been created\n" +
         STAMP + b"1000 98 99 I am_proc_start: [0,703,10044,com.android.launcher3,activity,test]\n")
BOOT = STAMP + b"1000 98 99 I UserController: Finished processing BOOT_COMPLETED for u0\n"
TOP = (STAMP + b"10044 703 703 I wm_on_top_resumed_gained_called: "
       b"[143,com.android.launcher3.uioverrides.QuickstepLauncher,topStateChangedWhenResumed]\n")
KILL = (STAMP + b"lmkd 238 238 I lowmemorykiller: Kill 'com.android.launcher3' (703), uid 10044, "
        b"oom_score_adj 100 to free 103kB rss, 45kB anon rss, 12kB swap, test\n")
DIED = STAMP + b"1000 98 99 I am_proc_died: [0,703,com.android.launcher3,100,2]\n"
GOOD = START + TOP + BOOT + LOG + TOP


class WebMemoryTests(unittest.TestCase):
    def measure(self, log, console=CONSOLE):
        out = io.StringIO()
        with redirect_stdout(out):
            transition(console, log)
        return out.getvalue()

    def test_sizes_and_order(self):
        for size in (b"524284", b"786428"):
            self.assertIn(size.decode(), self.measure(GOOD, CONSOLE.replace(b"524284", size)))
        for console in (CONSOLE * 2, CONSOLE.replace(b"zram0", b"mmcblk0"), CONSOLE.replace(b"524284", b"999")):
            with self.assertRaises(ValueError):
                self.measure(GOOD, console)

    def test_stale_or_failed_transition(self):
        for bad in (START + TOP + LOG + BOOT + TOP, START + BOOT + LOG + TOP,
                    START + TOP + BOOT + LOG, GOOD + DIED, GOOD + LOG,
                    GOOD.replace(b"PASS DOM_PIXELCOPY", b"FAIL pixels"),
                    START + TOP + BOOT + LOG + TOP.replace(b"703", b"704")):
            with self.assertRaises(ValueError):
                self.measure(bad)

    def test_lmkd_requires_matching_process_and_death(self):
        killed = START + TOP + LAUNCH + ROWS[0] + KILL + DIED + b"".join(ROWS[1:]) + BOOT
        with self.assertRaisesRegex(ValueError, "LMKD killed Launcher3.*103.*45.*12"):
            self.measure(killed)
        for bad in (killed.replace(DIED, b""), killed.replace(b"(703)", b"(999)"), killed.replace(b"uid 10044", b"uid 42")):
            with self.assertRaisesRegex(ValueError, "expected one"):
                self.measure(bad)
