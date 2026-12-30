package org.mid4x10.downloadprobe;

import android.app.Activity;
import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.SharedPreferences;
import android.database.Cursor;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.net.Uri;
import android.os.Bundle;
import android.os.Environment;
import android.provider.MediaStore;
import android.provider.MediaStore.MediaColumns;
import android.util.Log;
import android.view.Gravity;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.Arrays;

public final class Probe extends Activity {
    private static final String NAME = "MID4X10.png";
    private static final Uri DOWNLOADS = MediaStore.Downloads.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY);

    private static void check(boolean ok) throws IOException {
        if (!ok) throw new IOException("Downloads verification failed");
    }

    private Bitmap test(boolean remove) throws IOException {
        ContentResolver resolver = getContentResolver();
        SharedPreferences state = getSharedPreferences("probe", MODE_PRIVATE);
        String saved = state.getString("uri", null);
        check(remove == (saved != null));
        int[] expected = Pattern.pixels();
        Uri uri;
        if (!remove) {
            ContentValues values = new ContentValues();
            values.put(MediaColumns.DISPLAY_NAME, NAME);
            values.put(MediaColumns.MIME_TYPE, "image/png");
            values.put(MediaColumns.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS + "/");
            values.put(MediaColumns.IS_PENDING, 1);
            uri = resolver.insert(DOWNLOADS, values);
            check(uri != null && state.edit().putString("uri", uri.toString()).commit());
            Bitmap source = Bitmap.createBitmap(expected, Pattern.WIDTH, Pattern.HEIGHT, Bitmap.Config.ARGB_8888);
            try (OutputStream output = resolver.openOutputStream(uri)) {
                check(output != null && source.compress(Bitmap.CompressFormat.PNG, 100, output));
            }
            values.clear();
            values.put(MediaColumns.IS_PENDING, 0);
            check(resolver.update(uri, values, null, null) == 1);
        } else {
            uri = Uri.parse(saved);
        }
        String[] fields = {MediaColumns.OWNER_PACKAGE_NAME, MediaColumns.DISPLAY_NAME,
                MediaColumns.RELATIVE_PATH, MediaColumns.IS_PENDING};
        try (Cursor cursor = resolver.query(uri, fields, null, null, null)) {
            check(cursor != null && cursor.getCount() == 1 && cursor.moveToFirst());
            check(getPackageName().equals(cursor.getString(0)) && NAME.equals(cursor.getString(1))
                    && (Environment.DIRECTORY_DOWNLOADS + "/").equals(cursor.getString(2))
                    && cursor.getInt(3) == 0);
        }
        Bitmap decoded;
        try (InputStream input = resolver.openInputStream(uri)) {
            decoded = BitmapFactory.decodeStream(input);
        }
        check(decoded != null && decoded.getWidth() == Pattern.WIDTH && decoded.getHeight() == Pattern.HEIGHT);
        int[] actual = new int[expected.length];
        decoded.getPixels(actual, 0, Pattern.WIDTH, 0, 0, Pattern.WIDTH, Pattern.HEIGHT);
        check(Arrays.equals(expected, actual));
        if (remove) {
            check(resolver.delete(uri, null, null) == 1);
            try (Cursor cursor = resolver.query(uri, fields, null, null, null)) {
                check(cursor != null && cursor.getCount() == 0);
            }
            check(state.edit().remove("uri").commit());
        }
        return decoded;
    }

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        boolean remove = getIntent().getBooleanExtra("remove", false);
        LinearLayout view = new LinearLayout(this);
        view.setOrientation(LinearLayout.VERTICAL);
        view.setGravity(Gravity.CENTER);
        view.setBackgroundColor(0xff102035);
        TextView title = new TextView(this);
        title.setGravity(Gravity.CENTER);
        title.setTextSize(25);
        title.setTextColor(0xffffffff);
        title.setText("Downloads   /   " + NAME);
        view.addView(title);
        ImageView image = new ImageView(this);
        image.setPadding(0, 24, 0, 24);
        view.addView(image, 576, 372);
        TextView result = new TextView(this);
        result.setGravity(Gravity.CENTER);
        result.setTextSize(19);
        result.setTextColor(0xff64e6bb);
        result.setText("Checking MediaStore…");
        view.addView(result);
        setContentView(view);
        new Thread(() -> {
            try {
                Bitmap decoded = test(remove);
                runOnUiThread(() -> {
                    image.setImageBitmap(decoded);
                    result.setText((remove ? "Reopened and deleted" : "Published and reopened")
                            + "    ·    57,600 pixels verified");
                    Log.i("MidDownload", (remove ? "deleted" : "published") + " pixels=57600");
                });
            } catch (Exception e) {
                Log.e("MidDownload", "probe failed", e);
                runOnUiThread(() -> result.setText("Verification failed"));
            }
        }).start();
    }
}
