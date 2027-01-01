package org.mid4x10.camera2probe;

import java.nio.ByteBuffer;
import java.util.Arrays;

// Host-testable decoder for the two synthetic slots in kernel/camera/graph.h.
final class Frames {
    static final int WIDTH = 640, HEIGHT = 480;
    static final byte QUALITY = 90;
    static final int MINIMUM = 8, LIMIT = 64;
    private final long[] images, results;
    private final boolean repeat, paired;
    private long previewTime;
    private boolean stopping, ended;
    private int slots, lastSlot;
    private final byte[][][] patterns = new byte[2][][];

    Frames() { this(false); }

    Frames(boolean jpeg) { this(jpeg, false); }

    Frames(boolean jpeg, boolean repeat) { this(jpeg, repeat, false); }

    Frames(boolean jpeg, boolean repeat, boolean paired) {
        if ((jpeg && repeat) || (paired && !jpeg)) throw new IllegalArgumentException("Conflicting modes");
        this.repeat = repeat;
        this.paired = paired;
        images = new long[repeat ? LIMIT : jpeg ? 1 : 2];
        results = new long[images.length];
    }

    private int imageCount, resultCount;
    private long lastFrame = -1;

    // Owned by the ImageReader thread. Only frozen copies cross threads.
    static final class PreviewCopies {
        private final byte[][][] frozen = new byte[2][][];
        private byte[][] scratch;
        private int count;

        byte[][] writable() {
            if (scratch == null)
                scratch = new byte[][]{new byte[WIDTH * HEIGHT], new byte[WIDTH * HEIGHT / 4],
                                       new byte[WIDTH * HEIGHT / 4]};
            return scratch;
        }

        byte[][] snapshot() {
            if (count >= LIMIT) throw new IllegalArgumentException("Too many preview images");
            int slot = scratch[0][0] & 255;
            if (slot > 1) throw new IllegalArgumentException("Unexpected preview slot");
            // Compare after close. The worker must still validate the first
            // copy against the sensor formula before accepting this pattern.
            if (frozen[slot] == null) {
                frozen[slot] = scratch;
                scratch = null;
            } else if (!Arrays.deepEquals(frozen[slot], scratch)) {
                throw new IllegalArgumentException("Changed preview planes");
            }
            ++count;
            return frozen[slot];
        }
    }

    // ImageReader may expose planar or interleaved chroma and omit final row padding.
    static byte[] plane(ByteBuffer input, int row, int pixel, boolean luma) {
        byte[] samples = new byte[luma ? WIDTH * HEIGHT : WIDTH * HEIGHT / 4];
        copyPlane(input, row, pixel, luma, samples);
        return samples;
    }

    static void copyPlane(ByteBuffer input, int row, int pixel, boolean luma, byte[] samples) {
        int w = luma ? WIDTH : WIDTH / 2, h = luma ? HEIGHT : HEIGHT / 2;
        long span = (w - 1L) * pixel + 1;
        if (samples.length != w * h || pixel < 1 || row < span || (h - 1L) * row + span > input.remaining())
            throw new IllegalArgumentException("Invalid plane layout");
        ByteBuffer data = input.duplicate();
        if (pixel == 1 && row == w) {
            data.get(samples);
            return;
        }
        // Copy only the accessible span, including on the unpadded final row.
        byte[] interleaved = pixel == 2 ? new byte[(int)span] : null;
        int start = data.position();
        for (int y = 0; y < h; ++y) {
            int offset = start + y * row;
            if (pixel == 1) {
                data.position(offset);
                data.get(samples, y * w, w);
            } else if (pixel == 2) {
                data.position(offset);
                data.get(interleaved);
                for (int x = 0; x < w; ++x) samples[y * w + x] = interleaved[2 * x];
            } else {
                for (int x = 0; x < w; ++x) samples[y * w + x] = data.get(offset + x * pixel);
            }
        }
    }

    private void check(int slot, long time, long[] own, long[] other) {
        if (slot >= own.length || time <= 0 || (slot > 0 && own[slot - 1] >= time)
                || (previewTime != 0 && previewTime != time)
                || (other[slot] != 0 && other[slot] != time))
            throw new IllegalArgumentException("Unexpected timestamp or extra frame");
        own[slot] = time;
    }

    void result(long number, long time) {
        if (ended || number <= lastFrame) throw new IllegalArgumentException("Out of order capture");
        check(resultCount, time, results, images);
        lastFrame = number;
        ++resultCount;
    }

    int slot() { return lastSlot; }
    int count() { return imageCount; }

    boolean requestStop() {
        if (!repeat || stopping || Math.min(imageCount, resultCount) < MINIMUM || slots != 3) return false;
        stopping = true;
        return true;
    }

    // Camera2 dispatches completion after the final result. The ImageReader
    // callbacks are independent and may still have buffers to deliver.
    void sequence(long number) {
        if (!stopping || ended || number != lastFrame || imageCount > resultCount)
            throw new IllegalArgumentException("Unexpected end of capture sequence");
        ended = true;
    }

