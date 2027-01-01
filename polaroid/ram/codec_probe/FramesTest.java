package org.mid4x10.codecprobe;

import java.nio.ByteBuffer;

public class FramesTest {
    private static void reject(Runnable test) {
        try {
            test.run();
            throw new AssertionError("Unexpected success");
        } catch (IllegalStateException expected) {}
    }

    // MediaImage exposes logical Y, Cb, Cr even when Cr precedes Cb in memory.
    private static void planar(int stride, int cb, int cr) {
        int[] offsets = {0, cb, cr};
        int[] colors = {32, 80, 128, 176};
        ByteBuffer storage = ByteBuffer.allocateDirect(stride * 192 * 3 / 2);
        for (int frame = 0; frame < 4; frame++) {
            ByteBuffer[] planes = new ByteBuffer[3];
            for (int p = 0; p < 3; p++) {
                int row = p == 0 ? stride : stride / 2;
                int width = p == 0 ? 320 : 160;
                int height = p == 0 ? 192 : 96;
                // MediaCodec.MediaImage ends the slice at the last visible sample.
                ByteBuffer plane = storage.slice(offsets[p], row * (height - 1) + width);
                planes[p] = plane;
                for (int y = 0; y < height; y++) {
                    for (int x = 0; x < width; x++) {
                        int q = (y * 2 / height) * 2 + x * 2 / width;
                        plane.put(y * row + x, (byte) colors[(frame + p + q) & 3]);
                    }
                }
            }
            int index = frame;
            for (int p = 0; p < 3; p++) {
                int row = p == 0 ? stride : stride / 2;
                Frames.check(index, p, planes[p], row, 1);
            }
            reject(() -> Frames.check(index, 1, planes[2], stride / 2, 1));
            reject(() -> Frames.check(index, 2, planes[1], stride / 2, 1));
            if (stride != 320) reject(() -> Frames.check(index, 0, planes[0], 320, 1));
            planes[1].put(planes[1].limit() - 1, (byte) 0);
            reject(() -> Frames.check(index, 1, planes[1], stride / 2, 1));
        }
    }

    private static int[] picture(int index, int... colors) {
        int[] pixels = new int[320 * 192];
        for (int q = 0; q < 4; q++) {
            int start = (q >= 2 ? 96 * 320 : 0) + (q % 2) * 160;
            for (int y = 0; y < 96; y++) {
                int row = start + y * 320;
                java.util.Arrays.fill(pixels, row, row + 160, 0xff000000 | colors[(index + q) % 4]);
            }
        }
        return pixels;
    }

    private static void surface() {
        for (int i = 0; i < 4; i++) {
            int[] frame = picture(i, 0x132500, 0x97234b, 0x00bee3, 0x6eff00);
            frame[95 * 320 + 160] = 0xff888888; // filtered transition
            frame[0] ^= 0x030303;
            if (!Frames.matches(i, frame)) throw new AssertionError("BT.601 limited");
            for (int other = 0; other < 4; other++) {
                if (i != other && Frames.matches(other, frame)) throw new AssertionError("order");
            }
            if (Frames.matches(i, picture(i, 0x131d00, 0xa1314b, 0x00abe8, 0x64e800))
                    || Frames.matches(i, picture(i, 0x203100, 0x932e50, 0x00b4d5, 0x6df306))
                    || Frames.matches(i, picture(i, 0x003a13, 0x4b38ab, 0xcf8100, 0x21ff59))
                    || Frames.matches(i, picture(i, 0, 0, 0, 0)))
                throw new AssertionError("BT.709, full range, swapped UV or blank");
            frame[frame.length - 1] ^= 0x80;
            if (Frames.matches(i, frame)) throw new AssertionError("last sample");
            frame[frame.length - 1] ^= 0xff000080;
            if (Frames.matches(i, frame)) throw new AssertionError("transparent");
        }
    }

