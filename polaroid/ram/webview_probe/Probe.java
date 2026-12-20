package org.mid4x10.webprobe;

import android.app.Activity;
import android.content.pm.PackageInfo;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Rect;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.Process;
import android.util.Base64;
import android.util.Log;
import android.view.PixelCopy;
import android.view.ViewGroup;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;

/** Offline WebView test for an isolated ARM Android 17 guest. Never accepts external content. */
public final class Probe extends Activity {
    private static final String TAG = "MidWebProbe";
    private static final String HTML = "<!doctype html><meta name=viewport content='width=device-width, initial-scale=1'>"
            + "<style>body{margin:0;display:grid;grid-template-columns:1fr 1fr;height:100vh}</style>"
            + "<body><div></div><div></div><div></div><div></div></body>";
    private static final String JS = "(()=>{const t=document.querySelectorAll('body>div');"
            + "if(t.length!==4)return false;"
            + "t.forEach((v,i)=>v.style.backgroundColor=['red','lime','blue','yellow'][i]);"
            + "return ['255, 0, 0','0, 255, 0','0, 0, 255','255, 255, 0'].every((s,i)=>"
            + "getComputedStyle(t[i]).backgroundColor==='rgb('+s+')'&&t[i].offsetHeight>0)})()";
    private final Handler main = new Handler(Looper.getMainLooper());
    private WebView web;
    private boolean done;
    private boolean loaded;
    private int attempts;
    private int notReady;
    private int noFocus;
    private int rejected;
    private int copyErrors;
    private int lastError;
    private int mismatches;
    private int uniformSamples;
    private boolean redrawRequested;

    private int lastWidth, lastHeight;
    private boolean canvasDiagnostic;
    private boolean visualReady;
    private boolean drawnAfterVisual;
    private volatile boolean committedAfterVisual;

