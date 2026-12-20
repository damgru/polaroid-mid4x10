"""One host-triggered QEMU replay and one focused Activity in user 0."""
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock, patch
import os
import subprocess
import sys
import tempfile
import unittest

from check_touch_probe import passed
from tee_touch import Touch, PROFILE, FOCUS, START as ACTIVITY


KERNEL = [b"[    1.100000] " + row + b"\r\n" for row in (
    b"OF: fdt: Machine model: linux,dummy-virt",
    b"init: Loaded kernel module /lib/modules/silead.ko",
    b"init: Loading module /lib/modules/mid4x10_touch_test.ko with args 'qmp_once=1'",
    b"input: silead_ts as /devices/i2c-0/0-0040/input/input2",
    b"mid4x10: virtual touch waiting for host",
    b"init: Loaded kernel module /lib/modules/mid4x10_touch_test.ko",
    b"mid4x10: replay requested",
    b"mid4x10: one replay completed")]
CONSOLE = b"".join(KERNEL)
STAMP = b"01-02 01:02:03.123456  "
BOOT = STAMP + b"1000 98 99 I UserController: Finished processing BOOT_COMPLETED for u0\n"
TRIGGER = STAMP + b"shell 163 163 I VMcheck : starting touch probe after BOOT_COMPLETED\n"
START = (STAMP + b"1000 98 99 I am_proc_start: [0,182,10075,org.mid4x10.touchprobe,"
         b"next-top-activity,{org.mid4x10.touchprobe/org.mid4x10.touchprobe.Probe}]\n")
MAIN = STAMP + b"10075 182 182 I MidTouchProbe: "
ROWS = [BOOT, TRIGGER, START] + [MAIN + msg + b"\n" for msg in (
    b"START multitouch", b"READY display=1024x600", b"DEVICE silead_ts direct=1",
    b"PASS silead_ts tap down pair corners lift survivor up")]
GOOD = b"".join(ROWS)


def windows(token=b"affe"):
    def sample(name):
        return (b"  FocusedWindows:\r\n    displayId=0, name='" + name +
                b" org.mid4x10.touchprobe/org.mid4x10.touchprobe.Probe'\r\n")
    return b"MID4X10-focus-start\r\n" + sample(b"affe") + sample(token) + b"MID4X10-focus-end\r\n"