    private static void chain(int plane, int stride, int step, int offset) {
        int tile = plane == 0 ? 16 : 8;
        int width = 40 * tile;
        int height = 30 * tile;
        int span = (width - 1) * step + 1;
        int end = offset + (height - 1) * stride + span;
        ByteBuffer storage = ByteBuffer.allocateDirect(end + 16);
        // Padding, unused interleaved samples and the prefix are not pixels.
        for (int i = 0; i < storage.capacity(); i++) storage.put(i, (byte) 0xf3);
        ByteBuffer data = storage.asReadOnlyBuffer();
        data.position(offset);
        data.limit(end);
        int replacement = new int[] {222, 44, 208}[plane];
        for (int frame = 0; frame < 32; frame++) {
            int left = frame == 0 ? 0 : width - frame * tile;
            int right = frame == 0 ? width : left + tile;
            for (int y = frame == 0 ? 0 : height - tile; y < height; y++) {
                for (int x = left; x < right; x++) {
                    int base = plane == 0 ? 16 + (7 * (y / 16) + 3 * (x / 16)) % 200 : 80 * plane;
                    storage.put(offset + y * stride + x * step, (byte) (frame == 0 ? base : replacement));
                }
            }
            Frames.checkChain(frame, plane, data, stride, step);
            if (data.position() != offset || data.limit() != end) throw new AssertionError("cursor");
            int stale = frame == 0 ? 1 : frame - 1;
            reject(() -> Frames.checkChain(stale, plane, data, stride, step));
        }
        for (int pos : new int[] {offset, offset + 35 * stride + 7 * step, end - 1}) {
            byte old = storage.get(pos);
            storage.put(pos, (byte) (old ^ 1));
            reject(() -> Frames.checkChain(31, plane, data, stride, step));
            storage.put(pos, old);
        }
        if (plane != 0) reject(() -> Frames.checkChain(31, 3 - plane, data, stride, step));
        reject(() -> Frames.checkChain(-1, plane, data, stride, step));
        reject(() -> Frames.checkChain(32, plane, data, stride, step));
        reject(() -> Frames.checkChain(31, -1, data, stride, step));
        reject(() -> Frames.checkChain(31, 3, data, stride, step));
        reject(() -> Frames.checkChain(31, plane, null, stride, step));
        reject(() -> Frames.checkChain(31, plane, data, span - 1, step));
        reject(() -> Frames.checkChain(31, plane, data, stride, 0));
        reject(() -> Frames.checkChain(31, plane, data, stride, Integer.MAX_VALUE));
        reject(() -> Frames.checkChain(31, plane, data, Integer.MAX_VALUE, step));
        data.limit(end - 1);
        reject(() -> Frames.checkChain(31, plane, data, stride, step));
    }

    public static void main(String[] args) {
        chain(0, 672, 1, 5);
        chain(1, 320, 1, 0);
        chain(2, 336, 1, 3);
        chain(1, 672, 2, 4);
        chain(2, 672, 2, 5);
        chain(2, 1280, 4, 1);
        System.out.println("PASS chain frames 0..31, padded YUV and interleaved chroma");
        surface();
        planar(384, 92160, 73728); // YV12 with right padding
        planar(320, 61440, 76800); // packed I420 copy
        for (int i = 0; i < 4; i++) Frames.timestamp(i, 1000000L + 100000L * i);
        reject(() -> Frames.timestamp(0, 1100000));
        reject(() -> Frames.timestamp(4, 1400000));
        ByteBuffer data = ByteBuffer.allocate(96 * 336 + 3);
        data.position(3);
        int[] values = {80, 128, 176, 32};
        for (int y = 0; y < 96; y++) {
            for (int x = 0; x < 160; x++) {
                data.put(3 + 336 * y + x * 2, (byte) values[y / 48 * 2 + x / 80]);
            }
        }
        Frames.check(0, 1, data, 336, 2);
        reject(() -> Frames.check(1, 1, data, 336, 2));
        reject(() -> Frames.check(0, 2, data, 336, 2));
        reject(() -> Frames.check(0, 1, data, 318, 2));
        data.put(3 + 336 * 95 + 159 * 2, (byte) 33);
        reject(() -> Frames.check(0, 1, data, 336, 2));
        System.out.println("PASS timestamps, chroma order, stride, padding and final pixel");
    }
}
