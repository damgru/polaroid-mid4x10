"""Repair the known AvatarPicker loader order in a disposable ARMv7 software VM."""
import os
import subprocess

from android import build_apex_preopt as pre
from check_finalizer_image import boot_key
from check_stock import require

ROOT = "/system/system_ext/priv-app/AvatarPicker/"
APK = ROOT + "AvatarPicker.apk"
PAIR = ROOT + "oat/arm/AvatarPicker"
TEST_BASE = "/system/framework/android.test.base.jar"
LIBS = (TEST_BASE, *pre.WINDOW)


def contexts(checksums):
    # The merged manifest lists the required library before both optional ones.
    old = pre.context([f"/system{lib}*{checksums[lib]}" for lib in pre.WINDOW]
                      + [f"{TEST_BASE}*{checksums[TEST_BASE]}"])
    new = pre.context([f"{lib}*{checksums[lib]}" for lib in LIBS])
    return old, new


def stage(work, tmp, product):
    from prepare_vm_copy import software_guest
    from vm_codec_policy import install

    fs = software_guest(work)
    product = product.resolve()
    system = product / "system"
    images = []
    for name in pre.BOOT:
        path = "framework/arm/" + name
        data = fs.contents("/system/" + path, limit=64 << 20)
        require(data == (system / path).read_bytes(), "AvatarPicker boot image mismatch")
        images.append(data)
    ref = fs.contents("/system/" + pre.REF, limit=16 << 20)
    require(pre.tag(ref, "bootclasspath-checksums") == boot_key(images), "stale ART reference")
    files = [system / pre.jar_path(lib) for lib in LIBS]
    checksums = {}
    for lib, source in zip(LIBS, files):
        data = fs.contents("/system/" + pre.jar_path(lib), limit=16 << 20)
        require(source.read_bytes() == data, "AvatarPicker dependency mismatch")
        checksums[lib] = pre.checksum(data)
    old, new = contexts(checksums)
    apk = fs.contents(APK, limit=16 << 20)
    require(apk == (product / APK[1:]).read_bytes(), "unexpected AvatarPicker APK")
    pre.verify_art(ref, fs.contents(PAIR + ".odex"), fs.contents(PAIR + ".vdex"), APK, old, "verify")
    folder = tmp / "avatar"
    folder.mkdir()
    dest = folder / "AvatarPicker.odex"
    with pre.memory_file(apk) as (source, fds):
        cmd = [*pre.flags(product.parents[2], system, ref), "--copy-dex-files=false",
               "--dex-file=" + source, "--dex-location=" + APK, "--oat-file=" + str(dest),
               "--class-loader-context=" + pre.context(files),
               "--stored-class-loader-context=" + pre.context(LIBS)]
        subprocess.run(cmd, pass_fds=fds, cwd=folder, check=True, timeout=180,
                       env={**os.environ, "TMPDIR": str(folder), "ANDROID_DATA": str(folder)})
    odex, vdex = dest.read_bytes(), dest.with_suffix(".vdex").read_bytes()
    pre.verify_art(ref, odex, vdex, APK, new, "verify")
    install(work, fs, folder, {PAIR + ".odex": odex, PAIR + ".vdex": vdex})
