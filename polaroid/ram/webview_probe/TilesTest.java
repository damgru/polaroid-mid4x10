package org.mid4x10.webprobe;

public class TilesTest {
    public static void main(String[] args) throws java.io.IOException {
        if (args.length > 0) {
            java.io.DataInputStream samples = new java.io.DataInputStream(System.in);
            for (String expected : args) {
                for (int frame = 0; frame < 8; frame++) {
                    int[] pixels = new int[64 * 64];
                    for (int i = 0; i < pixels.length; i++) pixels[i] = samples.readInt();
                    int tl = pixels[16 * 64 + 16], tr = pixels[16 * 64 + 48];
                    int bl = pixels[48 * 64 + 16], br = pixels[48 * 64 + 48];
                    boolean last = frame >= 4;
                    boolean match = last ? Tiles.match(br, tl, tr, bl) : Tiles.match(tl, tr, bl, br);
                    String result = match ? "OK" : Tiles.windowFailure(last, tl, tr, bl, br);
                    if ("UNKNOWN".equals(result)) result = Tiles.gridFailure(last, pixels);
                    if ("OK".equals(expected)) {
                        assert Tiles.coverage(last, pixels).equals(" correct=36 misplaced=0 magenta=0 other=0");
                        assert Tiles.coverage(!last, pixels).equals(" correct=0 misplaced=36 magenta=0 other=0");
                        pixels[8 * 64 + 8] = 0xffff00ff;
                        pixels[56 * 64 + 56] = 0xff121212;
                        pixels[32 * 64 + 32] = 0xffff00ff;
                        assert Tiles.coverage(last, pixels).equals(" correct=34 misplaced=0 magenta=1 other=1");
                    }
                    assert expected.equals(result) : frame + " expected " + expected + " got " + result;
                }
            }
            assert samples.read() == -1;
        }
        int red = 0xffff0000, green = 0xff00ff00, blue = 0xff0000ff, yellow = 0xffffff00;
        assert Tiles.windowFailure(false, blue, green, red, 0xff00ffff).equals("SWAP_RB");
        assert Tiles.windowFailure(true, green, red, 0xff00ffff, blue).equals("SWAP_RB");
        assert Tiles.windowFailure(false, 0xff0f3fff, 0xff20f700, 0xffd00000, 0xff2fffff).equals("SWAP_UV");
        assert Tiles.windowFailure(false, 0xffee0e0e, 0xff0dee0e, 0xff100fef, 0xffebec0c).equals("FULL_RANGE");
        assert Tiles.windowFailure(false, 0xffff1800, 0xff00d800, 0xff000fff, 0xfffff000).equals("BT709");
        assert Tiles.windowFailure(false, 0xffff1800, 0xff00d800, 0xff000fff, red).equals("UNKNOWN");
        assert Tiles.windowFailure(true, red, green, blue, yellow).equals("OTHER_FRAME");
        assert Tiles.windowFailure(false, green, blue, yellow, red).equals("OTHER_FRAME");
        assert Tiles.windowFailure(false, blue, yellow, red, green).equals("FLIP_Y");
        assert Tiles.windowFailure(true, blue, green, red, yellow).equals("FLIP_X");
        assert Tiles.windowFailure(false, yellow, blue, green, red).equals("ROTATE_180");
        assert Tiles.windowFailure(false, blue, red, yellow, green).equals("QUARTER_TURN");
        assert Tiles.windowFailure(false, red, green, blue, 0x00ffff00).equals("ALPHA");
        assert Tiles.windowFailure(false, red, red, red, red).equals("UNIFORM");
        assert Tiles.uniform(red, red, red, red);
        assert Tiles.uniform(0, 0, 0, 0);
        assert !Tiles.uniform(red, red, red, green);
        assert !Tiles.uniform(red, green, red, red);
        assert !Tiles.uniform(red, green, blue, yellow);
        assert Tiles.match(red, green, blue, yellow);
        assert Tiles.match(0xffef1010, green, blue, yellow);
        assert !Tiles.match(0xffee1010, green, blue, yellow);
        assert !Tiles.match(0x00ff0000, green, blue, yellow);
        assert !Tiles.match(green, red, blue, yellow);
        assert !Tiles.match(red, red, red, red);
        assert !Tiles.match(0, 0, 0, 0);
        assert Tiles.diagnostic(red, green, blue, yellow).equals("MATCH");
        assert Tiles.diagnostic(0xffef1010, green, blue, yellow).equals("MATCH");
        assert Tiles.diagnostic(0xffee1010, green, blue, yellow).equals("MISMATCH");
        assert Tiles.diagnostic(red, blue, green, yellow).equals("MISMATCH");
        assert Tiles.diagnostic(0, 0, 0, 0).equals("UNIFORM");
        assert Tiles.compareCanvas("FAIL pixels", 32, 1024, 540, 1024, 540);
        assert !Tiles.compareCanvas("FAIL pixels", 0, 1024, 540, 1024, 540);
        assert !Tiles.compareCanvas("FAIL pixels", 32, 1024, 540, 1024, 541);
        assert !Tiles.compareCanvas("FAIL pixels", 32, 63, 540, 63, 540);
        assert !Tiles.compareCanvas("FAIL timeout", 1, 1024, 540, 1024, 540);
        assert !Tiles.compareCanvas("PASS DOM_PIXELCOPY", 1, 1024, 540, 1024, 540);
        System.out.println("PASS Tile colors, tolerance, alpha, position, solid, transparent");
    }
}
