"""Identify the ARMv7 finalizer trial in an Android 17 VM system image."""
import argparse
import hashlib
import io
from pathlib import Path
import re
import struct
import tempfile
import zipfile
import zlib

from android.build_apex_preopt import BOOT, memory_file, read_ext4, tag
from audit_image import Ext4
from check_stock import require
from image_boot import raw_system


# DEX after hidden API encoding, specific to the CP2A.260605.016 VM build.
DEX = {
    "control": "21f09f9a50c302faab355e06bc86b32eba351adf5fe8b53272fc6f00b82c03f3",
    "trial": "e2bec2c71ee87af699f0b294db637981f8d8e02947c9fc3e4bd692f45c0da2f2",
}
LOCATION = b"/apex/com.android.art/javalib/core-libart.jar"


def member(container, name, limit):
    with zipfile.ZipFile(io.BytesIO(container)) as archive:
        require(archive.namelist().count(name) == 1, f"ambiguous or missing {name}")
        require(0 < archive.getinfo(name).file_size <= limit, f"invalid size of {name}")
        return archive.read(name)


def verify(variant, jar, oat, vdex, art):
    dex = member(jar, "classes.dex", 2 << 20)
    require(hashlib.sha256(dex).hexdigest() == DEX[variant], "unexpected core-libart DEX")
    crc = struct.pack("<I", zlib.crc32(dex))
    require(vdex.startswith(b"vdex027\0") and len(vdex) >= 64 and
            struct.unpack_from("<4I", vdex, 8) == (4, 0, 60, 4) and vdex[60:64] == crc,
            "VDEX location checksum mismatch")
    require(oat.startswith(b"\x7fELF\x01\x01") and oat[16:20] == b"\x03\0\x28\0",
            "expected ARM32 OAT")
    # OatDexFile stores the location, DEX magic, ZIP CRC and DEX signature.
    record = struct.pack("<I", len(LOCATION)) + LOCATION + dex[:8] + crc + dex[12:32]
    require(oat.count(record) == 1, "wrong OAT dex record")
    header = b"oat\n275\0"
    pos = oat.find(header)
    require(oat.count(header) == 1 and len(oat) >= pos + 24 and
            struct.unpack_from("<II", oat, pos + 16) == (3, 1), "unexpected ARM OAT header")
    require(art.startswith(b"art\n119\0") and art[28:32] == oat[pos + 8:pos + 12],
            "ART image does not reference this OAT")


def boot_key(headers):
    """Read the component count and image checksum from the two ART 119 roots."""
    require(len(headers) == 2, "expected two boot roots")
    parts = []
    for data, count in zip(headers, (14, 38)):
        require(len(data) >= 32 and data.startswith(b"art\n119\0") and
                struct.unpack_from("<I", data, 12)[0] == count, "unexpected boot image layout")
        parts.append(f"i;{count}/{struct.unpack_from('<I', data, 24)[0]:08x}")
    return ":".join(parts)


def odex_paths(fs):
    pending = ["/system"]
    visited = set()
    while pending:
        directory = pending.pop()
        listing = fs.read("ls -p", directory)
        require(listing, "missing directory " + directory)
        for row in listing.decode().splitlines():
            if not row:
                continue
            fields = row.split("/")
            require(len(fields) == 8, "bad directory entry")
            inode, mode, name = fields[1], fields[2], fields[5]
            if name in (".", "..") or inode == "0":
                continue
            path = directory + "/" + name
            if mode.startswith("04"):
                require(inode not in visited and len(visited) < 1024, "unexpected directory tree")
                visited.add(inode)
                pending.append(path)
            elif name.endswith(".odex"):
                require(mode.startswith("10") and re.fullmatch(r"[a-zA-Z0-9_@.-]+", name),
                        "invalid ODEX entry")
                yield path


def verify_desktop(fs, *, web_preopt=False):
    expected = boot_key([fs.contents("/system/framework/arm/" + name, limit=64 << 20)
                         for name in BOOT])
    paths = list(odex_paths(fs))
    if web_preopt:
        from preopt_webprobe import OAT, TARGET, WEB_APK, verify as verify_probe
        require(paths.count(TARGET + ".odex") == 1, "missing WebProbe ODEX")
        apk = fs.contents(WEB_APK, limit=8 << 20)
        verify_probe(apk, fs.contents(OAT, limit=16 << 20),
                     fs.contents(TARGET + ".odex"), fs.contents(TARGET + ".vdex"))
    count = 153 if web_preopt else 152
    require(len(set(paths)) == len(paths) == count, f"expected the {count}-file desktop ODEX profile")
    for path in paths:
        require(tag(read_ext4(fs.path, path), "bootclasspath-checksums") == expected,
                "stale boot classpath in " + path)


def check_image(image, variant, *, desktop=False, web_preopt=False):
    require(not web_preopt or desktop, "WebProbe preopt requires the desktop profile")
    with tempfile.TemporaryDirectory() as work:
        fs = Ext4(raw_system(image, Path(work)))
        apex = fs.contents("/system/apex/com.android.art.apex", limit=64 << 20)
        with memory_file(member(apex, "apex_payload.img", 64 << 20)) as (payload, fds):
            jar = read_ext4(payload, "/javalib/core-libart.jar", fds)
        base = "/system/framework/arm/boot-core-libart"
        fs.link(base[1:] + ".vdex", "../boot-core-libart.vdex")
        verify(variant, jar, fs.contents(base + ".oat"),
               fs.contents("/system/framework/boot-core-libart.vdex"), fs.contents(base + ".art"))
        if desktop:
            verify_desktop(fs, web_preopt=web_preopt)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("variant", choices=DEX)
    parser.add_argument("--desktop", action="store_true", help="check the 152 desktop ODEX references")
    parser.add_argument("--web-preopt", action="store_true", help="expect the additional MidWebProbe ARM pair")
    args = parser.parse_args()
    check_image(args.image, args.variant, desktop=args.desktop, web_preopt=args.web_preopt)
    if args.desktop:
        print(f"Matched all {152 + int(args.web_preopt)} desktop ODEX boot classpath references")
    print("Matched ARM core-libart DEX, OAT, VDEX and ART for", args.variant)
