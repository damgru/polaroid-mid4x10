"""Check first-boot zram timing and ART results in a disposable ARM VM."""
import argparse
from pathlib import Path
import re
import xml.etree.ElementTree as ET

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


CACHE = "/misc/apexdata/com.android.art/dalvik-cache"


def check_precompiled(fs, system):
    # odrefresh still writes cache-info on a blank /data. Trigger 1 alone
    # cannot distinguish this case from recompilation after an APEX update.
    metrics = ET.fromstring(fs.contents("/misc/odrefresh/odrefresh-metrics.xml"))
    require(metrics.tag == "odrefresh_metrics" and
            metrics.findtext("odrefresh_metrics_version") == "4" and
            metrics.findtext("stage_reached") == "60" and metrics.findtext("status") == "1",
            "expected complete Android 17 odrefresh metrics")
    for group in ("primary_bcp", "secondary_bcp", "system_server"):
        result = metrics.find(group + "_dex2oat_result")
        require(result is not None and result.attrib == {"status": "5", "exit-code": "-1", "signal": "0"}
                and metrics.findtext(group + "_compilation_millis") == "0",
                f"expected no dex2oat invocation for {group}")
    cache = ET.fromstring(fs.contents(CACHE + "/cache-info.xml"))
    module = cache.find("artModuleInfo")
    require(module is not None and module.get("name") == "com.android.art" and
            module.get("versionCode") == metrics.findtext("art_apex_version") and
            module.get("versionCode", "").isdigit(), "ART cache version mismatch")
    props = cache.findall("./systemProperties/item[@k='ro.dalvik.vm.enable_uffd_gc']")
    require(len(props) == 1 and props[0].get("v") == "true", "expected ART userfaultfd GC")
    require(not re.search(rb"\.(?:art|oat|odex|vdex)/", fs.read("ls -p", CACHE + "/arm")),
            "unexpected local ARM artifacts")
    for path in ("arm/boot.art", "arm/boot.oat", "boot.vdex", "oat/arm/services.odex"):
        system.regular("/system/framework/" + path)
    system.link("system/framework/arm/boot.vdex", "../boot.vdex")


def check_artifacts(fs, system=None):
    # AOSP 17 frameworks/proto_logging/stats/atoms/art/odrefresh_extension_atoms.proto
    metrics = fs.contents("/misc/odsign/metrics/odsign-metrics.txt")
    records = [line for line in metrics.splitlines() if line.startswith(b"odsign_record ")]
    require(records == [b"odsign_record 1"], "odsign did not report STATUS_ALL_OK")
    if system is None:
        cache = fs.read("ls -p", CACHE + "/arm")
        require(b".oat/" in cache or b".odex/" in cache, "missing compiled ARM artifacts")
    else:
        check_precompiled(fs, system)
    tombstones = fs.read("ls -p", "/tombstones")
    require(b"/.//" in tombstones and b"tombstone_" not in tombstones,
            "guest tombstones present or directory missing")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("console", type=Path)
    parser.add_argument("data", type=Path, help="unmounted 4 GiB test data partition after shutdown")
    parser.add_argument("--precompiled", type=Path, metavar="RAW_SYSTEM",
                        help="require reuse of the raw ext4 system image's ARM artifacts on fresh data")
    args = parser.parse_args()
    require(args.data.is_file() and not args.data.is_symlink() and args.data.stat().st_size == 4096 * MIB,
            "expected a regular 4 GiB test image")
    check_swap(read_local(args.console, 64 << 20))
    if args.precompiled:
        require(args.precompiled.is_file() and not args.precompiled.is_symlink(),
                "expected a regular raw test system image")
        check_artifacts(Ext4(args.data), Ext4(args.precompiled))
        print("Early zram and precompiled ART checks passed. Later boot stages are unchecked.")
    else:
        check_artifacts(Ext4(args.data))
        print("Early zram and on-device ART compilation passed. Later boot stages are unchecked.")
