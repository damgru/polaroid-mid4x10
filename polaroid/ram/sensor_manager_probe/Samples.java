package org.mid4x10.sensorprobe;
final class Samples {
    int count;
    long first, last;
    void accept(long timestamp, float[] v) {
        if (timestamp <= last) throw new IllegalArgumentException("timestamp");
        if (v.length != 3 || !(Math.abs(v[0]) < .0002f && Math.abs(v[1]) < .0002f
                && Math.abs(v[2] - 9.6936f) < .0002f))
            throw new IllegalArgumentException("pose");
        if (++count == 1) first = timestamp;
        last = timestamp;
    }
    boolean ready() { return count >= 8 && last - first >= 100000000L; }
}
