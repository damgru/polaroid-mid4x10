"""Verify the Android 17 VM priority trial without running a device."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from check_finalizer_priority import PROBE, compare, snapshot


SOURCE = Path("libart/src/main/java/java/lang/Daemons.java")
PATCH = Path(__file__).resolve().parent / "android/mid4x10-vm-finalizer-priority.patch"


@unittest.skipUnless(os.getenv("AOSP"), "requires Android 17 libcore")
class FinalizerPriorityTest(unittest.TestCase):
    def test_only_finalizer_after_fork(self):
        original = (Path(os.environ["AOSP"]) / "libcore" / SOURCE).read_text()
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            path = root / SOURCE
            path.parent.mkdir(parents=True)
            path.write_text(original)
            subprocess.run(["git", "apply", PATCH], cwd=root, check=True)
            patched = path.read_text()
            start = original.index("if (postZygoteFork) {", original.index("public final void run()"))
            end = "zygoteStartLatch.countDown();"
            self.assertEqual(patched[:start], original[:start])
            self.assertEqual(patched[patched.index(end, start):], original[original.index(end, start):])
            block = patched[start:patched.index(end, start)]
            test = root / "Daemon.java"
            test.write_text(HARNESS.replace("/* policy */", block))
            subprocess.run(["javac", "-d", root, test], check=True)
            subprocess.run(["java", "-ea", "-cp", root, "Daemon"], check=True, timeout=15)


HARNESS = """
class Daemon {
    static class FinalizerDaemon extends Daemon {}
    static class HeapTaskDaemon extends Daemon {}
    static class ReferenceQueueDaemon extends Daemon {}
    static class FinalizerWatchdogDaemon extends Daemon {}
    static class VMRuntime {
        static int value;
        static VMRuntime getRuntime() { return new VMRuntime(); }
        int getSystemDaemonNiceness() { return value; }
    }
    static class Thread {
        static int calls, nice;
        static Thread currentThread() { return new Thread(); }
        void setPosixNicenessInternal(int n) { calls++; nice = n; }
    }
    void apply(boolean postZygoteFork) {
        /* policy */
    }
    public static void main(String[] args) {
        Daemon target = new FinalizerDaemon();
        for (Daemon d : new Daemon[]{target, new HeapTaskDaemon(), new ReferenceQueueDaemon(),
                                     new FinalizerWatchdogDaemon()}) {
            for (int n : new int[]{-8, -1, 0, 4, 10, 19}) {
                Thread.calls = 0;
                VMRuntime.value = n;
                d.apply(false);
                assert Thread.calls == 0;
                d.apply(true);
                assert Thread.calls == 1;
                assert Thread.nice == (d == target ? Math.min(n, 0) : n);
            }
        }
    }
}
"""


CONTROL = b"""I/boot_progress_ams_ready( 11): 900
I/am_proc_start( 11): [0,22,10065,com.android.systemui,service]
I/am_proc_start( 11): [0,33,10066,com.android.launcher3,service]
MID4X10-nice-start
 11  12  -2 FinalizerDaemon
 22  23   4 FinalizerDaemon
 33  34   4 FinalizerDaemon
 44  45   1 FinalizerDaemon
MID4X10-nice-end
"""
TRIAL = CONTROL.replace(b" 4 Finalizer", b" 0 Finalizer")


class PrioritySnapshotTest(unittest.TestCase):
    def test_compare(self):
        before, after = compare(CONTROL, TRIAL.replace(b"\n", b"\r\r\n"))
        self.assertEqual(before, {"system_server": -2, "SystemUI": 4, "Launcher3": 4})
        self.assertEqual(after, {"system_server": -2, "SystemUI": 0, "Launcher3": 0})
        for control, trial in ((TRIAL, TRIAL), (CONTROL, CONTROL), (CONTROL, TRIAL.replace(b"-2", b"0"))):
            with self.assertRaises(ValueError):
                compare(control, trial)

    def test_priority_before_later_desktop_failure(self):
        death = b"I/am_proc_died( 11): [0,22,com.android.systemui,-800,1]\n"
        with self.assertRaises(ValueError):
            compare(CONTROL + death, TRIAL)
        self.assertEqual(compare(CONTROL + death, TRIAL, sample_only=True), compare(CONTROL, TRIAL))
        for bad in (CONTROL.replace(b"MID4X10-nice-end", death + b"MID4X10-nice-end"),
                    CONTROL + CONTROL, CONTROL[:-1], CONTROL + b"MID4X10-nice-start\n"):
            with self.assertRaises(ValueError):
                compare(bad, TRIAL, sample_only=True)

    def test_bad_evidence(self):
        for log in (TRIAL + b"I/am_proc_died( 11): [0,22,com.android.systemui]\n",
                    TRIAL.replace(b" 23 ", b" 34 "), TRIAL.replace(b" 23 ", b" 22 "),
                    TRIAL.replace(b"-2", b"-21"), TRIAL.replace(b"nice-end", b"nice-error"),
                    TRIAL.replace(b" 44 ", b" 33 "), TRIAL.replace(b" 22 ", b" 99 ")):
            with self.assertRaises(ValueError):
                snapshot(log)

    def test_probe_filter(self):
        rows = b" 11 12   0 FinalizerDaemon\n 13 14  -5 FinalizerDaemon\n"
        cmd = b'ps() { cat; }\n' + PROBE
        out = subprocess.check_output(["sh", "-c", cmd], input=rows +
                                      b" 1 2 3 FinalizerDaemonX\n 2 4 5 unrelated\n")
        self.assertEqual(out, b"MID4X10-nice-start\n" + rows + b"MID4X10-nice-end\n")
