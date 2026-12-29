"""Private replay and synthetic cross-thread controls for download ANRs."""
import os
from pathlib import Path
import unittest

from check_download_anr import Missing, evidence


TRACE = """Subject: ContentProvider not responding
proc 42
context binder
  thread 51: l 11
    incoming transaction 7: 00000000 from 3:6 to 42:51 code 3 flags 10 pri 0 elapsed 111ms
----- pid 42 at time -----
Cmd line: android.process.media
ABI: 'arm'
"binder:42_a" prio=5 tid=2 Runnable
  | sysTid=51 nice=0
  | state=R schedstat=( 62000000 321000000 4 )
  at android.util.MemoryIntArray$1.createFromParcel(test)
  at android.provider.Settings$NameValueCache.getStringForUser(test)
  at android.app.DownloadManager.getRecommendedMaxBytesOverMobile(test)
  at com.android.providers.downloads.DownloadInfo.getRequiredNetworkType(test)
  at com.android.providers.downloads.Helpers.scheduleJob(test)
  at com.android.providers.downloads.DownloadProvider.insert(test)
  at android.content.ContentProviderNative.onTransact(test)

----- end 42 -----
----- dumping ended at 200
"""


class DownloadAnrTest(unittest.TestCase):
    def test_insert(self):
        self.assertEqual(evidence(TRACE), (111, 62, 321))

    def test_mismatch(self):
        for old, new in (("42:51", "42:52"), ("thread 51", "thread 50"),
                         ("code 3", "code d"), ("flags 10", "flags 11"),
                         ("Runnable", "Blocked"), ("'arm'", "'arm64'"),
                         ("ContentProvider not responding", "Broadcast"),
                         ("sysTid=51", "sysTid=60"), ("schedstat", "other"),
                         ("scheduleJob", "cancelJob"), ("end 42", "end 43"),
                         ("dumping ended", "truncated"),
                         ("  at com.android.providers.downloads.Helpers",
                          '"other" tid=3\n  at com.android.providers.downloads.Helpers')):
            with self.subTest(old=old), self.assertRaises(Missing):
                evidence(TRACE.replace(old, new))
        with self.assertRaises(Missing):
            evidence(TRACE + TRACE)

    @unittest.skipUnless(os.environ.get("DW_DOWNLOAD_ANR"), "private ARMv7 provider ANR")
    def test_dual(self):
        trace = Path(os.environ["DW_DOWNLOAD_ANR"]).read_text()
        self.assertEqual(evidence(trace), (13678, 852, 18264))
