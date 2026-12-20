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

    static boolean compareCanvas(String result, int mismatches, int w, int h, int lastW, int lastH) {
        return "FAIL pixels".equals(result) && mismatches > 0 && w >= 64 && h >= 64
                && w == lastW && h == lastH;
    }

    static boolean match(int tl, int tr, int bl, int br) {
        return near(tl, 0xffff0000) && near(tr, 0xff00ff00)
                && near(bl, 0xff0000ff) && near(br, 0xffffff00);
    }
}
