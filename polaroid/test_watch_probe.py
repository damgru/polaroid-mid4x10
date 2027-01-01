import contextlib
import io
import os
import pty
import select
import termios
import unittest
from unittest.mock import patch

import watch_probe as w


class WatchTest(unittest.TestCase):
    def run_trace(self, events, data, **mode):
        with patch.object(w, "identity", side_effect=events), \
             patch.object(w, "open_console", return_value=(42, [])), \
             patch.object(w.os, "read", side_effect=data), \
             patch.object(w, "close_console") as close, \
             patch.object(w.time, "sleep"), \
             contextlib.redirect_stdout(io.StringIO()) as output:
            result = w.watch(None, 1, **mode)
        self.output = output.getvalue()
        close.assert_called_with((42, []))
        return result

    def test_fragmented_report_then_stock(self):
        self.assertEqual(self.run_trace(
            [w.STOCK, None, w.PROBE, w.PROBE, None, w.STOCK],
            [w.OK[:12], w.OK[12:] + b"\r\n"]), 0)

    def test_enumeration_is_not_proof(self):
        self.assertEqual(self.run_trace([w.PROBE, w.STOCK], [BlockingIOError()]), 1)

    def test_failure_wins(self):
        self.assertEqual(self.run_trace([w.PROBE, w.PROBE, w.STOCK], [w.OK + b"\n", w.FAIL]), 1)

    def test_reconnect_cannot_reuse_old_report(self):
        self.assertEqual(self.run_trace(
            [w.PROBE, None, w.PROBE, w.STOCK], [w.OK + b"\n", b""]), 1)

    def test_only_complete_success_line(self):
        for data in ([w.OK], [b"prefix " + w.OK + b"\n"], [w.OK + b" extra\n"],
                     [b"x" * 2048, w.OK + b"\n"], [w.OK + b"\n", OSError()]):
            with self.subTest(data=data):
                self.assertEqual(self.run_trace([w.PROBE] * len(data) + [w.STOCK], data), 1)
        self.assertEqual(self.run_trace([w.PROBE, w.PROBE, w.STOCK],
                                        [b"noise\n" + w.OK + b"\r", b"\n"]), 0)

    def test_sd_wait_reports_are_distinct_from_legacy(self):
        pair = (w.SD_OK + b"\n") * 2
        self.assertEqual(self.run_trace([w.PROBE, w.STOCK], [pair]), 1)
        self.assertEqual(self.run_trace([w.PROBE, w.STOCK], [pair], sd_wait=True), 0)
        self.assertEqual(self.output.count("No automatic reboot"), 1)
        self.assertLess(self.output.index("No automatic reboot"), self.output.index("stock USB\n"))
        for frame in ((w.OK + b"\n") * 2, w.SD_OK + b"\n", w.SD_OK + b"\n" + w.SD_OK):
            with self.subTest(frame=frame):
                self.assertEqual(self.run_trace([w.PROBE, w.STOCK], [frame], sd_wait=True), 1)
                self.assertNotIn("No automatic reboot", self.output)

    def test_sd_wait_fragmented_and_reconnected(self):
        self.assertEqual(self.run_trace([w.PROBE] * 3 + [w.STOCK],
                                        [w.SD_OK + b"\r", b"\n" + w.SD_OK, b"\n"], sd_wait=True), 0)
        for first_count in (1, 2):
            line = w.SD_OK + b"\n"
            self.assertEqual(self.run_trace([w.PROBE, None, w.PROBE, w.STOCK],
                                            [line * first_count, line], sd_wait=True), 1)

    def test_sd_wait_late_failure_or_timeout(self):
        pair = (w.SD_OK + b"\n") * 2
        for error in (w.FAIL, OSError()):
            self.assertEqual(self.run_trace([w.PROBE, w.PROBE, w.STOCK], [pair, error], sd_wait=True), 1)
        with patch.object(w.time, "monotonic", side_effect=[0, 0, 2]):
            self.assertEqual(self.run_trace([w.PROBE], [pair], sd_wait=True), 2)
        self.assertIn("No automatic reboot", self.output)

    def test_snapshot_must_repeat_on_one_connection(self):
        frame = w.SNAPSHOT + b"REG95=85 REG96=0d\r\n"
        self.assertEqual(self.run_trace([w.PROBE, w.PROBE, w.STOCK],
                                        [frame[:9], frame[9:] + frame], snapshot=True), 0)
        self.assertEqual(self.output.count("REG95=85 REG96=0d"), 1)
        self.assertEqual(self.run_trace([w.PROBE, None, w.PROBE, w.STOCK],
                                        [frame, frame], snapshot=True), 1)
        for data in (frame, (w.SD_OK + b"\n") * 2, frame * 2 + w.SNAPSHOT + b"unavailable\n",
                     frame * 2 + frame.replace(b"0d", b"00"), frame.replace(b"85", b"zz") * 2):
            self.assertEqual(self.run_trace([w.PROBE, w.STOCK], [data], snapshot=True), 1)
        self.assertEqual(self.run_trace([w.PROBE, w.STOCK], [frame * 2], sd_wait=True), 1)

    def test_camera_snapshot(self):
        frame = w.SNAPSHOT + b"REG92=f8 REG93=a0 REG94=77\r\n"
        for valid in (frame, frame.replace(b"f8", b"00").replace(b"77", b"ff")):
            self.assertEqual(self.run_trace([w.PROBE, w.PROBE, w.STOCK],
                                            [valid[:-1], valid[-1:] + valid], camera_snapshot=True), 0)
            self.assertEqual(self.output.count(valid.strip().decode("ascii")), 1)
        self.assertEqual(self.run_trace([w.PROBE, None, w.PROBE, w.STOCK],
                                        [frame, frame], camera_snapshot=True), 1)
        for data in ([frame], [frame + frame[:-1]], [frame * 2, frame.replace(b"77", b"76")],
                     [frame.replace(b"f8", b"F8") * 2], [frame.replace(b"a0", b"0") * 2],
                     [frame.replace(b"77", b"777") * 2], [frame * 2, w.SNAPSHOT + b"unavailable\n"],
                     [frame * 2, w.FAIL], [frame * 2, OSError()]):
            with self.subTest(data=data):
                events = [w.PROBE] * len(data) + [w.STOCK]
                self.assertEqual(self.run_trace(events, data, camera_snapshot=True), 1)
        for other in ("snapshot", "sd_wait"):
            with self.assertRaises(ValueError):
                w.watch(None, 1, camera_snapshot=True, **{other: True})

    def test_iomux_snapshot(self):
        frame = w.IOMUX + b"CMD=3 SPK=3 SD=0f3f BT=00ff\r\n"
        zero = w.IOMUX + b"CMD=0 SPK=0 SD=0000 BT=0000\n"
        for valid in (frame, zero):
            self.assertEqual(self.run_trace([w.PROBE, w.PROBE, w.STOCK],
                                            [valid[:21], valid[21:] + valid], iomux_snapshot=True), 0)
            self.assertEqual(self.output.count(valid.strip().decode("ascii")), 1)
            self.assertIn("Verified two identical IOMUX reports", self.output)
        self.assertEqual(self.run_trace([w.PROBE, None, w.PROBE, w.STOCK],
                                        [frame, frame], iomux_snapshot=True), 1)
        for data in ([frame], [frame + frame[:-1]], [frame * 2, zero],
                     [frame * 2, w.IOMUX + b"unavailable\n"], [frame * 2, w.FAIL], [frame * 2, OSError()]):
            with self.subTest(data=data):
                events = [w.PROBE] * len(data) + [w.STOCK]
                self.assertEqual(self.run_trace(events, data, iomux_snapshot=True), 1)
        for old, new in ((b"CMD=3", b"CMD=4"), (b"SPK=3", b"SPK=4"),
                         (b"0f3f", b"0040"), (b"0f3f", b"0080"), (b"0f3f", b"0fff"),
                         (b"0f3f", b"1000"), (b"0f3f", b"0F3F"), (b"0f3f", b"f3f"),
                         (b"00ff", b"0100"), (b"00ff", b"00FF"), (b"00ff", b"ff")):
            with self.subTest(old=old, new=new):
                bad = frame.replace(old, new)
                self.assertEqual(self.run_trace([w.PROBE, w.STOCK], [bad * 2], iomux_snapshot=True), 1)
        for other in ("snapshot", "camera_snapshot", "sd_wait"):
            with self.assertRaises(ValueError):
                w.watch(None, 1, iomux_snapshot=True, **{other: True})

    def test_irq_mux_and_bias(self):
        frame = w.IOMUX + b"PMIC=0,0 RTC=3,1\r\n"
        self.assertEqual(self.run_trace([w.PROBE, w.PROBE, w.STOCK],
                                        [frame[:9], frame[9:] + frame], irq_snapshot=True), 0)
        self.assertIn("Verified two identical IOMUX reports", self.output)
        for old, new in ((b"0,0", b"4,0"), (b"0,0", b"0,2"), (b"3,1", b"4,1"),
                         (b"3,1", b"3,2"), (b"RTC=", b"RTC= "), (b"0,0", b"00,0")):
            bad = frame.replace(old, new)
            self.assertEqual(self.run_trace([w.PROBE, w.STOCK], [bad * 2], irq_snapshot=True), 1)
        for other in ("snapshot", "camera_snapshot", "sd_wait", "iomux_snapshot"):
            with self.assertRaises(ValueError):
                w.watch(None, 1, irq_snapshot=True, **{other: True})

    def test_mixed_profiles_invalidate_one_connection(self):
        frames = (w.OK, w.SD_OK, w.SNAPSHOT + b"REG95=85 REG96=0d",
                  w.SNAPSHOT + b"REG92=f8 REG93=a0 REG94=77",
                  w.IOMUX + b"CMD=1 SPK=2 SD=0a12 BT=00bd", w.IOMUX + b"PMIC=1,0 RTC=0,1")
        for index, frame in enumerate(frames):
            mode = dict(sd_wait=index == 1, snapshot=index == 2, camera_snapshot=index == 3,
                        iomux_snapshot=index == 4, irq_snapshot=index == 5)
            good = (frame + b"\n") * 2
            for other in frames:
                if other == frame:
                    continue
                wrong = other + b"\r\n"
                for chunks in ([wrong + good], [good, wrong[:13], wrong[13:-1], b"\n"]):
                    with self.subTest(index=index, other=other, reads=len(chunks)):
                        events = [w.PROBE] * len(chunks) + [w.STOCK]
                        self.assertEqual(self.run_trace(events, chunks, **mode), 1)
                self.assertEqual(self.run_trace([w.PROBE, None, w.PROBE, w.STOCK],
                                                [wrong + good, good], **mode), 0)

    def test_receive_without_echo_and_restore(self):
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        original = termios.tcgetattr(slave)
        console = w.receive_only(os.ttyname(slave))
        try:
            frame = w.OK + b"\r\n"
            os.write(master, frame)
            self.assertTrue(select.select([console[0]], [], [], 1)[0])
            self.assertEqual(os.read(console[0], 4096), frame)
            self.assertFalse(select.select([master], [], [], 0.1)[0])
        finally:
            w.close_console(console)
        self.assertEqual(termios.tcgetattr(slave), original)
