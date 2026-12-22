"""Identify an enumerated microSD on stock MID4X10 from a read-only sysfs snapshot.

Run --shell to print the fixed remote command. Pipe its adb shell output back
without options. Exit 0 means SD enumerated, 1 means none enumerated, 2 means
inconclusive. Enumeration says nothing about readability or safe installation.
"""
import argparse
from pathlib import Path
import re
import sys


# Legacy adb shell can lose the remote exit status. Require a complete frame,
# including successful directory listings even for the unpopulated host.
SHELL = r"""
[ "$(getprop ro.product.model)" = MID4X10 ] || exit 2
[ "$(getprop ro.build.version.release)" = 5.1.1 ] || exit 2
[ "$(getprop sys.boot_completed)" = 1 ] || exit 2
echo MID4X10-5.1.1
for h in mmc0 mmc1 mmc2; do
    cd -P "/sys/class/mmc_host/$h" || exit 2
    pwd -P || exit 2
    entries=$(ls .) || exit 2
    for card in $entries; do
        case "$card" in
            mmc*:*)
                kind=$(cat "$card/type") || exit 2
                echo "$card $kind"
                if [ "$h" = mmc1 ] && [ "$kind" = SD ]; then
                    for disk in "$card"/block/mmcblk*; do
                        size=$(cat "$disk/size") || exit 2
                        echo "${disk##*/} $size"
                    done
                fi
                ;;
        esac
    done
done
echo END
""".strip()

FRAME = re.compile(
    rb"MID4X10-5\.1\.1\n"
    rb"/sys/devices/1021c000\.rksdmmc/mmc_host/mmc0\nmmc0:[0-9a-f]{4} MMC\n"
    rb"/sys/devices/10214000\.rksdmmc/mmc_host/mmc1\n"
    rb"(?:mmc1:[0-9a-f]{4} SD\nmmcblk[1-9][0-9]* ([1-9][0-9]{0,15})\n)?"
    rb"/sys/devices/10218000\.rksdmmc/mmc_host/mmc2\nmmc2:[0-9a-f]{4} SDIO\n"
    rb"END\n"
)


def sectors(snapshot):
    match = FRAME.fullmatch(snapshot.replace(b"\r\n", b"\n"))
    if not match:
        raise ValueError("incomplete or unexpected stock MMC topology")
    return int(match[1]) if match[1] else None


def match_reader(count, name, root=Path("/sys/class/block"), *, android=True):
    """Check geometry only. Do not open the disk or infer identity from size."""
    from fit_sd_image import check_sectors, profile
    if not re.fullmatch(r"sd[a-z]+|mmcblk[0-9]+", name):
        raise ValueError("expected a whole reader disk name")
    disk = root / name
    if (disk / "partition").exists():
        raise ValueError("expected a whole disk")

    def field(key):
        return (disk / key).read_text(encoding="ascii").strip()

    if name.startswith("sd"):
        if field("removable") != "1":
            raise ValueError("not a removable reader")
    elif field("device/type") != "SD":
        raise ValueError("not an SD card")
    if field("queue/logical_block_size") != "512" or field("size") != str(count):
        raise ValueError("reader geometry differs from the tablet")
    check_sectors(count)
    if android and count <= profile(4096)[0]:
        raise ValueError("insufficient capacity for 4 GiB userdata")
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--reader", help="match a Linux reader name against the stock snapshot for 4 GiB userdata")
    options.add_argument("--shell", action="store_true", help="print the read-only adb shell command")
    args = parser.parse_args()
    if args.shell:
        print(SHELL)
        return 0
    try:
        count = sectors(sys.stdin.buffer.read(1024))
        if args.reader is not None and count is not None:
            print(match_reader(count, args.reader))
            return 0
    except (ValueError, OSError) as exc:
        print(f"UNKNOWN {exc}", file=sys.stderr)
        return 2
    if count is None:
        print("No microSD enumerated on stock mmc1 (10214000)", file=sys.stderr if args.reader is not None else sys.stdout)
        return 1
    print(f"microSD enumerated on stock mmc1 (10214000), {count * 512} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