    private boolean canvasEnabled() {
        try (InputStream marker = getAssets().open("canvas.marker")) {
            return marker.read() == '1' && marker.read() == -1;
        } catch (IOException absent) {
            return false;
        }
    }

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        Log.i(TAG, "START");
        if (Build.VERSION.SDK_INT != 37 || Process.is64Bit()
                || !"armeabi-v7a".equals(Build.SUPPORTED_ABIS[0])) {
            end("FAIL runtime");
            return;
        }
        main.postDelayed(() -> end("FAIL timeout"), 600000);
        try {
            canvasDiagnostic = canvasEnabled();
            web = !canvasDiagnostic ? new WebView(this) : new WebView(this) {
                @Override protected void onDraw(Canvas canvas) {
                    super.onDraw(canvas);
                    if (visualReady && !done) drawnAfterVisual = true;
                }
            };
            PackageInfo provider = WebView.getCurrentWebViewPackage();
            if (provider == null || !"com.android.webview".equals(provider.packageName)) {
                end("FAIL provider");
                return;
            }
            Log.i(TAG, "PROVIDER com.android.webview");
            WebSettings settings = web.getSettings();
            settings.setBlockNetworkLoads(true);
            settings.setAllowFileAccess(false);
            settings.setAllowContentAccess(false);
            settings.setJavaScriptEnabled(true);
            web.setWebViewClient(new WebViewClient() {
                @Override public boolean onRenderProcessGone(WebView view, RenderProcessGoneDetail detail) {
                    end("FAIL renderer");
                    return true;
                }

                @Override public void onPageFinished(WebView view, String url) {
                    if (done || loaded || !url.startsWith("data:")) return;
                    loaded = true;
                    view.evaluateJavascript(JS, result -> {
                        if (done) return;
                        if (!"true".equals(result)) {
                            end("FAIL DOM");
                            return;
                        }
                        Log.i(TAG, "DOM_OK");
                        view.postVisualStateCallback(1, new WebView.VisualStateCallback() {
                            @Override public void onComplete(long id) {
                                if (done) return;
                                main.postDelayed(Probe.this::capture, 500);
                                if (canvasDiagnostic) {
                                    // Visual readiness precedes drawing. A commit is window-wide,
                                    // not proof that the WebView itself has drawn.
                                    visualReady = true;
                                    if (view.isAttachedToWindow() && view.isHardwareAccelerated()) {
                                        view.getViewTreeObserver().registerFrameCommitCallback(
                                                () -> committedAfterVisual = true);
                                    }
                                }
                            }
                        });
                    });
                }
            });
            setContentView(web);
            web.loadData(Base64.encodeToString(HTML.getBytes(StandardCharsets.UTF_8),
                    Base64.NO_WRAP), "text/html", "base64");
        } catch (RuntimeException | LinkageError error) {
            end("FAIL init");
        }
    }

    private void capture() {
        if (done) return;
        if (++attempts > 60) {
            end("FAIL pixels");
            return;
        }
        if (!web.isShown() || web.getWidth() < 64 || web.getHeight() < 64) {
            notReady++;
            retry();
            return;
        }
        if (!hasWindowFocus()) {
            noFocus++;
            retry();
            return;
        }
        // The visual-state callback can precede window focus. Request a
        // new frame once, without reloading the document or resetting retries.
        if (noFocus > 0 && !redrawRequested) {
            redrawRequested = true;
            web.postInvalidateOnAnimation();
        }
        int[] pos = new int[2];
        web.getLocationInWindow(pos);
        int width = web.getWidth(), height = web.getHeight();
        Rect src = new Rect(pos[0], pos[1], pos[0] + width, pos[1] + height);
        Bitmap bmp = Bitmap.createBitmap(64, 64, Bitmap.Config.ARGB_8888);
        try {
            PixelCopy.request(getWindow(), src, bmp, status -> {
                boolean focused = hasWindowFocus();
                boolean match = false;
                if (!done && status == PixelCopy.SUCCESS && focused) {
                    int tl = bmp.getPixel(16, 16), tr = bmp.getPixel(48, 16);
                    int bl = bmp.getPixel(16, 48), br = bmp.getPixel(48, 48);
                    match = Tiles.match(tl, tr, bl, br);
                    if (Tiles.uniform(tl, tr, bl, br)) uniformSamples++;
                }
                bmp.recycle();
                if (done) return;
                if (match) end("PASS DOM_PIXELCOPY");
                else {
                    if (status != PixelCopy.SUCCESS) {
                        copyErrors++;
                        lastError = status;
                    } else if (!focused) noFocus++;
                    else {
                        mismatches++;
                        lastWidth = width;
                        lastHeight = height;
                    }
                    retry();
                }
            }, main);
        } catch (IllegalArgumentException error) {
            bmp.recycle();
            rejected++;
            retry();
        }
    }

    private void retry() {
        main.postDelayed(this::capture, 1500);
    }

    private String compareCanvas(String result) {
        int w = web.getWidth(), h = web.getHeight();
        if (!Tiles.compareCanvas(result, mismatches, w, h, lastWidth, lastHeight)
                || !hasWindowFocus() || !web.isAttachedToWindow() || !web.isShown()) return "SKIPPED";
        Bitmap bmp = Bitmap.createBitmap(64, 64, Bitmap.Config.ARGB_8888);
        try {
            Canvas canvas = new Canvas(bmp);
            canvas.scale(64f / w, 64f / h);
            web.draw(canvas);
            return Tiles.diagnostic(bmp.getPixel(16, 16), bmp.getPixel(48, 16),
                    bmp.getPixel(16, 48), bmp.getPixel(48, 48));
        } finally {
            bmp.recycle();
        }
    }

    private void end(String result) {
        if (done) return;
        done = true;
        // Keep the four acceptance markers separate. No bitmap or page data in logs.
        if (attempts > 0) {
            Log.i("MidWebPixels", "notReady=" + notReady + " noFocus=" + noFocus
                    + " rejected=" + rejected + " errors=" + copyErrors
                    + " lastError=" + lastError + " mismatches=" + mismatches
                    + " uniformSamples=" + uniformSamples + " redrawRequested=" + redrawRequested);
        }
        Log.i(TAG, result);
        // Final verdict already recorded. Never use a software draw as a window pass.
        if (canvasDiagnostic && "FAIL pixels".equals(result)) {
            String state = "drawn=" + drawnAfterVisual + " committed=" + committedAfterVisual;
            String status;
            try {
                status = compareCanvas(result);
            } catch (RuntimeException | LinkageError | OutOfMemoryError error) {
                status = "ERROR";
            }
            Log.i("MidWebCanvas", state + " canvas=" + status);
        }
        finish();
    }

    @Override protected void onDestroy() {
        if (!done) Log.i(TAG, "FAIL interrupted");
        done = true;
        main.removeCallbacksAndMessages(null);
        if (web != null) {
            if (web.getParent() instanceof ViewGroup) ((ViewGroup) web.getParent()).removeView(web);
            web.destroy();
        }
        super.onDestroy();
    }
}
