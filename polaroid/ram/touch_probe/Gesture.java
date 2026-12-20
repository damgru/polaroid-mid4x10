package org.mid4x10.touchprobe;

/** One gesture from mid4x10_touch_test.c as dispatched by Android 17 TouchInputMapper. */
final class Gesture {
    // Public MotionEvent action values. Kept independent of android.jar for host tests.
    private static final int DOWN = 0, UP = 1, MOVE = 2, ADD = 5, LIFT = 6;
    private static final int[] ACTIONS = {DOWN, UP, DOWN, ADD, MOVE, LIFT, MOVE, UP};
    private int step, device, first, left = -1, right = -1;
    private long start, last;

    private static void require(boolean valid, String reason) {
        if (!valid) throw new IllegalArgumentException(reason);
    }

    static void identity(String name, String descriptor, int vendor, int product,
                         boolean virtual, boolean external, float maxX, float maxY) {
        // EventHub generates this descriptor from ":0000:0000:name:silead_ts".
        // The emulated I2C bus produces a real evdev device, not a framework virtual ID.
        require("silead_ts".equals(name) && vendor == 0 && product == 0 && !virtual && !external
                && "14985068ff116f8478e9b141b6bf191a990de638".equalsIgnoreCase(descriptor), "device");
        require(point(maxX, maxY, 800, 480), "axes");
    }

    private static boolean point(float x, float y, int rawX, int rawY) {
        // Raw ranges are inclusive. Check actual display coordinates, independent of window insets.
        return Math.abs(x - rawX * 1024f / 801) < 0.75f
                && Math.abs(y - rawY * 600f / 481) < 0.75f;
    }

    int step() { return step; }

    boolean accept(int source, long down, long time, int action, int index,
                   int[] ids, float[] x, float[] y) {
        require(step < ACTIONS.length && action == ACTIONS[step], "action");
        int n = (step >= 3 && step <= 5) ? 2 : 1;
        require(ids.length == n && x.length == n && y.length == n && index >= 0 && index < n
                && (index == 0 || action == ADD || action == LIFT), "shape");
        require(ids[0] >= 0 && (n == 1 || (ids[1] >= 0 && ids[0] != ids[1])), "ids");
        if (step == 0) {
            device = source;
            start = down;
            first = ids[0];
        }
        require(source > 0 && source == device && time >= last, "stream");
        // The second SYN_REPORT replaces tracking ID 0 with two new contacts.
        // InputReader sends UP, DOWN and POINTER_DOWN at a single timestamp.
        if (step == 2) start = time;
        require(down == start && (step == 0 ? time == start :
                (step == 2 || step == 3 || step == 6 ? time == last : time > last)),
                "time");
        switch (step) {
            case 0:
                require(point(x[0], y[0], 400, 240), "center");
                break;
            case 1:
                require(ids[0] == first && point(x[0], y[0], 400, 240), "center-up");
                break;
            case 2:
                require(ids[0] != first && point(x[0], y[0], 100, 100), "left-down");
                left = ids[0];
                break;
            case 3:
                require(ids[1-index] == left && ids[index] != first, "added");
                require(point(x[1-index], y[1-index], 100, 100)
                        && point(x[index], y[index], 700, 380), "pair");
                right = ids[index];
                break;
            case 4:
            case 5:
                int l = ids[0] == left ? 0 : 1;
                require(ids[l] == left && ids[1-l] == right && point(x[l], y[l], 0, 0), "left");
                require(step == 4 ? point(x[1-l], y[1-l], 800, 480)
                        : index == l && point(x[1-l], y[1-l], 780, 466), "right");
                break;
            default:
                require(ids[0] == right && point(x[0], y[0], 780, 466), "survivor");
        }
        last = time;
        return ++step == ACTIONS.length;
    }
}
