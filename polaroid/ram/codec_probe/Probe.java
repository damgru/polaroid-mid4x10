package org.mid4x10.codecprobe;

import android.app.Activity;
import android.graphics.ImageFormat;
import android.graphics.Rect;
import android.media.Image;
import android.media.MediaCodec;
import android.media.MediaCodecInfo;
import android.media.MediaFormat;
import android.os.Build;
import android.os.Bundle;
import android.os.Process;
import android.os.SystemClock;
import android.util.Log;
import java.io.IOException;
import java.io.InputStream;
import java.nio.ByteBuffer;

/** Disposable ARMv7 guest only. Ignore intents and read only this APK's synthetic stream. */
public final class Probe extends Activity {
    private static final String TAG = "MidCodecProbe";
    private static final String NAME = "c2.android.avc.decoder";
    private String phase = "runtime";

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        Log.i(TAG, "START");
        new Thread(() -> {
            try {
                if (Build.VERSION.SDK_INT != 37 || Process.is64Bit()
                        || !"armeabi-v7a".equals(Build.SUPPORTED_ABIS[0]))
                    throw new IllegalStateException();
                decode();
                Log.i(TAG, "PASS AVC_YUV420_EOS");
            } catch (IOException | RuntimeException | LinkageError error) {
                Log.e(TAG, "FAIL " + phase + " " + error.getClass().getSimpleName());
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

    private void decode() throws IOException {
        phase = "configure";
        MediaFormat format = MediaFormat.createVideoFormat("video/avc", 320, 192);
        format.setByteBuffer("csd-0", asset("sps"));
        format.setByteBuffer("csd-1", asset("pps"));
        format.setInteger(MediaFormat.KEY_COLOR_FORMAT,
                MediaCodecInfo.CodecCapabilities.COLOR_FormatYUV420Flexible);
        MediaCodec codec = MediaCodec.createByCodecName(NAME);
        try {
            if (!NAME.equals(codec.getName()) || !codec.getCodecInfo().isSoftwareOnly())
                throw new IllegalStateException();
            codec.configure(format, null, null, 0);
            phase = "start";
            codec.start();
            Log.i(TAG, "DECODER " + NAME);
            long deadline = SystemClock.elapsedRealtime() + 480000L;
            MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
            int sent = 0, received = 0;
            while (SystemClock.elapsedRealtime() < deadline) {
                phase = "input";
                if (sent <= 4) {
                    int in = codec.dequeueInputBuffer(50000);
                    if (in >= 0) {
                        ByteBuffer data = codec.getInputBuffer(in);
                        data.clear();
                        if (sent < 4) data.put(asset("frame" + sent));
                        codec.queueInputBuffer(in, 0, data.position(), Frames.pts(sent),
                                sent == 4 ? MediaCodec.BUFFER_FLAG_END_OF_STREAM : 0);
                        sent++;
                    }
                }
                phase = "output";
                int out = codec.dequeueOutputBuffer(info, 50000);
                if (out < 0) continue;
                try {
                    if (info.size > 0) {
                        phase = "timestamp";
                        Frames.timestamp(received, info.presentationTimeUs);
                        phase = "image";
                        try (Image image = codec.getOutputImage(out)) {
                            if (image == null || image.getFormat() != ImageFormat.YUV_420_888
                                    || !new Rect(0, 0, 320, 192).equals(image.getCropRect()))
                                throw new IllegalStateException();
                            Image.Plane[] planes = image.getPlanes();
                            if (planes.length != 3) throw new IllegalStateException();
                            for (int p = 0; p < planes.length; p++) {
                                phase = "pixels" + p;
                                Frames.check(received, p, planes[p].getBuffer(),
                                        planes[p].getRowStride(), planes[p].getPixelStride());
                            }
                        }
                        Log.i(TAG, "FRAME index=" + received + " ptsUs=" + info.presentationTimeUs);
                        received++;
                    }
                } finally {
                    codec.releaseOutputBuffer(out, false);
                }
                if ((info.flags & MediaCodec.BUFFER_FLAG_END_OF_STREAM) != 0) {
                    phase = "eos";
                    if (sent != 5 || received != 4) throw new IllegalStateException();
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
}
