"""Match a selected SystemUI APK, its three DEX files and ARM preopt pair on an Android 17 VM."""
import argparse
import io
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import zipfile
import zlib

from android.build_apex_preopt import BOOT, tag
from android import build_apex_preopt as pre
from audit_image import Ext4
from image_boot import raw_system
from check_finalizer_image import boot_key
from check_stock import require

BASE = "/system/system_ext/priv-app/SystemUI/"
APK = BASE + "SystemUI.apk"
OAT = BASE + "oat/arm/SystemUI.odex"
VDEX = BASE + "oat/arm/SystemUI.vdex"
NAMES = ("classes.dex", "classes2.dex", "classes3.dex")


def verify_pair(apk, oat, vdex):
    """Check ART 275 OatDexFile identities and the VDEX 027 checksum section."""
    header = b"oat\n275\0"
    pos = oat.find(header)
    require(oat.startswith(b"\x7fELF\x01\x01") and oat[16:20] == b"\x03\0\x28\0"
            and oat.count(header) == 1 and len(oat) >= pos + 24
            and struct.unpack_from("<II", oat, pos + 16) == (3, len(NAMES)), "wrong ARM ODEX header")
    require(vdex.startswith(b"vdex027\0") and len(vdex) >= 60 + 4 * len(NAMES)
            and struct.unpack_from("<4I", vdex, 8) == (4, 0, 60, 4 * len(NAMES)), "wrong VDEX header")
    with zipfile.ZipFile(io.BytesIO(apk)) as archive:
        names = sorted(n for n in archive.namelist() if re.fullmatch(r"classes[0-9]*\.dex", n))
        require(names == list(NAMES), "unexpected SystemUI DEX set")
        previous = pos
        for index, name in enumerate(NAMES):
            require(112 <= archive.getinfo(name).file_size <= 32 << 20, "invalid DEX size")
            dex = archive.read(name)
            require(re.fullmatch(rb"dex\n[0-9]{3}\x00", dex[:8]), "wrong DEX magic")
            crc = struct.pack("<I", zlib.crc32(dex))
            offset = 60 + 4 * index
            require(vdex[offset:offset + 4] == crc, "VDEX mismatch for " + name)
            location = (APK if not index else APK + "!" + name).encode()
            record = struct.pack("<I", len(location)) + location + dex[:8] + crc + dex[12:32]
            require(oat.count(record) == 1 and oat.find(record) > previous, "ODEX mismatch for " + name)
            previous = oat.find(record)


def rebuild(product, fs, apk, ref):
    """Use the exact VM dexpreopt output name and build-id option in a private directory."""
    product = product.resolve()
    system = product / "system"
    deps = ["framework/arm/" + name for name in BOOT] + [pre.jar_path(name) for name in pre.WINDOW]
    for name in deps:
        require((system / name).read_bytes() == fs.contents("/system/" + name, limit=64 << 20),
                "different SystemUI dependency " + name)
    libs = [system / pre.jar_path(name) for name in pre.WINDOW]
    stored = pre.context(["/system" + name for name in pre.WINDOW])
    with tempfile.TemporaryDirectory() as directory, pre.memory_file(apk) as (source, fds):
        work = Path(directory).resolve()
        dest = work / "package.odex"
        cmd = [*pre.flags(product.parents[2], system, ref), "--generate-build-id",
               "--dex-file=" + source, "--dex-location=" + APK, "--oat-file=" + str(dest),
               "--class-loader-context=" + pre.context(libs), "--stored-class-loader-context=" + stored]
        subprocess.run(cmd, pass_fds=fds, cwd=work, timeout=420, check=True,
                       env={**os.environ, "TMPDIR": str(work), "ANDROID_DATA": str(work)})
        odex, vdex = dest.read_bytes(), dest.with_suffix(".vdex").read_bytes()
    pre.verify_art(ref, odex, vdex, APK, tag(ref, "classpath"), "verify")
    verify_pair(apk, odex, vdex)
    return odex, vdex


def check(fs, expected, *, product=None):
    apk = fs.contents(APK, limit=64 << 20)
    require(apk == expected, "different SystemUI APK")
    oat = fs.contents(OAT, limit=16 << 20)
    vdex = fs.contents(VDEX, limit=16 << 20)
    verify_pair(apk, oat, vdex)
    key = boot_key([fs.contents("/system/framework/arm/" + name, limit=64 << 20) for name in BOOT])
    require(tag(oat, "bootclasspath-checksums") == key, "stale SystemUI boot images")
    if product is not None:
        require(rebuild(product, fs, apk, oat) == (oat, vdex), "different rebuilt SystemUI artifacts")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("system", type=Path)
    parser.add_argument("apk", type=Path, help="expected private signed build")
    parser.add_argument("--rebuild", type=Path, metavar="PRODUCT",
                        help="also reproduce both files using the matching private AOSP host tools")
    args = parser.parse_args()
    require(0 < args.apk.stat().st_size <= 64 << 20, "invalid APK size")
    with tempfile.TemporaryDirectory() as work:
        check(Ext4(raw_system(args.system, Path(work))), args.apk.read_bytes(), product=args.rebuild)
    if args.rebuild:
        print("PASS byte-identical SystemUI ARM preopt rebuild")
    print("PASS SystemUI APK, three DEX records, ARM ODEX, VDEX and boot image checksums")
