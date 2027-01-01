"""Synthetic uid/threadtime evidence and output-directory guards for the WebView probe."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from android.build_webview_probe import build
from check_webview_probe import passed, video_passed


STAMP = b"01-02 01:02:03.123456  "
LAUNCH = (STAMP + b"1000   98   99 I am_proc_start: [0,182,10075,org.mid4x10.webprobe,"
          b"top-activity,{org.mid4x10.webprobe/org.mid4x10.webprobe.Probe}]\n")
ROWS = [STAMP + b"10075   182   182 I MidWebProbe: " + msg + b"\n" for msg in
        (b"START", b"PROVIDER com.android.webview", b"DOM_OK", b"PASS DOM_PIXELCOPY")]
LOG = LAUNCH + b"".join(ROWS)


class TestWebViewProbe(unittest.TestCase):
    def test_activity(self):
        self.assertTrue(passed(LOG))
        self.assertTrue(passed(LOG.replace(b"top-activity,", b"activity,")
                               .replace(b"/org.mid4x10.webprobe.", b"/.").replace(b"\n", b"\r\n")))
        for old, new in ((b".Probe}", b".Other}"), (b"[0,", b"[1,"), (b"top-activity", b"service"),
                         (b"1000 ", b"1001 "), (b"10075 ", b"10076 "),
                         (b"182   182", b"183   183"), (b"182   182", b"182   189"),
                         (b"DOM_OK", b"FAIL DOM"), (b"PASS DOM_PIXELCOPY", b"FAIL pixels")):
            with self.subTest(old=old):
                self.assertFalse(passed(LOG.replace(old, new)))

    def test_canvas_does_not_count_as_window_pixels(self):
        canvas = STAMP + b"10075   182   182 I MidWebCanvas: drawn=true committed=true canvas=MATCH\n"
        self.assertFalse(passed(LOG.replace(ROWS[-1], canvas)))
        self.assertFalse(passed(LOG.replace(b"PASS DOM_PIXELCOPY", b"FAIL pixels") + canvas))

    def test_async_activity_launch(self):
        for kind in (b"next-activity", b"next-top-activity"):
            trace = LOG.replace(b"top-activity", kind)
            self.assertTrue(passed(trace))
            self.assertFalse(passed(trace.replace(b".Probe}", b".Other}")))
            self.assertFalse(passed(trace.replace(ROWS[-1], b"")))
        for invalid in (b"next-service", b"next-next-activity", b"top-next-activity"):
            self.assertFalse(passed(LOG.replace(b"top-activity", invalid)))

    def test_missing_duplicate_reordered(self):
        for line in ROWS + [LAUNCH]:
            self.assertFalse(passed(LOG.replace(line, b"")))
            self.assertFalse(passed(LOG + line))
        self.assertFalse(passed(LAUNCH + b"".join(reversed(ROWS))))
        self.assertFalse(passed(ROWS[0] + LAUNCH + b"".join(ROWS[1:])))

    def test_crash_and_anr(self):
        for event in (b"am_crash: [182,0,", b"am_anr: [0,182,", b"am_anr  : [0,182,"):
            self.assertFalse(passed(LOG + event + b"org.mid4x10.webprobe,"))
            self.assertTrue(passed(LOG + event + b"org.mid4x10.webprobe.other,"))

    def test_cli_no_payload(self):
        with tempfile.TemporaryDirectory() as temp:
            start, end = Path(temp) / "start", Path(temp) / "end"
            start.write_bytes(b"private-sentinel\n" + LAUNCH)
            end.write_bytes(b"".join(ROWS))
            script = Path(__file__).with_name("check_webview_probe.py")
            for files, code in (((start, end), 0), ((end, start), 2)):
                result = subprocess.run([sys.executable, "-B", script, *files], capture_output=True)
                self.assertEqual(result.returncode, code)
                self.assertNotIn(b"private-sentinel", result.stdout + result.stderr)

    def test_build_paths(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            aosp = root / "aosp"
            product = root / "out/target/product/mid4x10"
            aosp.mkdir()
            product.mkdir(parents=True)
            existing = root / "existing"
            existing.mkdir()
            link = root / "link"
            link.symlink_to(root / "missing")
            with self.assertRaises(FileExistsError):
                build(aosp, product, existing)
            for path in (aosp / "app", root / "out/app", product / "app", link):
                with self.assertRaises(ValueError):
                    build(aosp, product, path)
                self.assertFalse(path.exists())


VIDEO_BOOT = STAMP + b"1000 98 99 I UserController: Finished processing BOOT_COMPLETED for u0\n"
VIDEO_TRIGGER = STAMP + b"shell 163 163 I VMcheck : starting web video probe after BOOT_COMPLETED\n"
VIDEO_CREATE = (STAMP + b"1000 98 191 I wm_create_activity: [0,123,5,org.mid4x10.webprobe/.Probe,"
                b"org.mid4x10.webprobe.VIDEO,NULL,NULL,268435456]\n")
VIDEO_MAIN = STAMP + b"10075 182 182 I MidWebVideo: "
VIDEO_ROWS = [VIDEO_BOOT, VIDEO_TRIGGER, VIDEO_CREATE, LAUNCH] + [VIDEO_MAIN + msg + b"\n" for msg in (
    b"START", b"PROVIDER com.android.webview", b"VP9_READY", b"FRAME_FIRST", b"TIME_ADVANCED",
    b"FRAME_LAST", b"ENDED", b"PASS VP9_WEBM_CANVAS")]
VIDEO = b"".join(VIDEO_ROWS)


class TestWebVideoProbe(unittest.TestCase):
    def test_explicit_activity(self):
        for kind in (b"next-activity", b"activity", b"top-activity", b"next-top-activity"):
            trace = VIDEO.replace(b"top-activity,", kind + b",")
            self.assertTrue(passed(trace, video=True))
            self.assertTrue(passed(trace.replace(b"shell", b"2000").replace(b"\n", b"\r\n")
                                   .replace(b"/.Probe,", b"/org.mid4x10.webprobe.Probe,")
                                   .replace(b"/org.mid4x10.webprobe.Probe}", b"/.Probe}"), video=True))
        self.assertFalse(passed(VIDEO))
        self.assertFalse(passed(LOG, video=True))
        self.assertTrue(passed(LOG, video=False))

    def test_playback_order(self):
        for row in VIDEO_ROWS:
            self.assertFalse(passed(VIDEO.replace(row, b""), video=True))
            self.assertFalse(passed(VIDEO + row, video=True))
        for a, b in zip(VIDEO_ROWS, VIDEO_ROWS[1:]):
            self.assertFalse(passed(VIDEO.replace(a + b, b + a), video=True))

    def test_identity(self):
        for old, new in ((b"for u0", b"for u1"), (b"shell", b"root"), (b"1000 98 191", b"1000 97 191"),
                         (b"[0,123", b"[1,123"), (b"[0,182", b"[1,182"), (b"/.Probe,", b"/.Other,"),
                         (b".VIDEO,", b".WEB,"), (b".Probe}", b".Fake}"), (b"top-activity", b"service"),
                         (b"10075 182 182 I", b"10076 182 182 I"), (b"10075 182 182 I", b"10075 183 183 I"),
                         (b"10075 182 182 I", b"10075 182 189 I"), (b"182 I MidWebVideo", b"182 D MidWebVideo"),
                         (b"com.android.webview", b"org.other.webview"), (b"MidWebVideo", b"MidWebProbe"),
                         (b"FRAME_LAST", b"FAIL frame"), (b"VP9_WEBM_CANVAS", b"DOM_PIXELCOPY")):
            with self.subTest(old=old, new=new):
                self.assertFalse(passed(VIDEO.replace(old, new, 1), video=True))

    def test_mixed_or_failed(self):
        for row in (ROWS[0], VIDEO_MAIN + b"FAIL timeout\n", STAMP + b"10076 42 43 E MidWebVideo: FAIL\n",
                    STAMP + b"10075 182 182 I MidWebCanvas: drawn=true\n",
                    b"am_anr  : [0,182,org.mid4x10.webprobe,", b"am_crash: [182,0,org.mid4x10.webprobe,",
                    VIDEO_CREATE.replace(b".VIDEO,", b".OTHER,"), LAUNCH.replace(b"10075", b"110075")):
            self.assertFalse(passed(VIDEO + row, video=True))
        self.assertTrue(passed(VIDEO + b"am_anr: [0,182,org.mid4x10.webprobe.other,", video=True))

    def test_video_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            start, end = Path(temp) / "start", Path(temp) / "end"
            start.write_bytes(b"private-sentinel\n" + b"".join(VIDEO_ROWS[:5]))
            end.write_bytes(b"".join(VIDEO_ROWS[5:]))
            script = Path(__file__).with_name("check_webview_probe.py")
            for files, code in (((start, end), 0), ((end, start), 2)):
                result = subprocess.run([sys.executable, "-B", script, "--video", *files], capture_output=True)
                self.assertEqual(result.returncode, code)
                self.assertNotIn(b"private-sentinel", result.stdout + result.stderr)
                if code == 0:
                    self.assertEqual(result.stdout, b"PASS VP9_WEBM_CANVAS\n")


REPEAT_ROWS = VIDEO_ROWS[:5] + [VIDEO_MAIN + msg + b"\n" for msg in (
    b"PROVIDER com.android.webview", b"DOCUMENT 1", b"VP9_READY", b"FRAME_FIRST",
    b"TIME_ADVANCED", b"FRAME_LAST", b"ENDED", b"CLOSED 1", b"REOPEN 2",
    b"PROVIDER com.android.webview", b"DOCUMENT 2", b"VP9_READY", b"FRAME_FIRST",
    b"TIME_ADVANCED", b"FRAME_LAST", b"ENDED", b"PASS VP9_WEBM_CANVAS_REPEAT")]
REPEAT = b"".join(REPEAT_ROWS)


class RepeatVideoTest(unittest.TestCase):
    def test_exact_repeat(self):
        self.assertTrue(passed(REPEAT, video_repeat=True))
        self.assertFalse(passed(VIDEO, video_repeat=True))
        self.assertFalse(passed(REPEAT, video=True))
        self.assertFalse(passed(REPEAT))
        for index, row in enumerate(REPEAT_ROWS):
            prefix, suffix = REPEAT_ROWS[:index], REPEAT_ROWS[index + 1:]
            self.assertFalse(passed(b"".join(prefix + suffix), video_repeat=True))
            self.assertFalse(passed(b"".join(prefix + [row, row] + suffix), video_repeat=True))
            if suffix:
                swapped = prefix + [suffix[0], row] + suffix[1:]
                self.assertFalse(passed(b"".join(swapped), video_repeat=True))

    def test_reopen_same_app(self):
        first, second = REPEAT.split(b"CLOSED 1\n")
        first += b"CLOSED 1\n"
        for extra in (LAUNCH, VIDEO_CREATE, VIDEO_MAIN + b"FAIL renderer\n",
                      STAMP + b"1000 98 99 I am_proc_died: [0,182,org.mid4x10.webprobe,0,10]\n",
                      STAMP + b"10075 182 182 I wm_on_destroy_called: "
                      b"[42,org.mid4x10.webprobe.Probe,performDestroy,1234]\n"):
            self.assertFalse(passed(first + extra + second, video_repeat=True))
        for old, new in ((b"DOCUMENT 2", b"DOCUMENT 1"), (b"182 182", b"183 183"),
                         (b"182 182", b"182 183"), (b"10075", b"10076"),
                         (b"MidWebVideo", b"MidWebProbe"), (b"ENDED", b"FAIL end")):
            self.assertFalse(passed(first + second.replace(old, new), video_repeat=True))
        renderer = STAMP + b"1000 98 99 I am_proc_died: [0,183,com.android.webview:sandboxed_process1,0,10]\n"
        self.assertTrue(passed(first + renderer + second, video_repeat=True))

    def test_repeat_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "repeat"
            path.write_bytes(REPEAT)
            script = Path(__file__).with_name("check_webview_probe.py")
            result = subprocess.run([sys.executable, "-B", script, "--video-repeat", path],
                                    capture_output=True, check=True)
            self.assertEqual(result.stdout, b"PASS VP9_WEBM_CANVAS_REPEAT\n")


WINDOW_ROWS = VIDEO_ROWS[:4] + [VIDEO_MAIN + msg + b"\n" for msg in (
    b"START", b"PROVIDER com.android.webview", b"VP9_READY", b"FRAME_FIRST", b"WINDOW_FIRST",
    b"TIME_ADVANCED", b"FRAME_LAST", b"ENDED", b"WINDOW_LAST", b"PASS VP9_WEBM_WINDOW")]
WINDOW = b"".join(WINDOW_ROWS)


def frame_window_trace():
    callback = STAMP + b"10075 182 182 I MidVideoDiag: FRAME_CALLBACK\n"
    first = STAMP + b"10075 182 182 I MidWebPixels: committed=first\n"
    last = first.replace(b"first", b"last")
    trace = WINDOW.replace(WINDOW_ROWS[6], callback + WINDOW_ROWS[6]).replace(
        WINDOW_ROWS[8], first + WINDOW_ROWS[8]).replace(WINDOW_ROWS[12], last + WINDOW_ROWS[12])
    return trace, callback, first, last


class WindowVideoTest(unittest.TestCase):
    def test_exact_window(self):
        self.assertTrue(video_passed(WINDOW, window=True))
        self.assertTrue(passed(WINDOW, video_window=True))
        for row in WINDOW_ROWS:
            self.assertFalse(passed(WINDOW.replace(row, b""), video_window=True))
            self.assertFalse(passed(WINDOW.replace(row, row + row), video_window=True))
        for a, b in zip(WINDOW_ROWS, WINDOW_ROWS[1:]):
            self.assertFalse(passed(WINDOW.replace(a + b, b + a), video_window=True))
        for old, new in ((b"WINDOW_FIRST", b"FAIL pixels"), (b".VIDEO,", b".WINDOW,"),
                         (b"182 182 I MidWebVideo: WINDOW_LAST", b"182 189 I MidWebVideo: WINDOW_LAST"),
                         (b"MidWebVideo: WINDOW_FIRST", b"MidWebCanvas: WINDOW_FIRST"),
                         (b"PASS VP9_WEBM_WINDOW", b"PASS VP9_WEBM_CANVAS")):
            self.assertFalse(passed(WINDOW.replace(old, new), video_window=True))

    def test_distinct_modes(self):
        for log in (LOG, VIDEO, REPEAT, VIDEO.replace(b"CANVAS", b"WINDOW")):
            self.assertFalse(passed(log, video_window=True))
        self.assertFalse(passed(WINDOW))
        self.assertFalse(passed(WINDOW, video=True))
        self.assertFalse(passed(WINDOW, video_repeat=True))
        for log in (VIDEO, REPEAT, WINDOW):
            self.assertFalse(video_passed(log, repeat=True, window=True))
            self.assertFalse(passed(log, video=True, video_repeat=True))
            self.assertFalse(passed(log, video=True, video_window=True))
            self.assertFalse(passed(log, video_repeat=True, video_window=True))

    def test_opus_requires_media_activity_and_decode(self):
        trace, callback, first, last = frame_window_trace()
        diag = STAMP + b"10075 182 182 I MidVideoDiag: "
        proof = diag + b"HTTP_206_COMPLETE\n"
        active = diag + b"OPUS_MEDIA_ACTIVE\n"
        decoded = diag + b"OPUS_DECODED\n"
        local = trace.replace(callback, b"")
        http = local.replace(WINDOW_ROWS[-1], proof + WINDOW_ROWS[-1])
        valid = http.replace(last, active + last).replace(proof, proof + decoded)
        self.assertTrue(passed(valid, video_window_opus=True))
        remote = valid.replace(b"HTTP_206_COMPLETE", b"HTTP_PEER_PLAYED")
        self.assertTrue(video_passed(remote, peer=True))
        wait = diag + b"PEER_WAIT_PLAYING\n"
        ready = VIDEO_MAIN + b"VP9_READY\n"
        for failure in (b"binding", b"lost", b"link changed"):
            failed = remote.replace(ready, VIDEO_MAIN + b"FAIL Wi-Fi " + failure + b"\n" + ready)
            self.assertFalse(video_passed(failed, peer=True))
        playing = remote.replace(ready, wait + ready)
        self.assertTrue(video_passed(playing, peer=True, peer_play_first=True))
        for bad in (remote, remote + wait, wait + remote, playing + wait,
                    playing.replace(wait, wait.replace(b"182 182", b"182 193")),
                    playing.replace(wait, wait.replace(b"10075", b"10076"))):
            self.assertFalse(video_passed(bad, peer=True, peer_play_first=True))
        self.assertFalse(video_passed(valid.replace(ready, wait + ready), peer_play_first=True))
        partial = diag.replace(b"182 182", b"182 193") + b"PEER_RANGE_EBML\n"
        self.assertTrue(video_passed(partial + remote, peer=True))
        self.assertFalse(video_passed(partial + remote.replace(b"HTTP_PEER_PLAYED", b"PEER_REQUEST"), peer=True))
        self.assertFalse(video_passed(valid, peer=True))
        self.assertFalse(passed(remote, video_window_opus=True))
        for marker in (active, decoded, last):
            self.assertFalse(video_passed(remote.replace(marker, b""), peer=True))
        self.assertTrue(passed(valid, video_window_http=True))
        for bad in (http, valid + active, valid.replace(proof, b""), valid.replace(decoded, b""),
                    valid.replace(active, b""), valid.replace(active, active.replace(b"182", b"192")),
                    valid.replace(decoded, decoded.replace(b"10075", b"10076")),
                    valid.replace(proof + decoded, decoded + proof),
                    valid.replace(active, b"").replace(first, active + first)):
            self.assertFalse(passed(bad, video_window_opus=True))
        with patch("android.build_webview_probe.video_fixture", return_value={}) as fixture, \
                patch("android.build_webview_probe.build_fixture") as package:
            build(None, None, None, video_window_opus=True)
            fixture.assert_called_once_with(srgb=True, opus=True)
            self.assertEqual(package.call_args.args[-1], {name + ".marker": b"1" for name in
                                                         ("window", "video", "viewport", "http", "opus")})

    @unittest.skipUnless(shutil.which("javac") and shutil.which("java"), "requires JDK")
    def test_peer_network_lifecycle(self):
        src = (Path(__file__).parent / "ram/webview_probe/Probe.java").read_text()
        body = src[src.index("    private ConnectivityManager peerManager;"):
                   src.index("    // Independent transport diagnostic.")]
        harness = """
