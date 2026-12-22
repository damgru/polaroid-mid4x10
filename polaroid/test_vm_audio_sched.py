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
