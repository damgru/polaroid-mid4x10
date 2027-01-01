package org.mid4x10.camera2probe;

import java.nio.ByteBuffer;

public final class FramesTest {
    private static void rejects(Runnable action) {
        try {
            action.run();
            throw new AssertionError("Invalid input accepted");
        } catch (IllegalArgumentException expected) {}
    }

    static int[] image(Frames frames, int slot, long time, int corrupt) {
        ByteBuffer y = ByteBuffer.allocateDirect(672 * 479 + 640);
        ByteBuffer uv = ByteBuffer.allocateDirect(672 * 239 + 640);
        for (int row = 0; row < 480; ++row)
            for (int x = 0; x < 640; ++x) y.put(row * 672 + x, (byte)(row + x + slot));
        for (int row = 0; row < 240; ++row)
            for (int x = 0; x < 640; x += 2) {
                uv.put(row * 672 + x, (byte)(64 + row + slot));
                uv.put(row * 672 + x + 1, (byte)(192 + x + 1 + slot));
            }
        byte[][] data = {Frames.plane(y, 672, 1, true), Frames.plane(uv, 672, 2, false),
                Frames.plane(uv.position(1), 672, 2, false)};
        assert uv.position() == 1;
        if (corrupt >= 0) data[corrupt][data[corrupt].length - 1] ^= 1;
        return frames.image(time, data[0], data[1], data[2]);
    }

    private static void jpeg() {
        // Only framing is checked here. The app also requires ImageDecoder to succeed.
        ByteBuffer packet = ByteBuffer.wrap(new byte[]{0, -1, -40, 4, -1, -39}, 1, 5);
        Frames first = new Frames(true);
        assert first.jpeg(11, packet).length == 5 && packet.position() == 1;
        assert !first.complete();
        rejects(() -> first.result(0, 10));
        first.result(0, 11);
        assert first.complete();
        rejects(() -> first.jpeg(12, packet));
        rejects(() -> first.result(1, 12));
        Frames second = new Frames(true);
        second.result(3, 10);
        rejects(() -> second.jpeg(9, packet));
        rejects(() -> second.jpeg(10, ByteBuffer.allocate(3)));
        rejects(() -> second.jpeg(10, ByteBuffer.wrap(new byte[]{-1, -40, 4, -1, 0})));
        rejects(() -> second.jpeg(10, ByteBuffer.wrap(new byte[]{-1, 0, 4, -1, -39})));
        ByteBuffer oversized = ByteBuffer.allocate(512 * 1024 - 7);
        oversized.putShort(0, (short)0xffd8).putShort(oversized.limit() - 2, (short)0xffd9);
        rejects(() -> second.jpeg(10, oversized));
        second.jpeg(10, packet);
        assert second.complete();
        rejects(() -> new Frames().jpeg(10, packet));
        rejects(() -> image(new Frames(true), 0, 10, -1));
    }

    public static void main(String[] args) {
        jpeg();
        Frames f = new Frames();
        f.result(0, 100);
        int[] rgb = image(f, 0, 100, -1);
        assert rgb.length == 640 * 480 && rgb[0] == 0xff550000;
        image(f, 1, 200, -1);
        assert !f.complete();
        rejects(() -> f.result(0, 200));
        rejects(() -> f.result(1, 201));
        f.result(1, 200);
        assert f.complete();
        rejects(() -> f.result(2, 300));
        rejects(() -> image(new Frames(), 1, 10, -1));
        for (int i = 0; i < 3; ++i) {
            int channel = i;
            rejects(() -> image(new Frames(), 0, 10, channel));
        }
        Frames reverse = new Frames();
        image(reverse, 0, 10, -1);
        rejects(() -> image(reverse, 1, 10, -1));
        rejects(() -> reverse.result(1, 11));
        rejects(() -> Frames.plane(ByteBuffer.allocate(640 * 480 - 1), 640, 1, true));
        rejects(() -> Frames.plane(ByteBuffer.allocate(640 * 480), 639, 1, true));
        rejects(() -> Frames.plane(ByteBuffer.allocate(320 * 240), 320, 2, false));
        System.out.println("Camera2 synthetic frame, stride, RGB and timestamp checks passed");
    }
}
