"""Validate private RTL8723BS VQ0 inputs and prepare a local Android firmware directory."""
import argparse
import hashlib
from pathlib import Path
import struct


def pair(directory):
    # The generic RTL8723BS pair in the same stock directory is different.
    folder = Path(directory)
    content = []
    for part, size, digest in (
        ("fw", 46236, "20dd9e162d48099906579c5e1bd3c7b65a7e8cbf79954bba59ef0ce985e93827"),
        ("config", 67, "4d6a05ae9cab9d8cb6bd671482a65c2a6bf38da3a5a6a0c75ca7e6764809cedd"),
    ):
        src = folder / ("rtl8723bs_VQ0_" + part)
        if src.is_symlink() or not src.is_file() or src.stat().st_size != size:
            raise ValueError(f"Expected stock VQ0 {part} file")
        data = src.read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"Unexpected VQ0 {part} content")
        content.append(data)
    return tuple(content)


def files(directory, rom):
    fw, config = pair(directory)
    expected = download(fw, config, rom)
    return [(path, 0o40700, b"") for path in ("vendor", "vendor/firmware", "vendor/firmware/rtl_bt")] + [
        ("vendor/firmware/rtl_bt/rtl8723bs_fw.bin", 0o100400, fw),
        ("vendor/firmware/rtl_bt/rtl8723bs_config.bin", 0o100400, config),
        ("expected.bin", 0o100400, expected),
    ]


def download(fw, config, rom):
    # Compute the expected 8723B download independently of Linux btrtl.
    if len(fw) < 38 or fw[:8] != b"Realtech" or fw[-8:] != bytes.fromhex("ff0101005104fd77"):
        raise ValueError("Wrong Realtek project or EPATCH signature")
    count, first, second, n0, n1, start0, start1 = struct.unpack_from("<5H2I", fw, 12)
    if (count, first, second) != (2, 1, 2) or rom not in (0, 1):
        raise ValueError("Unexpected ROM table")
    if min(n0, n1) < 4 or not (30 <= start0 and start0 + n0 <= start1 and start1 + n1 <= len(fw) - 8):
        raise ValueError("Invalid EPATCH ranges")
    start, size = ((start0, n0), (start1, n1))[rom]
    return fw[start:start + size - 4] + fw[8:12] + config


def stage(source, destination):
    fw, config = pair(source)
    target = Path(destination).resolve()
    if target.is_relative_to(Path(__file__).resolve().parents[2]):
        raise ValueError("Keep the private firmware outside this repository")
    target.mkdir(mode=0o700)
    for name, data in (("fw", fw), ("config", config)):
        with (target / ("rtl8723bs_VQ0_" + name)).open("xb") as output:
            output.write(data)
    pair(target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    stage(args.source, args.destination)
    print("Validated and staged the two private VQ0 inputs")
