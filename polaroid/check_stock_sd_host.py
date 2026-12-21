"""Identify an enumerated microSD on stock MID4X10 from a read-only sysfs snapshot.

Run --shell to print the fixed remote command. Pipe its adb shell output back
without options. Exit 0 means SD enumerated, 1 means none enumerated, 2 means
inconclusive. Enumeration says nothing about readability or safe installation.
"""
import argparse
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shell", action="store_true", help="print the read-only adb shell command")
    if parser.parse_args().shell:
        print(SHELL)
        return 0
    try:
        count = sectors(sys.stdin.buffer.read(1024))
    except ValueError as exc:
        print(f"UNKNOWN {exc}", file=sys.stderr)
        return 2
    if count is None:
        print("No microSD enumerated on stock mmc1 (10214000)")
        return 1
    print(f"microSD enumerated on stock mmc1 (10214000), {count * 512} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
