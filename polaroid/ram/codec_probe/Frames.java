package org.mid4x10.codecprobe;

import java.nio.ByteBuffer;
import java.util.Arrays;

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

    // h264_frame.py emits one IDR followed by 31 P pictures. Each replaces
    // one more macroblock on the bottom row, starting at the right edge.
    static void checkChain(int frame, int plane, ByteBuffer data, int rowStride, int pixelStride) {
        if (frame < 0 || frame > 31 || plane < 0 || plane > 2 || data == null)
            throw new IllegalStateException("Chain frame or plane");
        int tile = plane == 0 ? 16 : 8;
        int width = 40 * tile;
        int height = 30 * tile;
        long span = (width - 1L) * pixelStride + 1;
        if (pixelStride < 1 || (plane == 0 && pixelStride != 1) || rowStride < span
                || (height - 1L) * rowStride + span > data.remaining())
            throw new IllegalStateException("Chain plane layout");

        // One bulk read per packed row avoids per-pixel direct buffer calls
        // on ARM. The last row need not include any trailing padding.
        ByteBuffer view = data.duplicate();
        byte[] expected = new byte[width];
        byte[] actual = new byte[width];
        byte[] interleaved = pixelStride == 2 ? new byte[(int) span] : null;
        for (int y = 0; y < height; y++) {
            if (y % tile == 0) {
                if (plane == 0) {
                    for (int x = 0; x < width; x += tile) {
                        int luma = 16 + (y / tile * 7 + x / tile * 3) % 200;
                        Arrays.fill(expected, x, x + tile, (byte) luma);
                    }
                } else {
                    Arrays.fill(expected, (byte) (plane == 1 ? 80 : 160));
                }
                if (y == height - tile) {
                    int pcm = plane == 0 ? 222 : plane == 1 ? 44 : 208;
                    Arrays.fill(expected, width - frame * tile, width, (byte) pcm);
                }
            }
            int row = data.position() + y * rowStride;
            if (pixelStride == 1) {
                view.position(row);
                view.get(actual);
            } else if (pixelStride == 2) {
                view.position(row);
                view.get(interleaved);
                for (int x = 0; x < width; x++) actual[x] = interleaved[2 * x];
            } else {
                for (int x = 0; x < width; x++)
                    actual[x] = view.get(row + x * pixelStride);
            }
            if (!Arrays.equals(expected, actual))
                throw new IllegalStateException("Chain pixels frame " + frame + " plane " + plane + " row " + y);
        }
    }

    // Fixed stream, SDR BT.601 limited range. For C=Y-16, D=Cb-128, E=Cr-128,
    // RGB = clip(round(1.16438*C + {1.59603*E, -0.39176*D-0.81297*E, 2.01723*D})).
    // Permit small rounding/dithering differences, not a different matrix.
    private static final int[] RGB = {0x132500, 0x97234b, 0x00bee3, 0x6eff00};

    static boolean matches(int index, int[] pixels) {
        if (index < 0 || index >= 4 || pixels.length != 320 * 192) return false;
        // Chroma filtering near the two internal tile boundaries is implementation dependent.
        for (int y = 0; y < 192; y++) {
            if (y >= 94 && y < 98) continue;
            for (int x = 0; x < 320; x++) {
                if (x >= 158 && x < 162) continue;
                int expected = RGB[(index + (x / 160) + 2 * (y / 96)) & 3];
                int actual = pixels[y * 320 + x];
                if ((actual >>> 24) != 255) return false;
                for (int shift = 0; shift <= 16; shift += 8) {
                    if (Math.abs(((actual >>> shift) & 255) - ((expected >>> shift) & 255)) > 6)
                        return false;
                }
            }
        }
        return true;
    }
}
