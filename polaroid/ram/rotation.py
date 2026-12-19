"""Feed QEMU FMQ samples into Android 17's actual accelerometer judge on the host."""
from pathlib import Path
import subprocess
import tempfile
from xml.etree import ElementTree


HARNESS = """
import java.io.PrintWriter;

class Rotation {
    final Object mLock = new Object();
    final boolean LOG = false;
    final String TAG = "Rotation";
    int mCurrentRotation = -1;
    int proposed = -1;
    void onProposedRotationChanged(int value) { proposed = value; }
    static class SystemClock { static long elapsedRealtimeNanos() { return System.nanoTime(); } }
    static class SensorManager { static final float STANDARD_GRAVITY = 9.80665f; }
    static class Sensor {}
    static class SensorEvent { long timestamp; float[] values; }
    interface SensorEventListener {
        void onSensorChanged(SensorEvent event);
        void onAccuracyChanged(Sensor sensor, int accuracy);
    }
    static class Context {
        Context getResources() { return this; }
        int[] getIntArray(int id) { return new int[]{TILT_VALUES}; }
    }
    static class Slog {
        static void v(String tag, String message) {}
        static void wtf(String tag, String message) { throw new AssertionError(message); }
    }

    JUDGE_SOURCE

    public static void main(String[] args) throws Exception {
        var input = new java.io.BufferedReader(new java.io.InputStreamReader(System.in));
        for (int pose = 1; pose <= 6; ++pose) {
            var owner = new Rotation();
            var judge = owner.new AccelSensorJudge(new Context());
            judge.resetLocked(true);
            for (int i = 0; i < 20; ++i) {
                String[] row = input.readLine().split(" ");
                if (Integer.parseInt(row[1]) != pose) throw new AssertionError("pose order");
                var event = new SensorEvent();
                event.timestamp = Long.parseLong(row[2]);
                event.values = new float[]{Float.parseFloat(row[3]), Float.parseFloat(row[4]),
                                           Float.parseFloat(row[5])};
                judge.onSensorChanged(event);
            }
            int expected = pose <= 4 ? pose - 1 : -1;
            if (owner.proposed != expected || judge.getProposedRotationLocked() != expected) {
                throw new AssertionError("pose " + pose + " proposed " + owner.proposed);
            }
        }
        System.out.println("Android AccelSensorJudge verified four rotations and two flat poses");
    }
}
"""


def check_rotation(aosp, log):
    rows = [line for line in log.splitlines() if line.startswith(b"POSE ")]
    if len(rows) != 120:
        raise SystemExit(f"Expected 120 FMQ samples, got {len(rows)}: {log[-750:]!r}")
    base = aosp / "frameworks/base"
    source = (base / "services/core/java/com/android/server/wm/WindowOrientationListener.java").read_text()
    judge = source[source.index("    abstract class OrientationJudge "):
                   source.index("    final class OrientationSensorJudge ")]
    resource = "config_autoRotationTiltTolerance"
    config = ElementTree.parse(base / "core/res/res/values/config.xml")
    values = config.findall(f"./integer-array[@name='{resource}']/item")
    judge = judge.replace("com.android.internal.R.array." + resource, "0")
    code = HARNESS.replace("JUDGE_SOURCE", judge).replace("TILT_VALUES", ",".join(str(int(v.text)) for v in values))
    java = aosp.resolve() / "prebuilts/jdk/jdk21/linux-x86/bin"
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "Rotation.java"
        path.write_text(code)
        subprocess.run([java / "javac", "-proc:none", path], check=True, cwd=tmp)
        subprocess.run([java / "java", "-cp", tmp, "Rotation"], input=b"\n".join(rows), check=True, cwd=tmp)
