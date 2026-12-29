"""Replay callback ordering without a guest, using the Android probe methods."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from android.build_webview_probe import SOURCE


@unittest.skipUnless(shutil.which("javac") and shutil.which("java"), "requires JDK")
class PlaybackTest(unittest.TestCase):
    def test_media_before_inactive_and_destruction(self):
        src = (SOURCE / "Probe.java").read_text()
        listener = src[src.index("    private void reportMediaActive()"):src.index("    private Loopback server;")]
        harness = """
import java.util.*;
class Probe {
    static final String DIAG = "MidVideoDiag";
    static final class AudioAttributes {
        static final int USAGE_MEDIA = 1;
        final int usage;
        AudioAttributes(int value) { usage = value; }
        int getUsage() { return usage; }
    }
    static final class AudioPlaybackConfiguration {
        final AudioAttributes attributes;
        AudioPlaybackConfiguration(int value) { attributes = new AudioAttributes(value); }
        AudioAttributes getAudioAttributes() { return attributes; }
    }
    static class AudioManager {
        abstract static class AudioPlaybackCallback {
            public abstract void onPlaybackConfigChanged(List<AudioPlaybackConfiguration> configs);
        }
    }
    static class Log {
        static int count;
        static void i(String tag, String message) {
            if (!tag.equals(DIAG) || !message.equals("OPUS_MEDIA_ACTIVE")) throw new AssertionError();
            ++count;
        }
    }
    static class Queue extends ArrayDeque<Runnable> {
        void post(Runnable action) { add(action); }
        void drain() { while (!isEmpty()) remove().run(); }
    }
    final Queue main = new Queue();
    boolean done, mediaActive;
    int reported = 2;
""" + listener + """
    void notifyUsage(int usage) {
        playback.onPlaybackConfigChanged(Collections.singletonList(new AudioPlaybackConfiguration(usage)));
    }
    public static void main(String[] args) {
        Probe p = new Probe();
        p.notifyUsage(4);
        p.main.drain();
        if (p.mediaActive || Log.count != 0) throw new AssertionError();
        p.notifyUsage(1);
        p.notifyUsage(1);
        p.playback.onPlaybackConfigChanged(Collections.emptyList());
        if (p.mediaActive || Log.count != 0) throw new AssertionError();
        p.main.drain();
        if (!p.mediaActive || Log.count != 1) throw new AssertionError();
        Probe interrupted = new Probe();
        interrupted.notifyUsage(1);
        interrupted.done = true;
        interrupted.main.drain();
        if (interrupted.mediaActive || Log.count != 1) throw new AssertionError();
    }
}
"""
        with tempfile.TemporaryDirectory() as work:
            (Path(work) / "Probe.java").write_text(harness)
            subprocess.run(["javac", "Probe.java"], cwd=work, check=True)
            subprocess.run(["java", "Probe"], cwd=work, check=True)
