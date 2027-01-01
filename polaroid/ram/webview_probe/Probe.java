package org.mid4x10.webprobe;

import android.app.Activity;
import android.content.pm.PackageInfo;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Rect;
import android.media.AudioAttributes;
import android.media.AudioManager;
import android.media.AudioPlaybackConfiguration;
import android.net.ConnectivityManager;
import android.net.LinkAddress;
import android.net.LinkProperties;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.NetworkRequest;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.Looper;
import android.os.Process;
import android.util.Base64;
import android.util.Log;
import android.view.PixelCopy;
import android.view.ViewGroup;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.Proxy;
import java.net.URL;
import java.nio.charset.StandardCharsets;

/** WebView test for an isolated ARM Android 17 guest. Never accepts caller-supplied URLs. */
public final class Probe extends Activity {
    private String tag = "MidWebProbe";
    private boolean video, videoDebug, repeat, videoWindow;
    private int run = 1;
    private final Runnable timeout = () -> end("FAIL timeout");
    private static final String DIAG = "MidVideoDiag";
    private int traces;
    private String previousTrace;
    private static final String[] STAGES = {
            "VP9_READY", "FRAME_FIRST", "TIME_ADVANCED", "FRAME_LAST", "ENDED"
    };
    private int reported;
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
    private static final String PEER = "http://192.0.2.3:18081/";
    private boolean opus, mediaActive, peer;
    private volatile boolean peerRequested;
    private volatile byte[] playerPage;
    private AudioManager audio;
    private HandlerThread playbackThread;
    private boolean playbackRegistered;

    private void reportMediaActive() {
        if (done || mediaActive || reported < 2) return;
        mediaActive = true;
        Log.i(DIAG, "OPUS_MEDIA_ACTIVE");
    }

    private final AudioManager.AudioPlaybackCallback playback = new AudioManager.AudioPlaybackCallback() {
        @Override public void onPlaybackConfigChanged(java.util.List<AudioPlaybackConfiguration> configs) {
            // AudioManager coalesces pending configurations on its handler.
            // Keep WebView work off this queue and post only positive evidence.
            for (AudioPlaybackConfiguration config : configs) {
                if (config.getAudioAttributes().getUsage() == AudioAttributes.USAGE_MEDIA) {
                    main.post(Probe.this::reportMediaActive);
                    return;
                }
            }
        }
    };
    private Loopback server;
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
    private String previousMismatch;
    private int mismatchLogs;
    private boolean redrawRequested;

    private int lastWidth, lastHeight;
    private boolean canvasDiagnostic, softwareVideo, softwareDrawn;
    private boolean windowControl, showingControl, playFirst, frameFirst, viewport;
    private int controlSamples;
    private boolean visualReady;
    private boolean drawnAfterVisual;
    private volatile boolean committedAfterVisual;

