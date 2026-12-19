"""Prepare Android 17 ARM runtime APEX and compressed EROFS for a disposable VM."""
from pathlib import Path
import re
import struct
import subprocess
import sys
import zipfile


def prepare(aosp, tmp):
    apex = aosp / "prebuilts/runtime/mainline/runtime/apex/com.android.runtime-arm.apex"
    with zipfile.ZipFile(apex) as package, apex.open("rb") as stream:
        info = package.getinfo("apex_payload.img")
        stream.seek(info.header_offset + 26)
        name, extra = struct.unpack("<HH", stream.read(4))
        offset = stream.tell() + name + extra
        if info.compress_type != zipfile.ZIP_STORED or offset % 4096:
            raise ValueError("Expected page-aligned uncompressed APEX payload")
        image = tmp / "runtime.img"
        image.write_bytes(package.read(info))

    tool = [sys.executable, aosp / "external/avb/avbtool.py"]
    subprocess.run([*tool, "verify_image", "--image", image], check=True)
    metadata = subprocess.check_output([*tool, "info_image", "--image", image], text=True)
    fields = dict(re.findall(r"^ +([^:\n]+): +(\S+)", metadata, re.M))
    size = int(fields["Image Size"])
    if (fields["Version of dm-verity"] != "1" or fields["Hash Algorithm"] != "sha256"
            or size != int(fields["Tree Offset"]) or size % 4096 or size <= 0
            or fields["Data Block Size"] != "4096" or fields["Hash Block Size"] != "4096"
            or any(not re.fullmatch("[a-f0-9]{64}", fields[k]) for k in ("Root Digest", "Salt"))):
        raise ValueError("Unsupported runtime AVB geometry")
    (tmp / "runtime.h").write_text(
        f"#define OFFSET_BYTES {offset}\n#define PAYLOAD_BYTES {info.file_size}\n"
        f"#define DATA_BLOCKS {size // 4096}\n"
        f'#define ROOT_HASH "{fields["Root Digest"]}"\n#define SALT "{fields["Salt"]}"\n')
    tree = tmp / "erofs"
    tree.mkdir()
    (tree / "pattern").write_bytes(bytes(range(256)) * 256)
    erofs = tmp / "fixture.img"
    subprocess.run(["mkfs.erofs", "-zlz4", str(erofs), str(tree)], check=True)
    if erofs.stat().st_size >= 65536:
        raise ValueError("EROFS test data did not compress")
    return [("runtime.apex", 0o100400, apex.read_bytes()), ("fixture.img", 0o100400, erofs.read_bytes())]
