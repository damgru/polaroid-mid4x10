package org.mid4x10.camera2probe;

import android.app.Activity;
import android.content.pm.PackageManager;
import android.graphics.Bitmap;
import android.graphics.Rect;
import android.view.PixelCopy;
import android.graphics.ImageFormat;
import android.graphics.ImageDecoder;
import android.hardware.camera2.*;
import android.hardware.camera2.params.OutputConfiguration;
import android.hardware.camera2.params.SessionConfiguration;
import android.media.Image;
import android.media.ImageReader;
import android.os.Bundle;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.Looper;
import android.util.Log;
import android.view.Gravity;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.util.Arrays;
import java.util.ArrayList;
import java.util.concurrent.atomic.AtomicReference;

public final class Probe extends Activity {
    private static final String TAG = "MidCamera2Probe";
    private Frames frames;
    private boolean jpeg, repeat, paired, stopped;
    private int sequenceId;
    private boolean window;
    // The test sensor has two deterministic patterns. Verify every plane
    // but allocate at most one immutable VGA bitmap per pattern.
    private final Bitmap[] patterns = new Bitmap[2];
    private final AtomicReference<Bitmap> latest = new AtomicReference<>();
    private final ArrayList<Runnable> samples = new ArrayList<>(2);
    private int confirmed, completedCount;
    private Bitmap copied;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final HandlerThread worker = new HandlerThread(TAG);
    private Handler pixels, input;
    private HandlerThread drain;
    private final Frames.PreviewCopies buffers = new Frames.PreviewCopies();
    private CameraDevice camera;
    private CameraCaptureSession session;
    private ImageReader reader, yuv;
    private ImageView preview;
    private TextView status;
    private volatile boolean done;
    private boolean started;
    private final Runnable display = () -> {
        Bitmap bitmap = latest.getAndSet(null);
        if (!done && bitmap != null) preview.setImageBitmap(bitmap);
    };
    private final Runnable timeout = () -> fail("timeout");

    private void report(String text) {
        Log.i(TAG, text);
        status.setText("Camera2   •   QEMU   •   " + text);
    }

    private void fail(String reason) {
        if (done) return;
        report("FAIL " + reason);
        stop();
    }

