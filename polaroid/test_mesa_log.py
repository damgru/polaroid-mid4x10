"""Synthetic Softpipe diagnostics with Android uid/threadtime logging."""
import unittest

from check_mesa_log import diagnostics

CONSOLE = b"""Kernel command line: test
init: Loading SELinux policy
init: ... started service 'surfaceflinger' has pid 10
init: ... started service 'bootanim' has pid 11
init: Service 'bootanim' (pid 11) exited with status 0 oneshot
"""
STAMP = b"12-20 00:01:00.002000 "
LINES = (
    b"1000 10 20 I SurfaceFlinger: vendor    : Mesa",
    b"1000 10 20 I SurfaceFlinger: renderer  : softpipe",
    b"1003 11 22 D BootAnimation: BootAnimationShownTiming start time: 32ms",
    b"root 8 8 I Zygote  : System server process 14 has been created",
    b"1003 11 22 D BootAnimation: BootAnimationShownTiming End time: 42ms",
    b"1000 10 23 I sf_stop_bootanim: 44",
    b"1000 14 24 I wm_boot_animation_done: 45",
)
LOG = b"".join(STAMP + line + b"\n" for line in LINES)


class MesaLogTest(unittest.TestCase):
    def test_observation(self):
        self.assertFalse(any(diagnostics(CONSOLE, LOG.replace(b"\n", b"\r\n")).values()))
        denied = STAMP + b'1000 10 20 W libc : Access denied finding property "vendor.mesa.test"\n'
        gl = STAMP + b"1003 11 22 E Mesa    : GL_INVALID_ENUM in glEnable(GL_TEXTURE_2D)\n"
        data = denied * 2 + LOG + denied.replace(b"mesa.test", b"minigbm.debug") + gl + gl.replace(b"11 ", b"111 ")
        self.assertEqual(list(diagnostics(CONSOLE, data).values()), [2, 1, 1])

    def test_missing_or_unrelated(self):
        for line in LINES:
            with self.subTest(line=line), self.assertRaises(ValueError):
                diagnostics(CONSOLE, LOG.replace(line, b""))
        for bad in (LOG.replace(b"11 22", b"12 22"), LOG.replace(b"14 24", b"15 24"),
                    LOG.replace(LINES[0], LINES[1]), LOG + LOG):
            with self.assertRaises(ValueError):
                diagnostics(CONSOLE, bad)
        with self.assertRaises(ValueError):
            diagnostics(CONSOLE + b"permissive=1", LOG)
