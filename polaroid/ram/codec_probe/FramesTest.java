package org.mid4x10.codecprobe;

import java.nio.ByteBuffer;

public class FramesTest {
    private static void reject(Runnable test) {
        try {
            test.run();
            throw new AssertionError("Unexpected success");
        } catch (IllegalStateException expected) {}
    }

    public static void main(String[] args) {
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
