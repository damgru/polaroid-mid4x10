"""Client PCM on the same thread and resumed stream as the synthetic mixer trace."""
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

from check_web_input import measure
from test_web_feed import FEED, FIRST, HAL, LAST, MIXER, STAMP, TIMEOUT, fixture


def trace(longest=0, mask=0, first=0, last=287999):
    return MIXER + (f"MidInput port=9 rate=48000 channels=2 bytes=4 frames=288000 "
                    f"first={first} last={last} longest={longest} blocks={mask:015x}\n").encode()


def sample(row):
    return fixture().replace(b"215812 frames", b"288000 frames").replace(HAL, row + HAL)


class WebInputTest(unittest.TestCase):
    def test_silence_mask_and_port(self):
        # One leading block, two interior blocks and the final two seconds.
        row = trace(9600, 1 | (3 << 19) | (((1 << 20) - 1) << 40), 4800, 191999)
        log = sample(row).replace(FIRST, row + FIRST)
        result = measure(log.replace(b"\n", b"\r\n"))
        self.assertEqual(result["input"]["port"], result["feed"]["port"])
        self.assertEqual(result["input"]["longest_ms"], 200)
        self.assertEqual([s["silence_ms"] for s in result["input"]["seconds"]],
                         [100, 100, 100, 0, 1000, 1000])
        self.assertEqual(result["feed"]["seconds"][1]["silence_ms"], 400)
        mono = row.replace(b"channels=2 bytes=4", b"channels=1 bytes=2")
        self.assertEqual(measure(sample(mono))["input"]["channels"], 1)

    def test_identity_format_and_order(self):
        row = trace()
        log = sample(row)
        for old, new in ((b"1041 ", b"1042 "), (b" 35 ", b" 36 "), (b" 71 ", b" 72 "),
                         (b"port=9", b"port=8"), (b"48000", b"44100"), (b"channels=2", b"channels=3"),
                         (b"bytes=4", b"bytes=1"), (b"frames=288000", b"frames=287999"),
                         (b"blocks=0", b"blocks=A"), (b"blocks=0", b"blocks="), (b"blocks=", b"blocks=0")):
            with self.subTest(old=old, new=new), self.assertRaises(ValueError):
                measure(sample(row.replace(old, new)))
        for bad in (sample(b""), sample(row * 2), log.replace(b"288000 frames", b"287999 frames"),
                    log.replace(FEED[-1] + row, row + FEED[-1]), log.replace(row + HAL, HAL + row)):
            with self.assertRaises(ValueError):
                measure(bad)

    def test_inconsistent_mask_and_gaps(self):
        for row in (trace(first=8, last=7), trace(last=288000), trace(mask=1), trace(mask=1 << 59),
                    trace(first=4800), trace(last=283199), trace(9599), trace(4799, 1 << 1),
                    trace(0, (1 << 60) - 1), trace(10, (1 << 60) - 2, 0, 10)):
            with self.subTest(row=row), self.assertRaises(ValueError):
                measure(sample(row))
        self.assertEqual(measure(sample(trace(9598)))["input"]["longest"], 9598)
        self.assertEqual(measure(sample(trace(9, (1 << 60) - 2, 0, 10)))["input"]["longest"], 9)

    def test_exit_status(self):
        def clean(longest):
            return re.sub(rb"silence=(5|15|25) other=0",
                          lambda m: f"silence={int(m[1])-4} other=4".encode(), sample(trace(longest)))

        drop = STAMP + b"1041 42 79 W AHAL_StreamAlsaMonoPipe: transfer: sink 0 incomplete data sent, dropping 4096 frames\n"
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "console"
            for log, args, code in ((clean(4799), [], 0), (clean(4800), [], 1), (sample(trace()), [], 1),
                                    (clean(0).replace(FEED[0], drop + FEED[0]), [], 1),
                                    (clean(0).replace(LAST, TIMEOUT), ["--diagnose-timeout"], 1)):
                path.write_bytes(log)
                result = subprocess.run([sys.executable, "-B", Path(__file__).with_name("check_web_input.py"),
                                         *args, path], capture_output=True, timeout=10)
                self.assertEqual(result.returncode, code)
                self.assertEqual(json.loads(result.stdout), measure(log, timeout=bool(args)))