    boolean complete() {
        if (repeat) return ended && imageCount == resultCount;
        return imageCount == images.length && resultCount == results.length && (!paired || previewTime != 0);
    }

    byte[] jpeg(long time, ByteBuffer input) {
        // The virtual HAL reserves eight bytes of JPEG_MAX_SIZE for the BLOB footer.
        if (images.length != 1 || input.remaining() < 4 || input.remaining() > 512 * 1024 - 8)
            throw new IllegalArgumentException("Invalid JPEG size");
        byte[] data = new byte[input.remaining()];
        input.duplicate().get(data);
        if (data[0] != (byte)0xff || data[1] != (byte)0xd8 ||
                data[data.length - 2] != (byte)0xff || data[data.length - 1] != (byte)0xd9)
            throw new IllegalArgumentException("Missing JPEG boundary");
        check(imageCount, time, images, results);
        ++imageCount;
        return data;
    }

    private static int clamp(int value) {
        return Math.max(0, Math.min(255, (value + 128) >> 8));
    }

    int[] image(long time, byte[] y, byte[] u, byte[] v) {
        return image(time, y, u, v, false);
    }

    int[] image(long time, byte[] y, byte[] u, byte[] v, boolean reusePatterns) {
        if ((!paired && images.length == 1) || y.length != WIDTH * HEIGHT || u.length != y.length / 4 || v.length != u.length)
            throw new IllegalArgumentException("Wrong plane size");
        // The first luma sample identifies the virtual DMA slot. A dropped
        // source frame can leave consecutive captures on the same slot.
        int slot = repeat || paired ? (y[0] & 255) : imageCount;
        if (slot > 1 || (ended && imageCount >= resultCount))
            throw new IllegalArgumentException("Unexpected slot or extra image");
        if (paired) {
            if (previewTime != 0 || time <= 0 || (images[0] != 0 && images[0] != time)
                    || (results[0] != 0 && results[0] != time))
                throw new IllegalArgumentException("Unexpected paired preview");
        } else {
            check(imageCount, time, images, results);
        }
        boolean reuse = repeat && reusePatterns;
        byte[][] expected = reuse ? patterns[slot] : null;
        int[] rgb = null;
        if (expected != null) {
            if (!Arrays.equals(y, expected[0]) || !Arrays.equals(u, expected[1]) || !Arrays.equals(v, expected[2]))
                throw new IllegalArgumentException("Unexpected YUV samples for slot " + slot);
        } else {
            // The paired still displays only the decoded JPEG.
            if (!paired && !(reuse && (slots & (1 << slot)) != 0)) rgb = new int[y.length];
            validate(slot, y, u, v, rgb);
            // The caller can reuse all three input arrays after this call.
            if (reuse) patterns[slot] = new byte[][]{y.clone(), u.clone(), v.clone()};
        }
        lastSlot = slot;
        slots |= 1 << slot;
        if (paired) previewTime = time;
        else ++imageCount;
        return rgb;
    }

    private static void validate(int slot, byte[] y, byte[] u, byte[] v, int[] rgb) {
        // Synthetic GC0329 only. Y wraps every 256 columns, U is constant
        // across the row and V wraps every 128 chroma samples. Compare the
        // entire row before copying converted pixels from its first period.
        final int period = 256, half = WIDTH / 2;
        byte[] ramp = new byte[WIDTH + period - 1];
        byte[] blue = new byte[half], red = new byte[half];
        for (int x = 0; x < ramp.length; ++x) ramp[x] = (byte)x;
        for (int x = 0; x < half; ++x) red[x] = (byte)(193 + 2 * x + slot);
        for (int r = 0; r < HEIGHT; ++r) {
            int row = r * WIDTH, chroma = (r / 2) * half, offset = (r + slot) & 255;
            if (!Arrays.equals(y, row, row + WIDTH, ramp, offset, offset + WIDTH))
                throw new IllegalArgumentException("Unexpected Y row " + r);
            if ((r & 1) == 0) {
                Arrays.fill(blue, (byte)(64 + r / 2 + slot));
                if (!Arrays.equals(u, chroma, chroma + half, blue, 0, half)
                        || !Arrays.equals(v, chroma, chroma + half, red, 0, half))
                    throw new IllegalArgumentException("Unexpected UV row " + r / 2);
            }
            if (rgb == null) continue;
            for (int x = 0; x < period; ++x) {
                int i = row + x, j = chroma + x / 2;
                int c = 298 * ((y[i] & 255) - 16), d = (u[j] & 255) - 128, e = (v[j] & 255) - 128;
                rgb[i] = 0xff000000 | clamp(c + 409 * e) << 16 |
                        clamp(c - 100 * d - 208 * e) << 8 | clamp(c + 516 * d);
            }
            for (int x = period; x < WIDTH; x += period)
                System.arraycopy(rgb, row, rgb, row + x, Math.min(period, WIDTH - x));
        }
    }
}
