"""Reject skipped ARM32 tests, incomplete logs and stale staging symlinks."""
from pathlib import Path
import tempfile
import unittest

from check_boringssl_boot import CONFIGS, SERVICES, check_files, verify


def fixture():
    rows = [f"init: Parsing file /{name}..." for name in CONFIGS]
    for pid, name in enumerate(SERVICES, 40):
        rows += [f"init: ... started service '{name}' has pid {pid}",
                 f"init: Service '{name}' (pid {pid}) exited with status 0 waiting took 1 seconds"]
    return "\r\n".join(rows).encode()


class SelfTests(unittest.TestCase):
    def test_imports_and_pids(self):
        log = fixture()
        verify(log)
        for row in log.splitlines():
            with self.subTest(row=row), self.assertRaises(ValueError):
                verify(log.replace(row, b""))
        for bad in (log + log, log.replace(b"(pid 41)", b"(pid 43)"),
                    log.replace(b"status 0", b"status 1", 1),
                    log + b"init: Unable to read config file '/" + CONFIGS[0].encode() + b"'"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                verify(bad)

    def test_staged_files(self):
        with tempfile.TemporaryDirectory() as work:
            product = Path(work)
            for name in CONFIGS:
                path = product / ("system/" + name if name.startswith("vendor/") else name)
                path.parent.mkdir(parents=True)
                source = path.with_name(path.name.replace("zygote32", "zygote64_32"))
                source.write_bytes(b"init action")
                path.write_bytes(source.read_bytes())
            check_files(product)
            path.write_bytes(b"different")
            with self.assertRaises(ValueError):
                check_files(product)
            path.unlink()
            path.symlink_to(source.name)
            with self.assertRaises(ValueError):
                check_files(product)
