import unittest

from check_stock_return import verify


BEFORE = (b"BEGIN\nMID4X10\n5.1.1\nvendor/product/board:5.1.1/test/1:user/test-keys\n"
          b"12345678-1234-4321-8765-123456789abc\n1\nEND\n")
AFTER = BEFORE.replace(b"9abc", b"9abd")


class StockReturnTest(unittest.TestCase):
    def test_completed_boot(self):
        verify(BEFORE.replace(b"\n", b"\r\n"), AFTER)

    def test_stale_session(self):
        with self.assertRaisesRegex(ValueError, "Same kernel"):
            verify(BEFORE, BEFORE)

    def test_different_build(self):
        with self.assertRaisesRegex(ValueError, "fingerprint"):
            verify(BEFORE, AFTER.replace(b"/test/", b"/other/"))

    def test_invalid_observations(self):
        for src, dst in ((b"\n1\n", b"\n0\n"), (b"MID4X10", b"OTHER"),
                         (b"5.1.1", b"5.1.2"), (b"12345678", b""),
                         (b"END\n", b""), (b"END\n", b"END\nextra\n")):
            with self.subTest(src=src, dst=dst):
                with self.assertRaises(ValueError):
                    verify(BEFORE.replace(src, dst), AFTER)
                with self.assertRaises(ValueError):
                    verify(BEFORE, AFTER.replace(src, dst))
