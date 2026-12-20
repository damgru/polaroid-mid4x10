import unittest

from check_locked_boot import locked_boot


def row(body, identity="1000 23 24 I"):
    return f"01-01 01:01:01.100000 {identity} {body}\n".encode()


LINES = [
    row("Zygote32Timing: ZygotePreload took to complete: 1ms", "root 21 21 V"),
    row("Zygote  : System server process 23 has been created", "root 21 21 I"),
    row("boot_progress_ams_ready: 412", "1000 23 23 I"),
    row("am_proc_start: [0,33,10071,com.android.systemui,service,{component}]"),
    row("am_proc_bound: [0,33,com.android.systemui]"),
    row("SystemServerTiming: StartSystemUI took to complete: 23ms", "1000 23 23 V"),
    row("boot_progress_enable_screen: 716"),
    row("am_proc_start: [0,36,10072,com.android.launcher3,bound-service,{component}]"),
    row("am_proc_bound: [0,36,com.android.launcher3]"),
    row("wm_boot_animation_done: 822"),
    row("uc_send_user_broadcast: [0,android.intent.action.LOCKED_BOOT_COMPLETED]"),
]
LOG = b"".join(LINES)


class LockedBootTest(unittest.TestCase):
    def test_complete(self):
        self.assertEqual(locked_boot(LOG), 822)
        self.assertEqual(locked_boot(LOG.replace(b"\n", b"\r\n")), 822)

    def test_through_broadcast(self):
        post = row("UserController: Posting BOOT_COMPLETED user #0")
        sent = row("uc_send_user_broadcast: [0,android.intent.action.BOOT_COMPLETED]")
        done = row("UserController: Finished processing BOOT_COMPLETED for u0")
        events = post + sent + done
        self.assertEqual(locked_boot(LOG + events, through_broadcast=True), 822)
        for bad in (LOG, events + LOG, LOG + sent + post + done, LOG + events + sent,
                    LOG + events.replace(b" 23 ", b" 25 "), LOG + post + done,
                    LOG + events.replace(b"u0", b"u1"),
                    LOG + events + row("am_crash: [36,0,com.android.launcher3,0]")):
            with self.assertRaises(ValueError):
                locked_boot(bad, through_broadcast=True)

    def test_missing_or_duplicate(self):
        for line in LINES:
            for n in (0, 2):
                with self.subTest(line=line, n=n), self.assertRaises(ValueError):
                    locked_boot(LOG.replace(line, line * n))

    def test_identity_order_and_uptime(self):
        for before, after in ((b"root 21 21 I", b"root 22 22 I"), (b"[0,36,", b"[0,33,"),
                              (b"bound: [0,36,", b"bound: [0,37,"), (b"LOCKED_", b""),
                              (b"[0,android.", b"[1,android."), (b"822", b"123"),
                              (b"1000 23 24 I wm", b"1000 25 24 I wm"),
                              (LINES[-2] + LINES[-1], LINES[-1] + LINES[-2])):
            with self.subTest(before=before), self.assertRaises(ValueError):
                locked_boot(LOG.replace(before, after))

    def test_ui_stopped(self):
        for event in ("am_proc_died: [0,33,com.android.systemui,-800,0]",
                      "am_crash: [36,0,com.android.launcher3,0]",
                      "am_anr  : [0,36,com.android.launcher3,0]"):
            with self.assertRaises(ValueError):
                locked_boot(LOG + row(event))
