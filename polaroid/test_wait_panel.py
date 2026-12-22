"""Execute the PID 1 fbdev path against synthetic ARM32 ioctl replies and RAM."""
import ctypes
from pathlib import Path
import struct
import shutil
import subprocess
import tempfile
import unittest


from probe_panel import row_pixels, verify_frame


@unittest.skipUnless(shutil.which("cc"), "requires a C compiler")
class WaitPanelIOTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        wrapper = """
typedef unsigned long word;
static long (*syscall5)(word,word,word,word,word,word);
#include "wait_panel.h"
int run(int ok, __typeof__(syscall5) call) {
    syscall5 = call;
    return show_wait_panel(ok);
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            lib = Path(tmp) / "panel.so"
            subprocess.run(["cc", "-O2", "-Wall", "-Wextra", "-Werror", "-fPIC", "-shared",
                            "-I", Path(__file__).parent / "ram", "-x", "c", "-", "-o", lib],
                           input=wrapper, text=True, check=True)
            cls.invoke = ctypes.CDLL(str(lib)).run
        cls.hook = ctypes.CFUNCTYPE(ctypes.c_long, *([ctypes.c_ulong] * 6))
        cls.invoke.argtypes = [ctypes.c_int, cls.hook]

    def render(self, success, fault=None):
        memory = bytearray()
        fixed = bytearray(68)
        struct.pack_into("<I", fixed, 20, 600 * 4096)
        struct.pack_into("<I", fixed, 32, 2)
        struct.pack_into("<I", fixed, 44, 4096)
        var = bytearray(160)
        struct.pack_into("<17I", var, 0, 1024, 600, 1024, 600, 0, 0, 32, 0, 16, 8, 0, 8, 8, 0, 0, 8, 0)
        if fault == "stride":
            struct.pack_into("<I", fixed, 44, 4092)
        if fault == "bgr":
            struct.pack_into("<I", var, 32, 0)
        if fault == "panned":
            struct.pack_into("<I", var, 20, 1)
        position = None
        closed = False

        def call(nr, fd, arg, size, d, e):
            nonlocal closed, position
            if nr == 5:
                return 3 if arg == 2 and ctypes.string_at(fd) == b"/dev/fb0" else -1
            if fd != 3 or closed:
                return -1
            if nr == 54 and arg in (0x4602, 0x4600):
                data = bytes(fixed if arg == 0x4602 else var)
                ctypes.memmove(size, data, len(data))
                return 0
            if nr == 4 and position is None:
                memory.extend(ctypes.string_at(arg, size))
                return size - 1 if fault == "short write" else size
            if nr == 19 and arg == size == 0:
                position = 0
                if fault == "last byte":
                    memory[-1] ^= 1
                return 0
            if nr == 3 and position is not None and position + size <= len(memory):
                ctypes.memmove(arg, bytes(memory[position:position + size]), size)
                position += size
                return size - 1 if fault == "short read" else size
            if nr == 6:
                closed = True
                return 0
            return -1

        self.assertEqual(self.invoke(success, self.hook(call)), int(fault is None))
        self.assertTrue(closed)
        if fault is None:
            self.assertEqual(position, 600 * 4096)
            self.assertEqual(len(memory), position)
        return memory

    def test_patterns(self):
        for success in (0, 1):
            frame = self.render(success)
            for y in range(600):
                self.assertEqual(frame[y*4096:(y+1)*4096], row_pixels(y, success))
            for x, color in enumerate((0xff0000, 0xff00, 0xff, 0xffffff)):
                self.assertEqual(struct.unpack_from("<I", frame, x * 1024)[0], color)
            self.assertEqual(struct.unpack_from("<I", frame, 448 * 4096 + 448 * 4)[0],
                             0x00ff80 if success else 0x102030)
            self.assertEqual(struct.unpack_from("<I", frame, 320 * 4096 + 512 * 4)[0],
                             0x102030 if success else 0xff3040)

    def test_refuse_before_write_and_check_readback(self):
        for fault in ("stride", "bgr", "panned"):
            with self.subTest(fault=fault):
                self.assertFalse(self.render(1, fault))
        for fault in ("short write", "short read", "last byte"):
            with self.subTest(fault=fault):
                self.render(1, fault)


class MappingTest(unittest.TestCase):
    def setUp(self):
        self.words = {0x2007c004: 1 << 27, 0x2007c000: 0,
                      0x1010e000: 1, 0x1010e020: 0, 0x1010e02c: 0x0c000400, 0x1010e030: 1024,
                      0x1010e004: 0x08000c00, 0x1010e008: 0, 0x1010e010: 0x262020,
                      0x1010e06c: 0x0480000a, 0x1010e070: 0x006e046e,
                      0x1010e074: 0x02680002, 0x1010e078: 0x000a0262,
                      0x1010e034: 599 << 16 | 1023, 0x1010e038: 599 << 16 | 1023,
                      0x1010e300: 0x61000000, 0x1010e304: 1, 0x61000000: 0x62000001,
                      0x20050004: 1856, 0x20050008: 931, 0x2005000c: 11}
        self.words.update({0x62000000 + 4*y: 0x70000003 + 4096*y for y in range(600)})
        self.frame = b"".join(row_pixels(y) for y in range(600))

    def read(self, addr, size):
        if size == 4:
            return struct.pack("<I", self.words[addr])
        off = addr - 0x70000000
        self.assertTrue(0 <= off < len(self.frame))
        return self.frame[off:off+size]

    def test_require_complete_mapped_frame(self):
        verify_frame(self.read)
        self.frame = self.frame[:-1] + bytes([1])
        with self.assertRaisesRegex(ValueError, "row 599"):
            verify_frame(self.read)

    def test_panel_output_with_intact_pixels(self):
        for offset, bits in ((4, (0, 4, 10, 11, 27)), (8, (24,)), (0x10, (12,)),
                             (0x2c, (22, 24, 26, 27, 28)),
                             (0x6c, (0, 16)), (0x70, (0, 16)),
                             (0x74, (0, 16)), (0x78, (0, 16))):
            addr = 0x1010e000 + offset
            for bit in bits:
                self.words[addr] ^= 1 << bit
                with self.subTest(offset=offset, bit=bit), self.assertRaisesRegex(ValueError, "VOP"):
                    verify_frame(self.read)
                self.words[addr] ^= 1 << bit
        self.words[0x1010e010] ^= 0xff
        verify_frame(self.read)

    def test_reject_bad_routes(self):
        for addr, value in ((0x2007c004, 0), (0x2007c000, 1 << 27),
                            (0x1010e304, 0), (0x1010e030, 512), (0x20050008, 0),
                            (0x61000000, 0), (0x62000000, 0x68400003), (0x62000000, 0x1010e003),
                            (0x62000000, 0x70000001), (0x62000004, 0x70000003)):
            old = self.words[addr]
            self.words[addr] = value
            with self.subTest(addr=addr, value=value), self.assertRaises(ValueError):
                verify_frame(self.read)
            self.words[addr] = old
