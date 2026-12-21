"""Check only the VM security service milestone in an Android init console."""
import argparse
from pathlib import Path
import re

from check_stock import require


SERVICES = (
    (b"keystore2", b"keystore", b"android.system.keystore2.IKeystoreService/default"),
    (b"vendor.gatekeeper_nonsecure", b"hal_gatekeeper_default",
     b"android.hardware.gatekeeper.IGatekeeper/default"),
    (b"vendor.keymint-default", b"hal_keymint_default",
     b"android.hardware.security.keymint.IKeyMintDevice/default"),
)


def check_vm_keystore(log):
    end = re.search(rb"init: Service 'exec \d+ \(/system/bin/vdc keymaster earlyBootEnded\)' "
                    rb"\(pid \d+\) exited with status 0\b", log)
    require(end, "missing successful earlyBootEnded exit")
    early = log[:end.start()]
    pids = set()
    for service, domain, interface in SERVICES:
        name = service.decode()
        quoted = b"service '" + service + b"'"
        starts = list(re.finditer(rb"init: \.\.\. started " + re.escape(quoted) + rb" has pid (\d+)\b", early))
        require(len(starts) == 1, f"expected a single {name} start")
        pid = starts[0].group(1)
        require(pid not in pids, "service PID reused")
        pids.add(pid)
        caller = (rb"servicemanager: Caller\(pid=" + pid + rb",uid=\d+,sid=u:r:" + domain +
                  rb":s0\) Found " + re.escape(interface) + rb" in (device|framework) VINTF manifest\.")
        require(re.search(caller, early[starts[0].end():]), f"missing {name} VINTF lookup")
        require(b"init: Service '" + service + b"'" not in early, f"{name} exited during startup")


def check_vm_snapshots(log, size):
    """Require one complete sequence without stitching overlapping kernel ring samples."""
    require(size > 0 and log and len(log) % (size + 1) == 0, "incomplete VM kernel sample")
    for service, _, _ in SERVICES:
        tag = re.escape(b"'" + service + b"'")
        starts = set(re.findall(rb"init: \.\.\. started service " + tag + rb" has pid (\d+)\b", log))
        require(len(starts) == 1 and b"init: Service '" + service + b"'" not in log,
                "missing or restarted VM security service")
    complete = False
    for offset in range(0, len(log), size + 1):
        require(log[offset] == 0, "missing VM sample delimiter")
        sample = log[offset + 1:offset + 1 + size]
        if not complete:
            try:
                check_vm_keystore(sample)
            except ValueError:
                continue  # The ring may wrap or the command may still be running.
            complete = True
    require(complete, "no complete VM keystore handoff in one kernel sample")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("console", type=Path)
    check_vm_keystore(parser.parse_args().console.read_bytes())
    print("VM services reached earlyBootEnded. Full boot and hardware security remain unverified.")
