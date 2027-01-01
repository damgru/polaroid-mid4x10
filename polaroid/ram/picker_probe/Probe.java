package org.mid4x10.downloadprobe;

import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.net.Uri;
import android.os.Bundle;
import android.os.Process;
import android.provider.MediaStore;
import android.util.Log;
import android.view.Gravity;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;
import java.io.InputStream;
import java.util.Arrays;

/** Runs under a different application ID and UID from the pattern publisher. */
public final class Probe extends Activity {
    private static final int PICK = 42;
    private TextView status;
    private ImageView image;

    private void report(String text) {
        status.setText(text);
        Log.i("MidPicker", text);
    }

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        LinearLayout view = new LinearLayout(this);
        view.setOrientation(LinearLayout.VERTICAL);
        view.setGravity(Gravity.CENTER);
        view.setBackgroundColor(0xff102035);
        image = new ImageView(this);
        view.addView(image, 576, 324);
        status = new TextView(this);
        status.setTextColor(0xff64e6bb);
        status.setTextSize(20);
        status.setGravity(Gravity.CENTER);
        status.setPadding(0, 24, 0, 0);
        view.addView(status);
        setContentView(view);
        if (state == null) {
            report("Waiting for photo selection");
            try {
                startActivityForResult(new Intent(MediaStore.ACTION_PICK_IMAGES).setType("image/png"), PICK);
            } catch (RuntimeException e) {
                report("Picker unavailable");
            }
        }
    }

    @Override protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if (request != PICK) return;
        Uri uri = data == null ? null : data.getData();
        if (result != RESULT_OK || uri == null) {
            report("No photo selected");
            return;
        }
        int read = Intent.FLAG_GRANT_READ_URI_PERMISSION;
        int write = Intent.FLAG_GRANT_WRITE_URI_PERMISSION;
        if (!"content".equals(uri.getScheme()) || !"media".equals(uri.getAuthority())
                || uri.getPath() == null || !uri.getPath().startsWith("/picker/")
                || (data.getFlags() & (read | write)) != read
                || checkUriPermission(uri, Process.myPid(), Process.myUid(), read)
                        != PackageManager.PERMISSION_GRANTED
                || checkUriPermission(uri, Process.myPid(), Process.myUid(), write)
                        == PackageManager.PERMISSION_GRANTED) {
            report("Unexpected picker grant");
            return;
        }
        report("Checking selected PNG");
        new Thread(() -> {
            try {
                Bitmap bitmap = verify(uri);
                runOnUiThread(() -> {
                    image.setImageBitmap(bitmap);
                    report("Read-only picker grant  ·  57,600 pixels verified");
                });
            } catch (Exception e) {
                runOnUiThread(() -> report("Selected image verification failed"));
            }
        }).start();
    }

    private Bitmap verify(Uri uri) throws Exception {
        BitmapFactory.Options opts = new BitmapFactory.Options();
        opts.inJustDecodeBounds = true;
        try (InputStream input = getContentResolver().openInputStream(uri)) {
            BitmapFactory.decodeStream(input, null, opts);
        }
        if (!"image/png".equals(opts.outMimeType) || opts.outWidth != Pattern.WIDTH
                || opts.outHeight != Pattern.HEIGHT) throw new IllegalArgumentException();
        Bitmap bitmap;
        try (InputStream input = getContentResolver().openInputStream(uri)) {
            bitmap = BitmapFactory.decodeStream(input);
        }
        if (bitmap == null || bitmap.getWidth() != Pattern.WIDTH
                || bitmap.getHeight() != Pattern.HEIGHT) throw new IllegalArgumentException();
        int[] actual = new int[Pattern.WIDTH * Pattern.HEIGHT];
        bitmap.getPixels(actual, 0, Pattern.WIDTH, 0, 0, Pattern.WIDTH, Pattern.HEIGHT);
        if (!Arrays.equals(actual, Pattern.pixels())) throw new IllegalArgumentException();
        return bitmap;
    }
}