    private boolean enabled(String asset) {
        try (InputStream marker = getAssets().open(asset)) {
            return marker.read() == '1' && marker.read() == -1;
        } catch (IOException absent) {
            return false;
        }
    }

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        video = "org.mid4x10.webprobe.VIDEO".equals(getIntent().getAction());
        if (video) tag = "MidWebVideo";
        Log.i(tag, "START");
        if (Build.VERSION.SDK_INT != 37 || Process.is64Bit()
                || !"armeabi-v7a".equals(Build.SUPPORTED_ABIS[0])) {
            end("FAIL runtime");
            return;
        }
        canvasDiagnostic = enabled("canvas.marker");
        videoDebug = video && enabled("video.marker");
        videoWindow = videoDebug && enabled("window.marker");
        frameFirst = videoWindow && enabled("frame.marker");
        playFirst = videoWindow && enabled("play.marker");
        windowControl = videoWindow && enabled("control.marker");
        softwareVideo = videoWindow && enabled("software.marker");
        viewport = videoWindow && enabled("viewport.marker");
        opus = viewport && enabled("http.marker") && enabled("opus.marker");
        peer = opus && enabled("peer.marker");
        repeat = videoDebug && enabled("repeat.marker");
        int profiles = (softwareVideo ? 1 : 0) + (windowControl ? 1 : 0)
                + (playFirst ? 1 : 0) + (frameFirst ? 1 : 0) + (viewport ? 1 : 0);
        if (videoWindow && (repeat || profiles > 1)) end("FAIL profile");
        else if (peer) waitForPeer();
        else if (viewport && enabled("http.marker")) startServer();
        else openPage();
    }

    // This VM WLAN has no Internet upstream. Follow its link properties
    // on the main looper instead of racing a one-shot network snapshot.
    private ConnectivityManager peerManager;
    private Network boundPeer;
    private final Runnable bindTimeout = () -> end("FAIL Wi-Fi binding");

    private static boolean peerLink(LinkProperties props) {
        if (!"wlan0".equals(props.getInterfaceName()) || props.getHttpProxy() != null) return false;
        for (LinkAddress local : props.getLinkAddresses()) {
            if (local.getPrefixLength() == 24
                    && "192.0.2.2".equals(local.getAddress().getHostAddress())) return true;
        }
        return false;
    }

    private final ConnectivityManager.NetworkCallback peerCallback =
            new ConnectivityManager.NetworkCallback() {
        @Override public void onLinkPropertiesChanged(Network network, LinkProperties props) {
            if (done || peerManager == null) return;
            if (boundPeer != null) {
                if (boundPeer.equals(network) && !peerLink(props)) end("FAIL Wi-Fi link changed");
                return;
            }
            if (!peerLink(props)) return;
            try {
                if (!peerManager.bindProcessToNetwork(network)) return;
                boundPeer = network;
                main.removeCallbacks(bindTimeout);
                new Thread(() -> probeRange(network), "PeerRange").start();
                openPage();
            } catch (RuntimeException error) {
                end("FAIL Wi-Fi binding");
            }
        }

        @Override public void onLost(Network network) {
            if (!done && network.equals(boundPeer)) end("FAIL Wi-Fi lost");
        }
    };

    private void waitForPeer() {
        try {
            ConnectivityManager manager = getSystemService(ConnectivityManager.class);
            NetworkRequest wifi = new NetworkRequest.Builder()
                    .addTransportType(NetworkCapabilities.TRANSPORT_WIFI).build();
            manager.registerNetworkCallback(wifi, peerCallback, main);
            peerManager = manager;
            main.postDelayed(bindTimeout, 60000);
        } catch (RuntimeException error) {
            end("FAIL Wi-Fi binding");
        }
    }

    private void releasePeer() {
        if (peerManager == null) return;
        try {
            peerManager.unregisterNetworkCallback(peerCallback);
        } finally {
            if (boundPeer != null) peerManager.bindProcessToNetwork(null);
            peerManager = null;
            boundPeer = null;
        }
    }

    // Independent transport diagnostic. Never supply these bytes to WebView
    // or count the request as a movie transfer or playback confirmation.
    private static void probeRange(Network network) {
        HttpURLConnection conn = null;
        Log.i(DIAG, "PEER_RANGE_START");
        try {
            conn = (HttpURLConnection) network.openConnection(new URL(PEER + "fixture.webm"), Proxy.NO_PROXY);
            conn.setInstanceFollowRedirects(false);
            conn.setUseCaches(false);
            conn.setConnectTimeout(15000);
            conn.setReadTimeout(15000);
            conn.setRequestProperty("Accept-Encoding", "identity");
            conn.setRequestProperty("Range", "bytes=0-3");
            if (conn.getResponseCode() != 206) {
                Log.i(DIAG, "PEER_RANGE_STATUS");
                return;
            }
            String range = conn.getHeaderField("Content-Range");
            if (range == null || !range.matches("bytes 0-3/[1-9][0-9]{3,4}")
                    || Integer.parseInt(range.substring(10)) < 8192
                    || Integer.parseInt(range.substring(10)) > 65536
                    || !"4".equals(conn.getHeaderField("Content-Length"))
                    || !"video/webm".equals(conn.getContentType())
                    || conn.getHeaderField("Transfer-Encoding") != null
                    || conn.getHeaderField("Content-Encoding") != null) {
                Log.i(DIAG, "PEER_RANGE_HEADERS");
                return;
            }
            try (InputStream input = conn.getInputStream()) {
                boolean ebml = input.read() == 0x1a && input.read() == 0x45
                        && input.read() == 0xdf && input.read() == 0xa3 && input.read() == -1;
                Log.i(DIAG, ebml ? "PEER_RANGE_EBML" : "PEER_RANGE_BODY");
            }
        } catch (IOException | RuntimeException error) {
            Log.i(DIAG, "PEER_RANGE_ERROR");
        } finally {
            if (conn != null) conn.disconnect();
        }
    }

    private void startServer() {
        main.postDelayed(timeout, 600000);
        new Thread(() -> {
            try (InputStream stream = getAssets().open("fixture.webm")) {
                Loopback listener = new Loopback(stream.readAllBytes());
                main.post(() -> {
                    if (done) {
                        listener.close();
                        return;
                    }
                    main.removeCallbacks(timeout);
                    server = listener;
                    openPage();
                });
            } catch (IOException | RuntimeException error) {
                main.post(() -> end("FAIL listener"));
            }
        }, "VP9Loopback").start();
    }

    private void openPage() {
        if (done) return;
        main.postDelayed(timeout, 600000);
        try {
            String origin = peer ? PEER : server == null ? null : server.origin();
            web = !canvasDiagnostic && !softwareVideo ? new WebView(this) : new WebView(this) {
                @Override protected void onDraw(Canvas canvas) {
                    super.onDraw(canvas);
                    if (softwareVideo && !softwareDrawn && !canvas.isHardwareAccelerated()) {
                        softwareDrawn = true;
                        Log.i("MidWebPixels", "layer=software");
                    }
                    if (visualReady && !done) drawnAfterVisual = true;
                }
            };
            if (softwareVideo) web.setLayerType(WebView.LAYER_TYPE_SOFTWARE, null);
            PackageInfo provider = WebView.getCurrentWebViewPackage();
            if (provider == null || !"com.android.webview".equals(provider.packageName)) {
                end("FAIL provider");
                return;
            }
            Log.i(tag, "PROVIDER com.android.webview");
            WebSettings settings = web.getSettings();
            settings.setBlockNetworkLoads(origin == null);
            if (origin != null) settings.setCacheMode(WebSettings.LOAD_NO_CACHE);
            settings.setAllowFileAccess(false);
            settings.setAllowContentAccess(false);
            settings.setJavaScriptEnabled(true);
            if (video) settings.setMediaPlaybackRequiresUserGesture(false);
            web.setWebViewClient(new WebViewClient() {
                @Override public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
                    if (!peer) return null;
                    if ("GET".equals(request.getMethod()) && request.isForMainFrame()
                            && PEER.equals(request.getUrl().toString()) && playerPage != null) {
                        Log.i(DIAG, "PLAYER_PAGE");
                        return new WebResourceResponse("text/html", "UTF-8", new ByteArrayInputStream(playerPage));
                    }
                    if ("GET".equals(request.getMethod()) && !request.isForMainFrame()
                            && (PEER + "fixture.webm").equals(request.getUrl().toString())) {
                        Log.i(DIAG, "PEER_REQUEST");
                        peerRequested = true;
                        return null;
                    }
                    return new WebResourceResponse("text/plain", "UTF-8", 403, "Forbidden", null, null);
                }

                @Override public void onReceivedError(WebView view, WebResourceRequest request,
                                                      WebResourceError error) {
                    if (peer && (PEER + "fixture.webm").equals(request.getUrl().toString()))
                        Log.i(DIAG, "PEER_NETWORK_ERROR " + error.getErrorCode());
                    super.onReceivedError(view, request, error);
                }

                @Override public void onReceivedHttpError(WebView view, WebResourceRequest request,
                                                          WebResourceResponse error) {
                    if (peer && (PEER + "fixture.webm").equals(request.getUrl().toString()))
                        Log.i(DIAG, "PEER_HTTP_ERROR " + error.getStatusCode());
                }

                @Override public boolean onRenderProcessGone(WebView view, RenderProcessGoneDetail detail) {
                    if (view == web) end("FAIL renderer");
                    return true;
                }

                @Override public void onPageFinished(WebView view, String url) {
                    if (done || view != web || loaded) return;
                    if (videoDebug) Log.i(DIAG, url.startsWith("data:") ? "PAGE" : "OTHER_PAGE");
                    if (origin == null ? !url.startsWith("data:") : !origin.equals(url)) return;
                    loaded = true;
                    if (video) {
                        if (opus) pollVideo();
                        else if (repeat) verifyDocument(view);
                        else startVideo();
                        return;
                    }
                    view.evaluateJavascript(JS, result -> {
                        if (done) return;
                        if (!"true".equals(result)) {
                            end("FAIL DOM");
                            return;
                        }
                        Log.i(tag, "DOM_OK");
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
            String page = video ? "<!doctype html><body></body>" : HTML;
            if (viewport) {
                page = "<!doctype html><meta name='viewport' content='width=device-width,initial-scale=1'>"
                        + "<style>html,body{margin:0;background:#f0f}</style><body></body>";
                if (opus) {
                    // Start the packaged player while parsing the page. Only the WebM
                    // travels over HTTP. Still wait for the exact origin before polling.
                    try (InputStream js = getAssets().open("video.js")) {
                        page = Loopback.opusPage(page, new String(js.readAllBytes(), StandardCharsets.UTF_8), peer);
                        if (peer) Log.i(DIAG, "PEER_WAIT_PLAYING");
                    }
                    Log.i(DIAG, "INLINE_PLAYER");
                }
                Log.i(DIAG, "DEVICE_VIEWPORT");
            }
            if (repeat) page = "<!doctype html><body id='playback" + run + "'></body>";
            if (videoDebug) Log.i(DIAG, "LOAD");
            if (origin != null) {
                if (peer) {
                    page = page.replace("<!doctype html>", "<!doctype html><meta http-equiv='Content-Security-Policy'"
                            + " content=\"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline';"
                            + " media-src 'self'\">");
                    // Serve the packaged document explicitly. Only the movie crosses wlan0.
                    playerPage = page.getBytes(StandardCharsets.UTF_8);
                    web.loadUrl(PEER);
                } else {
                    web.loadDataWithBaseURL(origin, page, "text/html", "UTF-8", origin);
                }
                return;
            }
            web.loadData(Base64.encodeToString(page.getBytes(StandardCharsets.UTF_8),
                    Base64.NO_WRAP), "text/html", "base64");
        } catch (IOException | RuntimeException | LinkageError error) {
            end("FAIL init");
        }
    }

    private void verifyDocument(WebView view) {
        String check = "document.body.id==='playback" + run + "' && !document.querySelector('video')"
                + " && typeof window.midVideo==='undefined' && typeof window.midTrace==='undefined'";
        try {
            view.evaluateJavascript(check, result -> {
                if (done || view != web) return;
                if (!"true".equals(result)) {
                    end("FAIL document");
                    return;
                }
                Log.i(tag, "DOCUMENT " + run);
                startVideo();
            });
        } catch (RuntimeException error) {
            end("FAIL document");
        }
    }

    private void closePage() {
        WebView previous = web;
        web = null;
        if (previous == null) return;
        if (previous.getParent() instanceof ViewGroup)
            ((ViewGroup) previous.getParent()).removeView(previous);
        previous.destroy();
    }

    private void completedVideo() {
        if (!repeat) {
            end("PASS VP9_WEBM_CANVAS");
        } else if (run == 2) {
            end("PASS VP9_WEBM_CANVAS_REPEAT");
        } else {
            // Leave time for the previous renderer and graphics context to be reclaimed.
            // Keep the Activity alive, without retaining its WebView or any JS callback.
            main.removeCallbacks(timeout);
            try {
                closePage();
            } catch (RuntimeException error) {
                end("FAIL close");
                return;
            }
            Log.i(tag, "CLOSED 1");
            main.postDelayed(() -> {
                if (done) return;
                run = 2;
                loaded = false;
                reported = traces = 0;
                previousTrace = null;
                Log.i(tag, "REOPEN 2");
                openPage();
            }, 120000);
        }
    }

    private void startVideo() {
        try (InputStream js = getAssets().open("video.js");
                InputStream stream = server == null ? getAssets().open("fixture.webm") : null) {
            String program = new String(js.readAllBytes(), StandardCharsets.UTF_8);
            String data = stream == null ? "null" :
                    "'" + Base64.encodeToString(stream.readAllBytes(), Base64.NO_WRAP) + "'";
            if (videoDebug) Log.i(DIAG, "EVALUATE");
            web.evaluateJavascript(program + "(" + data + "," + videoDebug + "," + videoWindow + "," + windowControl
                    + "," + playFirst + "," + frameFirst + "," + opus + ")", ignored -> {
                if (done) return;
                if (videoDebug) Log.i(DIAG, "EVALUATED");
                pollVideo();
            });
        } catch (IOException | RuntimeException error) {
            end("FAIL fixture");
        }
    }

    private void pollVideo() {
        if (done) return;
        try {
            String query = videoDebug ? "[window.midVideo(),window.midTrace()]" : "window.midVideo()";
            if (peer) query = "typeof window.midVideo==='function' ? " + query + " : null";
            web.evaluateJavascript(query, result -> {
                if (peer && "null".equals(result)) {
                    end("FAIL player document");
                    return;
                }
                if (done) return;
                if (videoDebug) {
                    // Only numeric state fields. Never log page content, errors or URLs.
                    int split = result == null ? -1 : result.indexOf(',');
                    if (split < 2 || !result.startsWith("[")
                            || !result.substring(split).matches(",[1-7][0-4][0-3][01]{4}[0-4]\\]")) {
                        end("FAIL diagnostics");
                        return;
                    }
                    String trace = result.substring(split + 1, result.length() - 1);
                    if (traces < 12 && !trace.equals(previousTrace)) {
                        Log.i(DIAG, "ready=" + trace.charAt(1) + " network=" + trace.charAt(2)
                                + " metadata=" + trace.charAt(3) + " data=" + trace.charAt(4)
                                + " kick=" + trace.charAt(5) + " playing=" + trace.charAt(6)
                                + " error=" + trace.charAt(7));
                        traces++;
                        previousTrace = trace;
                    }
                    result = result.substring(1, split);
                }
                if (result != null && result.matches("\"(media|seek|metadata|first|play|canvas|time|end|last|unsupported|callback|audio)\"")) {
                    end("FAIL " + result.substring(1, result.length() - 1));
                    return;
                }
                if (result == null || !result.matches("[01235]") || result.charAt(0) - '0' < reported) {
                    end("FAIL script");
                    return;
                }
                int stage = result.charAt(0) - '0';
                if (videoWindow && reported < 2 && stage > 2) {
                    end("FAIL missed first frame");
                    return;
                }
                boolean first = reported < 2 && stage == 2;
                if (first && frameFirst) Log.i(DIAG, "FRAME_CALLBACK");
                while (reported < stage) Log.i(tag, STAGES[reported++]);
                if (videoWindow && (first || stage == STAGES.length)) {
                    attempts = 0;
                    previousMismatch = null;
                    mismatchLogs = 0;
                    awaitWindowFrame(first ? 3 : 4);
                } else if (stage == STAGES.length) completedVideo();
                else main.postDelayed(this::pollVideo, 1000);
            });
        } catch (RuntimeException error) {
            end("FAIL poll");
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
        if (showingControl && (width != lastWidth || height != lastHeight)) {
            controlResult("RESIZED");
            return;
        }
        Bitmap bmp = Bitmap.createBitmap(64, 64, Bitmap.Config.ARGB_8888);
        try {
            PixelCopy.request(getWindow(), src, bmp, status -> {
                boolean focused = hasWindowFocus();
                boolean match = false;
                if (!done && status == PixelCopy.SUCCESS && focused) {
                    int tl = bmp.getPixel(16, 16), tr = bmp.getPixel(48, 16);
                    int bl = bmp.getPixel(16, 48), br = bmp.getPixel(48, 48);
                    match = videoWindow && reported == STAGES.length
                            ? Tiles.match(br, tl, tr, bl) : Tiles.match(tl, tr, bl, br);
                    if (Tiles.uniform(tl, tr, bl, br)) uniformSamples++;
                    if (videoWindow && !showingControl && !match && mismatchLogs < 4) {
                        boolean last = reported == STAGES.length;
                        String reason = Tiles.windowFailure(last, tl, tr, bl, br);
                        if (viewport || "UNKNOWN".equals(reason)) {
                            int[] pixels = new int[64 * 64];
                            bmp.getPixels(pixels, 0, 64, 0, 0, 64, 64);
                            if ("UNKNOWN".equals(reason)) reason = Tiles.gridFailure(last, pixels);
                            if (viewport) reason += Tiles.coverage(last, pixels);
                        }
                        if (!reason.equals(previousMismatch)) {
                            Log.i("MidWebPixels", (last ? "last=" : "first=") + reason);
                            previousMismatch = reason;
                            mismatchLogs++;
                        }
                    }
                }
                bmp.recycle();
                if (done) return;
                if (showingControl && focused && status == PixelCopy.SUCCESS) {
                    if (match) controlResult("MATCH");
                    else if (++controlSamples >= 5) controlResult("MISMATCH");
                    else retry();
                } else if (match && windowControl) controlResult("VIDEO_MATCH");
                else if (match && videoWindow) windowMatched();
                else if (match) end("PASS DOM_PIXELCOPY");
                else {
                    if (status != PixelCopy.SUCCESS) {
                        copyErrors++;
                        lastError = status;
                    } else if (!focused) noFocus++;
                    else {
                        mismatches++;
                        lastWidth = width;
                        lastHeight = height;
                        if (windowControl && !showingControl && mismatches == 3) {
                            showControl();
                            return;
                        }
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

    // This profile deliberately stops on the first frame. Even a matching
    // Canvas in the same window is not a successful video playback.
    private void controlResult(String result) {
        Log.i("MidWebPixels", "control=" + result);
        end("FAIL window control");
    }

    private void showControl() {
        try {
            web.evaluateJavascript("window.midControl()", result -> {
                if (done) return;
                if (!"\"READY\"".equals(result)) {
                    controlResult("\"VIDEO_BOUNDS\"".equals(result) ? "VIDEO_BOUNDS"
                            : "\"CANVAS_BOUNDS\"".equals(result) ? "CANVAS_BOUNDS" : "STATE");
                    return;
                }
                showingControl = true;
                awaitWindowFrame(2);
            });
        } catch (RuntimeException error) {
            controlResult("SCRIPT");
        }
    }

    // A Canvas readback can finish before the WebView submits a frame.
    // Submission is only a sampling barrier. PixelCopy must still match.
    private void awaitWindowFrame(long request) {
        web.postVisualStateCallback(request, new WebView.VisualStateCallback() {
            @Override public void onComplete(long id) {
                if (done) return;
                if (!web.isAttachedToWindow() || !web.isHardwareAccelerated()) {
                    if (showingControl) controlResult("NO_SURFACE");
                    else end("FAIL surface");
                    return;
                }
                web.getViewTreeObserver().registerFrameCommitCallback(() -> {
                    if (done) return;
                    if (!showingControl) Log.i("MidWebPixels",
                            reported == STAGES.length ? "committed=last" : "committed=first");
                    main.postDelayed(Probe.this::capture, 500);
                });
                web.postInvalidateOnAnimation();
            }
        });
    }

    private void windowMatched() {
        if (softwareVideo && (!softwareDrawn || web.getLayerType() != WebView.LAYER_TYPE_SOFTWARE)) {
            end("FAIL layer");
            return;
        }
        if (reported == STAGES.length) {
            Log.i(tag, "WINDOW_LAST");
            if (peer || server != null) {
                if (peer ? !peerRequested : !server.delivered()) {
                    end("FAIL HTTP range");
                    return;
                }
                // Only the independent server can attest to the response length and status.
                Log.i(DIAG, peer ? "HTTP_PEER_PLAYED" : "HTTP_206_COMPLETE");
                if (opus) {
                    Log.i(DIAG, "OPUS_DECODED");
                    if (!mediaActive) {
                        end("FAIL media inactive");
                        return;
                    }
                }
            }
            end("PASS VP9_WEBM_WINDOW");
            return;
        }
        Log.i(tag, "WINDOW_FIRST");
        try {
            if (opus) {
                audio = getSystemService(AudioManager.class);
                if (!audio.getActivePlaybackConfigurations().isEmpty()) {
                    end("FAIL busy audio");
                    return;
                }
                playbackThread = new HandlerThread("MidPlayback");
                playbackThread.start();
                audio.registerAudioPlaybackCallback(playback, new Handler(playbackThread.getLooper()));
                playbackRegistered = true;
            }
            web.evaluateJavascript("window.midResume()", result -> {
                if (done) return;
                if ("true".equals(result)) pollVideo();
                else end("FAIL resume");
            });
        } catch (RuntimeException error) {
            end("FAIL resume");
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
        if (server != null) server.close();
        // Keep the four acceptance markers separate. No bitmap or page data in logs.
        if (attempts > 0) {
            Log.i("MidWebPixels", "notReady=" + notReady + " noFocus=" + noFocus
                    + " rejected=" + rejected + " errors=" + copyErrors
                    + " lastError=" + lastError + " mismatches=" + mismatches
                    + " uniformSamples=" + uniformSamples + " redrawRequested=" + redrawRequested);
        }
        Log.i(tag, result);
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
        if (!done) Log.i(tag, "FAIL interrupted");
        done = true;
        if (server != null) server.close();
        try {
            if (playbackRegistered) audio.unregisterAudioPlaybackCallback(playback);
        } finally {
            if (playbackThread != null) playbackThread.quit();
        }
        main.removeCallbacksAndMessages(null);
        closePage();
        releasePeer();
        super.onDestroy();
    }
}
