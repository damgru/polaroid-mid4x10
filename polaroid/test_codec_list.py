import unittest

from check_codec_list import TYPES, inventory


CONSOLE = b"""Kernel command line: test
init: ... started service 'media.codeclist.generator' has pid 29
servicemanager: Caller(pid=29,uid=1013,sid=u:r:mediacodeclist_generator:s0) Found android.hardware.media.c2.IComponentStore/software in framework VINTF manifest.
init: Service 'media.codeclist.generator' (pid 29) exited with status 0 oneshot
"""
STAMP = b"01-01 01:01:01.100000 media 29 32 I "
BEGIN = STAMP + b"MediaCodecListGenerator: Generating MediaCodecList...\n"
SERVICES = STAMP + b'Codec2Client: Available Codec2 services: "software" "__ApexCodecs__"\n'
VIDEO = b"".join(STAMP + b"Codec2InfoBuilder: adding type 'video/" + name + b"'\n" for name in TYPES)
END = STAMP + b"MediaCodecListGenerator: MediaCodecList generated and serialized (1234 bytes).\n"
LOG = BEGIN + SERVICES + VIDEO + END


class CodecListTest(unittest.TestCase):
    def test_inventory(self):
        self.assertEqual(inventory(CONSOLE, LOG), 1234)
        self.assertEqual(inventory(CONSOLE, LOG.replace(b"\n", b"\r\n")), 1234)

    def test_transport(self):
        for old, new in ((b"pid=29", b"pid=28"), (b"uid=1013", b"uid=1000"),
                         (b"software", b"default"), (b"status 0", b"status 1")):
            with self.assertRaises(ValueError):
                inventory(CONSOLE.replace(old, new), LOG)

    def test_incomplete_or_unrelated(self):
        for log in (LOG.replace(b'"software" ', b""), LOG.replace(b"vp9", b"other"),
                    BEGIN + SERVICES + VIDEO.replace(b"29 32", b"29 33") + END,
                    BEGIN + SERVICES + END + VIDEO, BEGIN + SERVICES + BEGIN + VIDEO + END):
            with self.assertRaises(ValueError):
                inventory(CONSOLE, log)
