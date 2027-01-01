"""Match Settings launches across both VM logcat streams."""
import unittest

from settings_launch import measure

START = b"[0,1300,1000,com.android.settings,top-activity,{com.android.settings/com.android.settings.FallbackHome}]"
BOUND = b"[0,1300,com.android.settings]"
LOG = b"""I/artd    (  840): GetBestInfo: odex next to the dex file (/system/system_ext/priv-app/Settings/oat/arm/Settings.odex) is kOatUpToDate with filter 'speed' executable 'false'
I/boot_progress_ams_ready(  598): 320144
I/am_proc_start(  598): %s
  330.000   598   695 I am_proc_start: %s
I/am_proc_bound(  598): %s
  331.004   598  1104 I am_proc_bound: %s
I/wm_restart_activity(  598): [0,123,3,com.android.settings/.FallbackHome]
I/wm_on_top_resumed_gained_called( 1300): [123,com.android.settings.FallbackHome,resume]
I/wm_activity_launch_time(  598): [0,123,com.android.settings/.FallbackHome,43742]
I/UserController(  598): Finished processing BOOT_COMPLETED for u0
""" % (START, START, BOUND, BOUND)


class SettingsLaunchTest(unittest.TestCase):
    def test_artifact_and_launch(self):
        for compiler in (b"speed", b"verify"):
            log = LOG.replace(b"speed", compiler).replace(b"\n", b"\r\n")
            self.assertEqual(measure(log), (compiler.decode(), 43742, [("FallbackHome", 1004)], True))
            self.assertFalse(measure(log.split(b"I/UserController")[0])[-1])

    def test_post_boot_art(self):
        dump = (b"MID-art-start\n  path: /system/system_ext/priv-app/Settings/Settings.apk\n"
                b"    arm: [status=speed] [reason=prebuilt] [primary-abi]\nMID-art-ok\nMID-art-end\n")
        self.assertEqual(measure(LOG + dump, art_dump=True), measure(LOG))
        for bad in (dump + LOG, LOG, LOG + dump * 2, LOG + dump.replace(b"speed", b"verify"),
                    LOG + dump.replace(b"Settings.apk", b"Other.apk"), LOG + dump.replace(b"ok", b"error")):
            with self.assertRaises(ValueError):
                measure(bad, art_dump=True)

    def test_incomplete_or_conflicting_records(self):
        for bad in (LOG + LOG, LOG.replace(b"331.004", b"329.999"), LOG.replace(b"598  1104", b"588  1104"),
                    LOG.replace(BOUND, b"[0,1301,com.android.settings]"),
                    LOG.replace(b"kOatUpToDate", b"kOatDexOutOfDate"),
                    LOG + LOG.splitlines()[0].replace(b"speed", b"verify"),
                    LOG.replace(b"330.000", b"missing"), LOG.replace(b"331.004", b"missing"),
                    LOG + b"I/am_proc_start(  598): " + START + b"\n",
                    LOG.replace(b"  331.004", b"330.789 598 111 I am_proc_died: [0,1300,com.android.settings,0,1]\n  331.004")):
            with self.assertRaises(ValueError):
                measure(bad)
