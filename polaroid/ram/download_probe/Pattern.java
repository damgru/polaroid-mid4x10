package org.mid4x10.downloadprobe;

/** Opaque sRGB pattern for a lossless PNG round trip. */
final class Pattern {
    static final int WIDTH = 320, HEIGHT = 180;

    static int[] pixels() {
        int[] pixels = new int[WIDTH * HEIGHT];
        for (int y = 0; y < HEIGHT; y++) {
            for (int x = 0; x < WIDTH; x++) {
                int dx = x - 222, dy = y - 69;
                int color = (54 + y) << 16 | (76 + y / 2) << 8 | 160;
                if (dx * dx + dy * dy <= 30 * 30) color = 0xffde90;
                if (y > 56 + Math.abs(x - 76) * 2 / 3) color = 0x4c487f;
                if (y > 86 + Math.abs(x - 157) / 2) color = 0x383862;
                if (y > 70 + Math.abs(x - 303) / 2) color = 0x24294d;
                if (y >= 127) {
                    color = 0x18344e + (y - 127) * 0x000102;
                    if ((y & 3) == 1 && Math.abs(dx + y % 9 - 5) < 14 + y % 13) color = 0xfeb783;
                }
                pixels[y * WIDTH + x] = 0xff000000 | color;
            }
        }
        return pixels;
    }
}
