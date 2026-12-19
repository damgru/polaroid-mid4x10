#!/usr/bin/env python3
"""Recover two verified stock APKs into a separate private, incomplete system copy."""
import argparse
import base64
import hashlib
import io
import os
import re
from pathlib import Path
import shutil
import subprocess
import zipfile

from audit_system import MARKER, SECTOR, SYSTEM_BYTES, scan
from check_stock import require

BLOCK = 4096
# Current file extent, unallocated duplicate, byte length, lost sectors,
# SHA-256 after reconstruction and Android API 22 signature verification.
APPS = (
    ("/app/FotaUpdateReboot/FotaUpdateReboot.apk", 13354, 177401, 609648, 8,
     "143b2323059665f7ade4e249bc7323d18d242f87ff8814835209c705ad8a3bf3"),
    ("/app/Gmail2/Gmail2.apk", 14761, 178808, 12576606, 28,
     "f6fe4af2dbc62dba697b1fbef9fc2cd76eece0eb278b5a98391aee05253916d6"),
)


def debugfs(image, command):
    return subprocess.check_output(["debugfs", "-R", command, image],
                                   stderr=subprocess.PIPE, env=dict(os.environ, LC_ALL="C"))


def classify(image, hits):
    """Distinguish allocated blocks from free space without treating either as valid."""
    allocated = set()
    for block in sorted({s // 8 for s in hits}):
        answer = debugfs(image, f"testb {block}").strip()
        if answer == f"Block {block} marked in use".encode():
            allocated.add(block)
        else:
            require(answer == f"Block {block} not in use".encode(), "unknown bitmap state")
    return allocated


def merge(primary, duplicate, expected, digest):
    require(len(primary) == len(duplicate), "truncated duplicate")
    result = bytearray(primary)
    changed = []
    for pos in range(0, len(primary), SECTOR):
        old = primary[pos:pos + SECTOR]
        other = duplicate[pos:pos + SECTOR]
        if old.startswith(MARKER):
            require(not other.startswith(MARKER), "both copies damaged at the same offset")
            result[pos:pos + SECTOR] = other
            changed.append(pos)
        elif not other.startswith(MARKER):
            require(old == other, "unmarked data differs")
    require(len(changed) == expected, "unexpected damage count")
    require(hashlib.sha256(result).hexdigest() == digest, "unexpected reconstructed APK")
    return bytes(result), changed


GMS_NAME = "/app/GmsCore/GmsCore.apk"
GMS_START = 17833 * BLOCK
GMS_LENGTH = 49520564
GMS_OFFSET = 21612 * SECTOR
GMS_SIZE = 4 * SECTOR
DEX_DIGEST = "d4e68b808270f9d14fe420d4b8489261ee858338af16c3d4d2e02929235b84ec"


def gms_fragment(primary, donor):
    """Only restore the four sectors backed by a complete, verified classes3.dex."""
    require(len(primary) == len(donor) == GMS_LENGTH, "unexpected GmsCore length")
    end = GMS_OFFSET + GMS_SIZE
    for pos in range(0, GMS_LENGTH, SECTOR):
        old = primary[pos:pos + SECTOR]
        other = donor[pos:pos + SECTOR]
        if GMS_OFFSET <= pos < end:
            require(old.startswith(MARKER) and not other.startswith(MARKER), "unexpected DEX damage")
        elif not old.startswith(MARKER) and not other.startswith(MARKER):
            require(old == other, "unmarked GmsCore data differs")
    patch = donor[GMS_OFFSET:end]
    require(hashlib.sha256(patch).hexdigest() ==
            "534eb4935356f428ed9116faf96cc432c3f089484284825dafe304922ad712c1",
            "different GmsCore fragment")
    restored = primary[:GMS_OFFSET] + patch + primary[end:]
    with zipfile.ZipFile(io.BytesIO(restored)) as archive:
        dex = archive.read("classes3.dex")  # also checks CRC
        manifest = archive.read("META-INF/MANIFEST.MF").replace(b"\r\n", b"\n")
    require(hashlib.sha256(dex).hexdigest() == DEX_DIGEST, "unexpected classes3.dex")
    expected = b"Name: classes3.dex\nSHA1-Digest: " + base64.b64encode(hashlib.sha1(dex).digest())
    require(expected in manifest.split(b"\n\n"), "DEX manifest mismatch")
    require(dex[:8] == b"dex\n035\0" and hashlib.sha1(dex[32:]).digest() == dex[12:32],
            "DEX header mismatch")
    return restored


def recover(image, directory, signer, gms_capture=None):
    require(image.is_file() and image.stat().st_size == SYSTEM_BYTES, "expected 2 GiB file")
    require(not directory.resolve().is_relative_to(Path(__file__).resolve().parents[1]),
            "choose a private location outside the repository")
    directory.mkdir(mode=0o700)
    copy = directory / "system.incomplete"
    with image.open("rb") as source, copy.open("xb") as target:
        shutil.copyfileobj(source, target, 1024**2)
    require(re.search(rb"^Block size:[ \t]+4096$", debugfs(copy, "stats"), re.M),
            "unexpected ext4 geometry")
    patches = []
    with copy.open("rb") as stream:
        _, before = scan(stream)
        for name, start, mirror, length, count, digest in APPS:
            stream.seek(start * BLOCK)
            primary = stream.read(length)
            require(debugfs(copy, "cat " + name) == primary, "file extent mismatch")
            blocks = (length + BLOCK - 1) // BLOCK
            bitmap = debugfs(copy, f"testb {mirror} {blocks}").splitlines()
            require(bitmap == [f"Block {i} not in use".encode()
                               for i in range(mirror, mirror + blocks)], "unexpected mirror extent")
            stream.seek(mirror * BLOCK)
            apk, offsets = merge(primary, stream.read(length), count, digest)
            with zipfile.ZipFile(io.BytesIO(apk)) as archive:
                require(archive.testzip() is None, "ZIP check failed")
            path = directory / Path(name).name
            with path.open("xb") as target:
                target.write(apk)
            subprocess.run(["java", "-jar", signer, "verify", "--min-sdk-version", "22",
                            "--max-sdk-version", "22", path], capture_output=True, check=True)
            patches.extend((start * BLOCK + pos, apk[pos:pos + SECTOR]) for pos in offsets)
        if gms_capture is not None:
            require(gms_capture.is_file() and gms_capture.stat().st_size in
                    (GMS_LENGTH, (GMS_LENGTH + SECTOR - 1) // SECTOR * SECTOR),
                    "expected an isolated GmsCore capture")
            stream.seek(GMS_START)
            primary = stream.read(GMS_LENGTH)
            require(debugfs(copy, "cat " + GMS_NAME) == primary, "GmsCore extent mismatch")
            restored = gms_fragment(primary, gms_capture.read_bytes()[:GMS_LENGTH])
            patches.extend((GMS_START + pos, restored[pos:pos + SECTOR])
                           for pos in range(GMS_OFFSET, GMS_OFFSET + GMS_SIZE, SECTOR))
    # No writes to the original. Apply only after both APKs pass all checks.
    with copy.open("r+b") as output:
        for pos, data in patches:
            output.seek(pos)
            output.write(data)
        output.seek(0)
        _, after = scan(output)
    require(after == before - {pos // SECTOR for pos, _ in patches}, "marker audit failed")
    if gms_capture is not None:
        require(debugfs(copy, "cat " + GMS_NAME) == restored, "GmsCore readback failed")
        print("Recovered classes3.dex only. GmsCore APK remains damaged.")
    for name, *_, digest in APPS:
        require(hashlib.sha256(debugfs(copy, "cat " + name)).hexdigest() == digest,
                "ext4 readback failed")
    with image.open("rb") as source, copy.open("rb") as target:
        edits = dict(patches)
        for offset in range(0, SYSTEM_BYTES, 1024**2):
            data = bytearray(source.read(1024**2))
            require(len(data) == 1024**2, "short source on readback")
            for pos, part in edits.items():
                index = pos - offset
                if 0 <= index < len(data):
                    require(data[index:index + len(MARKER)] == MARKER, "source changed")
                    data[index:index + SECTOR] = part
            require(data == target.read(len(data)), "unexpected modification in private copy")
        require(not source.read(1) and not target.read(1), "unexpected image length")
    for label, hits in (("Before", before), ("After", after)):
        used = classify(copy, hits)
        print(f"{label}: {len(hits)} marked sectors, {sum(s // 8 in used for s in hits)} "
              f"in {len(used)} allocated blocks")
    print(f"Restored {len(patches)} sectors. Incomplete private copy only. Do not flash.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("new_directory", type=Path)
    parser.add_argument("apksigner_jar", type=Path)
    parser.add_argument("--gms-capture", type=Path, help="optional complementary stock GmsCore copy")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        recover(args.image, args.new_directory, args.apksigner_jar, args.gms_capture)
    except (OSError, ValueError, subprocess.SubprocessError, zipfile.BadZipFile) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
