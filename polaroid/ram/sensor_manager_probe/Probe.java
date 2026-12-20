package org.mid4x10.sensorprobe;
import android.app.Activity;
import android.hardware.*;
import android.os.*;
import android.util.Log;
public final class Probe extends Activity implements SensorEventListener2 {
    private static final String TAG = "MidSensorProbe";
    private final Handler h = new Handler(Looper.getMainLooper());
    private final Samples samples = new Samples();
    private SensorManager sm;
    private Sensor acc;
    private boolean done, flushing;
    private long start;
    private void end(String result) {
        if (done) return;
        done = true;
        h.removeCallbacksAndMessages(null);
        if (sm != null) sm.unregisterListener(this);
        Log.i(TAG, result + " count=" + samples.count + " spanNs=" + (samples.last - samples.first));
        finish();
    }
    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        Log.i(TAG, "START pose=5");
        try {
            sm = getSystemService(SensorManager.class);
            acc = sm.getDefaultSensor(Sensor.TYPE_ACCELEROMETER);
            if (acc == null || !"STK8312".equals(acc.getName()) || !"Sensortek".equals(acc.getVendor())) {
                end("FAIL list"); return;
            }
            start = SystemClock.elapsedRealtimeNanos();
            if (!sm.registerListener(this, acc, 20000, 0, h)) { end("FAIL register"); return; }
            Log.i(TAG, "REGISTER STK8312 periodUs=20000");
            h.postDelayed(() -> end("FAIL timeout"), 120000);
        } catch (RuntimeException e) { end("FAIL " + e.getClass().getSimpleName()); }
    }
    @Override public void onSensorChanged(SensorEvent event) {
        if (done || event.timestamp < start) return;
        if (event.sensor != acc) { end("FAIL identity"); return; }
        try {
            samples.accept(event.timestamp, event.values);
            if (!flushing && samples.ready()) {
                flushing = true;
                Log.i(TAG, "SAMPLES xyz=" + java.util.Arrays.toString(event.values));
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
