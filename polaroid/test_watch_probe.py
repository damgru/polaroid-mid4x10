import contextlib
import io
import unittest
from unittest.mock import patch

import watch_probe as w


class WatchTest(unittest.TestCase):
    def run_trace(self, events, data):
        with patch.object(w, "identity", side_effect=events), \
             patch.object(w, "open_console", return_value=42), \
             patch.object(w.os, "read", side_effect=data), \
             patch.object(w.os, "close") as close, \
             patch.object(w.time, "sleep"), \
             contextlib.redirect_stdout(io.StringIO()):
            result = w.watch(None, 1)
        close.assert_called_with(42)
        return result

    def test_fragmented_report_then_stock(self):
        self.assertEqual(self.run_trace(
            [w.STOCK, None, w.PROBE, w.PROBE, None, w.STOCK],
            [w.OK[:12], w.OK[12:] + b"\r\n"]), 0)

    def test_enumeration_is_not_proof(self):
        self.assertEqual(self.run_trace([w.PROBE, w.STOCK], [BlockingIOError()]), 1)

    def test_failure_wins(self):
        self.assertEqual(self.run_trace([w.PROBE, w.PROBE, w.STOCK], [w.OK, w.FAIL]), 1)

    def test_reconnect_cannot_reuse_old_report(self):
        self.assertEqual(self.run_trace(
            [w.PROBE, None, w.PROBE, w.STOCK], [w.OK, b""]), 1)
