package org.mid4x10.codecprobe;

import android.app.Activity;
import android.graphics.Bitmap;
import android.graphics.ImageFormat;
import android.graphics.Rect;
import android.media.Image;
import android.media.MediaCodec;
import android.media.MediaCodecInfo;
import android.media.MediaFormat;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Process;
import android.os.SystemClock;
import android.util.Log;
import android.view.PixelCopy;
import android.view.Surface;
import android.view.SurfaceHolder;
import android.view.SurfaceView;
import java.io.IOException;
import java.io.InputStream;
import java.nio.ByteBuffer;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;

/** Disposable ARMv7 guest only. Only the output mode is selectable. Read only this APK's synthetic stream. */
public final class Probe extends Activity {
    private String tag = "MidCodecProbe";
    private final CountDownLatch ready = new CountDownLatch(1);
    private Surface surface;
    private volatile boolean lost;
    private static final String NAME = "c2.android.avc.decoder";
    private boolean chain;
    private String phase = "runtime";

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        boolean render = "org.mid4x10.codecprobe.SURFACE".equals(getIntent().getAction());
        chain = "org.mid4x10.codecprobe.CHAIN".equals(getIntent().getAction());
        if (chain) tag = "MidChainProbe";
        if (render) tag = "MidSurfaceProbe";
        Log.i(tag, "START");
        if (render) {
            SurfaceView view = new SurfaceView(this);
            view.getHolder().setFixedSize(320, 192);
            view.getHolder().addCallback(new SurfaceHolder.Callback() {
                @Override public void surfaceCreated(SurfaceHolder holder) {}
                @Override public void surfaceChanged(SurfaceHolder holder, int format, int w, int h) {
                    if (w == 320 && h == 192 && ready.getCount() != 0) {
                        surface = holder.getSurface();
                        ready.countDown();
                    }
                }
                @Override public void surfaceDestroyed(SurfaceHolder holder) {
                    lost = true;
                    ready.countDown();
                }
            });
            setContentView(view);
        }
        new Thread(() -> {
            try {
                if (Build.VERSION.SDK_INT != 37 || Process.is64Bit()
                        || !"armeabi-v7a".equals(Build.SUPPORTED_ABIS[0]))
                    throw new IllegalStateException();
                if (render) {
                    phase = "surface";
                    if (!ready.await(60, TimeUnit.SECONDS) || lost || !surface.isValid())
                        throw new IllegalStateException();
                }
                decode();
                Log.i(tag, chain ? "PASS AVC_CHAIN_YUV420_EOS" :
                        render ? "PASS AVC_SURFACE_PIXELCOPY_EOS" : "PASS AVC_YUV420_EOS");
            } catch (IOException | InterruptedException | RuntimeException | LinkageError error) {
                Log.e(tag, "FAIL " + phase + " " + error.getClass().getSimpleName());
            } finally {
                runOnUiThread(this::finish);
            }
        }, "CodecProbe").start();
    }

    private ByteBuffer asset(String name) throws IOException {
        try (InputStream input = getAssets().open(name)) {
            return ByteBuffer.wrap(input.readAllBytes());
        }
    }

    // releaseOutputBuffer(true) queues asynchronously. Never release the next
    // picture until this one has been read from the decoder's own Surface.
    private void checkSurface(int index, long deadline) throws InterruptedException {
        Handler main = new Handler(getMainLooper());
        int[] pixels = new int[320 * 192];
        Bitmap bitmap = Bitmap.createBitmap(320, 192, Bitmap.Config.ARGB_8888);
        for (int attempt = 0; attempt < 32 && SystemClock.elapsedRealtime() < deadline; attempt++) {
            phase = "copy";
            if (lost || !surface.isValid()) throw new IllegalStateException();
            CountDownLatch copied = new CountDownLatch(1);
            int[] result = {PixelCopy.ERROR_UNKNOWN};
            bitmap.eraseColor(0);
            PixelCopy.request(surface, bitmap, status -> {
                result[0] = status;
                copied.countDown();
            }, main);
            if (!copied.await(30, TimeUnit.SECONDS) || lost || !surface.isValid())
                throw new IllegalStateException();
            if (result[0] == PixelCopy.SUCCESS) {
                phase = "rgb";
                bitmap.getPixels(pixels, 0, 320, 0, 0, 320, 192);
                if (Frames.matches(index, pixels)) {
                    bitmap.recycle();
                    return;
                }
                // Only a known stale picture may be retried, never bad colors.
                if (index == 0 || !Frames.matches(index - 1, pixels))
                    throw new IllegalStateException();
                phase = "stale";
            } else {
                phase = "copy" + result[0];
                if (result[0] != PixelCopy.ERROR_SOURCE_NO_DATA) throw new IllegalStateException();
            }
            Thread.sleep(100);
        }
        throw new IllegalStateException();
    }

    private void decode() throws IOException, InterruptedException {
        phase = "configure";
        int count = chain ? 32 : 4;
        String prefix = chain ? "chain-" : "";
        MediaFormat format = MediaFormat.createVideoFormat("video/avc", chain ? 640 : 320, chain ? 480 : 192);
        if (chain) format.setInteger(MediaFormat.KEY_MAX_INPUT_SIZE, 524288);
        format.setByteBuffer("csd-0", asset(prefix + "sps"));
        format.setByteBuffer("csd-1", asset(prefix + "pps"));
        if (surface == null) {
            format.setInteger(MediaFormat.KEY_COLOR_FORMAT,
                    MediaCodecInfo.CodecCapabilities.COLOR_FormatYUV420Flexible);
        } else {
            format.setInteger(MediaFormat.KEY_COLOR_STANDARD, MediaFormat.COLOR_STANDARD_BT601_NTSC);
            format.setInteger(MediaFormat.KEY_COLOR_RANGE, MediaFormat.COLOR_RANGE_LIMITED);
            format.setInteger(MediaFormat.KEY_COLOR_TRANSFER, MediaFormat.COLOR_TRANSFER_SDR_VIDEO);
        }
        MediaCodec codec = MediaCodec.createByCodecName(NAME);
        try {
            if (!NAME.equals(codec.getName()) || !codec.getCodecInfo().isSoftwareOnly())
                throw new IllegalStateException();
            codec.configure(format, surface, null, 0);
            phase = "start";
            codec.start();
            Log.i(tag, "DECODER " + NAME);
            long deadline = SystemClock.elapsedRealtime() + 480000L;
            MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
            int sent = 0, received = 0;
            while (SystemClock.elapsedRealtime() < deadline) {
                phase = "input";
                if (sent <= count) {
                    int in = codec.dequeueInputBuffer(50000);
                    if (in >= 0) {
                        ByteBuffer data = codec.getInputBuffer(in);
                        data.clear();
                        if (sent < count) data.put(asset(prefix + "frame" + sent));
                        codec.queueInputBuffer(in, 0, data.position(), pts(sent),
                                sent == count ? MediaCodec.BUFFER_FLAG_END_OF_STREAM : 0);
                        sent++;
                    }
                }
                phase = "output";
                int out = codec.dequeueOutputBuffer(info, 50000);
                if (out < 0) continue;
                boolean render = surface != null && info.size > 0;
                try {
                    if (info.size > 0) {
                        phase = "timestamp";
                        if (received >= count || info.presentationTimeUs != pts(received))
                            throw new IllegalStateException();
                        if (!render) checkImage(codec, out, received);
                    }
                } finally {
                    codec.releaseOutputBuffer(out, render);
                }
                if (info.size > 0) {
                    if (render) checkSurface(received, deadline);
                    Log.i(tag, "FRAME index=" + received + " ptsUs=" + info.presentationTimeUs);
                    received++;
                }
                if ((info.flags & MediaCodec.BUFFER_FLAG_END_OF_STREAM) != 0) {
                    phase = "eos";
                    if (sent != count + 1 || received != count) throw new IllegalStateException();
                    codec.stop();
                    return;
                }
            }
            phase = "timeout";
            throw new IllegalStateException();
        } finally {
            codec.release();
        }
    }

    private long pts(int i) {
        return chain ? 1000000L + i * 40000L : Frames.pts(i);
    }

    private void checkImage(MediaCodec codec, int out, int received) {
        phase = "image";
        try (Image image = codec.getOutputImage(out)) {
            if (image == null || image.getFormat() != ImageFormat.YUV_420_888
                    || !new Rect(0, 0, chain ? 640 : 320, chain ? 480 : 192).equals(image.getCropRect()))
                throw new IllegalStateException();
            Image.Plane[] planes = image.getPlanes();
            if (planes.length != 3) throw new IllegalStateException();
            for (int p = 0; p < planes.length; p++) {
                phase = "pixels" + p;
                if (chain) Frames.checkChain(received, p, planes[p].getBuffer(),
                        planes[p].getRowStride(), planes[p].getPixelStride());
                else Frames.check(received, p, planes[p].getBuffer(),
                        planes[p].getRowStride(), planes[p].getPixelStride());
            }
        }
    }
}
