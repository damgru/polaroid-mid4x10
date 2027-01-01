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
        return image(frames, slot, time, corrupt, false);
    }

    static int[] image(Frames frames, int slot, long time, int corrupt, boolean reuse) {
        byte[][] data = planes(slot);
        if (corrupt >= 0) data[corrupt][data[corrupt].length - 1] ^= 1;
        return frames.image(time, data[0], data[1], data[2], reuse);
    }

    private static byte[][] planes(int slot) {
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
        return data;
    }

    private static void privatePatterns() {
        Frames stream = new Frames(false, true);
        for (int slot = 0; slot < 2; ++slot) {
            long time = 10 + slot * 2;
            byte[][] data = planes(slot);
            assert stream.image(time, data[0], data[1], data[2], true) != null;
            for (byte[] plane : data) {
                int middle = plane.length / 2;
                plane[middle] ^= 1;
                rejects(() -> stream.image(time + 1, data[0], data[1], data[2], true));
                plane[middle] ^= 1;
            }
            assert image(stream, slot, time + 1, -1, true) == null;
        }
        assert stream.count() == 4;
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

    private static void paired() {
        rejects(() -> new Frames(false, false, true));
        rejects(() -> new Frames(true, true, true));
        ByteBuffer packet = ByteBuffer.wrap(new byte[]{-1, -40, 4, -1, -39});
        for (String order : new String[]{"YJR", "YRJ", "JYR", "JRY", "RYJ", "RJY"}) {
            Frames pair = new Frames(true, false, true);
            for (char event : order.toCharArray()) {
                assert !pair.complete();
                switch (event) {
                    case 'Y': image(pair, 1, 100, -1); break;
                    case 'J': pair.jpeg(100, packet); break;
                    case 'R': pair.result(3, 100); break;
                }
            }
            assert pair.complete() && pair.count() == 1 && pair.slot() == 1 && !pair.requestStop();
            rejects(() -> image(pair, 1, 100, -1));
            rejects(() -> pair.jpeg(100, packet));
            rejects(() -> pair.result(4, 100));
        }
        Frames first = new Frames(true, false, true);
        rejects(() -> image(first, 0, 100, 2));
        image(first, 0, 100, -1);
        rejects(() -> first.jpeg(99, packet));
        rejects(() -> first.result(3, 101));
        Frames last = new Frames(true, false, true);
        last.jpeg(100, packet);
        rejects(() -> image(last, 0, 101, -1));
        last.result(3, 100);
        assert !last.complete();
        image(last, 0, 100, -1);
        assert last.complete();
    }

    private static void repeating() {
        rejects(() -> new Frames(true, true));
        Frames stream = new Frames(false, true);
        rejects(() -> stream.sequence(-1));
        rejects(() -> image(stream, 2, 1, -1));
        rejects(() -> image(stream, 1, 1, 2));
        for (int i = 0; i < 8; ++i) {
            int slot = i < 3 ? 1 : 0;
            image(stream, slot, 100 + i, -1);
            assert stream.slot() == slot && !stream.requestStop();
            stream.result(i, 100 + i);
            assert !stream.complete();
        }
        assert stream.requestStop() && !stream.requestStop();
        stream.result(8, 108);
        rejects(() -> stream.sequence(7));
        stream.sequence(8);
        assert !stream.complete();
        rejects(() -> stream.sequence(8));
        rejects(() -> stream.result(9, 109));
        rejects(() -> image(stream, 0, 109, -1));
        image(stream, 0, 108, -1);
        assert stream.complete() && stream.count() == 9;
        rejects(() -> image(stream, 1, 109, -1));

        Frames delayed = new Frames(false, true);
        for (int i = 0; i < 8; ++i) {
            delayed.result(i, 100 + i);
            image(delayed, 0, 100 + i, -1);
        }
        assert !delayed.requestStop();
        delayed.result(8, 108);
        image(delayed, 1, 108, -1);
        assert delayed.requestStop() && !delayed.complete();
        delayed.sequence(8);
        assert delayed.complete();
        Frames limit = new Frames(false, true);
        for (int i = 0; i < 64; ++i) limit.result(i, 100 + i);
        rejects(() -> limit.result(64, 164));
    }

    private static void layouts() {
        for (int step : new int[]{1, 2, 3}) {
            int row = 320 * step;
            int end = 5 + 239 * row + 319 * step + 1;
            ByteBuffer plane = ByteBuffer.allocateDirect(end + 1).position(5).limit(end);
            byte[] expected = new byte[320 * 240];
            for (int i = 0; i < expected.length; ++i) {
                expected[i] = (byte)(i + 17);
                plane.put(5 + i * step, expected[i]);
            }
            assert java.util.Arrays.equals(expected, Frames.plane(plane, row, step, false));
            assert plane.position() == 5 && plane.limit() == end;
            plane.limit(end - 1);
            rejects(() -> Frames.plane(plane, row, step, false));
        }
    }

    private static void reusePlanes(boolean luma) {
        int width = luma ? 640 : 320, height = luma ? 480 : 240;
        byte[] destination = new byte[width * height];
        byte[] expected = new byte[destination.length];
        for (int step : new int[]{1, 2, 3}) {
            int span = (width - 1) * step + 1;
            for (int row : new int[]{width * step, width * step + 17}) {
                int start = 7, end = start + (height - 1) * row + span;
                // The final row ends at its last sample, without trailing padding.
                ByteBuffer source = ByteBuffer.allocateDirect(end + 9).position(start).limit(end);
                for (int pass = 0; pass < 2; ++pass) {
                    for (int i = 0; i < expected.length; ++i) {
                        expected[i] = (byte)(i + 31 * pass + step);
                        source.put(start + (i / width) * row + (i % width) * step, expected[i]);
                    }
                    Frames.copyPlane(source, row, step, luma, destination);
                    assert java.util.Arrays.equals(destination, expected);
                    assert source.position() == start && source.limit() == end;
                }
                rejects(() -> Frames.copyPlane(source, row, step, luma, new byte[destination.length - 1]));
                rejects(() -> Frames.copyPlane(source, row, step, luma, new byte[destination.length + 1]));
                rejects(() -> Frames.copyPlane(source, span - 1, step, luma, destination));
                rejects(() -> Frames.copyPlane(source, row, 0, luma, destination));
                rejects(() -> Frames.copyPlane(source, Integer.MAX_VALUE, step, luma, destination));
                source.limit(end - 1);
                rejects(() -> Frames.copyPlane(source, row, step, luma, destination));
                assert source.position() == start && source.limit() == end - 1;
            }
        }
    }

    private static void reuseSlots() {
        Frames.PreviewCopies copies = new Frames.PreviewCopies();
        byte[][][] pending = new byte[Frames.LIMIT][][];
        byte[][][] reference = {planes(0), planes(1)};
        // Simulate an entire sequence arriving before the worker runs.
        for (int i = 0; i < pending.length; ++i) {
            byte[][] input = copies.writable();
            int slot = i % 2;
            for (int c = 0; c < 3; ++c)
                System.arraycopy(reference[slot][c], 0, input[c], 0, input[c].length);
            pending[i] = copies.snapshot();
            assert pending[i] == pending[slot] && copies.writable() != pending[i];
            if (i == 2) {
                for (byte[] channel : input) {
                    channel[channel.length - 1] ^= 1;
                    rejects(copies::snapshot);
                    channel[channel.length - 1] ^= 1;
                }
                input[0][0] = -1;
                rejects(copies::snapshot);
            }
        }
        rejects(copies::snapshot);
        Frames stream = new Frames(false, true);
        for (int i = 0; i < pending.length; ++i) {
            byte[][] data = pending[i];
            stream.result(i, i + 1);
            stream.image(i + 1, data[0], data[1], data[2], true);
            assert stream.requestStop() == (i + 1 == Frames.MINIMUM);
        }
        stream.sequence(Frames.LIMIT - 1);
        assert stream.complete();
    }

    private static int channel(int x) {
        return Math.max(0, Math.min(255, (x + 128) >> 8));
    }

    private static void periodicPreview() {
        for (int slot = 0; slot < 2; ++slot) {
            byte[][] data = planes(slot);
            int[] rgb = new Frames(false, true).image(1, data[0], data[1], data[2], true);
            for (int i = 0; i < rgb.length; ++i) {
                int j = (i / 640 / 2) * 320 + i % 640 / 2;
                int c = 298 * ((data[0][i] & 255) - 16);
                int d = (data[1][j] & 255) - 128, e = (data[2][j] & 255) - 128;
                int expected = 0xff000000 | channel(c + 409 * e) << 16 |
                        channel(c - 100 * d - 208 * e) << 8 | channel(c + 516 * d);
                assert rgb[i] == expected : i;
            }
            for (int plane = 0; plane < 3; ++plane) {
                int step = plane == 0 ? 256 : 128;
                byte[] bytes = data[plane];
                for (int index : new int[]{step - 1, step, step * 2, bytes.length - 1}) {
                    bytes[index] ^= 1;
                    rejects(() -> new Frames(false, true).image(1, data[0], data[1], data[2], true));
                    bytes[index] ^= 1;
                }
            }
        }
    }

    public static void main(String[] args) {
        periodicPreview();
        reuseSlots();
        reusePlanes(true);
        reusePlanes(false);
        layouts();
        privatePatterns();
        paired();
        repeating();
        Frames cached = new Frames(false, true);
        int[] first = image(cached, 1, 100, -1, true);
        assert first != null && image(cached, 1, 101, -1, true) == null;
        int[] second = image(cached, 0, 102, -1, true);
        assert second != null && !java.util.Arrays.equals(first, second);
        assert image(cached, 0, 103, -1, true) == null;
        assert cached.count() == 4;
        for (int plane = 0; plane < 3; ++plane) {
            int channel = plane;
            rejects(() -> image(cached, 0, 104 + channel, channel, true));
        }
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
