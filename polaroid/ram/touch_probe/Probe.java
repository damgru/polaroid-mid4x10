package org.mid4x10.touchprobe;

import android.app.Activity;
import android.graphics.Rect;
import android.os.Bundle;
import android.util.Log;
import android.view.Display;
import android.view.InputDevice;
import android.view.MotionEvent;
import android.view.Surface;
import android.view.View;
import android.view.WindowManager;

/** Only consumes framework events delivered to its focused window. */
public final class Probe extends Activity {
    private static final String TAG = "MidTouchProbe";
    private static final int TOUCH = InputDevice.SOURCE_TOUCHSCREEN;
    private final Gesture gesture = new Gesture();
    private boolean ready, done;

    private void end(String result) {
        if (done) return;
        done = true;
        Log.i(TAG, result);
        finish();
    }

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        Log.i(TAG, "START multitouch");
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        setContentView(new View(this));
        getWindow().getDecorView().postDelayed(() -> end("FAIL timeout"), 120000);
    }

    private boolean displayMatches() {
        Rect bounds = getWindowManager().getCurrentWindowMetrics().getBounds();
        return getDisplay() != null && getDisplay().getDisplayId() == Display.DEFAULT_DISPLAY
                && getDisplay().getRotation() == Surface.ROTATION_0
                && bounds.equals(new Rect(0, 0, 1024, 600));
    }

    @Override public void onWindowFocusChanged(boolean focus) {
        super.onWindowFocusChanged(focus);
        if (done) return;
        if (ready && !focus) { end("FAIL focus"); return; }
        if (!focus || ready) return;
        if (!displayMatches()) { end("FAIL display"); return; }
        getWindow().getDecorView().requestUnbufferedDispatch(InputDevice.SOURCE_CLASS_POINTER);
        ready = true;
        Log.i(TAG, "READY display=1024x600");
    }

    private static float maximum(InputDevice device, int axis) {
        InputDevice.MotionRange range = device.getMotionRange(axis, TOUCH);
        if (range == null || range.getMin() != 0) throw new IllegalArgumentException("range");
        return range.getMax();
    }

    @Override public boolean dispatchTouchEvent(MotionEvent e) {
        if (done) return true;
        try {
            if (!ready || !hasWindowFocus() || !displayMatches() || e.getSource() != TOUCH
                    || (e.getFlags() & (MotionEvent.FLAG_CANCELED
                    | MotionEvent.FLAG_WINDOW_IS_OBSCURED | MotionEvent.FLAG_WINDOW_IS_PARTIALLY_OBSCURED)) != 0)
                throw new IllegalArgumentException("delivery");
            InputDevice device = e.getDevice();
            if (device == null || device.getId() != e.getDeviceId() || !device.supportsSource(TOUCH))
                throw new IllegalArgumentException("source");
            Gesture.identity(device.getName(), device.getDescriptor(), device.getVendorId(),
                    device.getProductId(), device.isVirtual(), device.isExternal(),
                    maximum(device, MotionEvent.AXIS_X), maximum(device, MotionEvent.AXIS_Y));
            if (gesture.step() == 0) {
                getWindow().getDecorView().requestUnbufferedDispatch(e);
                Log.i(TAG, "DEVICE silead_ts direct=1");
            }
            int n = e.getPointerCount();
            int[] ids = new int[n];
            float[] x = new float[n], y = new float[n];
            for (int i = 0; i < n; i++) {
                if (e.getToolType(i) != MotionEvent.TOOL_TYPE_FINGER)
                    throw new IllegalArgumentException("tool");
                ids[i] = e.getPointerId(i);
            }
            // Historical X/Y are local. Restore the window offset for each pointer.
            // This probe uses a full-display, unscaled window and consumes events at Activity entry.
            for (int h = 0; h < e.getHistorySize(); h++) {
                for (int i = 0; i < n; i++) {
                    x[i] = e.getHistoricalX(i, h) + (e.getRawX(i) - e.getX(i));
                    y[i] = e.getHistoricalY(i, h) + (e.getRawY(i) - e.getY(i));
                }
                gesture.accept(e.getDeviceId(), e.getDownTime(), e.getHistoricalEventTime(h),
                        MotionEvent.ACTION_MOVE, 0, ids, x, y);
            }
            for (int i = 0; i < n; i++) {
                x[i] = e.getRawX(i);
                y[i] = e.getRawY(i);
            }
            if (gesture.accept(e.getDeviceId(), e.getDownTime(), e.getEventTime(),
                    e.getActionMasked(), e.getActionIndex(), ids, x, y))
                end("PASS silead_ts tap down pair corners lift survivor up");
        } catch (IllegalArgumentException ex) {
            end("FAIL step=" + gesture.step() + " " + ex.getMessage());
        }
        return true;
    }

    @Override public void onDestroy() { end("FAIL destroyed"); super.onDestroy(); }
}
