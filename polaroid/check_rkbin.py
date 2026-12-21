"""Reproduce the four MiniLoader payloads privately with Rockchip's host packer."""
import argparse
import hashlib
from pathlib import Path
import struct
import subprocess
import tempfile

from check_miniloader import ENTRY, ENTRIES, PACKAGE_SIZE, flash_sections
from check_stock import read_local, require
from recover_boot_regions import rockchip_crc

# Public inputs only. See README for the three source revisions.
FILES = {
    "boot_merger.c": "aae50f2acc5614fdfdecaf3550c907de426f6084d192ebd51a936f2f4fa5baa9",
    "boot_merger.h": "0f286d4afafc06b5718ee320fa0ff54541182566dfdadde3415b3ab41ea1ef64",
    "RK3126MINIALL.ini": "19631f8d12df4d198d0dca1a0db7b3c45a982ad4a5cf11c5001a24f303883557",
    "RK3126_DDR3_300M_V2.03.bin": "874690355c48aaac6ea51935c1d65c4551c7cd7fffb3dede516b2dfe61c1b101",
    "RK3126_DDR3_300M_V2.05.bin": "508781b6bd6f7498f1885cd3d571ca3cf29ac04a8e7cf865794e74bdc986d8be",
    "rk3126usbplug.bin": "8042c20541c03f9456d4a98133b0d19d92240df20d4cebb896c8c3fc72ba90ca",
    "rk312xminiloaderall.bin": "b7ef57456f9405f99d7e464baa7866798ad83b851cf0b09eaf2f4689ed9d7b4b",
}


def pinned(folder, name):
    path = folder / name
    require(not path.is_symlink(), "expected a regular input")
    data = read_local(path, 128 * 1024)
    require(hashlib.sha256(data).hexdigest() == FILES[name], f"unexpected public input: {name}")
    return data


def matches(reference, built):
    """Compare stored section bytes, keeping the different container headers separate."""
    require(len(built) == len(reference) == PACKAGE_SIZE, "wrong merger output size")
    require(rockchip_crc(built[:-4]) == struct.unpack_from("<I", built, len(built) - 4)[0],
            "merger CRC mismatch")
    require(built[:10] == reference[:10] and built[10:14] == struct.pack("<I", 0x01030000) and
            built[21:44] == reference[21:44] and built[44] == 1 and
            built[45:102] == reference[45:102], "different chip, version or directory")
    result = []
    for i, (_, name, _) in enumerate(ENTRIES):
        pos = 102 + ENTRY.size * i
        size, kind, label, offset, length, delay = ENTRY.unpack_from(reference, pos)
        if i == 0:
            delay = 1  # Vendor INI requests 1, the comparison container records 0.
        if i == 1:
            label = "rk3126usbplug".encode("utf-16le").ljust(40, b"\0")
        require(ENTRY.unpack_from(built, pos) == (size, kind, label, offset, length, delay),
                f"unexpected entry for {name}")
        result.append(built[offset:offset+length] == reference[offset:offset+length])
    return tuple(result)


def audit(folder, package):
    require(not package.is_symlink(), "expected a regular BOOT file")
    reference = read_local(package, PACKAGE_SIZE)
    flash_sections(reference)
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        binaries = root / "tools/rk_tools/bin/rk31"
        binaries.mkdir(parents=True)
        for name in FILES:
            target = binaries if name.endswith(".bin") else root
            (target / name).write_bytes(pinned(folder, name))
        # boot_merger.h defines the version string. No U-Boot target build is needed.
        (root / "version.h").touch()
        subprocess.run(["gcc", "-std=gnu11", "-O2", "-I.", "boot_merger.c", "-o", "merger"],
                       cwd=root, check=True, timeout=30, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        ini = (root / "RK3126MINIALL.ini").read_bytes()
        for version, expected in ((b"2.05", (False, True, False, True)), (b"2.03", (True,) * 4)):
            (root / "trial.ini").write_bytes(ini.replace(b"V2.05.bin", b"V" + version + b".bin"))
            subprocess.run(["./merger", "trial.ini"], cwd=root, check=True, timeout=10,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            output = root / "RK3126MiniLoaderAll.bin"
            require(matches(reference, read_local(output, PACKAGE_SIZE)) == expected,
                    "unexpected RK3126 payload comparison")
            output.unlink()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", type=Path)
    parser.add_argument("package", type=Path)
    args = parser.parse_args()
    audit(args.inputs, args.package)
    print("DDR 2.05 matched USB plug and FlashBoot only. DDR 2.03 matched all four stored payloads.")
    print("Container metadata differs. No USB transfer or target code execution.")
