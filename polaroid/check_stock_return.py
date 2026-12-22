"""Compare two passive stock Android observations around a separate RAM trial."""
import argparse
from pathlib import Path
import re
import sys

SHELL = """
echo BEGIN
getprop ro.product.model
getprop ro.build.version.release
getprop ro.build.fingerprint
cat /proc/sys/kernel/random/boot_id
getprop sys.boot_completed
echo END
""".strip()

FRAME = re.compile(
    rb"BEGIN\nMID4X10\n5\.1\.1\n([!-~]+:5\.1\.1/[!-~]+)\n"
    rb"([0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12})\n1\nEND\n"
)


def observation(data):
    match = FRAME.fullmatch(data.replace(b"\r\n", b"\n"))
    if not match or len(data) > 512:
        raise ValueError("Incomplete or unexpected factory boot observation")
    return match.groups()


def verify(before, after):
    build, boot = observation(before)
    current, new_boot = observation(after)
    if current != build:
        raise ValueError("Factory build fingerprint changed")
    if new_boot == boot:
        raise ValueError("Same kernel session, no new boot confirmed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--shell", action="store_true", help="print the read-only shell command")
    mode.add_argument("--baseline", action="store_true", help="validate stdin before a trial")
    mode.add_argument("--before", type=Path, help="compare a private baseline file to stdin")
    args = parser.parse_args()
    if args.shell:
        print(SHELL)
        return 0
    data = sys.stdin.buffer.read(513)
    try:
        if args.baseline:
            observation(data)
            print("Stock Android baseline accepted")
        else:
            with args.before.open("rb") as stream:
                verify(stream.read(513), data)
            print("New kernel session and completed Android boot with matching build")
    except OSError:
        print("Cannot read baseline", file=sys.stderr)
        return 2
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
