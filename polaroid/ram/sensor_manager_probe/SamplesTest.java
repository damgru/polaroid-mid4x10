package org.mid4x10.sensorprobe;

final class SamplesTest {
    private static void reject(Samples samples, long t, float... vector) {
        try {
            samples.accept(t, vector);
            throw new AssertionError("Unexpected sample accepted");
        } catch (IllegalArgumentException expected) {}
    }

    public static void main(String[] args) {
        // QEMU pose=5 produces raw (0, 0, -21). The HAL inverts Z.
        float[] pose = {0, 0, 21 * .4616f};
        Samples samples = new Samples();
        for (int i = 1; i <= 8; i++) {
            assert !samples.ready();
            samples.accept(i * 20000000L, pose);
        }
        assert samples.ready();
        reject(samples, samples.last, pose);
        reject(samples, 1, pose);
        reject(samples, 0, pose);
        long next = samples.last + 1;
        reject(samples, next, Float.NaN, 0, pose[2]);
        reject(samples, next, 0, 0, Float.POSITIVE_INFINITY);
        reject(samples, next, 0, 0, -pose[2]);
        reject(samples, next, 0, 0, 0);
        reject(samples, next, 0, pose[2], 0);
        reject(samples, next, 0, 0);
        assert samples.count == 8 && samples.last == 160000000L;
        Samples burst = new Samples();
        for (int i = 1; i <= 8; i++) burst.accept(i, pose);
        assert !burst.ready();
        burst.accept(100000001L, pose);
        assert burst.ready();

        Samples upright = new Samples(true);
        for (int i = 1; i <= 8; i++) upright.accept(i * 20000000L, new float[]{21 * .4616f, 0, 0});
        assert upright.ready();
        reject(upright, next, pose);
        reject(upright, next, -pose[2], 0, 0);
        reject(upright, next, 0, pose[2], 0);
        reject(upright, next, Float.NaN, 0, 0);
        reject(upright, next, pose[2], Float.NaN, 0);
        reject(samples, next, pose[2], 0, 0);
        assert Samples.window(false, false, true, 0, 1024, 600, true, false);
        assert !Samples.window(false, false, false, 0, 1024, 600, true, false);
        assert !Samples.window(false, false, true, 90, 600, 1024, false, true);
        assert Samples.window(true, true, true, 90, 600, 1024, false, true);
        assert !Samples.window(true, false, true, 90, 600, 1024, false, true);
        assert !Samples.window(true, true, false, 90, 600, 1024, false, true);
        assert !Samples.window(true, true, true, 270, 600, 1024, false, true);
        assert !Samples.window(true, true, true, 90, 1024, 600, false, true);
        assert !Samples.window(true, true, true, 90, 600, 1024, true, false);
        assert !Samples.window(true, true, true, 90, 600, 1024, false, false);
        System.out.println("PASS pose 5, pose 2, timestamps and rotation window gates");
    }
}
