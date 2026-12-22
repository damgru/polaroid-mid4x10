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
    def run_trace(self, events, data):
        with patch.object(w, "identity", side_effect=events), \
             patch.object(w, "open_console", return_value=(42, [])), \
             patch.object(w.os, "read", side_effect=data), \
             patch.object(w, "close_console") as close, \
             patch.object(w.time, "sleep"), \
             contextlib.redirect_stdout(io.StringIO()):
            result = w.watch(None, 1)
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
