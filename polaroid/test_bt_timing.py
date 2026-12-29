"""Run the patched Bluetooth dispatcher with JVM coroutines and a blocked queue."""
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest


@unittest.skipUnless(os.getenv("AOSP"), "needs the original Android 17 tree and its Kotlin compiler")
class BluetoothTimingTest(unittest.TestCase):
    def test_deadline(self):
        aosp = Path(os.environ["AOSP"]).resolve()
        kotlin = aosp / "external/kotlinc"
        coroutines = kotlin / "lib/kotlinx-coroutines-core-jvm.jar"
        source = Path("service/src/ServerBinder.kt")
        patch = Path(__file__).resolve().parent / "android/mid4x10-vm-bt-timing.patch"
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            (root / source).parent.mkdir(parents=True)
            original = (aosp / "packages/modules/Bluetooth" / source).read_text()
            (root / source).write_text(original)
            subprocess.run(["git", "apply", patch], cwd=root, check=True)
            code = (root / source).read_text()
            methods = re.findall(r'runOnServerThread\("(\w+)"\)', code)
            self.assertEqual(len(methods), original.count("runOnServerThread {"))
            for part in code.split("override fun ")[1:]:
                if "runOnServerThread(" in part:
                    self.assertIn('runOnServerThread("' + part.split("(")[0] + '")', part)
            begin = code.index("    private fun <T> runOnServerThread")
            method = code[begin:code.index("    override fun registerAdapter", begin)]
            self.assertIn("withTimeout(10_000L)", method)
            (root / "Log.kt").write_text("""
package android.util
object Log { fun i(tag: String, msg: String) = println("$tag $msg") }
""")
            (root / "Probe.kt").write_text("""
import kotlinx.coroutines.*
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors

class Probe(val serviceDispatcher: CoroutineDispatcher) {
""" + method + """
    fun test() {
        check(runOnServerThread("ok") { delay(25); 42 } == 42)
        val marker = IllegalStateException("private")
        check(runCatching { runOnServerThread<Unit>("failed") { throw marker } }
              .exceptionOrNull() === marker)
    }
    fun slow() {
        val error = runCatching { runOnServerThread("slow") { delay(20_000) } }
        check(error.exceptionOrNull() is TimeoutCancellationException)
    }
    fun timeout() {
        val error = runCatching { runOnServerThread("blocked") { error("unexpected entry") } }
        check(error.exceptionOrNull() is TimeoutCancellationException)
    }
}
fun main() {
    val executor = Executors.newSingleThreadExecutor()
    executor.asCoroutineDispatcher().use { dispatcher ->
        val probe = Probe(dispatcher)
        probe.test()
        probe.slow()
        val gate = CountDownLatch(1)
        // A cancelled continuation still needs its dispatcher to unwind.
        executor.submit { gate.await(12, java.util.concurrent.TimeUnit.SECONDS) }
        try { probe.timeout() } finally { gate.countDown() }
    }
}
""")
            subprocess.run([kotlin / "bin/kotlinc", "-classpath", coroutines, "Probe.kt", "Log.kt",
                            "-include-runtime", "-d", "probe.jar"], cwd=root, check=True, timeout=180)
            lines = subprocess.check_output(["java", "-cp", f"probe.jar:{coroutines}", "ProbeKt"],
                                            cwd=root, text=True, timeout=60).splitlines()
            self.assertEqual(len(lines), 4)
            cases = (("ok", "ok"), ("failed", "error"), ("slow", "timeout"), ("blocked", "timeout"))
            for line, (method, status) in zip(lines, cases):
                match = re.fullmatch(f"MidBt method={method} status={status} " +
                                     r"queueUs=(-?\d+) workUs=(-?\d+) totalUs=(\d+)", line)
                self.assertIsNotNone(match)
                queue, work, total = map(int, match.groups())
                if method == "blocked":
                    self.assertEqual((queue, work), (-1, -1))
                    self.assertGreaterEqual(total, 9_900_000)
                else:
                    self.assertGreaterEqual(queue, 0)
                    self.assertGreaterEqual(work, 0)
                    self.assertGreaterEqual(total, queue + work)
                    if method == "slow":
                        self.assertGreaterEqual(work, 9_000_000)
