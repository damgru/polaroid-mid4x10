package org.mid4x10.codecprobe;

import java.nio.ByteBuffer;

final class Frames {
    static long pts(int i) {
        return 1000000L + i * 100000L;
    }

    static void timestamp(int index, long actual) {
        if (index >= 4 || actual != pts(index)) throw new IllegalStateException("Frame order");
    }

    static void check(int frame, int plane, ByteBuffer data, int rowStride, int pixelStride) {
        int width = plane == 0 ? 320 : 160;
        int height = plane == 0 ? 192 : 96;
        if (pixelStride < 1 || rowStride < (width - 1) * pixelStride + 1)
            throw new IllegalStateException("Stride");
        for (int y = 0; y < height; y++) {
            int row = data.position() + y * rowStride;
            for (int x = 0; x < width; x++) {
                int quadrant = (x < width / 2 ? 0 : 1) + (y < height / 2 ? 0 : 2);
                int expected = 32 + 48 * ((frame + plane + quadrant) % 4);
                if ((data.get(row + x * pixelStride) & 255) != expected)
                    throw new IllegalStateException("Pixel");
            }
        }
    }
}
