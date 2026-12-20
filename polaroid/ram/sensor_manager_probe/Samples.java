package org.mid4x10.sensorprobe;
final class Samples {
    private final boolean rotate;
    int count;
    long first, last;
    Samples() { this(false); }
    Samples(boolean rotate) { this.rotate = rotate; }

    static boolean window(boolean after, boolean callback, boolean focused,
                          int degrees, int width, int height, boolean landscape, boolean portrait) {
        return focused && (after
                ? callback && degrees == 90 && width == 600 && height == 1024 && portrait && !landscape
                : !callback && degrees == 0 && width == 1024 && height == 600 && landscape && !portrait);
    }

    void accept(long timestamp, float[] v) {
        if (timestamp <= last) throw new IllegalArgumentException("timestamp");
        if (v.length != 3 || !(Math.abs(v[0] - (rotate ? 9.6936f : 0)) < .0002f && Math.abs(v[1]) < .0002f
                && Math.abs(v[2] - (rotate ? 0 : 9.6936f)) < .0002f))
            throw new IllegalArgumentException("pose");
        if (++count == 1) first = timestamp;
        last = timestamp;
    }
    boolean ready() { return count >= 8 && last - first >= 100000000L; }
}