import java.util.List;

class LinkTest {
    record Network(int id) {}
    record LinkAddress(int getPrefixLength, String getHostAddress) {
        LinkAddress getAddress() { return this; }
    }
    record LinkProperties(String getInterfaceName, String getHttpProxy,
                          List<LinkAddress> getLinkAddresses) {}
    static class NetworkCapabilities { static final int TRANSPORT_WIFI = 1; }
    static class NetworkRequest {
        static class Builder {
            boolean wifi;
            Builder addTransportType(int t) { wifi = t == 1; return this; }
            NetworkRequest build() { assert wifi; return new NetworkRequest(); }
        }
    }
    static class ConnectivityManager {
        static class NetworkCallback {
            public void onLinkPropertiesChanged(Network n, LinkProperties p) {}
            public void onLost(Network n) {}
        }
        NetworkCallback observer;
        boolean reject, deny;
        int binds, releases;
        void registerNetworkCallback(NetworkRequest r, NetworkCallback c, Handler h) {
            if (deny) throw new SecurityException();
            assert observer == null;
            observer = c;
        }
        void unregisterNetworkCallback(NetworkCallback c) {
            assert observer == c;
            observer = null;
        }
        boolean bindProcessToNetwork(Network n) {
            if (n == null) { releases++; return true; }
            binds++;
            return !reject;
        }
    }
    static class Handler {
        Runnable pending;
        void postDelayed(Runnable r, int delay) { assert delay == 60000; pending = r; }
        void removeCallbacks(Runnable r) { assert pending == r; pending = null; }
    }
    static class Thread {
        Runnable r;
        Thread(Runnable action, String name) { r = action; }
        void start() { r.run(); }
    }
    final Handler main = new Handler();
    final ConnectivityManager manager = new ConnectivityManager();
    ConnectivityManager getSystemService(Class<?> type) { return manager; }
    int probes, pages;
    boolean done;
    String result;
    void probeRange(Network n) { assert boundPeer.equals(n); probes++; }
    void openPage() { pages++; }
    void end(String reason) { assert !done; done = true; result = reason; }
""" + body + """
    public static void main(String[] args) {
        Network a = new Network(100), b = new Network(101);
        var address = List.of(new LinkAddress(24, "192.0.2.2"));
        var ready = new LinkProperties("wlan0", null, address);
        var pending = new LinkProperties("wlan0", null, List.of());
        for (boolean loss : new boolean[]{true, false}) {
            var t = new LinkTest();
            t.waitForPeer();
            var cb = t.manager.observer;
            for (var p : List.of(pending, new LinkProperties("wlan1", null, address),
                    new LinkProperties("wlan0", "proxy", address),
                    new LinkProperties("wlan0", null, List.of(new LinkAddress(16, "192.0.2.2"))),
                    new LinkProperties("wlan0", null, List.of(new LinkAddress(24, "192.0.2.3")))))
                cb.onLinkPropertiesChanged(a, p);
            assert t.manager.binds == 0 && t.pages == 0;
            t.manager.reject = true;
            cb.onLinkPropertiesChanged(a, ready);
            cb.onLost(a);
            assert !t.done && t.main.pending != null && t.probes == 0;
            t.manager.reject = false;
            cb.onLinkPropertiesChanged(b, ready);
            cb.onLinkPropertiesChanged(b, ready);
            cb.onLinkPropertiesChanged(a, ready);
            cb.onLost(a);
            assert !t.done && t.manager.binds == 2 && t.probes == 1 && t.pages == 1;
            assert t.main.pending == null;
            if (loss) cb.onLost(new Network(101));
            else cb.onLinkPropertiesChanged(b, pending);
            assert t.result.equals(loss ? "FAIL Wi-Fi lost" : "FAIL Wi-Fi link changed");
            t.releasePeer();
            t.releasePeer();
            cb.onLinkPropertiesChanged(b, ready);
            assert t.pages == 1 && t.manager.observer == null && t.manager.releases == 1;
        }
        LinkTest t = new LinkTest();
        t.waitForPeer();
        t.main.pending.run();
        t.manager.observer.onLinkPropertiesChanged(a, ready);
        t.releasePeer();
        assert t.result.equals("FAIL Wi-Fi binding") && t.pages == 0 && t.manager.releases == 0;
        t = new LinkTest();
        t.manager.deny = true;
        t.waitForPeer();
        assert t.result.equals("FAIL Wi-Fi binding") && t.main.pending == null;
    }
}
"""
        with tempfile.TemporaryDirectory() as work:
            (Path(work) / "LinkTest.java").write_text(harness)
            subprocess.run(["javac", "LinkTest.java"], cwd=work, check=True)
            subprocess.run(["java", "-ea", "LinkTest"], cwd=work, check=True, timeout=10)

    @unittest.skipUnless(shutil.which("javac") and shutil.which("java"), "requires JDK")
    def test_peer_range_diagnostic(self):
        src = (Path(__file__).parent / "ram/webview_probe/Probe.java").read_text()
        body = src[src.index("    private static void probeRange"):src.index("    private void startServer")]
        harness = """
