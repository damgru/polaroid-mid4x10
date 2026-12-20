"""Synthetic ARM syscall and kallsyms tables only."""
import struct
import unittest

import check_stock_kexec as check


COUNT = 260
TABLE = 64


def fixture(extra=b"pad"):
    base = 0x10000
    image = bytearray(1536)
    names = [b"start", b"sys_read", b"sys_write", b"sys_open", b"sys_close", b"sys_getpid",
             b"sys_reboot", b"sys_ni_syscall", b"sys_kexec_load", b"compat_sys_kexec_load",
             b"sys_call_table", extra]
    addresses = [base, *range(base + 4, base + 28, 4), *([base + 32] * 3)]
    addresses += [base + TABLE] * (COUNT - len(addresses))
    for i, nr in enumerate((3, 4, 5, 6, 20, 88), 1):
        struct.pack_into("<I", image, TABLE + 4 * nr, addresses[i])
    struct.pack_into("<I", image, TABLE + 347 * 4, base + 32)
    image.extend(struct.pack(f"<{COUNT}I", *addresses))
    image.extend(struct.pack("<I12x", COUNT))
    for i in range(COUNT):
        image.extend((1, min(i, len(names) - 1)))
    image.extend(bytes(-len(image) % 16))
    markers = len(image)
    image.extend(struct.pack("<II8x", 0, 512))
    offsets, start = [], len(image)
    for i in range(256):
        offsets.append(len(image) - start)
        image.extend((b"T" + names[i] if i < len(names) else b"") + b"\0")
    image.extend(bytes(-len(image) % 16))
    image.extend(struct.pack("<256H", *offsets))
    return image, markers


class KexecTest(unittest.TestCase):
    def test_stub(self):
        check.verify(fixture()[0], COUNT)

    def test_corruption_or_different_dispatch(self):
        data, markers = fixture()
        for offset in (TABLE + 4 * 3, TABLE + 4 * 347, 1536 + 4 * 8, 1536 + 4 * 9,
                       1536 + COUNT * 4, markers + 4, -1):
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                bad = data.copy()
                bad[offset] ^= 1
                check.verify(bad, COUNT)

    def test_other_kexec_evidence(self):
        for name in (b"sys_kexec_file_load", b"machine_kexec", b"sys_kexec_load"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                check.verify(fixture(name)[0], COUNT)

    def test_truncation(self):
        with self.assertRaises(ValueError):
            check.verify(fixture()[0][:-1], COUNT)


if __name__ == "__main__":
    unittest.main()
