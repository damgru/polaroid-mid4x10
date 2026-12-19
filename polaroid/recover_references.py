#!/usr/bin/env python3
"""Repair the last five marked files in a private, already reconstructed ext4 copy."""
import argparse
from dataclasses import dataclass
import hashlib
import io
import os
from pathlib import Path
import subprocess
import tempfile
import zipfile

from audit_system import MARKER, SECTOR, SYSTEM_BYTES, scan
from check_stock import read_local, require
from recover_stock_apps import BLOCK, classify, debugfs, verify_apk


@dataclass(frozen=True)
class Reference:
    path: str
    block: int
    length: int
    donor_sha256: str
    result_sha256: str
    # Offsets in the stock file and reference, followed by sector count.
    ranges: tuple


MUSIC = "f4d320f940636cda2dfb3deb84b73414889257e2a201ec6af8ebd3d1a44f94c0"
SPEECH = "831665c671a1534b077d3d4f4d3264e7925bfacfe9af0d7d8e3e72ed4ce1068e"
WEBVIEW = "/app/WebViewGoogle/lib/arm/libwebviewchromium.so"
VELVET = "/priv-app/Velvet/Velvet.apk"
REFERENCES = (
    Reference("/app/GmsCore/GmsCore.apk", 17833, 49520564,
              "b23b377bf33e679a73b0c071b9d2613714e22f75fe64c81b201ddd79ed6d8e5f",
              "9c5fcc5a2ce9fa41f5b1048cddc38255ba96b6e7941833029daf2bcabebc4e43",
              ((2811904, 3097644, 4),)),
    Reference("/app/Music2/Music2.apk", 50718, 15504486, MUSIC, MUSIC,
              ((2181120, 2181120, 4), (2187264, 2187264, 8))),
    Reference(WEBVIEW, 72645, 29351752,
              "1e078cc327b3c77a551dd33369def8f698fc32e097dec637358f5e5387a2b580",
              "06707efa54ed11df90b27f67e667337a0a6c7eafebdcbd331f91c25075286c7b",
              ((25622528, 25622528, 4),)),
    Reference(VELVET, 149032, 30702926,
              "543079d5d396e0b0c1a1ef2d6a8019a74fd85cd5d469da60b425309738ce821d",
              "39e767602de82e92cec34a62cbebfd38912ac15d43848edfe321ec59820f24e9",
              ((10541056, 10543023, 4), (14723072, 14725471, 4))),
    Reference("/usr/srec/en-US/rescoring_lm", 170628, 10659152, SPEECH, SPEECH,
              ((6301696, 6301696, 4),)),
)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def repair(spec, current, donor):
    require(len(current) == spec.length, "wrong stock file length")
    require(digest(donor) == spec.donor_sha256, "wrong reference file")
    flank = 2048
    data = bytearray(current)
    for offset, source, count in spec.ranges:
        size = count * SECTOR
        require(offset % SECTOR == 0 and count > 0, "invalid sector range")
        for pos, buf in ((offset, current), (source, donor)):
            require(flank <= pos <= len(buf) - size - flank, "range outside file")
        require(current[offset-flank:offset] == donor[source-flank:source] and
                current[offset+size:offset+size+flank] == donor[source+size:source+size+flank],
                "different bytes adjacent to damage")
        for at in range(offset, offset + size, SECTOR):
            require(data.startswith(MARKER, at), "refusing to overwrite an unmarked sector")
        data[offset:offset+size] = donor[source:source+size]
    require(digest(data) == spec.result_sha256, "unexpected file after repair")
    return bytes(data)