import java.net.*;
import java.io.*;

class RangeTest {
    static final String DIAG = "MidVideoDiag", PEER = "http://192.0.2.3:18081/";
    static String tags;
    static class Log {
        static void i(String tag, String message) { tags += " " + message; }
    }
    static class Network extends HttpURLConnection {
        String range = "bytes 0-3/8192", length = "4";
        byte[] body = {26, 69, -33, -93};
        boolean closed;
        Network() { super(null); }
        public void connect() {}
        public void disconnect() { closed = true; }
        public boolean usingProxy() { return false; }
        HttpURLConnection openConnection(URL u, Proxy proxy) {
            if (proxy != Proxy.NO_PROXY || !u.toString().equals(PEER + "fixture.webm"))
                throw new AssertionError();
            return this;
        }
        public int getResponseCode() {
            if (getUseCaches() || getInstanceFollowRedirects() || getConnectTimeout() <= 0
                    || getReadTimeout() <= 0 || !"bytes=0-3".equals(getRequestProperty("Range"))
                    || !"identity".equals(getRequestProperty("Accept-Encoding")))
                throw new AssertionError();
            return responseCode;
        }
        public String getHeaderField(String key) {
            if ("Content-Length".equals(key)) return length;
            if ("Content-Range".equals(key)) return range;
            return null;
        }
        public String getContentType() { return "video/webm"; }
        public InputStream getInputStream() throws IOException {
            if (body == null) throw new IOException();
            return new ByteArrayInputStream(body);
        }
        void check(int status, String expected) {
            responseCode = status;
            closed = false;
            tags = "";
            probeRange(this);
            if (!closed || !tags.equals(" PEER_RANGE_START PEER_RANGE_" + expected))
                throw new AssertionError(tags);
        }
    }
    public static void main(String[] args) {
        Network n = new Network();
        n.check(206, "EBML");
        n.check(200, "STATUS");
        n.check(302, "STATUS");
        n.range = "bytes 1-4/8192"; n.check(206, "HEADERS");
        n.range = "bytes 0-3/8191"; n.check(206, "HEADERS");
        n.range = "bytes 0-3/65537"; n.check(206, "HEADERS");
        n.range = "bytes 0-3/65536"; n.check(206, "EBML");
        n.length = "5"; n.check(206, "HEADERS");
        n.length = "4";
        n.body = new byte[]{26, 69, -33, -93, 0}; n.check(206, "BODY");
        n.body = new byte[]{26, 69, -33}; n.check(206, "BODY");
        n.body = new byte[]{26, 69, -33, 0}; n.check(206, "BODY");
        n.body = null; n.check(206, "ERROR");
    }
""" + body + "}"
        with tempfile.TemporaryDirectory() as work:
            (Path(work) / "RangeTest.java").write_text(harness)
            subprocess.run(["javac", "RangeTest.java"], cwd=work, check=True)
            subprocess.run(["java", "RangeTest"], cwd=work, check=True, timeout=10)

    def test_peer_apk_excludes_local_movie(self):
        with patch("android.build_webview_probe.video_fixture") as fixture, patch(
                "android.build_webview_probe.build_fixture") as package:
            build(None, None, None, video_window_peer=True)
            fixture.assert_not_called()
            assets = package.call_args.args[-1]
            self.assertTrue(assets["video.js"])
            self.assertEqual(set(assets), {"video.js", "peer.marker", "opus.marker", "video.marker",
                                           "window.marker", "viewport.marker", "http.marker"})

    def test_http_requires_delivery_and_both_commits(self):
        trace, callback, first, last = frame_window_trace()
        local = trace.replace(callback, b"")
        proof = STAMP + b"10075 182 182 I MidVideoDiag: HTTP_206_COMPLETE\n"
        valid = local.replace(WINDOW_ROWS[-1], proof + WINDOW_ROWS[-1])
        self.assertTrue(passed(valid, video_window_http=True))
        self.assertTrue(passed(valid, video_window=True))
        for bad in (local, local + proof, valid + proof, valid.replace(first, b""),
                    valid.replace(last, b""), valid.replace(proof, proof.replace(b"182", b"183")),
                    valid.replace(b"206", b"200"), valid.replace(proof, callback + proof)):
            self.assertFalse(passed(bad, video_window_http=True))
        with patch("android.build_webview_probe.video_fixture", return_value={}) as fixture, \
                patch("android.build_webview_probe.build_fixture") as package:
            build(None, None, None, video_window_http=True)
            fixture.assert_called_once_with(srgb=True)
            self.assertEqual(package.call_args.args[-1], {name + ".marker": b"1" for name in
                                                         ("window", "video", "viewport", "http")})

    def test_explicit_srgb_keeps_viewport_profile(self):
        with patch("android.build_webview_probe.video_fixture", return_value={}) as fixture, \
                patch("android.build_webview_probe.build_fixture") as package:
            build(None, None, None, video_window_srgb=True)
            fixture.assert_called_once_with(srgb=True)
            self.assertEqual(package.call_args.args[-1], {"window.marker": b"1", "video.marker": b"1",
                                                        "viewport.marker": b"1"})
        for other in ("video_window_control", "video_window_software", "video_repeat",
                      "video_window_frame", "video_window_play"):
            with self.assertRaises(ValueError):
                build(None, None, None, video_window_srgb=True, **{other: True})

    def test_control_is_opt_in(self):
        with patch("android.build_webview_probe.video_fixture", side_effect=dict), \
                patch("android.build_webview_probe.build_fixture") as package:
            for options, markers in (
                    (dict(video_window_control=True), {"video", "window", "control"}),
                    (dict(video_window_frame=True), {"video", "window", "frame"}),
                    (dict(video_window_viewport=True), {"video", "window", "viewport"}),
                    (dict(video_window_play=True), {"video", "window", "play"}),
                    (dict(video_window_software=True), {"video", "window", "software"}),
                    (dict(video_window=True), {"video", "window"}),
                    (dict(video_repeat=True), {"video", "repeat"}),
                    (dict(video_debug=True), {"video"}),
                    (dict(video=True), set())):
                build(None, None, None, **options)
                self.assertEqual(package.call_args.args[-1], {m + ".marker": b"1" for m in markers})
            with self.assertRaisesRegex(ValueError, "single playback"):
                build(None, None, None, video_repeat=True, video_window_control=True)

            with self.assertRaisesRegex(ValueError, "separate profiles"):
                build(None, None, None, video_window_software=True, video_window_control=True)

        for other in ("video_window_control", "video_window_software", "video_repeat",
                      "video_window_frame", "video_window_play"):
            with self.assertRaises(ValueError):
                build(None, None, None, video_window_viewport=True, **{other: True})
        for other in ("video_window_control", "video_window_software", "video_repeat"):
            with self.assertRaises(ValueError):
                build(None, None, None, video_window_play=True, **{other: True})
            with self.assertRaises(ValueError):
                build(None, None, None, video_window_frame=True, **{other: True})
        with self.assertRaises(ValueError):
            build(None, None, None, video_window_frame=True, video_window_play=True)

    def test_frame_callback(self):
        trace, callback, first, last = frame_window_trace()
        self.assertTrue(passed(trace, video_window_frame=True))
        self.assertTrue(video_passed(trace, window=True))
        self.assertFalse(passed(trace, video_window_frame=True, video_window_software=True))
        for row in (callback, first, last):
            self.assertFalse(passed(trace.replace(row, b""), video_window_frame=True))
        for bad in (callback * 2, callback.replace(b"182 182", b"182 183"),
                    callback.replace(b"10075", b"10076"), callback.replace(b" I ", b" W "),
                    first.replace(b"committed=first", b"layer=software") + callback):
            self.assertFalse(passed(trace.replace(callback, bad), video_window_frame=True))
        for index in (4, 8):
            late = trace.replace(callback, b"").replace(WINDOW_ROWS[index], callback + WINDOW_ROWS[index])
            self.assertFalse(passed(late, video_window_frame=True))
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "window"
            path.write_bytes(trace)
            script = Path(__file__).with_name("check_webview_probe.py")
            cmd = [sys.executable, "-B", script, "--video-window-frame", path]
            result = subprocess.run(cmd, capture_output=True, check=True)
            self.assertEqual(result.stdout, b"PASS VP9_WEBM_WINDOW frame callback\n")
            path.write_bytes(WINDOW)
            self.assertEqual(subprocess.run(cmd, capture_output=True).returncode, 2)

    def test_software_video_layer(self):
        layer = STAMP + b"10075 182 182 I MidWebPixels: layer=software\n"
        first = STAMP + b"10075 182 182 I MidWebPixels: committed=first\n"
        last = first.replace(b"first", b"last")
        trace = WINDOW.replace(WINDOW_ROWS[8], layer + first + WINDOW_ROWS[8]).replace(
            WINDOW_ROWS[12], last + WINDOW_ROWS[12])
        self.assertTrue(passed(trace, video_window_software=True))
        self.assertTrue(video_passed(trace, window=True))
        self.assertFalse(passed(trace, video_repeat=True, video_window_software=True))
        for bad in (b"", layer * 2, layer.replace(b"182 182", b"182 183"),
                    layer.replace(b"software", b"hardware"), layer.replace(b"10075", b"10076")):
            self.assertFalse(passed(trace.replace(layer, bad), video_window_software=True))
        for row in (first, last, WINDOW_ROWS[8], WINDOW_ROWS[12]):
            self.assertFalse(passed(trace.replace(row, b""), video_window_software=True))
        self.assertFalse(passed(trace.replace(layer + first, first + layer), video_window_software=True))

    def test_window_commit_order(self):
        first = STAMP + b"10075 182 182 I MidWebPixels: committed=first\n"
        last = first.replace(b"first", b"last")
        trace = WINDOW.replace(WINDOW_ROWS[8], first + WINDOW_ROWS[8]).replace(
            WINDOW_ROWS[12], last + WINDOW_ROWS[12])
        self.assertTrue(video_passed(trace, window=True))
        for row in (first, last):
            for replacement in (b"", row * 2, row.replace(b"182 182", b"182 183")):
                self.assertFalse(video_passed(trace.replace(row, replacement), window=True))
            self.assertFalse(video_passed(trace.replace(row, b"") + row, window=True))
        self.assertFalse(video_passed(trace.replace(WINDOW_ROWS[8], b""), window=True))

    def test_control_never_proves_playback(self):
        for result in (b"MATCH", b"MISMATCH", b"VIDEO_MATCH", b"VIDEO_BOUNDS", b"CANVAS_BOUNDS"):
            trace = (b"".join(WINDOW_ROWS[:8]) + STAMP + b"10075 182 182 I MidWebPixels: control="
                     + result + b"\n" + VIDEO_MAIN + b"FAIL window control\n")
            self.assertFalse(video_passed(trace, window=True))
            self.assertFalse(video_passed(trace))
            self.assertFalse(video_passed(trace, repeat=True))
            control = STAMP + b"10075 182 182 I MidWebPixels: control=" + result + b"\n"
            self.assertFalse(video_passed(WINDOW + control, window=True))
        retry = STAMP + b"10075 182 182 I MidWebPixels: first=UNKNOWN\n"
        self.assertTrue(video_passed(WINDOW.replace(WINDOW_ROWS[8], retry + WINDOW_ROWS[8]), window=True))

    def test_window_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "window"
            path.write_bytes(WINDOW)
            script = Path(__file__).with_name("check_webview_probe.py")
            cmd = [sys.executable, "-B", script, "--video-window"]
            result = subprocess.run([*cmd, path], capture_output=True, check=True)
            self.assertEqual(result.stdout, b"PASS VP9_WEBM_WINDOW\n")
            software = [sys.executable, "-B", script, "--video-window-software", path]
            self.assertEqual(subprocess.run(software, capture_output=True).returncode, 2)
            line = STAMP + b"10075 182 182 I MidWebPixels: "
            path.write_bytes(WINDOW.replace(WINDOW_ROWS[8], line + b"layer=software\n" +
                                             line + b"committed=first\n" + WINDOW_ROWS[8]).replace(
                WINDOW_ROWS[12], line + b"committed=last\n" + WINDOW_ROWS[12]))
            result = subprocess.run(software, capture_output=True, check=True)
            self.assertEqual(result.stdout, b"PASS VP9_WEBM_WINDOW software layer\n")
            for flag in ("--video", "--video-repeat", "--video-window-software"):
                result = subprocess.run([*cmd, flag, path], capture_output=True)
                self.assertEqual(result.returncode, 2)
                self.assertIn(b"not allowed", result.stderr)
