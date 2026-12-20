#!/usr/bin/env python3
"""Reproduce the two local stock containers before packing a private RAM probe."""
import argparse
import hashlib
import os
from pathlib import Path
import runpy
import struct
import subprocess
import tempfile
import zlib

from check_stock import (BOOT, PAGE, RECOVERY, align, check_board, check_resource,
                         inspect, read_local, require)
from ram.build import build
from ram.smoke import smoke

ROOT = Path(__file__).resolve().parents[1]
RESOURCE = runpy.run_path(str(ROOT / "tools/make-resource.py"))


def pack(kernel, ramdisk, second, capacity):
    header = bytearray(PAGE)
    struct.pack_into("<8s8I", header, 0, b"ANDROID!", len(kernel), 0x60408000,
                     len(ramdisk), 0x62000000, len(second), 0x60f00000,
                     0x60088000, PAGE)
    # Rockchip legacy mkbootimg includes tags_addr through cmdline in the ID.
    # This field is for format interoperability, not authentication.
    image_id = hashlib.sha1(usedforsecurity=False)
    payload = bytearray()
    for part in (kernel, ramdisk, second):
        require(part and PAGE + len(payload) + align(len(part)) <= capacity,
                "empty component or image exceeds partition")
        image_id.update(part)
        image_id.update(struct.pack("<I", len(part)))
        payload.extend(part.ljust(align(len(part)), b"\0"))
    image_id.update(header[32:576])
    header[576:596] = image_id.digest()
    return bytes(header + payload)


def reproduce(data, capacity, dtb):
    kernel, second, size, _ = inspect(data, capacity, dtb)
    start = PAGE + align(len(kernel))
    rebuilt = pack(kernel, data[start:start + size], second, capacity)
    require(rebuilt.ljust(len(data), b"\0") == data, "stock round trip failed")
    return kernel, second


def _inflate(data, limit):
    stream = zlib.decompressobj(31)
    try:
        result = stream.decompress(data, limit + 1)
    except zlib.error as exc:
        raise ValueError("invalid probe gzip stream") from exc
    require(stream.eof and len(result) <= limit and not stream.unused_data,
            "incomplete, oversized or trailing probe gzip data")
    return result


def check_probe_kernel(kernel):
    """Check the actual ARM payload before packaging, independent of the build directory."""
    require(len(kernel) >= 60 and struct.unpack_from("<III", kernel, 36) ==
            (0x016f2818, 0, len(kernel)), "invalid probe zImage")
    # ARM head.S points to a size table. Its size word is the last four
    # bytes of the compressed Image, not the end of the entire zImage.
    table, = struct.unpack_from("<I", kernel, 56)
    require(60 <= table <= len(kernel) - 28, "invalid probe size table")
    count, magic, size_ptr = struct.unpack_from("<III", kernel, table)
    require(count == 6 and magic == 0x5a534c4b and table + 28 < size_ptr <= len(kernel) - 4,
            "unexpected ARM probe size table")
    start = kernel.find(b"\x1f\x8b\x08", table + 28, size_ptr)
    require(start >= 0, "missing gzip probe Image")
    image = _inflate(kernel[start:size_ptr + 4], 32 << 20)
    require(image.count(b"IKCFG_ST") == image.count(b"IKCFG_ED") == 1, "missing or ambiguous probe IKCONFIG")
    start = image.index(b"IKCFG_ST") + 8
    config = _inflate(image[start:image.index(b"IKCFG_ED")], 1 << 20).splitlines()
    require(b"CONFIG_IKCONFIG=y" in config and b"CONFIG_KERNEL_GZIP=y" in config,
            "unexpected probe IKCONFIG")
    for key in (b"CONFIG_BLOCK", b"CONFIG_MMC", b"CONFIG_SMP"):
        require(config.count(b"# " + key + b" is not set") == 1
                and not any(line.startswith(key + b"=") for line in config),
                f"probe must disable {key.decode()}")


def make_probe(args):
    dtb = read_local(args.dtb, BOOT)
    check_board(dtb)
    boot = reproduce(read_local(args.boot, BOOT), BOOT, dtb)
    recovery = reproduce(read_local(args.recovery, RECOVERY), RECOVERY, dtb)
    require(boot == recovery, "stock kernel or RSCE mismatch")
    print("Both stock containers reproduced byte for byte")
    kernel = read_local(args.build / "arch/arm/boot/zImage", BOOT)
    check_probe_kernel(kernel)
    path = args.build / "rk3126-midb147pce51-probe.dtb"
    tree = read_local(path, BOOT)
    for node, key, expected in [
        ("/", "compatible", "polaroid,midb147pce51 rockchip,rk3126"),
        ("/usb@10180000", "dr_mode", "peripheral"),
        *((f"/mmc@{addr}", "status", "disabled")
          for addr in ("10214000", "10218000", "1021c000")),
    ]:
        result = subprocess.check_output(["fdtget", "-t", "s", path, node, key])
        require(result.strip() == expected.encode(), f"unexpected probe {node} {key}")
    entries = RESOURCE["read_entries"](boot[1])
    second = RESOURCE["write_image"](boot[1], [("rk-kernel.dtb", tree), entries[1]])
    check_resource(second, tree)
    image = pack(kernel, build(), second, BOOT)
    embedded, _ = reproduce(image, BOOT, tree)
    start = PAGE + align(len(embedded))
    size, = struct.unpack_from("<I", image, 16)
    with tempfile.TemporaryDirectory() as tmp:
        zimage = Path(tmp) / "zImage"
        zimage.write_bytes(embedded)
        smoke(zimage, True, image[start:start + size], memory=512)
    return image


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("dtb", "boot", "recovery", "build", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    try:
        require(ROOT not in args.output.resolve().parents, "output must be outside checkout")
        image = make_probe(args)
        with os.fdopen(os.open(args.output, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as out:
            out.write(image)
        print(f"Private probe: {len(image)} bytes. No device operations performed.")
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        parser.error(str(error))
