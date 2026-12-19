import unittest

from check_vm_keystore import SERVICES, check_vm_keystore


class VmKeystoreTest(unittest.TestCase):
    def test_require_live_services_and_successful_exit(self):
        starts, calls = [], []
        for pid, (name, domain, interface) in enumerate(SERVICES, 123):
            number = str(pid).encode()
            starts.append(b"init: ... started service '" + name + b"' has pid " + number)
            calls.append(b"servicemanager: Caller(pid=" + number + b",uid=1000,sid=u:r:" +
                         domain + b":s0) Found " + interface + b" in device VINTF manifest.")
        end = b"init: Service 'exec 5 (/system/bin/vdc keymaster earlyBootEnded)' (pid 247) exited with status 0"
        log = b"\r\n".join(starts + calls + [end])
        check_vm_keystore(log)
        for line in starts + calls + [end]:
            with self.assertRaises(ValueError):
                check_vm_keystore(log.replace(line, b""))
        for bad in (log.replace(b"status 0", b"status 10"), log.replace(b"pid=123", b"pid=126"),
                    log.replace(b"u:r:keystore:", b"u:r:init:"), starts[0] + b"\n" + log,
                    log.replace(end, b"init: Service 'keystore2' received SIGABRT\n" + end),
                    log.replace(calls[0], b"") + b"\n" + calls[0]):
            with self.assertRaises(ValueError):
                check_vm_keystore(bad)