    private void stop() {
        done = true;
        main.removeCallbacks(timeout);
        if (session != null) session.close();
        if (camera != null) camera.close();
        // Keep the planes valid until the last in-flight copy has finished.
        if (reader != null) input.post(reader::close);
        if (yuv != null) pixels.post(yuv::close);
        if (drain != null) drain.quitSafely();
        worker.quitSafely();
    }

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        // Avoid retaining a camera frame in Recents between suite clients.
        // Leave the actual preview window available to PixelCopy.
        setRecentsScreenshotEnabled(false);
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        status = new TextView(this);
        status.setGravity(Gravity.CENTER);
        status.setPadding(0, 12, 0, 12);
        preview = new ImageView(this);
        root.addView(status);
        root.addView(preview, new LinearLayout.LayoutParams(-1, 0, 1));
        setContentView(root);
        worker.start();
        pixels = new Handler(worker.getLooper());
    }

    @Override public void onResume() {
        super.onResume();
        if (started) return;
        started = true;
        jpeg = getIntent().getBooleanExtra("jpeg", false);
        repeat = getIntent().getBooleanExtra("repeat", false);
        paired = getIntent().getBooleanExtra("paired", false);
        if ((repeat && jpeg) || (paired && (jpeg || repeat))) { fail("conflicting modes"); return; }
        window = getIntent().getBooleanExtra("window", false);
        if (window && !repeat) { fail("window requires repeat"); return; }
        if (window) preview.setScaleType(ImageView.ScaleType.CENTER);
        jpeg |= paired;
        frames = new Frames(jpeg, repeat, paired);
        report("START front 640x480 " + (paired ? "YUV_420_888+JPEG" : jpeg ? "JPEG" : "YUV_420_888"));
        main.postDelayed(timeout, window ? 240000 : 120000);
        if (checkSelfPermission(android.Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
            fail("permission");
            return;
        }
        try {
            CameraManager manager = getSystemService(CameraManager.class);
            String[] ids = manager.getCameraIdList();
            Log.i(TAG, "DEVICES count=" + ids.length);
            for (String id : ids) {
                CameraCharacteristics info = manager.getCameraCharacteristics(id);
                if (Integer.valueOf(CameraCharacteristics.LENS_FACING_FRONT)
                        .equals(info.get(CameraCharacteristics.LENS_FACING))) {
                    report("OPEN front");
                    manager.openCamera(id, getMainExecutor(), device);
                    return;
                }
            }
            fail("no front camera");
        } catch (CameraAccessException | RuntimeException e) { fail("open " + e); }
    }

    @Override public void onPause() {
        if (!done) fail("paused");
        super.onPause();
    }

    private final CameraDevice.StateCallback device = new CameraDevice.StateCallback() {
        @Override public void onOpened(CameraDevice opened) {
            if (done) { opened.close(); return; }
            camera = opened;
            try {
                input = pixels;
                if (repeat) {
                    drain = new HandlerThread("CameraDrain");
                    drain.start();
                    input = new Handler(drain.getLooper());
                }
                reader = ImageReader.newInstance(Frames.WIDTH, Frames.HEIGHT,
                        jpeg ? ImageFormat.JPEG : ImageFormat.YUV_420_888, jpeg ? 1 : 2);
                reader.setOnImageAvailableListener(Probe.this::read, input);
                ArrayList<OutputConfiguration> outputs = new ArrayList<>();
                outputs.add(new OutputConfiguration(reader.getSurface()));
                if (paired) {
                    yuv = ImageReader.newInstance(Frames.WIDTH, Frames.HEIGHT, ImageFormat.YUV_420_888, 1);
                    yuv.setOnImageAvailableListener(Probe.this::read, pixels);
                    outputs.add(new OutputConfiguration(yuv.getSurface()));
                }
                SessionConfiguration config = new SessionConfiguration(SessionConfiguration.SESSION_REGULAR,
                        outputs, getMainExecutor(), configured);
                boolean query = paired || getIntent().getBooleanExtra("query", false);
                if (query && !camera.isSessionConfigurationSupported(config)) {
                    fail("unsupported session");
                    return;
                }
                report(query ? "CONFIGURE 640x480 supported=true" : "CONFIGURE 640x480");
                camera.createCaptureSession(config);
            } catch (CameraAccessException | RuntimeException e) { fail("configure " + e); }
        }
        @Override public void onDisconnected(CameraDevice d) { d.close(); fail("disconnected"); }
        @Override public void onError(CameraDevice d, int error) { d.close(); fail("device " + error); }
    };

    private final CameraCaptureSession.StateCallback configured = new CameraCaptureSession.StateCallback() {
        @Override public void onConfigured(CameraCaptureSession active) {
            if (done) { active.close(); return; }
            session = active;
            report(repeat ? "REPEAT minimum=" + Frames.MINIMUM :
                    jpeg ? "STILL quality=" + Frames.QUALITY : "BURST 2");
            try {
                CaptureRequest.Builder b = camera.createCaptureRequest(
                        jpeg ? CameraDevice.TEMPLATE_STILL_CAPTURE : CameraDevice.TEMPLATE_PREVIEW);
                b.addTarget(reader.getSurface());
                if (paired) b.addTarget(yuv.getSurface());
                if (jpeg) {
                    b.set(CaptureRequest.JPEG_QUALITY, Frames.QUALITY);
                    session.captureSingleRequest(b.build(), getMainExecutor(), captures);
                } else if (repeat) {
                    sequenceId = session.setSingleRepeatingRequest(b.build(), getMainExecutor(), captures);
                } else {
                    session.captureBurstRequests(Arrays.asList(b.build(), b.build()), getMainExecutor(), captures);
                }
            } catch (CameraAccessException | RuntimeException e) { fail("capture " + e); }
        }
        @Override public void onConfigureFailed(CameraCaptureSession s) { fail("session"); }
    };

    private final CameraCaptureSession.CaptureCallback captures = new CameraCaptureSession.CaptureCallback() {
        @Override public void onCaptureCompleted(CameraCaptureSession s, CaptureRequest r, TotalCaptureResult result) {
            if (done) return;
            Long time = result.get(CaptureResult.SENSOR_TIMESTAMP);
            if (time == null) { fail("missing timestamp"); return; }
            long number = result.getFrameNumber();
            if (jpeg && !Byte.valueOf(Frames.QUALITY).equals(result.get(CaptureResult.JPEG_QUALITY))) {
                fail("JPEG quality");
                return;
            }
            Log.i(TAG, "RESULT frame=" + number + " timestamp=" + time +
                    (jpeg ? " quality=" + Frames.QUALITY : ""));
            pixels.post(() -> {
                try {
                    frames.result(number, time);
                    progress();
                } catch (RuntimeException e) { main.post(() -> fail("result " + e)); }
            });
        }
        @Override public void onCaptureSequenceCompleted(CameraCaptureSession s, int id, long last) {
            if (done || !repeat) return;
            if (s != session || id != sequenceId || !stopped) { fail("unexpected sequence"); return; }
            Log.i(TAG, "SEQUENCE last=" + last);
            pixels.post(() -> {
                try {
                    frames.sequence(last);
                    progress();
                } catch (RuntimeException e) { main.post(() -> fail("sequence " + e)); }
            });
        }
        @Override public void onCaptureFailed(CameraCaptureSession s, CaptureRequest r, CaptureFailure f) {
            fail("request " + f.getReason());
        }
        @Override public void onCaptureSequenceAborted(CameraCaptureSession s, int id) { fail("aborted"); }
    };

    private void read(ImageReader source) {
        byte[][] planes = null;
        try {
            boolean blob = jpeg && source == reader;
            long time;
            byte[] data = null;
            // Do not hand a slot to validation until the Image has closed.
            try (Image image = source.acquireNextImage()) {
                if (image == null) return;
                Image.Plane[] p = image.getPlanes();
                if (image.getWidth() != Frames.WIDTH || image.getHeight() != Frames.HEIGHT ||
                        image.getFormat() != (blob ? ImageFormat.JPEG : ImageFormat.YUV_420_888) ||
                        p.length != (blob ? 1 : 3))
                    throw new IllegalArgumentException("Unexpected image format");
                time = image.getTimestamp();
                if (blob) {
                    data = frames.jpeg(time, p[0].getBuffer());
                } else {
                    planes = buffers.writable();
                    for (int i = 0; i < 3; ++i)
                        Frames.copyPlane(p[i].getBuffer(), p[i].getRowStride(), p[i].getPixelStride(),
                                         i == 0, planes[i]);
                }
            }
            if (blob) {
                validate(true, time, data, null, null);
            } else if (repeat) {
                byte[][] slot = buffers.snapshot();
                pixels.post(() -> validate(false, time, slot[0], slot[1], slot[2]));
            } else {
                validate(false, time, planes[0], planes[1], planes[2]);
            }
        } catch (RuntimeException e) {
            main.post(() -> fail("image " + e));
        }
    }

    // Publish on the same looper as FAIL and disconnect. A worker may
    // finish converting a frame after the next suite client has started.
    private void publishImage(String text) {
        main.post(() -> {
            if (!done) Log.i(TAG, text);
        });
    }

    private void validate(boolean blob, long time, byte[] data, byte[] u, byte[] v) {
        if (done) return;
        try {
            Bitmap bitmap;
            if (blob) {
                bitmap = ImageDecoder.decodeBitmap(ImageDecoder.createSource(ByteBuffer.wrap(data)),
                        (decoder, info, src) -> {
                            if (!"image/jpeg".equals(info.getMimeType()) ||
                                    info.getSize().getWidth() != Frames.WIDTH ||
                                    info.getSize().getHeight() != Frames.HEIGHT)
                                throw new IllegalArgumentException("Invalid JPEG header");
                            decoder.setAllocator(ImageDecoder.ALLOCATOR_SOFTWARE);
                        });
                if (bitmap.getWidth() != Frames.WIDTH || bitmap.getHeight() != Frames.HEIGHT)
                    throw new IllegalArgumentException("Wrong decoded size");
                publishImage("JPEG bytes=" + data.length + " timestamp=" + time + " decoded=640x480");
            } else {
                int[] rgb = frames.image(time, data, u, v, repeat);
                bitmap = rgb == null ? null : Bitmap.createBitmap(rgb, Frames.WIDTH, Frames.HEIGHT, Bitmap.Config.ARGB_8888);
                publishImage("IMAGE bytes=460800 timestamp=" + time +
                        (repeat || paired ? " slot=" + frames.slot() : ""));
            }
            if (repeat) {
                int slot = frames.slot();
                if (bitmap != null) patterns[slot] = bitmap;
                if (window) {
                    if (bitmap != null) main.post(() -> queueSample(bitmap, time, slot));
                } else if (latest.getAndSet(patterns[slot]) == null) {
                    main.post(display);
                }
            } else if (bitmap != null) main.post(() -> { if (!done) preview.setImageBitmap(bitmap); });
            progress();
        } catch (IOException | RuntimeException e) { main.post(() -> fail("image " + e)); }
    }

    // Sample one pattern at a time. PixelCopy reads the submitted window,
    // which can lag behind both the ImageReader and the main thread.
    private void queueSample(Bitmap expected, long time, int slot) {
        if (done) return;
        samples.add(() -> {
            expected.setDensity(Bitmap.DENSITY_NONE);
            preview.setImageBitmap(expected);
            status.setText("Camera2   •   QEMU   •   YUV 640×480   •   slot " + slot);
            preview.postOnAnimation(() -> preview.postOnAnimation(() -> sample(expected, time, slot, 0)));
        });
        if (confirmed == samples.size() - 1) samples.get(confirmed).run();
    }

    private void sample(Bitmap expected, long time, int slot, int attempt) {
        if (done) return;
        int w = Frames.WIDTH, h = Frames.HEIGHT;
        if (preview.getWidth() < w || preview.getHeight() < h) { fail("preview clipped"); return; }
        int[] origin = new int[2];
        preview.getLocationInWindow(origin);
        int x = origin[0] + Math.round((preview.getWidth() - w) / 2f);
        int y = origin[1] + Math.round((preview.getHeight() - h) / 2f);
        if (copied == null) copied = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888);
        try {
            PixelCopy.request(getWindow(), new Rect(x, y, x + w, y + h), copied, result -> {
                if (done) return;
                if (result != PixelCopy.SUCCESS || !expected.sameAs(copied)) {
                    if (attempt >= 15) { fail("window mismatch result=" + result); return; }
                    main.postDelayed(() -> sample(expected, time, slot, attempt + 1), 500);
                    return;
                }
                Log.i(TAG, "WINDOW pixels=" + (w * h) + " timestamp=" + time + " slot=" + slot);
                ++confirmed;
                if (confirmed < samples.size()) samples.get(confirmed).run();
                else if (completedCount > 0) pass(completedCount);
            }, main);
        } catch (RuntimeException e) { fail("window " + e); }
    }

    private void progress() {
        if (frames.requestStop()) main.post(() -> {
            if (done) return;
            stopped = true;
            Log.i(TAG, "STOP");
            try {
                session.stopRepeating();
            } catch (CameraAccessException | RuntimeException e) { fail("stop " + e); }
        });
        if (frames.complete()) {
            int count = frames.count();
            main.post(() -> pass(count));
        }
    }

    private void pass(int count) {
        if (done) return;
        if (window && confirmed != 2) { completedCount = count; return; }
        report(repeat ? "PASS front 640x480 YUV_420_888 repeating=" + count
                : paired ? "PASS front 640x480 YUV_420_888+JPEG frames=1 quality=" + Frames.QUALITY
                : jpeg ? "PASS front 640x480 JPEG frames=1 quality=" + Frames.QUALITY
                : "PASS front 640x480 YUV_420_888 frames=2");
        stop();
    }
}
