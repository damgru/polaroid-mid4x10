"""Check first-boot zram timing and ART results in a disposable ARM VM."""
import argparse
from pathlib import Path
import re

from audit_image import Ext4
from check_stock import read_local, require
from ram.sd_card import MIB


def check_swap(log):
    start = log.find(b"processing action (post-fs) from (/system/etc/init/mid4x10-zram.rc:")
    swaps = list(re.finditer(rb"Adding [^\n]+ swap on [^\n]+", log))
    require(len(swaps) == 1 and re.match(rb"Adding 524284k swap on /dev/block/zram0\.\s+Priority:100 ",
                                       swaps[0][0]), "expected only 512 MiB zram0 swap")
    mount = log.find(b"__mount(source=/dev/block/by-name/mid4x10-data,target=/data,type=ext4)=0: Success")
    signing = log.find(b"starting service 'odsign'")
    end = log.find(b"starting service 'bpfloader'")
    require(0 <= start < swaps[0].start() < mount < signing < end, "incomplete or late swap setup")
    for failure in (b"__vm_enough_memory:", b"Out of memory:", b"oom-kill:", b"crash_dump32",
                    b"mkswap failed", b"avc:  denied", b"avc: denied"):
        require(failure not in log[:end], "guest fault before BPF loading: " + failure.decode())


def check_artifacts(fs):
    # AOSP 17 frameworks/proto_logging/stats/atoms/art/odrefresh_extension_atoms.proto
    metrics = fs.contents("/misc/odsign/metrics/odsign-metrics.txt")
    records = [line for line in metrics.splitlines() if line.startswith(b"odsign_record ")]
    require(records == [b"odsign_record 1"], "odsign did not report STATUS_ALL_OK")
    cache = fs.read("ls -p", "/misc/apexdata/com.android.art/dalvik-cache/arm")
    require(b".oat/" in cache or b".odex/" in cache, "missing compiled ARM artifacts")
    tombstones = fs.read("ls -p", "/tombstones")
    require(b"/.//" in tombstones and b"tombstone_" not in tombstones,
            "guest tombstones present or directory missing")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("console", type=Path)
    parser.add_argument("data", type=Path, help="unmounted 4 GiB test data partition after shutdown")
    args = parser.parse_args()
    require(args.data.is_file() and not args.data.is_symlink() and args.data.stat().st_size == 4096 * MIB,
            "expected a regular 4 GiB test image")
    check_swap(read_local(args.console, 64 << 20))
    check_artifacts(Ext4(args.data))
    print("Early zram and on-device ART compilation passed. Later boot stages are unchecked.")
