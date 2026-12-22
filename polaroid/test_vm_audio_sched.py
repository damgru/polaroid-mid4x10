"""Private ARM audio scheduler trace checks, including invalid guest lists."""
import json
import os
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import Mock, patch

import vm_audio_sched as audio


class TraceTest(unittest.TestCase):
    def setUp(self):
        self.mem = bytearray(16384)
        self.base = 0xc1000000
        self.leader = self.base + 4096
        self.clock = self.base + 13000
        self.syms = {"init_task": self.base, "timekeeper_data": self.clock}
        self.put(1576, self.leader + 1576)
        self.put(4096 + 1576, self.base + 1576)
        self.mem[6100:6112] = b"audioserver\0"
        self.put(4096 + 2040, self.base + 12000)
        self.put(12016, self.leader + 1796)
        for pos, tid, next_node in ((4096, 300, 8192 + 1796), (8192, 400, 12016)):
            self.put(pos + 1704, tid)
            self.put(pos + 1708, 300)
            self.put(pos + 1796, self.base + next_node)
            self.put(pos + 529, 1)
            struct.pack_into("<Q", self.mem, pos + 728, 2**35 + tid)
            struct.pack_into("<Q", self.mem, pos + 1520, 2**37 + tid)
        self.put(13064, 42)
        self.put(13036, 4)
        self.put(13040, 1600)

    def put(self, offset, value):
        struct.pack_into("<I", self.mem, offset, value)

    def read(self, address, length):
        offset = address - self.base
        return bytes(self.mem[offset:offset + length])

    def test_group_and_clock(self):
        self.assertEqual(audio.find_server(self.read, self.base), self.leader)
        row = audio.sample(self.read, self.leader, self.clock)
        self.assertEqual(row["wall_ns"], 42000000100)
        self.assertEqual(set(row["threads"]), {300, 400})
        self.assertEqual(row["threads"][400]["cpu_ns"], 2**35 + 400)
        self.assertEqual(row["threads"][400]["delay_ns"], 2**37 + 400)
        self.assertEqual(row["threads"][400]["queued"], 1)
        self.put(13000, 1)
        self.assertIsNone(audio.sample(self.read, self.leader, self.clock))

    def test_reject_foreign_thread(self):
        self.put(8192 + 1708, 301)
        with self.assertRaisesRegex(ValueError, "thread group"):
            audio.sample(self.read, self.leader, self.clock)

    def test_reject_bad_list(self):
        for target in (self.leader + 1796, 0, self.leader + 1):
            self.put(8192 + 1796, target)
            with self.assertRaisesRegex(ValueError, "guest list"):
                audio.sample(self.read, self.leader, self.clock)

    @patch("vm_audio_sched.validate_kernel")
    def test_private_output(self, validate):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "trace"
            with audio.AudioTrace(None, out) as trace:
                trace.record(self.read, self.syms)
            self.assertTrue(trace.stream.closed)
            self.assertEqual(out.stat().st_mode & 0o777, 0o600)
            self.assertEqual(json.loads(out.read_bytes())["pid"], 300)
            with self.assertRaises(FileExistsError):
                audio.AudioTrace(None, out)
            with self.assertRaisesRegex(ValueError, "outside"):
                audio.AudioTrace(None, Path(__file__).parent / "trace")

    def test_watchdog_still_checked(self):
        from qemu_early import second_stage
        for trace, count in ((None, 1), (Mock(), 10)):
            read = Mock(return_value=b"init: Service 'zygote' (pid 320) received SIGKILL")
            with patch("qemu_early.exec_second_stage"), patch("qemu_early.request", return_value=b"T02") as run:
                with self.assertRaisesRegex(ValueError, "zygote exited"):
                    second_stage(Mock(), {}, read, None, 4096, 1024, dw_services="vm-wake", audio_trace=trace)
            self.assertEqual(run.call_count, count)
            self.assertEqual(run.call_args.kwargs["interrupt_after"], 5 / count)
            if trace:
                self.assertEqual(trace.record.call_count, count)

    @unittest.skipUnless(os.getenv("DW_AUDIO_VMLINUX"), "needs the single-CPU software VM kernel")
    def test_actual_kernel(self):
        audio.validate_kernel(Path(os.environ["DW_AUDIO_VMLINUX"]))

    def test_reject_incomplete_layout(self):
        with self.assertRaisesRegex(ValueError, "BTF"):
            audio.check_layout("")


@unittest.skipUnless(os.getenv("DW_AUDIO_TRACE"), "needs the sampled ARM wake guest")
class GuestTraceTest(unittest.TestCase):
    def test_screen_updates_on_measured_threads(self):
        import datetime
        import re
        from board_sd import vm_logcat
        from qemu_early import check_vm_audio

        folder = Path(os.environ["DW_AUDIO_TRACE"])
        check_vm_audio((folder / "private.log").read_bytes())
        log = vm_logcat(folder / "data.raw").decode(errors="replace")
        with (folder / "sched.jsonl").open() as stream:
            rows = [json.loads(line) for line in stream]
        self.assertGreater(len(rows), 4000)
        self.assertEqual(len({r["pid"] for r in rows}), 1)
        self.assertNotIn("TimeCheck timeout for IAudioFlinger", log)

        # Logcat omits the year. Use the build-time adjustment in this
        # run instead of using the host year or the initial 1970 clock.
        utc = datetime.timezone.utc
        epoch = re.search(r"SystemClockTime: Setting time of day to sec=(\d+)", log)
        self.assertIsNotNone(epoch)
        year = datetime.datetime.fromtimestamp(int(epoch[1]), utc).year

        def timestamp(match):
            stamp = datetime.datetime.strptime(f"{year}-{match[1]}", "%Y-%m-%d %H:%M:%S.%f")
            return stamp.replace(tzinfo=utc).timestamp()

        prefix = r"^(\d\d-\d\d [0-9:.]+) +1041 +"
        calls = list(re.finditer(prefix + r"(\d+) +(\d+) D DeviceHalAidl: \[default\] "
                                r'setParameters: parameters: "screen_state=(on|off)"$', log, re.M))
        self.assertEqual([m[4] for m in calls], ["on", "off", "on", "off", "on"])
        for index, event in enumerate(calls):
            stop = calls[index + 1].start() if index + 1 < len(calls) else len(log)
            updates = list(re.compile(prefix + r"\d+ +\d+ D AHAL_Module: updateScreenState: "
                                      r"(\w+): ([01])$", re.M).finditer(log, event.end(), stop))
            self.assertEqual([m[2] for m in updates], ["default", "r_submix", "bluetooth"])
            self.assertEqual([m[3] for m in updates], ["1" if event[4] == "on" else "0"] * 3)
            start, end = timestamp(event), timestamp(updates[-1])
            self.assertLessEqual(start, end)
            left = max(i for i, row in enumerate(rows) if row["wall_ns"] / 1e9 < start)
            right = min(i for i, row in enumerate(rows) if row["wall_ns"] / 1e9 > end)
            self.assertLess(left, right)
            window = rows[left:right + 1]
            for row in window:
                self.assertEqual(row["pid"], int(event[2]))
                self.assertIn(event[3], row["threads"])
            for prev, cur in zip(window, window[1:]):
                self.assertTrue(0 < cur["wall_ns"] - prev["wall_ns"] < 10**9)
                for counter in ("cpu_ns", "delay_ns", "voluntary", "involuntary"):
                    self.assertGreaterEqual(cur["threads"][event[3]][counter],
                                            prev["threads"][event[3]][counter])
