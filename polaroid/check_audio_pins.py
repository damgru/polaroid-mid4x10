"""Check the optional ARMv7 audio PinnerService trial in a private desktop."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import tempfile

from audit_image import Ext4
from check_stock import read_local, require


LIBS = ("/system/lib/libaudiopolicymanagerdefault.so",
        "/system/lib/libaudiopolicycomponents.so",
        "/system/lib/libaudioclient_aidl_conversion.so")
APK = "/system/framework/framework-res.apk"
START = b"MID4X10-audio-pins-start"
END = b"MID4X10-audio-pins-end"
# Request only the system group. Exclude unrelated app names from the console.
PROBE = (b"echo " + START + b"; dumpsys -t 90 pinner | "
         b"sed -n '/^Group:system$/,/^Total Pinned = /p'; echo " + END + b"\n")


def expected(fs):
    sizes = {path: (fs.regular(path) + 4095) // 4096 * 4096 for path in LIBS}
    require(sum(sizes.values()) <= 1536 * 1024, "audio pins exceed the 1.5 MiB trial budget")
    return sizes


def check_overlay(old, new):
    key = b" array/config_defaultPinnerServiceFiles\n"
    original = key + b"      () (array) size=0\n        []\n"
    updated = key + b"      () (array) size=3\n        " + json.dumps(LIBS).encode() + b"\n"
    require(old.count(key) == old.count(original) == 1 and new == old.replace(original, updated),
            "expected only the three audio pins in aapt2 output")


def check_snapshot(log, sizes):
    lines = log.replace(b"\r\n", b"\n").split(b"\n")
    require(lines.count(START) == lines.count(END) == 1, "missing or repeated pinner snapshot")
    sample = lines[lines.index(START) + 1:lines.index(END)]
    require(sample.count(b"Group:system") == 1, "missing system pin group")
    group = sample.index(b"Group:system")
    rows = [line for line in sample[group + 1:] if line.startswith(b"  /") or b" pinned:" in line]
    require(len(rows) == len(sizes), "unexpected number of pins")
    for path, size in sizes.items():
        pattern = rb"  " + re.escape(path.encode()) + rb" pinned: " + str(size).encode()
        pattern += rb" bytes \([0-9]+[.,][0-9]{2} MB\) pinlist:false"
        require(sum(bool(re.fullmatch(pattern, line)) for line in rows) == 1, "wrong pin for " + path)
    total = sum(sizes.values())
    sums = [i for i, line in enumerate(sample) if line.startswith(b"Total Pinned = ")]
    require(len(sums) == 1 and sums[0] > max(map(sample.index, rows)) and
            sample[sums[0]].startswith(f"Total Pinned = {total} (".encode()), "wrong system pin total")
    return total


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("control", type=Path)
    parser.add_argument("trial", type=Path)
    parser.add_argument("aapt2", type=Path)
    parser.add_argument("--guest", type=Path)
    args = parser.parse_args()
    control, trial = Ext4(args.control), Ext4(args.trial)
    sizes = expected(trial)
    with tempfile.TemporaryDirectory() as tmp:
        def dump(fs):
            path = Path(tmp) / "framework-res.apk"
            path.write_bytes(fs.contents(APK, limit=64 << 20))
            return subprocess.check_output([args.aapt2, "dump", "resources", path], timeout=120)
        check_overlay(dump(control), dump(trial))
    for path in LIBS:
        require(control.contents(path) == trial.contents(path), "changed audio library")
    print("PASS audio resource delta, expected bytes", sum(sizes.values()))
    if args.guest:
        print("PASS system group pinned bytes", check_snapshot(read_local(args.guest, 128 << 20), sizes))


if __name__ == "__main__":
    main()
