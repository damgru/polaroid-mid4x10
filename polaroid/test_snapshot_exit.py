"""Check split-monitor exit and optionally replay an isolated Linux QEMU overlay."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, call

from ram.rockchip_boot import stop_snapshot


class SnapshotExitTest(unittest.TestCase):
    def test_normal(self):
        vm = Mock()
        vm.poll.return_value = None
        stop_snapshot(vm)
        self.assertEqual(vm.mock_calls, [call.poll(), call.terminate(), call.wait(timeout=10)])

    def test_reaped(self):
        vm = Mock()
        vm.poll.return_value = 0
        stop_snapshot(vm)
        self.assertEqual(vm.mock_calls, [call.poll(), call.wait()])

    def test_timeout(self):
        vm = Mock()
        vm.poll.return_value = None
        vm.wait.side_effect = [subprocess.TimeoutExpired("qemu", 10), -9]
        stop_snapshot(vm)
        self.assertEqual(vm.mock_calls, [call.poll(), call.terminate(), call.wait(timeout=10),
                                         call.kill(), call.wait()])

    @unittest.skipUnless(os.environ.get("DW_SNAPSHOT_QEMU"), "Linux QEMU and qemu-img")
    def test_pending_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp).resolve()
            card = directory / "card"
            empty = bytes(8 * 1024 * 1024)
            card.write_bytes(empty)
            cmd = [os.environ["DW_SNAPSHOT_QEMU"], "-M", "virt", "-cpu", "cortex-a7",
                   "-S", "-nodefaults", "-display", "none", "-qmp", "stdio", "-drive",
                   f"if=none,id=sys,format=raw,snapshot=on,file={card}"]
            expected = bytearray(empty)
            with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL,
                                  env={**os.environ, "TMPDIR": str(directory)}) as vm:
                try:
                    self.assertIn("QMP", json.loads(vm.stdout.readline()))
                    self.request(vm, "qmp_capabilities")
                    fds = [fd for fd in Path(f"/proc/{vm.pid}/fd").iterdir()
                           if str(fd.readlink()).startswith(str(directory / "vl."))]
                    self.assertEqual(len(fds), 1)
                    with fds[0].open("rb") as overlay:
                        for offset in (512, 32768, 983040):
                            self.request(vm, "human-monitor-command", {
                                "command-line": f'qemu-io sys "write -P 0x5a {offset} 4096"'})
                            expected[offset:offset + 4096] = b"\x5a" * 4096
                        stop_snapshot(vm)
                        self.assertEqual(vm.returncode, 0)
                        with (directory / "snapshot").open("wb") as target:
                            shutil.copyfileobj(overlay, target)
                finally:
                    if vm.poll() is None:
                        vm.kill()
            for args in (["rebase", "-u", "-f", "qcow2", "-F", "raw", "-b", "card", "snapshot"],
                         ["convert", "-f", "qcow2", "-O", "raw", "snapshot", "after"]):
                subprocess.run(["qemu-img", *args], cwd=directory, check=True, timeout=15)
            self.assertTrue(card.read_bytes() == empty)
            self.assertTrue((directory / "after").read_bytes() == expected)

    def request(self, vm, command, arguments=None):
        vm.stdin.write(json.dumps({"execute": command, "arguments": arguments or {}}).encode() + b"\n")
        vm.stdin.flush()
        for line in vm.stdout:
            # HMP qemu-io can also print its byte count on standard output.
            if line.startswith(b"{"):
                response = json.loads(line)
                if "event" not in response:
                    self.assertIn("return", response)
                    return
        self.fail("missing QMP response")
