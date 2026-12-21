"""Shared OP-TEE monitor transfer and handoff guards."""
from pathlib import Path
import struct
import unittest
from unittest.mock import Mock, call, patch

import qemu_early
import shared_monitor


class SharedMonitorTransferTest(unittest.TestCase):
    def test_transfer_writes_1024_byte_chunks_then_compares(self):
        address = 0x62000000
        data = bytes((i % 251 for i in range(2050)))
        with patch.object(shared_monitor, "request", return_value=b"OK") as request, \
             patch.object(shared_monitor, "compare") as compare:
            shared_monitor.transfer("socket", address, data)

        chunks = [data[offset:offset + 1024] for offset in range(0, len(data), 1024)]
        self.assertEqual(request.call_args_list, [
            call("socket", f"M{address + offset:x},{len(block):x}:{block.hex()}")
            for offset, block in zip(range(0, len(data), 1024), chunks)
        ])
        compare.assert_called_once_with("socket", address, data)

    def test_transfer_rejects_missing_write_ack(self):
        with patch.object(shared_monitor, "request", return_value=b"FAIL") as request, \
             patch.object(shared_monitor, "compare") as compare:
            with self.assertRaisesRegex(ValueError, "QEMU rejected loader memory"):
                shared_monitor.transfer("socket", 0x1000, b"payload")

        request.assert_called_once()
        compare.assert_not_called()

    def test_reject_second_secure_start_or_panic(self):
        log = Mock()
        guest = shared_monitor.Guest(None, None, None, log, ())
        boot = b"Primary CPU switching to normal world boot"
        for data in (b"", boot + boot, boot + b"Panic"):
            log.read_bytes.return_value = data
            with self.assertRaisesRegex(ValueError, "one clean"):
                guest.verify()

    def test_wrong_blx_target(self):
        jump = shared_monitor.INPUTS
        frame = [*jump[:3], *([0] * 12), jump[3] - 4]
        frame[6] = jump[4] + 4
        packet = struct.pack("<16I", *frame).hex().encode()
        with patch("qemu_handoff.request", side_effect=[b"OK", b"T05", packet]):
            with self.assertRaisesRegex(ValueError, "wrong bootrk BLX target"):
                shared_monitor.observe_linux(None, jump, blx=True)

    def test_stored_loader_requires_guarded_android_slot(self):
        for options in ({}, {"selector_record": True},
                        {"selector_record": True, "stock_slot": ("a", "b", "c"), "loader_args": "stock"}):
            with self.subTest(options=options), self.assertRaisesRegex(ValueError, "stored U-Boot"):
                qemu_early.early(Path("unused"), store_uboot=Path("unused"), **options)

    def test_mismatch_stops_before_vm_launch(self):
        with patch.object(shared_monitor, "load", return_value=b"reference"), \
                patch.object(shared_monitor, "command") as command:
            with self.assertRaisesRegex(ValueError, "MiniLoader payload differs"):
                with shared_monitor.start(None, None, None, None, None, trace_rng=False, sd_payload=b"other"):
                    self.fail("unexpected guest")
            command.assert_not_called()

    def test_same_monitor_requires_relocated_entry(self):
        with self.assertRaisesRegex(ValueError, "relocated-entry"):
            qemu_early.early(Path("unused"), same_monitor=True)


if __name__ == "__main__":
    unittest.main()
