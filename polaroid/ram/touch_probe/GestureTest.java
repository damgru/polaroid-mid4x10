package org.mid4x10.touchprobe;

public final class GestureTest {
    private static final String DESC = "14985068ff116f8478e9b141b6bf191a990de638";

    private static void reject(Runnable test) {
        try {
            test.run();
            throw new AssertionError("accepted invalid sequence");
        } catch (IllegalArgumentException expected) { }
    }

    private static void replay(boolean reverse, int fault) {
        int l = 1, r = 2;
        Gesture g = new Gesture();
        int[][] ids = {{0}, {0}, {l}, {l,r}, {r,l}, {l,r}, {r}, {r}};
        float[][] x = {{511.36f}, {511.36f}, {127.84f}, {127.84f,894.88f},
                       {1022.72f,0}, {0,997.15f}, {997.15f}, {997.15f}};
        float[][] y = {{299.38f}, {299.38f}, {124.74f}, {124.74f,474.01f},
                       {598.75f,0}, {0,581.29f}, {581.29f}, {581.29f}};
        int[] actions = {0,1,0,5,2,6,2,1}, index = {0,0,0,1,0,0,0,0};
        long[] times = {10,160,160,160,310,460,460,610};
        if (reverse) {
            ids[3] = new int[]{r,l};
            x[3] = new float[]{894.88f,127.84f};
            y[3] = new float[]{474.01f,124.74f};
            index[3] = 0;
        }
        switch (fault) {
            case 1: ids[4] = new int[]{l,r}; break;
            case 2: index[5] = 1; break;
            case 3: x[4][0] = 800; break;
            case 4: actions[7] = 3; break;
            case 5: y[1][0] = Float.NaN; break;
            case 6: ids[7][0] = l; break;
            case 7: ids[3][1] = l; break;
            case 8: times[6] = 310; break;
            case 9: index[3] ^= 1; break;
            case 10: x[0][0] = 400; break;
            case 11: x[5][1] = 1022.72f; break;
            case 12: actions[4] = 6; break;
            case 13: ids[2][0] = 0; break;
            case 16: actions[1] = 2; break;
        }
        for (int i = 0; i < 8; i++) {
            long down = (i < 2 || (fault == 15 && i == 3)) ? 10 : 160;
            boolean ok = g.accept(fault == 14 && i == 4 ? 4 : 2, down,
                    times[i], actions[i], index[i], ids[i], x[i], y[i]);
            if (ok != (i == 7)) throw new AssertionError("wrong completion point");
        }
    }

    public static void main(String[] args) {
        replay(true, 0);
        replay(false, 0);
        for (int i = 1; i <= 16; i++) {
            final int fault = i;
            reject(() -> replay(false, fault));
        }
        Gesture.identity("silead_ts", DESC, 0, 0, false, false, 1022.72f, 598.75f);
        reject(() -> Gesture.identity("silead_ts", DESC, 0, 0, true, false, 1022.72f, 598.75f));
        reject(() -> Gesture.identity("silead_ts", DESC, 1, 0, false, false, 1022.72f, 598.75f));
        reject(() -> Gesture.identity("silead_ts", DESC, 0, 0, false, true, 1022.72f, 598.75f));
        reject(() -> Gesture.identity("silead_ts", "other", 0, 0, false, false, 1022.72f, 598.75f));
        reject(() -> Gesture.identity("silead_ts", DESC, 0, 0, false, false, 800, 480));
        reject(() -> Gesture.identity("mouse", DESC, 0, 0, false, false, 1022.72f, 598.75f));
    }
}
