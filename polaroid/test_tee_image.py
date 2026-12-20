"""Reject partial secure and normal world traces from the product VM."""
import unittest

from tee_image import frames, verify


class ProductTest(unittest.TestCase):
    def test_scanout_after_service_start(self):
        first = b"MID4X10 VKMS 1024x600 planes=1 varied=1 crc=1000abcd\r\n"
        second = first.replace(b"1000abcd", b"cafefeed")
        start = b"init: ... started service 'surfaceflinger' has pid 222\n"
        self.assertFalse(frames(first + second + start))
        self.assertEqual(frames(start + first * 2 + second.replace(b"varied=1", b"varied=0")
                                + second.replace(b"1024x600", b"800x600")), {b"1000abcd"})
        self.assertEqual(len(frames(start + first + second)), 2)

    def test_evidence(self):
        services = ("vendor.mid4x10-keymint", "keystore2", "zygote", "surfaceflinger")
        events = [f"init: ... started service '{name}' has pid {pid}".encode()
                  for pid, name in enumerate(services, 220)]
        events.extend([
            b"optee: initialized driver",
            b"apexd: Marking APEXd as activated",
            b"init: Service 'exec 5 (/system/bin/vdc keymaster earlyBootEnded)' (pid 228) exited with status 0 waiting",
        ])
        for name in (b"keymint.IKeyMintDevice", b"sharedsecret.ISharedSecret"):
            events.append(b"servicemanager: Caller(pid=220,uid=9999,sid=u:r:hal_keymint_default:s0) Found "
                          b"android.hardware.security." + name + b"/default in device VINTF manifest.")
        normal = b"\n".join(events)
        secure = (b"I/TA: MID4X10 SharedSecret single-participant check returned\n"
                  b"I/TA: MID4X10 KeyMint confirmed early boot ended\n"
                  b"I/TA: MID4X10 KeyMint accepted MODULE_HASH\n")
        verify(normal, secure)
        for event in events:
            with self.subTest(event=event), self.assertRaises(ValueError):
                verify(normal.replace(event, b""), secure)
        for bad in (secure * 2, secure.replace(b"MODULE_HASH", b""), secure + b"Panic"):
            with self.assertRaises(ValueError):
                verify(normal, bad)
        for bad in (normal + b"\ninit: Service 'keystore2' (pid 221) received signal 6",
                    normal.replace(b"Caller(pid=220", b"Caller(pid=222"), normal + events[0]):
            with self.assertRaises(ValueError):
                verify(bad, secure)
