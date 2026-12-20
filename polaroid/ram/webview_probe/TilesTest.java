package org.mid4x10.webprobe;

public class TilesTest {
    public static void main(String[] args) {
        int red = 0xffff0000, green = 0xff00ff00, blue = 0xff0000ff, yellow = 0xffffff00;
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
        System.out.println("PASS Tile colors, tolerance, alpha, position, solid, transparent");
    }
}
