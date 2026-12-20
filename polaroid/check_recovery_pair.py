#!/usr/bin/env python3
"""Compare the stock install-recovery declarations with local Android image prefixes."""
import argparse
import hashlib
from pathlib import Path
import re
import subprocess

from audit_system import SYSTEM_BYTES
from check_stock import BOOT, PAGE, RECOVERY, align, check_board, inspect, read_local, require
from recover_stock_apps import debugfs


def declarations(script):
    # Parse the declared inputs as data only. Do not execute shell or apply the patch.
    lines = [line.strip() for line in script.splitlines() if b"applypatch" in line]
    require(len(lines) == 2, "expected two applypatch lines")
    probe = re.fullmatch(rb"if ! applypatch -c MTD:recovery:([0-9]+):([0-9a-f]{40}); then",
                         lines[0])
    install = re.fullmatch(
        rb"applypatch -b /system/etc/recovery-resource\.dat MTD:boot:([0-9]+):([0-9a-f]{40})"
        rb" MTD:recovery ([0-9a-f]{40}) ([0-9]+) ([0-9a-f]{40}):/system/recovery-from-boot\.p"
        rb" && log .+", lines[1])
    require(probe and install, "unrecognized recovery declarations")
    require(probe[1] == install[4] and probe[2] == install[3] and install[2] == install[5],
            "conflicting source or target declarations")
    return (int(install[1]), install[2]), (int(probe[1]), probe[2])


def compare(script, boot, recovery, dtb):
    results = []
    components = []
    for (size, expected), data, limit in zip(declarations(script), (boot, recovery), (BOOT, RECOVERY)):
        kernel, resource, ramdisk, _ = inspect(data, limit, dtb)
        active = PAGE + align(len(kernel)) + align(ramdisk) + align(len(resource))
        require(active == size, "declared length differs from active image")
        components.append((kernel, resource))
        # SHA-1 is the legacy script's comparison format, not a provenance check.
        digest = hashlib.sha1(data[:active], usedforsecurity=False).hexdigest().encode()
        results.append((active, digest == expected))
    require(components[0] == components[1], "kernel or resources differ")
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("system", "dtb", "boot", "recovery"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    try:
        require(args.system.is_file() and args.system.stat().st_size == SYSTEM_BYTES,
                "expected a local 2 GiB system image")
        tree = read_local(args.dtb, BOOT)
        check_board(tree)
        results = compare(debugfs(args.system, "cat /bin/install-recovery.sh"),
                          read_local(args.boot, BOOT), read_local(args.recovery, RECOVERY), tree)
    except (OSError, subprocess.SubprocessError):
        parser.error("check local files, debugfs and fdtget")
    except ValueError as error:
        parser.error(str(error))
    for label, (size, match) in zip(("boot", "recovery"), results):
        print(f"{label}: {size} active bytes, declared SHA-1 {'matches' if match else 'MISMATCH'}")
    print("No script executed or patch applied. This does not authenticate a factory image.")
    return int(any(not match for _, match in results))


if __name__ == "__main__":
    raise SystemExit(main())
