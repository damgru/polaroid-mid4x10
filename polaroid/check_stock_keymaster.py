#!/usr/bin/env python3
"""Identify the stock MIDB147PCE51 software HAL and incompatible OP-TEE modules offline.

Read trusted, private copies of the Android 5.1.1 system and boot images only.
No mounting, module loading, user partitions, keys or raw dump output.
"""
import argparse
import gzip
import io
from pathlib import Path
import re
import struct
import subprocess
import zlib

from audit_image import Ext4
from audit_system import MARKER, SYSTEM_BYTES
from check_stock import BOOT, PAGE, align, inspect, read_local, require
from stock_elf import sections


def dynamic(data):
    require(MARKER not in data, "read error marker in stock binary")
    layout = sections(data)

    def chunk(name):
        require(name in layout, "missing ELF metadata")
        _, offset, size = layout[name]
        require(size and offset + size <= len(data), "truncated ELF metadata")
        return data[offset:offset + size]

    strings = chunk(b".dynstr")

    def string(pos):
        end = strings.find(b"\0", pos)
        require(end >= 0, "bad dynamic string")
        return strings[pos:end]

    tags = list(struct.iter_unpack("<II", chunk(b".dynamic")))
    require(any(tag == 0 for tag, _ in tags), "missing DT_NULL")
    needed = set()
    for tag, value in tags:
        if tag == 0:
            break
        if tag == 1:
            needed.add(string(value))
    symbols = {(string(name), index != 0) for name, _, _, _, _, index
               in struct.iter_unpack("<IIIBBH", chunk(b".dynsym"))}
    return needed, symbols


def module_arch(data):
    require(len(data) >= 64 and MARKER not in data and data.startswith(b"\x7fELF")
            and data[5:7] == b"\x01\x01" and b"\0.modinfo\0" in data,
            "invalid little-endian module")
    kind, machine = struct.unpack_from("<HH", data, 16)
    require(kind == 1 and (data[4], machine) in {(1, 40), (2, 183)}, "unexpected module ABI")
    return "AArch64" if machine == 183 else "ARM32"


def init_check(rc):
    require(len(re.findall(rb"(?m)^service +keystore +/system/bin/keystore(?: |$)", rc)) == 1,
            "missing or repeated stock keystore service")
    possible_tee = rb"(?im)^[ \t]*(?:service|insmod|modprobe|start|exec)\s+[^\n#]*(?:optee|tee[-_]|trusty|tzdriver|keymaster)"
    require(not re.search(possible_tee, rc), "inspect possible TEE startup manually")


def check(system, dtb_path, boot_path):
    require(system.is_file() and system.stat().st_size == SYSTEM_BYTES, "expected stock system copy")
    dtb = read_local(dtb_path, BOOT)
    require(b"rockchip,rk3126\0" in dtb, "expected RK3126 DTB")
    boot = read_local(boot_path, BOOT)
    kernel, _, size, _ = inspect(boot, BOOT, dtb)
    require(kernel[36:40] == b"\x18\x28\x6f\x01", "expected ARM32 zImage")
    start = PAGE + align(len(kernel))
    with gzip.GzipFile(fileobj=io.BytesIO(boot[start:start + size])) as archive:
        ramdisk = archive.read(8 << 20)
        require(len(ramdisk) < 8 << 20, "ramdisk exceeds limit")
    rc = subprocess.run(["cpio", "--quiet", "-i", "--to-stdout", "init*.rc"], input=ramdisk,
                        capture_output=True, check=True, timeout=15)
    require(not rc.stderr, "ramdisk extraction warning")
    init_check(rc.stdout)
    fs = Ext4(system)

    def names(path):
        result = {line.split(b"/")[5] for line in fs.read("ls -p", path).splitlines()
                  if line.count(b"/") >= 7}
        require(b"." in result and b".." in result, "incomplete directory listing")
        return result

    hals = names("/lib/hw")
    libs = names("/lib")
    bins = names("/bin")
    if b"vendor" in names("/."):
        vendor = names("/vendor")
        if b"lib" in vendor:
            vendor_libs = names("/vendor/lib")
            libs |= vendor_libs
            if b"hw" in vendor_libs:
                require(not any(n.startswith((b"keystore.", b"keymaster."))
                                for n in names("/vendor/lib/hw")), "unexpected vendor HAL")
        if b"bin" in vendor:
            bins |= names("/vendor/bin")
    require({n for n in hals if n.startswith((b"keystore.", b"keymaster."))}
            == {b"keystore.default.so"}, "inspect additional or missing stock HAL")
    require(not any(re.search(rb"optee|libteec|tee[-_]supplicant|trusty|tzdriver", n, re.I)
                    for n in libs | bins), "inspect possible TEE client manually")
    hal = fs.contents("/lib/hw/keystore.default.so")
    deps, exports = dynamic(hal)
    require(not any(re.search(rb"tee|trusty|tzdriver", n, re.I) for n in deps),
            "possible TEE library in HAL")
    require(b"libsoftkeymaster.so" in deps and b"Keymaster OpenSSL HAL\0" in hal
            and (b"HMI", True) in exports, "unexpected stock HAL")
    deps, symbols = dynamic(fs.contents("/lib/libsoftkeymaster.so"))
    require(b"libcrypto.so" in deps and (b"EVP_PKEY_new", False) in symbols,
            "unexpected software backend")
    deps, symbols = dynamic(fs.contents("/bin/keystore"))
    require(b"libsoftkeymaster.so" in deps and (b"hw_get_module_by_class", False) in symbols,
            "unexpected stock service loader")

    for name in ("optee", "optee_armtz", "mali"):
        path = f"/lib/modules/{name}.ko"
        length = fs.regular(path)
        require(length <= 4 << 20, "module exceeds limit")
        data = fs.read("cat", path)
        require(len(data) == length and b"vermagic=3.10.0 " in data, "unexpected module build")
        require(module_arch(data) == ("ARM32" if name == "mali" else "AArch64"),
                "module ABI differs from known profile")
        if name == "optee_armtz":
            require(b"depends=optee\0" in data, "unexpected OP-TEE dependency")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("system", "dtb", "boot"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    try:
        check(args.system, args.dtb, args.boot)
    except (OSError, EOFError, struct.error, zlib.error, subprocess.SubprocessError, ValueError):
        parser.error("Incomplete evidence or unfamiliar stock profile. No capability inferred.")
    print("ARM32 boot and Mali control module. Standard keystore service. No common TEE startup in init*.rc.")
    print("ARM32 keystore.default.so exports HMI and links the OpenSSL software Keymaster backend.")
    print("optee.ko and optee_armtz.ko target AArch64 and cannot load in this ARM32 kernel.")
    print("Runtime selection and other secure-world capabilities remain unverified.")
