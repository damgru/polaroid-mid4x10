#!/usr/bin/env python3
"""Exercise AOSP init's recovery-mode handoff in diskless QEMU."""
import argparse
from pathlib import Path
import subprocess
import tempfile

if __package__:
    from .build import archive
    from .smoke import run_guest
else:
    from build import archive
    from smoke import run_guest


def receiver():
    with tempfile.TemporaryDirectory() as tmp:
        binary = Path(tmp) / "receiver"
        subprocess.run(["clang", "--target=armv7a-linux-gnueabi", "-nostdlib", "-static",
                        "-fuse-ld=lld", "-Wl,--build-id=none,-s,-z,max-page-size=4096",
                        Path(__file__).with_name("handoff.S"), "-o", binary], check=True)
        return binary.read_bytes()


def ramdisk(init):
    dirs = ("sys", "mnt", "debug_ramdisk", "second_stage_resources", "system", "system/bin")
    extra = [(d, 0o40755, b"") for d in dirs]
    # IsRecoveryMode() only checks for existence. Never run a recovery tool.
    extra.extend([("system/bin/recovery", 0o100400, b""),
                  ("system/bin/init", 0o100755, receiver())])
    return archive(init, extra)


def verify(log):
    markers = (b"init first stage started!", b"First stage mount skipped (recovery mode)",
               b"MIDB147PCE51: PID1 received selinux_setup", b"reboot: Restarting system")
    offset = 0
    for marker in markers:
        index = log.find(marker, offset)
        if index < 0 or b"Kernel panic" in log:
            raise ValueError(f"Failed at {marker!r}: {log[-2048:]!r}")
        offset = index + len(marker)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kernel", type=Path)
    parser.add_argument("init_first_stage", type=Path)
    args = parser.parse_args()
    payload = ramdisk(args.init_first_stage.read_bytes())
    verify(run_guest(args.kernel, payload, 1024, "rdinit=/init loglevel=8 panic=1"))
    print("AOSP recovery first stage reached selinux_setup and the probe restarted QEMU")
