package org.mid4x10.camera2probe;

import java.nio.ByteBuffer;

// Host-testable decoder for the two synthetic slots in kernel/camera/graph.h.
final class Frames {
    static final int WIDTH = 640, HEIGHT = 480;
    private final long[] images = new long[2], results = new long[2];
    private int imageCount, resultCount;
    private long lastFrame = -1;

    // ImageReader may expose planar or interleaved chroma and omit final row padding.
    static byte[] plane(ByteBuffer input, int row, int pixel, boolean luma) {
        int w = luma ? WIDTH : WIDTH / 2, h = luma ? HEIGHT : HEIGHT / 2;
        long span = (w - 1L) * pixel + 1;
        if (pixel < 1 || row < span || (h - 1L) * row + span > input.remaining())
            throw new IllegalArgumentException("Invalid plane layout");
        ByteBuffer data = input.duplicate();
        byte[] samples = new byte[w * h];
        int start = data.position();
        for (int y = 0; y < h; ++y) {
            int offset = start + y * row;
            if (pixel == 1) {
                data.position(offset);
                data.get(samples, y * w, w);
            } else {
                for (int x = 0; x < w; ++x) samples[y * w + x] = data.get(offset + x * pixel);
            }
        }
        return samples;
    }

    private void check(int slot, long time, long[] own, long[] other) {
        if (slot >= 2 || time <= 0 || (slot > 0 && own[slot - 1] >= time)
                || (other[slot] != 0 && other[slot] != time))
            throw new IllegalArgumentException("Unexpected timestamp or extra frame");
        own[slot] = time;
    }

    void result(long number, long time) {
        if (number <= lastFrame) throw new IllegalArgumentException("Out of order capture");
        check(resultCount, time, results, images);
        lastFrame = number;
        ++resultCount;
    }

    boolean complete() { return imageCount == 2 && resultCount == 2; }

    private static int clamp(int value) {
        return Math.max(0, Math.min(255, (value + 128) >> 8));
    }

    int[] image(long time, byte[] y, byte[] u, byte[] v) {
        if (y.length != WIDTH * HEIGHT || u.length != y.length / 4 || v.length != u.length)
            throw new IllegalArgumentException("Wrong plane size");
        int slot = imageCount;
        check(slot, time, images, results);
        int[] rgb = new int[y.length];
        for (int r = 0; r < HEIGHT; ++r) {
            for (int x = 0; x < WIDTH; ++x) {
                int i = r * WIDTH + x, j = (r / 2) * (WIDTH / 2) + x / 2;
                if (y[i] != (byte)(r + x + slot) || u[j] != (byte)(64 + r / 2 + slot)
                        || v[j] != (byte)(193 + (x & ~1) + slot))
                    throw new IllegalArgumentException("Unexpected YUV sample at " + x + "," + r);
                // Display the received samples, using limited-range BT.601 for preview.
                int c = 298 * ((y[i] & 255) - 16), d = (u[j] & 255) - 128, e = (v[j] & 255) - 128;
                rgb[i] = 0xff000000 | clamp(c + 409 * e) << 16 |
                        clamp(c - 100 * d - 208 * e) << 8 | clamp(c + 516 * d);
            }
        }
        ++imageCount;
        return rgb;
    }
}
