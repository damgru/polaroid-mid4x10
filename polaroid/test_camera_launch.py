"""Private serial logs are not needed to check launch correlation."""
import unittest

from camera_launch import bind_intervals, snapshot_waits


MODE = b"MID4X10-camera2-mode=repeat\r\n"
START = (b"10.000 11 22 I am_proc_start: [0,33,10090,org.mid4x10.camera2probe,next-top-activity,"
         b"{org.mid4x10.camera2probe/org.mid4x10.camera2probe.Probe}]\r\n")
SAMPLE = (b"11.001 11 22 I dvm_lock_sample: [system_server,1,ActivityManager:procStart,1000,"
          b"ActivityTaskManagerService.java,7223,void com.android.server.wm.ActivityTaskManagerService"
          b"$LocalService.onProcessMapped(int, com.android.server.wm.WindowProcessController),"
          b"AbsAppSnapshotController.java,204,void com.android.server.wm.AbsAppSnapshotController."
          b"lambda$recordSnapshotInner$0(com.android.server.wm.WindowContainer, java.util.function.Consumer, "
          b"android.window.TaskSnapshot),100]\r\n")
PID = b"MID4X10-camera2-pid=33\r\n"


class LaunchTest(unittest.TestCase):
    def test_only_confirmed_launch_on_same_thread(self):
        log = MODE + START + SAMPLE + PID
        self.assertEqual(list(snapshot_waits(log * 2)), [("repeat", 1000)] * 2)
        for old, new in [(b"=repeat", b"=private"), (b"=33", b"=35"), (b"[0,33", b"[1,33"),
                         (b"11.001", b"10.999"), (b"11 22 I dvm", b"11 23 I dvm"),
                         (b"11 22 I dvm", b"12 22 I dvm"), (b"procStart", b"other"),
                         (b"recordSnapshotInner", b"other"), (b"next-top-activity", b"other")]:
            self.assertEqual(list(snapshot_waits(log.replace(old, new))), [])
        for bad in (SAMPLE + START, START + MODE + SAMPLE,
                    START + START.replace(b"camera2probe", b"another") + SAMPLE):
            self.assertEqual(list(snapshot_waits(MODE + bad + PID)), [])

    def test_bind_matches_app_and_server_across_threads(self):
        bound = b"11.003 11 66 I am_proc_bound: [0,33,org.mid4x10.camera2probe]\r\n"
        log = MODE + START + SAMPLE + bound + PID
        self.assertEqual(list(bind_intervals(log)), [("repeat", 1003)])
        self.assertEqual(list(bind_intervals(log.replace(b"11.003", b"10.000"))), [("repeat", 0)])
        for bad in (bound.replace(b"[0,", b"[1,"), bound.replace(b",33,", b",32,"),
                    bound.replace(b"11 66", b"22 66"), bound.replace(b"11.003", b"9.999"),
                    bound.replace(b"probe]", b"probe.extra]"), bound + bound, START + bound,
                    MODE + bound, bound + b"MID4X10-camera2-suite-end\r\n", b""):
            self.assertEqual(list(bind_intervals(log.replace(bound, bad))), [])
        self.assertEqual(list(bind_intervals(log.replace(PID, b"MID4X10-camera2-pid=34\n"))), [])
