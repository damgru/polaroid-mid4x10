#!/usr/bin/env python3
"""Offline MIDB147PCE51 stock image layout check. Never prints image contents."""
import argparse
from pathlib import Path
import struct
import subprocess
import tempfile

PAGE = 16384
BLOCK = 512
BOOT = 0x6000 * BLOCK
RECOVERY = 0x10000 * BLOCK
TIMING = "/display-timings/timing0"
PROFILE = (
    ("/", "compatible", "rockchip,rk3126"),
    (TIMING, "hactive", 1024),
    (TIMING, "vactive", 600),
    (TIMING, "clock-frequency", 42000000),
    (TIMING, "lvds-format", 2),
    ("/i2c@2005a000/ts@40", "compatible", "gslX680"),
    ("/wireless-wlan", "wifi_chip_type", "rtl8723bs_vq0"),
    ("/wireless-wlan", "WIFI,axp_gpio", 3),
    ("/wireless-bluetooth", "BT,axp_gpio", 4),
    ("/codec@20030000", "compatible", "rk312x-codec"),
    ("/rk3126_cif_sensor/gc2145", "is_front", 0),
    ("/rk3126_cif_sensor/gc0329", "is_front", 1),
    *((node, "status", "okay") for node in (
        "/wireless-wlan", "/wireless-bluetooth", "/i2c@2005a000",
        "/i2c@20072000/axp192@34", "/i2c@20072000/rk818@1c")),
)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_local(path, maximum):
    require(path.is_file() and 0 < path.stat().st_size <= maximum,
            "expected a nonempty regular file within size limit")
    return path.read_bytes()


def check_board(dtb):
    # Parse exactly the bytes compared with the embedded tree.
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "tree.dtb"
        path.write_bytes(dtb)
        for node, key, expected in PROFILE:
            kind = "u" if isinstance(expected, int) else "s"
            result = subprocess.run(["fdtget", "-t", kind, path, node, key],
                                    capture_output=True)
            require(result.returncode == 0 and result.stdout.rstrip() == str(expected).encode(),
                    f"board mismatch at {node} {key}")


def align(size):
    return (size + PAGE - 1) // PAGE * PAGE


def check_resource(data, dtb):
    require(data[:4] == b"RSCE" and data[8:11] == bytes([1, 1, 1])
            and int.from_bytes(data[12:16], "little") == 2, "unexpected RSCE layout")
    start = 3 * BLOCK
    for index, name in enumerate((b"rk-kernel.dtb", b"logo.bmp"), 1):
        entry = data[index * BLOCK:(index + 1) * BLOCK]
        require(len(entry) == BLOCK and entry.startswith(b"ENTR" + name + b"\0"),
                "bad resource entry")
        offset, size = struct.unpack_from("<II", entry, 260)
        require(offset * BLOCK == start and size and start + size <= len(data),
                "bad resource extent")
        if index == 1:
            require(data[start:start + size] == dtb, "embedded DTB differs from reference")
        start += (size + BLOCK - 1) // BLOCK * BLOCK


def inspect(data, capacity, dtb):
    require(PAGE <= len(data) <= capacity and data.startswith(b"ANDROID!"),
            "unexpected image size or magic")
    k, ka, r, ra, s, sa, tags, page, dt = struct.unpack_from("<9I", data, 8)
    require((ka, ra, sa, tags, page, dt) ==
            (0x60408000, 0x62000000, 0x60f00000, 0x60088000, PAGE, 0),
            "unexpected stock load addresses or page geometry")
    ramdisk = PAGE + align(k)
    second = ramdisk + align(r)
    require(k and r >= 2 and s and second + align(s) <= len(data),
            "empty or truncated component")
    require(ka + k <= sa and sa + s <= ra, "overlapping load ranges")
    require(data[ramdisk:ramdisk + 2] == b"\x1f\x8b", "expected gzip ramdisk")
    resource = data[second:second + s]
    check_resource(resource, dtb)
    return data[PAGE:PAGE + k], resource, r, capacity - ramdisk - align(s)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("dtb", "boot", "recovery"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    try:
        dtb = read_local(args.dtb, BOOT)
        check_board(dtb)
        boot = inspect(read_local(args.boot, BOOT), BOOT, dtb)
        recovery = inspect(read_local(args.recovery, RECOVERY), RECOVERY, dtb)
        require(boot[:2] == recovery[:2], "kernel or resources differ between images")
    except FileNotFoundError as error:
        parser.error("missing fdtget (device-tree-compiler) or input file")
    except OSError:
        parser.error("local file or fdtget error")
    except ValueError as error:
        parser.error(str(error))
    print("MIDB147PCE51 layout OK, matching kernels and resources")
    for label, result in (("boot", boot), ("recovery", recovery)):
        print(f"{label}: ramdisk {result[2]} bytes, partition-only ceiling {result[3]} bytes")


if __name__ == "__main__":
    main()
