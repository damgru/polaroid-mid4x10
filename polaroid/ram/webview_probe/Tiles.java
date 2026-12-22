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
