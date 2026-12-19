"""Network boot evidence must come from the right APEX and init processes."""
import unittest

from check_network_boot import check_first_registration, check_network_boot


LOG = b"""init: processing action (load-bpf-programs) from (/system/etc/init/netbpfload.rc:38)
init: ... started service 'bpfloader' has pid 344
NetBpfLoad: /apex/com.android.tethering/bin/netbpfload api:37/3700 kver:7030009 (32-on-arm32:4k) libbpf: v1.4
NetBpfLoad: Experimental MID4X10 ARMv7 networking
NetBpfLoad: Loaded object: /apex/com.android.tethering/etc/bpf/mainline/offload.o, libbpf: 0
NetBpfLoad: Loaded object: /apex/com.android.tethering/etc/bpf/mainline/test.o, libbpf: 1
NetBpfLoad: Loaded object: /apex/com.android.tethering/etc/bpf/mainline/clatd.o, libbpf: 1
NetBpfLoad: Loaded object: /apex/com.android.tethering/etc/bpf/mainline/dscpPolicy.o, libbpf: 1
NetBpfLoad: Loaded object: /apex/com.android.tethering/etc/bpf/mainline/netd.o, libbpf: 1
NetBpfLoad: success.
init: Service 'bpfloader' (pid 344) exited with status 0 waiting took 1.0 seconds
init: ... started service 'netd1shot' has pid 352
init: Service 'netd1shot' (pid 352) exited with status 0 waiting took 0.1 seconds
init: ... started service 'netd' has pid 354
"""


class NetworkBootTest(unittest.TestCase):
    def test_require_every_stage_in_order(self):
        check_network_boot(LOG.replace(b"\n", b"\r\n"))
        lines = LOG.splitlines(keepends=True)
        for i in range(len(lines)):
            with self.subTest(line=i), self.assertRaises(ValueError):
                check_network_boot(b"".join(lines[:i] + lines[i + 1:]))
        with self.assertRaises(ValueError):
            check_network_boot(b"".join(lines[:-2] + lines[-2:][::-1]))

    def test_loader_only_never_implies_netd_passed(self):
        log = LOG.partition(b"init: Service 'netd1shot'")[0] + b"init: Service 'netd1shot' (pid 352) received SIGABRT"
        check_network_boot(log, loader_only=True)
        with self.assertRaisesRegex(ValueError, "netd1shot"):
            check_network_boot(log)
        for bad in (log.replace(b"netd.o", b"netd@funcs.o"), log.replace(b"status 0", b"status 38"),
                    log.replace(b"NetBpfLoad: success.", b"")):
            with self.assertRaises(ValueError):
                check_network_boot(bad, loader_only=True)

    def test_wrong_boot_or_failed_programs(self):
        for bad in (LOG + LOG, LOG.replace(b"pid 352)", b"pid 356)"),
                    LOG.replace(b"pid 354", b"pid 344"), LOG.replace(b"api:37", b"api:36"),
                    LOG.replace(b"32-on-arm32", b"32-on-arm64"), LOG.replace(b"status 0", b"status 8"),
                    b"NetBpfLoad: disabling mainline use of eBPF.\n" + LOG, b"avc:  denied\n" + LOG,
                    b"NetBpfLoad: MID4X10 BPF map ABI check failed\n" + LOG):
            with self.assertRaises(ValueError):
                check_network_boot(bad)

    def test_self_test_checkpoint_does_not_certify_daemon(self):
        log = LOG + b"init: Service 'netd' (pid 354) exited with status 1\n" + LOG.splitlines(True)[-1]
        check_network_boot(log, self_test_only=True)
        with self.assertRaisesRegex(ValueError, "one netd start"):
            check_network_boot(log)
        for bad in (log.replace(b"352", b"344"), log.replace(b"pid 352)", b"pid 355)"),
                    log.replace(b"pid 352) exited with status 0", b"pid 352) received SIGABRT")):
            with self.assertRaises(ValueError):
                check_network_boot(bad, self_test_only=True)

    def test_registration_matches_first_daemon_not_restart(self):
        console = LOG + b"init: ... started service 'netd' has pid 391\n"
        rows = [b"01-01 01:23:45.123456  root   354   354 I netd    : " + msg + b"\n"
                for msg in (b"netd starting", b"libnetd_updatable_init success",
                            b"Registering NetdNativeService: 10us", b"Registering MDnsService: 5us",
                            b"Netd started in 100us")]
        check_first_registration(console, b"".join(rows))
        for index in range(len(rows)):
            bad = rows.copy()
            bad[index] = bad[index].replace(b"354", b"391")
            with self.assertRaises(ValueError):
                check_first_registration(console, b"".join(bad))
        with self.assertRaises(ValueError):
            check_first_registration(console, b"".join(reversed(rows)))
