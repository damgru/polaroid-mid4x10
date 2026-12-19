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


def stage_mounts(system, aosp):
    """Stage private ARM APEX payloads on a disposable Android system disk."""
    directory = system / "etc/test-apex"
    directory.mkdir()
    commands = []
    tool = [sys.executable, aosp / "external/avb/avbtool.py"]
    for name in ("runtime", "i18n", "tzdata"):
        module = "com.android." + name
        package = aosp / "prebuilts/runtime/mainline" / name / "apex" / (module + "-arm.apex")
        image = directory / (module + ".img")
        with zipfile.ZipFile(package) as archive:
            image.write_bytes(archive.read("apex_payload.img"))
        info = subprocess.check_output([*tool, "info_image", "--image", image], text=True)
        if not re.search(r"^ +Root Digest: +[a-f0-9]{64}$", info, re.M):
            raise ValueError(f"Missing SHA-256 root digest for {module}")
        # i18n omits the tree. avbtool still regenerates and checks the signed root digest.
        flags = []
        if name == "i18n" and re.search(r"^ +Tree Size: +0 bytes$", info, re.M):
            flags.append("--accept_zeroed_hashtree")
        subprocess.run([*tool, "verify_image", "--image", image, *flags], check=True,
                       stdout=subprocess.PIPE)
        commands.extend([f"    mkdir /apex/{module} 0755 root root",
                         f"    mount ext4 loop@/system/etc/test-apex/{image.name} /apex/{module} ro nodev nosuid"])
    # Keep the linker and Bionic from one APEX. Only bootstrap init uses
    # the separate platform copies in /system/lib/bootstrap.
    for module, directory, names in (
        ("runtime", "lib/bionic", ("libc", "libm", "libdl", "libdl_android")),
        ("i18n", "lib", ("libandroidicu", "libicu", "libicu_jni", "libicui18n", "libicuuc")),
    ):
        for name in names:
            lib = system / "lib" / (name + ".so")
            lib.unlink()
            lib.symlink_to(f"/apex/com.android.{module}/{directory}/{lib.name}")
    linker = system / "bin/linker"
    linker.unlink()
    linker.symlink_to("/apex/com.android.runtime/bin/linker")
    rc = system / "etc/init/hw/init.rc"
    # mkswap needs the runtime linker before the board post-fs action.
    rc.write_text("on post-fs\n" + "\n".join(commands) + "\n\n" + rc.read_text())
