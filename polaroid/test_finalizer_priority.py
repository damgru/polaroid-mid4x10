"""Verify the Android 17 VM priority trial without running a device."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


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
