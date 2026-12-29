"""Distinguish host main thread inactivity from guest kernel stall reports."""
import os
from pathlib import Path
import unittest

from ram.loop_watch import MainLoop


class WatchTest(unittest.TestCase):
    def test_running_host(self):
        watch = MainLoop()
        for _ in range(3):
            watch.observe(os.getpid())
        watch.verify(b"rcu: Hierarchical RCU implementation.")

    def test_threshold_and_reset(self):
        watch = MainLoop()
        watch.sample(0, 100)
        watch.sample(2.99, 100)
        watch.sample(3, 101)
        watch.sample(5, 101)
        watch.verify(b"")
        watch.sample(6, 101)
        with self.assertRaisesRegex(ValueError, "unscheduled"):
            watch.verify(b"")

    def test_reject_incomplete(self):
        watch = MainLoop()
        with self.assertRaises(ValueError):
            watch.sample(1, 0)
        watch.sample(2, 100)
        with self.assertRaises(ValueError):
            watch.sample(3, 99)
        with self.assertRaises(ValueError):
            watch.verify(b"")

    def test_guest_stall_even_with_busy_host(self):
        watch = MainLoop()
        watch.sample(0, 100)
        watch.sample(1, 200)
        for marker in (b"INFO: rcu_sched self-detected stall on CPU",
                       b"INFO: rcu_sched detected expedited stalls on CPUs/tasks:",
                       b"INFO: rcu_preempt detected expedited stalls, but suppressed full report",
                       b"rcu_sched kthread starved for 10193 jiffies!",
                       b"rcu_sched kthread timer wakeup didn't happen for 2100 jiffies!"):
            with self.assertRaisesRegex(ValueError, "RCU stall"):
                watch.verify(b"[  976.5] rcu: " + marker)

    @unittest.skipUnless(os.getenv("DW_RCU_QUAD_LOG"), "private four-core stall trace")
    def test_quad_stalls(self):
        from ram.loop_watch import RCU_STALL
        log = Path(os.environ["DW_RCU_QUAD_LOG"]).read_bytes()
        reports = [line for line in log.splitlines() if RCU_STALL.search(line)]
        self.assertEqual(len(reports), 3)
        self.assertEqual([b"expedited" in line for line in reports], [False, True, False])
        watch = MainLoop()
        watch.sample(0, 100)
        watch.sample(1, 200)
        for report in reports:
            with self.assertRaisesRegex(ValueError, "RCU stall"):
                watch.verify(report)
