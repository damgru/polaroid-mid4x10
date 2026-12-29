package org.mid4x10.webprobe;

final class Tiles {
    private static boolean near(int color, int expected) {
        for (int shift = 0; shift <= 24; shift += 8) {
            if (Math.abs(((color >>> shift) & 255) - ((expected >>> shift) & 255)) > 16) return false;
        }
        return true;
    }

    static boolean uniform(int tl, int tr, int bl, int br) {
        return tl == tr && tl == bl && tl == br;
    }

    static String diagnostic(int tl, int tr, int bl, int br) {
        if (match(tl, tr, bl, br)) return "MATCH";
        return uniform(tl, tr, bl, br) ? "UNIFORM" : "MISMATCH";
    }

    // Diagnostic signatures for the four synthetic BT.601 limited-range tiles.
    // These are NEVER used to accept a frame. Keep the samples in the app.
    private static final int[][] alternatives = {
        {0xff0000ff, 0xff00ff00, 0xffff0000, 0xff00ffff},
        {0xff0f3fff, 0xff20f700, 0xffd00000, 0xff2fffff},
        {0xffee0e0e, 0xff0dee0e, 0xff100fef, 0xffebec0c},
        {0xffff1800, 0xff00d800, 0xff000fff, 0xfffff000},
    };
    private static final String[] signatures = {"SWAP_RB", "SWAP_UV", "FULL_RANGE", "BT709"};

    static String windowFailure(boolean last, int tl, int tr, int bl, int br) {
        if (uniform(tl, tr, bl, br)) return "UNIFORM";
        if ((tl & tr & bl & br) >>> 24 != 255) return "ALPHA";
        if (last ? match(tl, tr, bl, br) : match(br, tl, tr, bl)) return "OTHER_FRAME";
        int[] pixels = {tl, tr, bl, br};
        for (int i = 0; i < alternatives.length; i++) {
            boolean close = true;
            for (int j = 0; j < 4; j++) {
                int expected = alternatives[i][(j + (last ? 1 : 0)) % 4];
                for (int shift = 0; shift < 24; shift += 8) {
                    if (Math.abs(((pixels[j] >>> shift) & 255) - ((expected >>> shift) & 255)) > 6)
                        close = false;
                }
            }
            if (close) return signatures[i];
        }
        // Undo each possible spatial transform before testing the expected phase.
        if (phase(last, bl, br, tl, tr)) return "FLIP_Y";
        if (phase(last, tr, tl, br, bl)) return "FLIP_X";
        if (phase(last, br, bl, tr, tl)) return "ROTATE_180";
        if (phase(last, tr, br, tl, bl) || phase(last, bl, tl, br, tr)) return "QUARTER_TURN";
        return "UNKNOWN";
    }

    private static final int[] COLORS = {0xffff0000, 0xff00ff00, 0xff0000ff, 0xffffff00};

    // Aggregate synthetic test colors only. No raw image or pixel values leave the probe.
    static String coverage(boolean last, int[] pixels) {
        if (pixels.length != 64 * 64) throw new IllegalArgumentException("Expected 64x64 window");
        int correct = 0, misplaced = 0, magenta = 0, other = 0;
        for (int y = 8; y < 64; y += 8) {
            if (y == 32) continue;
            for (int x = 8; x < 64; x += 8) {
                if (x == 32) continue;
                int tile = (x / 32 + 2 * (y / 32) + (last ? 1 : 0)) % 4;
                int color = pixels[y * 64 + x];
                if (near(color, COLORS[tile])) correct++;
                else if (near(color, 0xffff00ff)) magenta++;
                else if (near(color, COLORS[0]) || near(color, COLORS[1])
                        || near(color, COLORS[2]) || near(color, COLORS[3])) misplaced++;
                else other++;
            }
        }
        return " correct=" + correct + " misplaced=" + misplaced + " magenta=" + magenta + " other=" + other;
    }

    // Nine points per tile, away from scaling seams. Never used for acceptance.
    static String gridFailure(boolean last, int[] pixels) {
        if (pixels.length != 64 * 64) throw new IllegalArgumentException("Expected 64x64 window");
        int[] centers = new int[4];
        int[] luma = {76, 150, 29, 226};
        boolean gray = true, lumaOnly = true, sameHue = true;
        for (int i = 0; i < 4; i++) {
            int x = 16 + 32 * (i % 2), y = 16 + 32 * (i / 2);
            int center = centers[i] = pixels[y * 64 + x];
            for (int dy = -8; dy <= 8; dy += 8) {
                for (int dx = -8; dx <= 8; dx += 8) {
                    if (!near(pixels[(y + dy) * 64 + x + dx], center)) return "PATCHY";
                }
            }
            int tile = (i + (last ? 1 : 0)) % 4;
            int r = (center >>> 16) & 255, g = (center >>> 8) & 255, b = center & 255;
            gray &= Math.max(r, Math.max(g, b)) - Math.min(r, Math.min(g, b)) <= 8;
            lumaOnly &= near(center, 0xff000000 | luma[tile] * 0x010101);
            sameHue &= (center & 0x808080) == (COLORS[tile] & 0x808080);
        }
        if (gray && lumaOnly) return "LUMA_ONLY";
        if (gray) return "GRAY";
        for (int i = 0; i < centers.length; i++) {
            for (int j = 0; j < i; j++) {
                if (near(centers[i], centers[j])) return "REPEATED";
            }
        }
        return sameHue ? "COLOR_DRIFT" : "FOUR_OTHER";
    }

    private static boolean phase(boolean last, int tl, int tr, int bl, int br) {
        return last ? match(br, tl, tr, bl) : match(tl, tr, bl, br);
    }

    static boolean compareCanvas(String result, int mismatches, int w, int h, int lastW, int lastH) {
        return "FAIL pixels".equals(result) && mismatches > 0 && w >= 64 && h >= 64
                && w == lastW && h == lastH;
    }

    static boolean match(int tl, int tr, int bl, int br) {
        return near(tl, 0xffff0000) && near(tr, 0xff00ff00)
                && near(bl, 0xff0000ff) && near(br, 0xffffff00);
    }
}
