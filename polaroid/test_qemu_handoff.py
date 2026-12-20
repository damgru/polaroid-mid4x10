"""Remote packet checks and opt-in real ARM decompression regressions."""
from contextlib import redirect_stdout
import io
import os
import struct
from pathlib import Path
import unittest
from unittest.mock import Mock

from check_appended import check, handoff, symbols
from qemu_handoff import request, run, set_entry


class DebuggerTest(unittest.TestCase):
    def test_stock_jump_registers(self):
        packet = bytearray(range(80))
        old = bytes(packet)
        jump = (0, 3066, 0x65600000, 0x60005b34, 0x62000000)
        set_entry(packet, jump[4], jump[2], jump)
        self.assertEqual(struct.unpack_from("<3I", packet), jump[:3])
        self.assertEqual(struct.unpack_from("<2I", packet, 56), jump[3:])
        self.assertEqual(packet[12:56], old[12:56])
        self.assertEqual(packet[64:], old[64:])
        for index in range(len(jump)):
            bad = list(jump)
            bad[index] ^= 4
            with self.subTest(index=index), self.assertRaisesRegex(ValueError, "loader registers"):
                set_entry(packet, jump[4], jump[2], tuple(bad))
        legacy = bytearray(old)
        set_entry(legacy, jump[4], jump[2], None)
        self.assertEqual(legacy, old[:8] + struct.pack("<I", jump[2]) + old[12:])

    def test_fragmented_reply(self):
        sock = Mock()
        sock.recv.side_effect = [b"+", b"$", b"O", b"K#", b"9", b"a"]
        self.assertEqual(request(sock, "g"), b"OK")
        self.assertEqual(sock.sendall.call_args_list[0].args, (b"$g#67",))
        sock.sendall.assert_called_with(b"+")

    def test_bad_reply(self):
        for parts in ([b"-"], [b"+", b"$", b"OK#00"], [b"+", b"$", b"OK#", b""]):
            sock = Mock()
            sock.recv.side_effect = parts
            with self.assertRaises(ValueError):
                request(sock, "g")


@unittest.skipUnless(os.getenv("APPENDED_QEMU_BUILD"), "requires appended ARM probe and QEMU")
class HandoffTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(os.environ["APPENDED_QEMU_BUILD"])
        cls.tree = (root / "rk3126-midb147pce51-probe.dtb").read_bytes()
        archive = (root / "usr/initramfs_inc_data").read_bytes()
        boot = root / "arch/arm/boot"
        cls.syms = symbols(boot / "compressed/vmlinux")
        cls.image = (boot / "Image").read_bytes()
        with redirect_stdout(io.StringIO()):
            cls.blob = check(root, archive, cls.tree)

    def test_both_paths(self):
        for entry in (0x60408000, 0x62000000):
            with self.subTest(entry=entry), redirect_stdout(io.StringIO()):
                r2 = handoff(entry, self.blob, self.syms, len(self.image))
                run(entry, self.blob, r2, self.image, self.tree)

    def test_reject_wrong_register_and_changed_bytes(self):
        entry = 0x60408000
        with redirect_stdout(io.StringIO()):
            r2 = handoff(entry, self.blob, self.syms, len(self.image))
        with self.assertRaisesRegex(ValueError, "unexpected handoff"):
            run(entry, self.blob, r2 + 8, self.image, self.tree)
        changed = bytes([self.image[0] ^ 1]) + self.image[1:]
        with self.assertRaisesRegex(ValueError, "memory differs"):
            run(entry, self.blob, r2, changed, self.tree)
        changed = self.tree[:-1] + bytes([self.tree[-1] ^ 1])
        with self.assertRaisesRegex(ValueError, "memory differs"):
            run(entry, self.blob, r2, self.image, changed)
