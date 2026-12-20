package org.mid4x10.bleprobe;

import java.util.Arrays;

public final class BeaconTest {
    private static final String ADDRESS = "C2:00:00:00:01:76";
    private static final byte[] DATA = {77, 73, 68, 49, 55, 54};

    private static boolean good(byte[] raw) {
        return Beacon.matches(ADDRESS, true, "MIDBLE176", -48, DATA, raw);
    }

    public static void main(String[] args) {
        byte[] raw = Arrays.copyOf(new byte[]{
            2, 1, 6, 10, 9, 77, 73, 68, 66, 76, 69, 49, 55, 54,
            9, -1, -1, -1, 77, 73, 68, 49, 55, 54
        }, 62);
        assert good(raw) && Beacon.COMPANY == 65535;
        assert !good(null) && !good(Arrays.copyOf(raw, 61));
        for (int i = 0; i < raw.length; i++) {
            raw[i] ^= 1;
            assert !good(raw);
            raw[i] ^= 1;
        }
        assert !Beacon.matches("C2:00:00:00:01:77", true, Beacon.NAME, -48, DATA, raw);
        assert !Beacon.matches(ADDRESS, false, Beacon.NAME, -48, DATA, raw);
        assert !Beacon.matches(ADDRESS, true, "MIDBLE", -48, DATA, raw);
        assert !Beacon.matches(ADDRESS, true, Beacon.NAME, -49, DATA, raw);
        assert !Beacon.matches(ADDRESS, true, Beacon.NAME, -48, null, raw);
        assert !Beacon.matches(ADDRESS, true, Beacon.NAME, -48, Arrays.copyOf(DATA, 5), raw);
        System.out.println("PASS BLE synthetic record and negative controls");
    }
}
