package org.mid4x10.sensorprobe;
import android.app.Activity;
import android.content.pm.ActivityInfo;
import android.content.res.Configuration;
import android.graphics.Rect;
import android.hardware.*;
import android.hardware.display.DisplayManager;
import android.view.Display;
import android.view.Surface;
import android.os.*;
import android.util.Log;
public final class Probe extends Activity implements SensorEventListener2 {
    private String tag = "MidSensorProbe";
    private boolean rotate, requested, portraitCallback, collecting, resumed;
    private final Handler h = new Handler(Looper.getMainLooper());
    private Samples samples = new Samples();
    private SensorManager sm;
    private Sensor acc;
    private boolean done, flushing;
    private long start;
    private void end(String result) {
        if (done) return;
        done = true;
        h.removeCallbacksAndMessages(null);
        if (sm != null) sm.unregisterListener(this);
        Log.i(tag, rotate ? result : result + stats());
        finish();
    }
    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        rotate = "org.mid4x10.sensorprobe.ROTATE".equals(getIntent().getAction());
        if (rotate) tag = "MidRotationProbe";
        Log.i(tag, rotate ? "START pose=2" : "START pose=5");
        try {
            if (rotate) {
                if (Build.VERSION.SDK_INT != 37 || android.os.Process.is64Bit()
                        || !"armeabi-v7a".equals(Build.SUPPORTED_ABIS[0])) {
                    end("FAIL runtime"); return;
                }
                setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_NOSENSOR);
            }
            sm = getSystemService(SensorManager.class);
            acc = sm.getDefaultSensor(Sensor.TYPE_ACCELEROMETER);
            if (acc == null || !"STK8312".equals(acc.getName()) || !"Sensortek".equals(acc.getVendor())) {
                end("FAIL list"); return;
            }
            start = SystemClock.elapsedRealtimeNanos();
            if (!sm.registerListener(this, acc, 20000, 0, h)) { end("FAIL register"); return; }
            Log.i(tag, "REGISTER STK8312 periodUs=20000");
            h.postDelayed(() -> end("FAIL timeout"), rotate ? 300000 : 120000);
            if (rotate) h.post(this::observeWindow);
        } catch (RuntimeException e) { end("FAIL " + e.getClass().getSimpleName()); }
    }
    private String stats() {
        return " count=" + samples.count + " spanNs=" + (samples.last - samples.first);
    }

    private boolean expectedWindow() {
        Display display = getSystemService(DisplayManager.class).getDisplay(Display.DEFAULT_DISPLAY);
        if (display == null || getDisplay() == null || getDisplay().getDisplayId() != Display.DEFAULT_DISPLAY
                || isInMultiWindowMode() || isInPictureInPictureMode()) return false;
        int rotation = display.getRotation();
        if (rotation != Surface.ROTATION_0 && rotation != Surface.ROTATION_90) return false;
        Rect bounds = getWindowManager().getCurrentWindowMetrics().getBounds();
        Rect maximum = getWindowManager().getMaximumWindowMetrics().getBounds();
        if (!bounds.equals(maximum)) return false;
        int orientation = getResources().getConfiguration().orientation;
        return Samples.window(requested, portraitCallback, resumed && hasWindowFocus(),
                rotation == Surface.ROTATION_0 ? 0 : 90, bounds.width(), bounds.height(),
                orientation == Configuration.ORIENTATION_LANDSCAPE,
                orientation == Configuration.ORIENTATION_PORTRAIT);
    }

    private void observeWindow() {
        if (done) return;
        try {
            if (!expectedWindow()) {
                collecting = false;
            } else if (!collecting) {
                // Exclude queued samples from before this focused window state.
                samples = new Samples(true);
                start = SystemClock.elapsedRealtimeNanos();
                collecting = true;
            } else if (samples.ready()) {
                collecting = false;
                if (requested) {
                    Log.i(tag, "AFTER rotation=90 size=600x1024 orientation=portrait focus=1" + stats());
                    end("PASS STK8312 pose=2 rotation=90 config=1");
                    return;
                }
                Log.i(tag, "BEFORE rotation=0 size=1024x600 orientation=landscape focus=1" + stats());
                requested = true;
                Log.i(tag, "REQUEST FULL_SENSOR");
                setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_FULL_SENSOR);
            }
            h.postDelayed(this::observeWindow, 500);
        } catch (RuntimeException error) { end("FAIL window"); }
    }

    @Override public void onConfigurationChanged(Configuration config) {
        super.onConfigurationChanged(config);
        if (rotate) {
            collecting = false;
            portraitCallback = requested && config.orientation == Configuration.ORIENTATION_PORTRAIT;
        }
    }

    @Override public void onWindowFocusChanged(boolean focused) {
        super.onWindowFocusChanged(focused);
        if (!focused) collecting = false;
    }

    @Override protected void onResume() { super.onResume(); resumed = true; }
    @Override protected void onPause() {
        resumed = collecting = false;
        super.onPause();
    }

    @Override public void onSensorChanged(SensorEvent event) {
        if (done || (rotate && !collecting) || event.timestamp < start) return;
        if (event.sensor != acc) { end("FAIL identity"); return; }
        try {
            samples.accept(event.timestamp, event.values);
            if (!rotate && !flushing && samples.ready()) {
                flushing = true;
                Log.i(tag, "SAMPLES xyz=" + java.util.Arrays.toString(event.values));
                if (!sm.flush(this)) end("FAIL flush");
            }
        } catch (IllegalArgumentException e) { end("FAIL " + e.getMessage()); }
    }
    @Override public void onFlushCompleted(Sensor sensor) {
        if (flushing && sensor == acc && samples.ready()) end("PASS STK8312 pose=5 flush=1");
        else end("FAIL completion");
    }
    @Override public void onAccuracyChanged(Sensor sensor, int status) {}
    @Override public void onDestroy() { end("FAIL destroyed"); super.onDestroy(); }
}
