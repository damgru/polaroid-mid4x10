"""Exercise the VM mixer counters without Android or captured samples."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


@unittest.skipUnless(shutil.which("c++"), "requires a C++ compiler")
class MixerFeedTest(unittest.TestCase):
    def test_decisions_by_output_cursor(self):
        harness = r"""
#include "MidFeed.h"
#include <cassert>

int main() {
    MidFeed feed;
    feed.observe(0, 9, 48000, 4462, 4462, true);
    feed.observe(44099, 9, 48000, 2000, 4462, true);
    feed.observe(44100, 9, 48000, 0, 4462, false);
    feed.observe(44100, 9, 48000, 900, 4462, false);
    feed.observe(264599, 9, 48000, 8000, 4462, true);
    feed.observe(264600, 10, 44100, 0, 4462, false);
    assert(feed.port == 9 && feed.rate == 48000);
    assert(feed.buckets[0].mixed == 2 && feed.buckets[0].shortMix == 1);
    assert(feed.buckets[0].empty == 0 && feed.buckets[0].partial == 0);
    assert(feed.buckets[1].empty == 1 && feed.buckets[1].partial == 1);
    assert(feed.buckets[1].mixed == 0 && feed.buckets[1].shortMix == 0);
    assert(feed.buckets[5].mixed == 1 && feed.buckets[5].shortMix == 0);
    for (int fault = 0; fault < 4; ++fault) {
        MidFeed changed = feed;
        changed.observe(90000, fault == 0 ? 10 : fault == 1 ? 0 : 9,
                        fault == 2 ? 44100 : fault == 3 ? 0 : 48000, 1, 1, true);
        changed.observe(95000, 9, 48000, 1, 1, true);
        assert(changed.port == -1);
        changed = MidFeed{};
        assert(changed.port == 0 && changed.rate == 0 && changed.buckets[0].mixed == 0);
    }
}
"""
        with tempfile.TemporaryDirectory() as work:
            exe = Path(work) / "feed"
            subprocess.run(["c++", "-std=c++17", "-Wall", "-Wextra", "-Werror", "-O2",
                            "-I", Path(__file__).parent / "android", "-x", "c++", "-", "-o", exe],
                           input=harness, text=True, check=True)
            subprocess.run([exe], check=True)