class TouchTest(unittest.TestCase):
    @unittest.skipUnless(os.getenv("TOUCH_FAULT_LOGS"), "needs the private dual desktop fault run")
    @patch("tee_touch.gesture")
    def test_android_fault_replay(self, send):
        from tee_image import verify, verify_audio, verify_boot_completed, verify_desktop, verify_preopt

        root = Path(os.environ["TOUCH_FAULT_LOGS"])
        log = (root / "normal.log").read_bytes()
        secure = (root / "secure.log").read_bytes()
        verify(log, secure)
        verify_preopt(log, touch=True)
        verify_boot_completed(log, secure)
        verify_audio(log)
        probe = Touch(None, verify_desktop, resume=True, fault=True)
        shell = BytesIO()
        end = 0
        for marker in (b"\nMID4X10-window-end", b"READY display=1024x600", b"\nMID4X10-focus-end"):
            end = log.index(b"\n", log.index(marker, end) + len(marker)) + 1
            self.assertFalse(probe.observe(log[:end], shell))
        self.assertEqual(shell.getvalue(), ACTIVITY + FOCUS)
        send.assert_called_once()
        self.assertTrue(probe.observe(log, shell))
        send.assert_called_once()
        self.assertFalse(probe.complete(log.replace(b"next resume restored IRQ", b"missing")))

    @patch("tee_touch.gesture")
    def test_secure_guest_single_gesture(self, send):
        launcher = Mock()
        probe = Touch(Path("private.qmp"), launcher)
        shell = BytesIO()
        initial = b"".join(KERNEL[:-2]) + PROFILE + b"\n" + BOOT
        self.assertFalse(probe.observe(initial, shell))
        launcher.assert_not_called()
        desktop = initial + b"MID4X10-window-end\r\n"
        self.assertFalse(probe.observe(desktop, shell))
        launcher.assert_called_once_with(desktop)
        self.assertEqual(shell.getvalue(), ACTIVITY)
        waiting = desktop + b"".join(ROWS[1:4])
        self.assertFalse(probe.observe(waiting, shell))
        send.assert_not_called()
        focused = waiting + ROWS[4]
        self.assertFalse(probe.observe(focused, shell))
        send.assert_not_called()
        self.assertEqual(shell.getvalue(), ACTIVITY + FOCUS)
        focused += windows()
        self.assertFalse(probe.observe(focused, shell))
        self.assertFalse(probe.observe(focused, shell))
        self.assertTrue(probe.observe(focused + b"".join(KERNEL[-2:] + ROWS[5:]), shell))
        send.assert_called_once_with(probe.path)
        self.assertEqual(shell.getvalue(), ACTIVITY + FOCUS)

    @patch("tee_touch.gesture")
    def test_changed_focus_rejects_replay(self, send):
        for bad in (windows(b"1234"), windows().replace(b"displayId=0", b"displayId=1"),
                    windows().replace(b"touchprobe", b"unrelated")):
            probe = Touch(None, Mock())
            focused = (b"".join(KERNEL[:-2]) + PROFILE + b"\nMID4X10-window-end\n" +
                       b"".join(ROWS[:5]))
            self.assertFalse(probe.observe(focused, BytesIO()))
            with self.assertRaisesRegex(ValueError, "unstable"):
                probe.observe(focused + bad, BytesIO())
        send.assert_not_called()

    def test_serial_prompt_before_real_irq(self):
        def prefixed(prefix):
            return CONSOLE.replace(KERNEL[-2], prefix + KERNEL[-2])
        self.assertTrue(passed(prefixed(b"console:/ $ "), GOOD))
        for bad in (b"console:/ $ echo ", b"logcat ", b"console:/ $ console:/ $ "):
            self.assertFalse(passed(prefixed(bad), GOOD))

    def test_resume_before_replay(self):
        pm = [b"[    2.000000] mid4x10: resume " + action + b" firmware, IRQ restored\r\n"
              for action in (b"retained", b"reloaded")]
        start = b"".join(KERNEL[:4]).replace(b"qmp_once=1", b"qmp_once=1 resume_test=1")
        end = b"".join(KERNEL[4:])
        console = start + b"".join(pm) + end
        self.assertTrue(passed(console, GOOD, resume=True))
        self.assertFalse(passed(console, GOOD))
        masked = b"[    2.100000] mid4x10: reset failed, IRQ masked\r\n"
        restored = b"[    2.200000] mid4x10: next resume restored IRQ after reset error\r\n"
        prefix = start.replace(b"resume_test=1", b"resume_test=1 resume_fault=1") + b"".join(pm)
        recovered = prefix + masked + restored + end
        self.assertTrue(passed(recovered, GOOD, resume=True, fault=True))
        self.assertFalse(passed(recovered, GOOD, resume=True))
        self.assertFalse(passed(recovered, GOOD, fault=True))
        for bad in (b"", masked, restored, restored + masked, masked + restored * 2):
            self.assertFalse(passed(prefix + bad + end, GOOD, resume=True, fault=True))
        probe = Touch(None, Mock(), resume=True)
        self.assertFalse(probe.complete(console + GOOD))
        probe.sent = True
        self.assertTrue(probe.complete(console + GOOD))
        for bad in (CONSOLE, start + end, start + pm[0] + end, start + pm[1] + end,
                    start + pm[1] + pm[0] + end, start + pm[0] * 2 + pm[1] + end,
                    start + end + b"".join(pm)):
            with self.assertRaisesRegex(ValueError, "profile"):
                Touch(None, Mock(), resume=True).observe(
                    bad.split(KERNEL[-2])[0] + PROFILE + b"\nMID4X10-window-end\n", BytesIO())
            self.assertFalse(passed(bad, GOOD, resume=True))

    def test_secure_guest_rejects_missing_profile(self):
        shell = BytesIO()
        with self.assertRaisesRegex(ValueError, "profile"):
            Touch(None, Mock()).observe(b"".join(KERNEL[:-2]) + b"MID4X10-window-end\n", shell)
        self.assertFalse(shell.getvalue())

    def test_wait_for_focus_and_never_repeat(self):
        armed = b"".join(KERNEL[:-2])
        focused = b"".join(ROWS[:5])
        self.assertTrue(passed(armed, focused, ready=True))
        self.assertFalse(passed(armed, focused))
        for console, log in ((CONSOLE, focused), (armed, GOOD), (armed, b"".join(ROWS[:4])),
                             (armed + KERNEL[-2], focused), (armed, focused + MAIN + b"FAIL focus\n")):
            self.assertFalse(passed(console, log, ready=True))

    def test_valid(self):
        self.assertTrue(passed(CONSOLE, GOOD))
        self.assertTrue(passed(CONSOLE, GOOD.replace(b"shell", b"2000")
                               .replace(b"/org.mid4x10.touchprobe.", b"/.")))

    def test_one_run(self):
        for rows, valid in ((KERNEL, lambda data: passed(data, GOOD)),
                            (ROWS, lambda data: passed(CONSOLE, data))):
            data = b"".join(rows)
            for row in rows:
                self.assertFalse(valid(data.replace(row, b"")))
                self.assertFalse(valid(data + row))
            for a, b in zip(rows, rows[1:]):
                self.assertFalse(valid(data.replace(a + b, b + a)))

    def test_bad_evidence(self):
        for old, new in ((b"dummy-virt", b"rk3126"), (b"qmp_once=1", b"replay=1")):
            self.assertFalse(passed(CONSOLE.replace(old, new), GOOD))
        for bad in (b"Kernel panic", b"mid4x10: replay IRQ failed"):
            self.assertFalse(passed(CONSOLE + bad, GOOD))
        for old, new in ((b"shell", b"root"), (b"1024x600", b"800x480"), (b"silead_ts", b"mouse"),
                         (b"10075 182 182", b"10075 182 183"), (b"10075 182 182", b"10076 182 182")):
            self.assertFalse(passed(CONSOLE, GOOD.replace(old, new, 1)))
        for bad in (b"am_anr: [0,182,org.mid4x10.touchprobe,", MAIN + b"FAIL timeout\n",
                    b"am_crash: [182,0,org.mid4x10.touchprobe,"):
            self.assertFalse(passed(CONSOLE, GOOD + bad))

    def test_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            start, end, kernel = (Path(temp) / p for p in ("start", "end", "console"))
            start.write_bytes(b"private-sentinel\n" + BOOT + TRIGGER + START)
            end.write_bytes(b"".join(ROWS[3:]))
            kernel.write_bytes(CONSOLE)
            script = Path(__file__).with_name("check_touch_probe.py")
            for files, code in (((start, end), 0), ((end, start), 2)):
                result = subprocess.run([sys.executable, "-B", script, "--console", kernel, *files],
                                        capture_output=True)
                self.assertEqual(result.returncode, code)
                self.assertNotIn(b"private-sentinel", result.stdout + result.stderr)
