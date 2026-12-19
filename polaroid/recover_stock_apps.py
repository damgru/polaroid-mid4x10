#!/usr/bin/env python3
"""Recover stock apps, entries and optional library candidates into a separate private, incomplete system copy."""
import argparse
import base64
import hashlib
import io
import os
import re
from pathlib import Path
import shutil
import struct
import subprocess
import zipfile

import stock_elf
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


LATIN_NAME = "/app/LatinIME/LatinIME.apk"
LATIN_START = 39262 * BLOCK
LATIN_LENGTH = 17547747
LATIN_OFFSET = 15562752
LATIN_DIGEST = "59e3e3467cf533906414c1181938147cb9add18ecbecec8aea0afbe5b40b55f7"
GMS_RESOURCES = (40400896, 40798208)
TABLE_BYTES = 4 * SECTOR


def damaged_table(data, pos):
    require(all(data[i:i + len(MARKER)] == MARKER
                for i in range(pos, pos + TABLE_BYTES, SECTOR)), "unexpected resource damage")


def latin_resources(data):
    """The gap spans 128 consecutive simple string references, four bytes into each entry."""
    require(len(data) == LATIN_LENGTH, "unexpected LatinIME length")
    damaged_table(data, LATIN_OFFSET)
    result = bytearray(data)
    for i in range(TABLE_BYTES // 16):
        struct.pack_into("<4I", result, LATIN_OFFSET + 16 * i,
                         1063 + i, 0x03000008, 0xb27e + i, 8)
    require(hashlib.sha256(result).hexdigest() == LATIN_DIGEST, "unexpected LatinIME APK")
    return bytes(result)


def gms_resources(data):
    """Rebuild two sections of the uncompressed resources.arsc for this release only."""
    require(len(data) == GMS_LENGTH, "unexpected GmsCore length")
    ca, nb = GMS_RESOURCES
    for pos in GMS_RESOURCES:
        damaged_table(data, pos)
    result = bytearray(data)
    # This Catalan variant has only one entry at index 3239, outside the hole.
    result[ca:ca + TABLE_BYTES] = b"\xff" * TABLE_BYTES
    # The Norwegian and Polish chunks share the index layout and entry keys.
    # Recover the last 404 offsets and the first 27 simple entries. Retain the
    # Norwegian string IDs except for four damaged references in the global pool.
    donor = 42156824 + 2845 * 4
    result[nb:nb + TABLE_BYTES] = data[donor:donor + TABLE_BYTES]
    corrections = {12: 17114, 13: 10859, 21: 23697, 22: 23757}
    for i in range(27):
        pos = nb + 404 * 4 + 16 * i + 12
        if i in corrections:
            struct.pack_into("<I", result, pos, corrections[i])
        else:
            result[pos:pos + 4] = data[pos:pos + 4]
    with zipfile.ZipFile(io.BytesIO(result)) as archive:
        table = archive.read("resources.arsc")
        manifest = archive.read("META-INF/MANIFEST.MF").replace(b"\r\n", b"\n")
    require(hashlib.sha256(table).hexdigest() ==
            "ebde78d7279c7872f661305aafb1442ce44e0411c49961aef437190d2510209f",
            "different GmsCore resource table")
    expected = b"Name: resources.arsc\nSHA1-Digest: " + base64.b64encode(hashlib.sha1(table).digest())
    require(expected in manifest.split(b"\n\n"), "resource manifest mismatch")
    return bytes(result)


def verify_apk(apk, path, signer):
    with zipfile.ZipFile(io.BytesIO(apk)) as archive:
        require(archive.testzip() is None, "ZIP check failed")
    with path.open("xb") as target:
        target.write(apk)
    subprocess.run(["java", "-jar", signer, "verify", "--min-sdk-version", "22",
                    "--max-sdk-version", "22", path], capture_output=True, check=True)


def check_mirror(copy, stream, mirror, length):
    blocks = (length + BLOCK - 1) // BLOCK
    bitmap = debugfs(copy, f"testb {mirror} {blocks}").splitlines()
    require(bitmap == [f"Block {i} not in use".encode()
                       for i in range(mirror, mirror + blocks)], "unexpected mirror extent")
    stream.seek(mirror * BLOCK)


def recover(image, directory, signer, gms_capture=None, resources=False, libraries=False):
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
            check_mirror(copy, stream, mirror, length)
            apk, offsets = merge(primary, stream.read(length), count, digest)
            verify_apk(apk, directory / Path(name).name, signer)
            patches.extend((start * BLOCK + pos, apk[pos:pos + SECTOR]) for pos in offsets)
        if resources:
            stream.seek(LATIN_START)
            primary = stream.read(LATIN_LENGTH)
            require(debugfs(copy, "cat " + LATIN_NAME) == primary, "LatinIME extent mismatch")
            latin = latin_resources(primary)
            verify_apk(latin, directory / Path(LATIN_NAME).name, signer)
            patches.extend((LATIN_START + pos, latin[pos:pos + SECTOR])
                           for pos in range(LATIN_OFFSET, LATIN_OFFSET + TABLE_BYTES, SECTOR))
        if gms_capture is not None or resources:
            stream.seek(GMS_START)
            restored = stream.read(GMS_LENGTH)
            require(debugfs(copy, "cat " + GMS_NAME) == restored, "GmsCore extent mismatch")
            regions = []
            if gms_capture is not None:
                require(gms_capture.is_file() and gms_capture.stat().st_size in
                        (GMS_LENGTH, (GMS_LENGTH + SECTOR - 1) // SECTOR * SECTOR),
                        "expected an isolated GmsCore capture")
                restored = gms_fragment(restored, gms_capture.read_bytes()[:GMS_LENGTH])
                regions.append((GMS_OFFSET, GMS_SIZE))
            if resources:
                restored = gms_resources(restored)
                regions.extend((pos, TABLE_BYTES) for pos in GMS_RESOURCES)
            patches.extend((GMS_START + pos, restored[pos:pos + SECTOR])
                           for start, size in regions for pos in range(start, start + size, SECTOR))
        if libraries:
            for spec in stock_elf.LIBRARIES:
                start = spec.block * BLOCK
                stream.seek(start)
                primary = stream.read(spec.length)
                require(debugfs(copy, "cat " + spec.path) == primary, "library extent mismatch")
                check_mirror(copy, stream, spec.mirror, spec.mirror_length)
                candidate = stock_elf.restore(spec, primary, stream.read(spec.mirror_length))
                patches.extend((start + pos, candidate[pos:pos + SECTOR])
                               for pos in range(spec.gap, spec.gap + stock_elf.GAP_BYTES, SECTOR))
    # No writes to the original. Apply only after all checks.
    with copy.open("r+b") as output:
        for pos, data in patches:
            output.seek(pos)
            output.write(data)
        output.seek(0)
        _, after = scan(output)
    require(after == before - {pos // SECTOR for pos, _ in patches}, "marker audit failed")
    if resources:
        require(debugfs(copy, "cat " + LATIN_NAME) == latin, "LatinIME readback failed")
        print("Recovered LatinIME and GmsCore resources.arsc.")
    if gms_capture is not None or resources:
        require(debugfs(copy, "cat " + GMS_NAME) == restored, "GmsCore readback failed")
        if gms_capture is not None:
            print("Recovered GmsCore classes3.dex.")
        print("GmsCore APK remains damaged.")
    if libraries:
        for spec in stock_elf.LIBRARIES:
            require(hashlib.sha256(debugfs(copy, "cat " + spec.path)).hexdigest() == spec.result_digest,
                    "library readback failed")
        print("Three library candidates reconstructed without a trusted original checksum.")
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
    parser.add_argument("--resources", action="store_true", help="repair LatinIME and GmsCore resource tables")
    parser.add_argument("--libraries", action="store_true", help="reconstruct three provisional ELF candidates")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        recover(args.image, args.new_directory, args.apksigner_jar, args.gms_capture, args.resources, args.libraries)
    except (OSError, ValueError, subprocess.SubprocessError, zipfile.BadZipFile) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
