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

    static boolean match(int tl, int tr, int bl, int br) {
        return near(tl, 0xffff0000) && near(tr, 0xff00ff00)
                && near(bl, 0xff0000ff) && near(br, 0xffffff00);
    }
}
