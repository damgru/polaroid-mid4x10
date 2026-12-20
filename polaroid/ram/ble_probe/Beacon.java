package org.mid4x10.bleprobe;

import java.util.Arrays;

/** Synthetic VHCI advertisement only. Android 17 pads legacy records to 62 bytes. */
final class Beacon {
    static final String NAME = "MIDBLE176";
    static final int COMPANY = 0xffff;
    private static final byte[] AD = Arrays.copyOf(new byte[]{
        2, 1, 6, 10, 9, 'M', 'I', 'D', 'B', 'L', 'E', '1', '7', '6',
        9, -1, -1, -1, 'M', 'I', 'D', '1', '7', '6'
    }, 62);

    static byte[] payload() {
        return new byte[]{'M', 'I', 'D', '1', '7', '6'};
    }

    static boolean matches(String address, boolean random, String name, int rssi,
                           byte[] manufacturerData, byte[] raw) {
        return random && "C2:00:00:00:01:76".equals(address) && NAME.equals(name)
                && rssi == -48 && Arrays.equals(payload(), manufacturerData) && Arrays.equals(AD, raw);
    }
}
