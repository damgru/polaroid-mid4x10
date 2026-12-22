"""Regression controls for the ARM seeder probe and init contract."""
from pathlib import Path
import tempfile
import unittest

from ram import rng_fault
from ram.seeder_smoke import RC, check_log, check_services


STOCK = """on early-init
    start prng_seeder
service prng_seeder /system/bin/prng_seeder
    user prng_seeder
    group prng_seeder
    stdio_to_kmsg
    socket prng_seeder stream+listen 0666 prng_seeder prng_seeder
"""
ERROR = (b"prng_seeder: Hanging forever because setup failed: Timed out initializing conditioner\n"
         b"    1: HWRNG read failed\n    2: No such device (os error 19)\n")
LOG = (b"binderfs protocol 8 x3 ready\n" + ERROR + b"seeder trial 0 done\n" + ERROR +
       b"seeder trial 1 done\nseeder trial 2 done\nseeder trial 3 done\nAndroid child exited cleanly\n"
       b"reboot: Restarting system\n")


class SeederTest(unittest.TestCase):
    def test_override_preserves_identity_and_socket(self):
        rc = RC.read_text()
        check_services(STOCK, rc)
        for option in ("override", "user prng_seeder", "stream+listen", "0666",
                       "--timeout-ms 5000", "--retry-interval-ms 100"):
            with self.subTest(option=option), self.assertRaises(ValueError):
                check_services(STOCK, rc.replace(option, ""))

    def test_upstream_change_requires_review(self):
        with self.assertRaises(ValueError):
            check_services(STOCK + "    disabled\n", RC.read_text())

    def test_four_trials(self):
        check_log(LOG)

    def test_fault_results_required_before_controls(self):
        marker = rng_fault.PASS + b"\n"
        check_log(LOG.replace(ERROR, marker + ERROR, 1), faults=True)
        for log in (LOG, marker + LOG, LOG + marker, LOG.replace(ERROR, marker + ERROR)):
            with self.assertRaises(ValueError):
                check_log(log, faults=True)

    def test_two_crypto_v1_clients(self):
        reads = (rng_fault.READ + b"\n") * 3
        log = LOG.replace(ERROR, rng_fault.PASS + b"\n" + ERROR, 1)
        for marker in (b"seeder trial 2 done", b"seeder trial 3 done"):
            log = log.replace(marker, reads + marker)
        check_log(log, faults=True, crypto=True)
        for bad in (log.replace(reads, b"", 1), log.replace(b"64 bytes", b"32 bytes", 1),
                    log.replace(reads, b"", 1).replace(reads, reads * 2), log + reads):
            with self.assertRaises(ValueError):
                check_log(bad, faults=True, crypto=True)
        with self.assertRaises(ValueError):
            check_log(log, crypto=True)

    def test_crypto_v1_rejects_mixed_transports(self):
        from ram.smoke import run_guest
        for options in ({"virtio_rng": True}, {"dtb": Path("board")}, {"sd": True}):
            with self.assertRaisesRegex(ValueError, "isolated diskless"):
                run_guest(None, None, 512, crypto_v1_qemu=Path("unused"), **options)

    def test_wrong_driver(self):
        with self.assertRaisesRegex(ValueError, "revision"):
            rng_fault.callbacks(b"wrong source")

    def test_matching_kernel_and_transport(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            kernel = root / "arch/arm/boot/zImage"
            module = root / "virt-rng/virtio-rng.ko"
            for item in (kernel, module):
                item.parent.mkdir(parents=True)
                item.touch()
            config = root / ".config"
            base = "CONFIG_ARM=y\nCONFIG_PM=y\nCONFIG_MODULES=y\n"
            config.write_text(base + "# CONFIG_HW_RANDOM is not set\n")
            self.assertTrue(rng_fault.needs_core(root, kernel, module))
            config.write_text(base + "CONFIG_HW_RANDOM=y\n# CONFIG_HW_RANDOM_VIRTIO is not set\n")
            self.assertFalse(rng_fault.needs_core(root, kernel, module))
            for image, transport in ((config, module), (kernel, config)):
                with self.assertRaisesRegex(ValueError, "fault test build"):
                    rng_fault.needs_core(root, image, transport)
            for invalid in ("CONFIG_HW_RANDOM=m", "CONFIG_HW_RANDOM=y\nCONFIG_HW_RANDOM_VIRTIO=y"):
                config.write_text(base + invalid)
                with self.assertRaisesRegex(ValueError, "standalone"):
                    rng_fault.needs_core(root, kernel, module)

    def test_false_success(self):
        for log in (LOG + ERROR, LOG.replace(ERROR, b"", 1), LOG.replace(b"19)", b"13)"),
                    LOG.replace(b"trial 2", b"trial 1"), LOG.replace(b"child exited", b"bad"),
                    LOG + b"Unhandled fault", LOG + b"Internal error:", LOG + b"Android child failed",
                    LOG + b"seeder test failed", LOG + b"Kernel panic", LOG + b"launch terminated",
                    LOG.replace(ERROR, b"") + ERROR * 2):
            with self.subTest(log=log), self.assertRaises(ValueError):
                check_log(log)


class JitterSeederTest(unittest.TestCase):
    def test_queued_requests(self):
        from ram.seeder_queue import check_log as check_queue
        log = b"""binderfs protocol 8 x3 ready
queue pending before exec=16
jent-init conditioned 192 bytes
queue startup complete=16
jent-init reseeded after 256 requests
jent-init reseeded after 256 requests
queue complete=513 bytes=496 EOF each
Android child exited cleanly
reboot: Restarting system
"""
        check_queue(log.replace(b"\n", b"\r\n"))
        for line in log.splitlines(keepends=True):
            with self.subTest(line=line), self.assertRaises(ValueError):
                check_queue(log.replace(line, b"", 1))
        lines = log.splitlines(keepends=True)
        for bad in (log + lines[4], log + b"queue failed", log + b"Kernel panic",
                    log.replace(b"exec=16", b"exec=160"), log.replace(b"496", b"495"),
                    b"".join(lines[:1] + [lines[2], lines[1]] + lines[3:])):
            with self.assertRaises(ValueError):
                check_queue(bad)

    def test_guest_requires_exact_reseed_boundaries(self):
        from ram.jitter_smoke import check_log as check_jitter

        log = b"""binderfs protocol 8 x3 ready
jitter waiting client=1
jitter partial client=1 consumed=191
jitter served client=1 bytes=496
jitter served client=256 bytes=496
jitter waiting client=257
jitter partial client=257 consumed=191
jitter served client=257 bytes=496
jitter served client=512 bytes=496
jitter waiting client=513
jitter partial client=513 consumed=191
prng_seeder: launch terminated: Err(HWRNG read failed in reseed

Caused by:
    early eof)
jitter rejected client=513 exit=255
Android child exited cleanly
reboot: Restarting system
"""
        check_jitter(log)
        for line in log.splitlines():
            if line.startswith(b"jitter "):
                with self.subTest(line=line), self.assertRaises(ValueError):
                    check_jitter(log.replace(line, b""))
        for bad in (log.replace(b"early eof", b"other error"), log.replace(b"exit=255", b"exit=0"),
                    log.replace(b"client=257", b"client=256"), log + b"Kernel panic",
                    log + b"jitter served client=513 bytes=496", log + b"launch terminated",
                    log.replace(b"consumed=191", b"consumed=192"), log.replace(b"bytes=496", b"bytes=495")):
            with self.assertRaises(ValueError):
                check_jitter(bad)