def verify_signed(image, spec, data, signer, tmp):
    if spec.path == "/usr/srec/en-US/rescoring_lm":
        return
    libraries = {}
    if spec.path == VELVET:
        for lib in ("libcronet.so", "libgoogle_speech_jni.so", "libgoogle_speech_micro_jni.so"):
            libraries[lib] = debugfs(image, "cat /priv-app/Velvet/lib/arm/" + lib)
    if spec.path == WEBVIEW:
        libraries["libwebviewchromium.so"] = data
        data = debugfs(image, "cat /app/WebViewGoogle/WebViewGoogle.apk")
    if libraries:
        # The OEM extracted JNI files but retained their signed manifest entries.
        # Complete a disposable verification archive only. Never repack the stock APK.
        archive = io.BytesIO(data)
        with zipfile.ZipFile(archive, "a") as apk:
            for name, payload in libraries.items():
                entry = "lib/armeabi-v7a/" + name
                require(entry not in apk.namelist() and payload.startswith(b"\x7fELF"),
                        "unexpected native library layout")
                apk.writestr(entry, payload)
        data = archive.getvalue()
    verify_apk(data, tmp / (Path(spec.path).stem + ".apk"), signer)


def recover(image, references, directory, signer):
    require(image.is_file() and image.stat().st_size == SYSTEM_BYTES, "expected 2 GiB local file")
    require(not directory.resolve().is_relative_to(Path(__file__).resolve().parents[1]),
            "choose a private location outside the repository")
    directory.mkdir(mode=0o700)
    edits = {}
    with tempfile.TemporaryDirectory(dir=directory) as work, image.open("rb") as source:
        tmp = Path(work)
        _, before = scan(source)
        for spec in REFERENCES:
            start = spec.block * BLOCK
            source.seek(start)
            current = source.read(spec.length)
            require(debugfs(image, "cat " + spec.path) == current, "unexpected stock extent")
            donor = read_local(references / Path(spec.path).name, 64 * 1024**2)
            result = repair(spec, current, donor)
            verify_signed(image, spec, result, signer, tmp)
            for offset, _, count in spec.ranges:
                for pos in range(offset, offset + count * SECTOR, SECTOR):
                    edits[start + pos] = result[pos:pos + SECTOR]
        sectors = {pos // SECTOR for pos in edits}
        require(len(sectors) == 32 and sectors <= before, "unexpected damage map")
        require(classify(image, before) == {pos // BLOCK for pos in edits},
                "unexpected allocated damage, run the earlier recovery stages first")
        output = tmp / "system.incomplete"
        source.seek(0)
        with output.open("xb") as target:
            for offset in range(0, SYSTEM_BYTES, 1024**2):
                block = bytearray(source.read(1024**2))
                require(len(block) == 1024**2, "short input")
                for pos, part in edits.items():
                    index = pos - offset
                    if 0 <= index < len(block):
                        require(block.startswith(MARKER, index), "input changed")
                        block[index:index+SECTOR] = part
                target.write(block)
        with output.open("rb") as target:
            _, after = scan(target)
            require(after == before - sectors and not classify(output, after),
                    "unexpected remaining markers")
            source.seek(0)
            target.seek(0)
            for offset in range(0, SYSTEM_BYTES, 1024**2):
                block = bytearray(target.read(1024**2))
                require(len(block) == 1024**2, "short output")
                original = source.read(len(block))
                for pos, part in edits.items():
                    index = pos - offset
                    if 0 <= index < len(block):
                        require(original.startswith(MARKER, index) and block[index:index+SECTOR] == part,
                                "sector readback failed")
                        block[index:index+SECTOR] = original[index:index+SECTOR]
                require(block == original, "unrelated bytes changed")
            require(not source.read(1) and not target.read(1), "unexpected image length")
        for spec in REFERENCES:
            require(digest(debugfs(output, "cat " + spec.path)) == spec.result_sha256,
                    "ext4 readback failed")
        output.rename(directory / output.name)
    print(f"Restored 32 sectors. Remaining markers: {len(after)}, all unallocated.")
    print("Incomplete stock backup. Provisional ELF repairs remain. Do not flash.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("image", "references", "new_directory", "apksigner_jar"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        recover(args.image, args.references, args.new_directory, args.apksigner_jar)
    except (OSError, ValueError, subprocess.SubprocessError, zipfile.BadZipFile) as exc:
        parser.error(str(exc))
