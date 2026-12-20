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

    public static void main(String[] args) {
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
