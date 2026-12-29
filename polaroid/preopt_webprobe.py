"""Preverify the private VM's existing video probe against its own ARM boot images."""
import os
from pathlib import Path
import re
import struct
import subprocess
import zlib

from android import build_apex_preopt as pre
from audit_image import Ext4
from check_finalizer_image import boot_key, member
from check_preopt import WEB_APK, WEB_ROOT
from check_stock import require
from check_systemui_art import OAT

ROOT = WEB_ROOT + "/oat"
TARGET = ROOT + "/arm/MidWebProbe"
LABEL = b"u:object_r:system_file:s0\0"


def verify(apk, ref, oat, vdex):
    pre.checksum(apk)  # Reject additional DEX entries.
    pre.verify_art(ref, oat, vdex, WEB_APK, "PCL[]", "verify")
    dex = member(apk, "classes.dex", 2 << 20)
    crc = struct.pack("<I", zlib.crc32(dex))
    path = WEB_APK.encode()
    record = struct.pack("<I", len(path)) + path + dex[:8] + crc + dex[12:32]
    require(oat.count(record) == 1, "wrong WebProbe ODEX")
    require(vdex.startswith(b"vdex027\0") and len(vdex) >= 64 and
            struct.unpack_from("<4I", vdex, 8) == (4, 0, 60, 4) and vdex[60:64] == crc,
            "wrong WebProbe VDEX")


def stage(work, tmp, product):
    fs = Ext4(work)
    require(not fs.read("stat", ROOT), "existing WebProbe oat directory")
    apk = fs.contents(WEB_APK, limit=8 << 20)
    product = product.resolve()
    system = product / "system"
    images = []
    for name in pre.BOOT:
        rel = "framework/arm/" + name
        data = fs.contents("/system/" + rel, limit=64 << 20)
        require(data == (system / rel).read_bytes(), "WebProbe boot image mismatch")
        images.append(data)
    ref = fs.contents(OAT, limit=16 << 20)
    require(pre.tag(ref, "bootclasspath-checksums") == boot_key(images), "stale SystemUI reference")
    root = tmp / "web-preopt"
    root.mkdir()
    dest = root / "MidWebProbe.odex"
    with pre.memory_file(apk) as (source, fds):
        cmd = [*pre.flags(product.parents[2], system, ref), "--generate-build-id",
               "--dex-file=" + source, "--dex-location=" + WEB_APK, "--oat-file=" + str(dest),
               "--class-loader-context=PCL[]", "--stored-class-loader-context=PCL[]"]
        subprocess.run(cmd, pass_fds=fds, cwd=root, check=True, timeout=180,
                       env={**os.environ, "TMPDIR": str(root), "ANDROID_DATA": str(root)})
    pair = {TARGET + ext: dest.with_suffix(ext).read_bytes() for ext in (".odex", ".vdex")}
    verify(apk, ref, *pair.values())
    (root / "label").write_bytes(LABEL)
    commands = []
    for path in (ROOT, ROOT + "/arm", *pair):
        if path in pair:
            commands.extend((f"write {Path(path).name} {path}", f"sif {path} mode 0100644"))
        else:
            commands.extend((f"mkdir {path}", f"sif {path} mode 040755"))
        commands.append(f"ea_set -f label {path} security.selinux")
    result = subprocess.run(["debugfs", "-w", "-f", "-", work.resolve()], cwd=root, check=True,
                            input="\n".join(commands) + "\n", text=True, capture_output=True)
    require(not result.stderr.splitlines()[1:], "WebProbe staging failed")
    for path in (ROOT, ROOT + "/arm", *pair):
        meta = fs.read("stat", path)
        mode = rb"regular\s+Mode:\s+0644\b" if path in pair else rb"directory\s+Mode:\s+0755\b"
        require(fs.label(path) == LABEL and re.search(mode, meta)
                and re.search(rb"User:\s+0\s+Group:\s+0\b", meta), "wrong WebProbe metadata")
    for path, data in {WEB_APK: apk, OAT: ref, **pair}.items():
        require(fs.contents(path, limit=16 << 20) == data, "WebProbe readback mismatch")
