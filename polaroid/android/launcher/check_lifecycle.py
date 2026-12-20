"""Run extracted Launcher3 callback routing with deterministic UI scheduling.

Apply the patch to a temporary copy of AOSP BubbleBarController.java. Android
views, Binder and background decoding are replaced by synchronous test doubles.
"""
from pathlib import Path
import argparse
import shutil
import re
import subprocess
import tempfile


def harness(source):
    def section(start, end):
        pos = source.index(start)
        return source[pos:source.index(end, pos)]
    registration = section("if (sBubbleBarEnabled) {", "mSystemUiProxy.setHasBubbleBar(true);")
    fields = section("private SafeCloseable mListenerCleanup;", "private BubbleBarItem")
    destroy = section("public void onDestroy() {", "// Saves bubble bar state")
    callback = section("private void onBubbleStateChange(", "bundle.setClassLoader(")
    entries = re.findall(r"getTaskbarUiThread\(\).execute\(\(\) -> applyViewChanges\(.*?;", source)
    assert len(entries) == 2
    gate = section("private void applyViewChanges(", "if (update.initialState)")
    listener = section("public void onBubbleStateChange(Bundle bundle)", "@Override\n        public void animateBubbleBarLocation")
    return """
import java.util.ArrayDeque;
import java.util.Queue;
import java.util.concurrent.Executor;
class BubbleBarController {
    @interface Nullable {}
    interface SafeCloseable { void close(); }
    record Bundle(boolean loaded) {}
    record BubbleBarViewUpdate() {}
    final boolean sBubbleBarEnabled = true;
    final Queue<Runnable> jobs = new ArrayDeque<>();
    final BubbleBarController mSystemUiProxy = this;
    int delivered;
    BubbleBarListener registered;
    BubbleBarController getBubblesListeners() { return this; }
    Executor getTaskbarUiThread() { return jobs::add; }
    SafeCloseable register(BubbleBarListener next) {
        registered = next;
        return () -> registered = null;
    }
    static class BubbleBarListener {
        final BubbleBarController mController;
        BubbleBarListener(BubbleBarController owner) { mController = owner; }
        """ + listener + """
    }
    """ + fields + """
    void init() {
        """ + registration + """
        }
    }
    """ + destroy + """
    }
    """ + callback + """
        BubbleBarViewUpdate viewUpdate = new BubbleBarViewUpdate();
        if (bundle.loaded) { """ + entries[0] + """ }
        else { """ + entries[1] + """ }
    }
    """ + gate + """
        delivered++;
    }
    void runJobs(int expected) {
        while (!jobs.isEmpty()) jobs.remove().run();
        if (delivered != expected) throw new AssertionError("expected " + expected + ", got " + delivered);
    }
    void exercise(boolean loaded, boolean restart) {
        Bundle update = new Bundle(loaded);
        init();
        BubbleBarListener old = registered;
        old.onBubbleStateChange(update);
        runJobs(1);
        old.onBubbleStateChange(update);
        onDestroy();
        if (restart) init();
        old.onBubbleStateChange(update);
        runJobs(1);
        if (!restart) init();
        registered.onBubbleStateChange(update);
        runJobs(2);
        registered.onBubbleStateChange(update);
        init();
        registered.onBubbleStateChange(update);
        runJobs(3);
    }
    public static void main(String[] args) {
        new BubbleBarController().exercise(Boolean.parseBoolean(args[0]), Boolean.parseBoolean(args[1]));
    }
}
"""


def run(path, jdk, expect_failure):
    opts = ["-XX:ActiveProcessorCount=2", "-Xmx192m", "-XX:-UsePerfData"]
    with tempfile.TemporaryDirectory() as work:
        test = Path(work) / "BubbleBarController.java"
        test.write_text(harness(path.read_text()))
        subprocess.run([jdk / "javac", *["-J" + arg for arg in opts], "-d", work, str(test)],
                       check=True, timeout=60)
        for loaded in ("true", "false"):
            for restart in ("true", "false"):
                proc = subprocess.run([jdk / "java", *opts, "-cp", work, "BubbleBarController", loaded, restart],
                                      text=True, capture_output=True, timeout=30)
                if expect_failure:
                    assert proc.returncode and "AssertionError: expected 1, got 3" in proc.stderr, proc.stderr
                else:
                    assert not proc.returncode, proc.stderr
    print("4/4", "reproduced stale deliveries" if expect_failure else "filtered stale and delivered active callbacks")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with Python assertions enabled")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("aosp", type=Path)
    aosp = parser.parse_args().aosp.resolve()
    jdk = aosp / "prebuilts/jdk/jdk21/linux-x86/bin"
    rel = Path("quickstep/src/com/android/launcher3/taskbar/bubbles/BubbleBarController.java")
    source = aosp / "packages/apps/Launcher3" / rel
    patch = Path(__file__).resolve().with_name("bubble-lifecycle.patch")
    with tempfile.TemporaryDirectory() as work:
        changed = Path(work) / rel
        changed.parent.mkdir(parents=True)
        shutil.copyfile(source, changed)
        subprocess.run(["git", "apply", "--whitespace=error", patch], cwd=work, check=True)
        run(source, jdk, True)
        run(changed, jdk, False)
