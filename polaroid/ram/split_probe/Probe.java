package org.mid4x10.splitprobe;

import android.app.Activity;
import android.os.Build;
import android.os.Bundle;
import android.util.Log;
import android.view.Gravity;
import android.widget.LinearLayout;
import android.widget.TextView;

public final class Probe extends Activity {
    private void line(LinearLayout view, String text, int size, int color) {
        TextView label = new TextView(this);
        label.setText(text);
        label.setTextSize(size);
        label.setTextColor(color);
        label.setPadding(0, 7, 0, 7);
        view.addView(label);
    }

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        String[] splits;
        try {
            splits = getPackageManager().getPackageInfo(getPackageName(), 0).splitNames;
        } catch (android.content.pm.PackageManager.NameNotFoundException e) {
            throw new IllegalStateException(e);
        }
        if (splits == null || splits.length != 1 || !"config.armeabi_v7a".equals(splits[0]))
            throw new IllegalStateException("Missing ABI split");
        int bits = Native.pointerBits();
        if (bits != 32 || Build.VERSION.SDK_INT != 37 || android.os.Process.is64Bit())
            throw new IllegalStateException("Wrong runtime");

        LinearLayout view = new LinearLayout(this);
        view.setOrientation(LinearLayout.VERTICAL);
        view.setGravity(Gravity.CENTER_VERTICAL);
        view.setBackgroundColor(0xff102035);
        view.setPadding(72, 0, 48, 0);
        line(view, "MID4X10    /    ANDROID " + Build.VERSION.RELEASE + "    /    API " + Build.VERSION.SDK_INT,
                15, 0xff92bcf4);
        line(view, "Split APK probe", 38, 0xffffffff);
        line(view, "base.apk   +   " + splits[0], 21, 0xffc7d7e9);
        line(view, "JNI   ·   " + bits + "-bit native library loaded", 21, 0xff64e6bb);
        setContentView(view);
        Log.i("MidSplit", "API 37 config.armeabi_v7a JNI 32");
    }
}
