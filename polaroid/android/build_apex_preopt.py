#!/usr/bin/env python3
"""Build ARM preopt artifacts outside an unmodified MID4X10 Android 17 VM image."""
import argparse
from contextlib import contextmanager
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import zipfile

VERSION = "CP2A.260605.016"
REF = "priv-app/TelephonyProvider/oat/arm/TelephonyProvider.odex"
WINDOW = ("/system_ext/framework/androidx.window.extensions.jar",
          "/system_ext/framework/androidx.window.sidecar.jar")
HTTP = "/system/framework/org.apache.http.legacy.jar"
BOOT = ("boot.art", "boot-framework-adservices.art")
# Source APK and ordered shared libraries observed on a first boot of this exact profile.
PROFILE = {
    "adservices/app/SdkSandbox": (),
    "adservices/priv-app/AdServicesApk": WINDOW,
    "appsearch/priv-app/com.android.appsearch.apk": (),
    "bt/app/Bluetooth": (),
    "devicelock/priv-app/DeviceLockController": (HTTP,) + WINDOW,
    "extservices/priv-app/ExtServices-sminus": WINDOW,
    "healthfitness/app/HealthConnectBackupRestore": (),
    "healthfitness/priv-app/HealthConnectController": WINDOW + (HTTP,),
    "mediaprovider/priv-app/MediaProvider": WINDOW,
    "mediaprovider/priv-app/Photopicker": WINDOW,
    "nfcservices/priv-app/NfcNciApex": (),
    "ondevicepersonalization/app/FederatedCompute": (),
    "ondevicepersonalization/priv-app/OnDevicePersonalization": (),
    "permission/priv-app/PermissionController": WINDOW + (HTTP,),
    "rkpd/priv-app/rkpdapp": (),
    "telephonycore/priv-app/TelecomUi": (),
    "tethering/priv-app/ServiceConnectivityResources": (),
    "tethering/priv-app/TetheringNext": (),
    "webapp/priv-app/WebAppService": WINDOW,
    "wifi/app/OsuLogin": (),
    "wifi/app/WifiDialog": (),
}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def targets():
    result = {}
    for spec, libs in PROFILE.items():
        module, folder, name = spec.split("/")
        path = f"/apex/com.android.{module}/{folder}/{name}@{VERSION}/{name}.apk"
        result[path] = libs
    require(len(result) == 21, "incomplete VM profile")
    return result


def stem(path):
    require(path in targets(), "unexpected APEX location")
    return path[1:].replace("/", "@") + "@classes"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def tag(data, name):
    key = b"\0" + name.encode() + b"\0"
    require(key in data, f"missing ART key {name}")
    return data.split(key, 1)[1].split(b"\0", 1)[0].decode()


def context(libs):
    parts = "#".join(f"PCL[{lib}]" for lib in libs)
    return "PCL[]" + ("{" + parts + "}" if parts else "")


def jar_path(name):
    return name.removeprefix("/system/").lstrip("/")


def checksum(data):
    # art/libdexfile/dex/dex_file_loader.h, kEmptyMultiDexChecksum.
    value = 1
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entries = [item for item in archive.infolist()
                   if re.fullmatch(r"classes[0-9]*\.dex", item.filename)]
        require(len(entries) == 1 and entries[0].filename == "classes.dex",
                "expected a single DEX in shared library")
        archive.read(entries[0])  # Also check the ZIP CRC.
        value ^= entries[0].CRC
    return value


@contextmanager
def memory_file(data):
    fd = os.memfd_create("apex-preopt")
    try:
        with os.fdopen(fd, "wb", closefd=False) as stream:
            stream.write(data)
        os.lseek(fd, 0, os.SEEK_SET)
        yield f"/proc/self/fd/{fd}", (fd,)
    finally:
        os.close(fd)


def read_ext4(image, path, fds=()):
    require(re.fullmatch(r"/[a-zA-Z0-9_@./-]+", path) and ".." not in path, "invalid ext4 path")
    proc = subprocess.run(["debugfs", "-R", "cat " + path, image], pass_fds=fds,
                          capture_output=True, check=True)
    require(proc.stdout and len(proc.stderr.splitlines()) <= 1, f"cannot read {path}")
    return proc.stdout


def apks(container, paths):
    with zipfile.ZipFile(io.BytesIO(container)) as archive:
        with memory_file(archive.read("apex_payload.img")) as (image, fds):
            return {p: read_ext4(image, "/" + p.split("/", 3)[3], fds) for p in paths}


def inputs(system, image, jobs):
    for module in sorted({p.split("/")[2] for p in jobs}):
        paths = [p for p in jobs if p.split("/")[2] == module]
        rel = f"apex/{module}.apex"
        actual = apks(read_ext4(image, "/system/" + rel), paths)
        local = apks((system / rel).read_bytes(), paths)
        for path in paths:
            require(actual[path] == local[path], "APK differs from product: " + path)
            yield path, actual[path]


def compiler_filter(path, media_speed):
    if not media_speed:
        return "verify"
    require(path in targets(), "unexpected APEX location")
    return "speed" if Path(path).name == "MediaProvider.apk" else "verify"


def verify(ref, odex, vdex, path, stored, *, media_speed=False):
    verify_art(ref, odex, vdex, path, stored, compiler_filter(path, media_speed))


def verify_art(ref, odex, vdex, path, stored, expected_filter):
    require(odex.startswith(b"\x7fELF\x01\x01") and odex[16:20] == b"\x03\0\x28\0"
            and vdex.startswith(b"vdex") and path.encode() in odex, "invalid ARM pair")
    for name in ("bootclasspath", "bootclasspath-checksums", "apex-versions",
                 "concurrent-copying", "assume-value-sdk-int"):
        require(tag(ref, name) == tag(odex, name), "different ART key " + name)
    require(tag(ref, "compiler-filter") == "verify"
            and tag(odex, "compiler-filter") == expected_filter
            and tag(odex, "compilation-reason") == "prebuilt", "invalid compilation")
    require(tag(odex, "classpath") == stored, "class loader context mismatch")


def flags(out, system, ref, *, compiler="verify"):
    bootclasspath = tag(ref, "bootclasspath")
    jars = []
    for location in bootclasspath.split(":"):
        name = Path(location).name
        require(re.fullmatch(r"[a-zA-Z0-9_.-]+\.jar", name), "unexpected boot jar name")
        found = list((out / "soong/dexpreopt_arm").glob("dex_*jars_input/" + name))
        require(len(found) == 1, "missing or ambiguous boot jar " + name)
        jars.append(str(found[0]))
    require(len(jars) == 52, "unexpected VM boot classpath")
    gc = (out / "soong/dexpreopt/uffd_gc_flag.txt").read_text().split()
    sdk = (out / "soong/dexpreopt/assume_value_flags.txt").read_text().split()
    require(gc == ["--runtime-arg", "-Xgc:CMC"]
            and sdk == ["--assume-value=Landroid/os/Build$VERSION;->SDK_INT:37"], "wrong GC or SDK")
    return [out / "host/linux-x86/bin/dex2oatd64", "-j1",
            "--runtime-arg", "-Xms64m", "--runtime-arg", "-Xmx512m",
            "--runtime-arg", "-Xbootclasspath:" + ":".join(jars),
            "--runtime-arg", "-Xbootclasspath-locations:" + bootclasspath,
            "--boot-image=" + ":".join(str(system / "framework" / name) for name in BOOT),
            "--android-root=" + str(system), "--instruction-set=arm",
            "--instruction-set-variant=cortex-a7", "--instruction-set-features=default",
            "--compiler-filter=" + compiler,
            "--compilation-reason=prebuilt", "--no-allow-profile-code",
            "--abort-on-hard-verifier-error", "--force-determinism", "--avoid-storing-invocation",
            "--runtime-arg", "-Xtarget-sdk-version:37", *gc, *sdk]


def generate(out, image, dest, *, media_speed=False):
    require(image.is_file() and image.stat().st_size == 2**31, "expected raw 2 GiB system image")
    require(not dest.exists() and not dest.is_symlink() and dest.parent.is_dir()
            and out not in dest.parents, "use a fresh directory outside OUT")
    system = out / "target/product/mid4x10/system"
    jobs = targets()
    deps = {}
    for rel in (REF, *("framework/arm/" + v for v in BOOT), *(jar_path(v) for v in (*WINDOW, HTTP))):
        data = (system / rel).read_bytes()
        require(data == read_ext4(image, "/system/" + rel), "different system dependency: " + rel)
        deps[rel] = sha(data)
    ref = (system / REF).read_bytes()
    checksums = {v: checksum((system / jar_path(v)).read_bytes()) for v in (*WINDOW, HTTP)}
    options = {}
    manifest = {}
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        work = Path(tmp)
        payload = work / "payload"
        arm = payload / "arm"
        arm.mkdir(parents=True)
        for path, data in inputs(system, image, jobs):
            libs = jobs[path]
            stored = context([f"{s}*{checksums[s]}" for s in libs])
            host = context([system / jar_path(s) for s in libs])
            name = stem(path)
            odex = arm / (name + ".odex")
            vdex = arm / (name + ".vdex")
            with memory_file(data) as (source, fds):
                mode = compiler_filter(path, media_speed)
                if mode not in options:
                    options[mode] = flags(out, system, ref, compiler=mode)
                cmd = [*options[mode],
                       "--dex-file=" + source, "--dex-location=" + path,
                       "--oat-file=" + str(odex), "--class-loader-context=" + host,
                       "--stored-class-loader-context=" + context(libs)]
                result = subprocess.run(cmd, pass_fds=fds, cwd=work, capture_output=True,
                                        env={**os.environ, "TMPDIR": tmp, "ANDROID_DATA": tmp},
                                        timeout=300)
                require(not result.returncode, "dex2oat failed for " + path)
            first, second = odex.read_bytes(), vdex.read_bytes()
            verify(ref, first, second, path, stored, media_speed=media_speed)
            manifest[path] = {"apk_sha256": sha(data), "odex_sha256": sha(first),
                              "vdex_sha256": sha(second), "stored_clc": stored}
            print(f"{len(manifest)}/21 {Path(path).name}", flush=True)
        require(manifest.keys() == jobs.keys() and len(list(arm.iterdir())) == 42, "incomplete set")
        (payload / "manifest.json").write_text(json.dumps({"jobs": manifest, "deps": deps},
                                                          indent=2, sort_keys=True) + "\n")
        dest.mkdir(mode=0o700)
        arm.rename(dest / "arm")
        (payload / "manifest.json").rename(dest / "manifest.json")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("out", "image", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        generate(args.out.resolve(), args.image.resolve(), args.output.parent.resolve() / args.output.name)
    except (ValueError, KeyError, OSError, subprocess.SubprocessError, zipfile.BadZipFile) as exc:
        print("preopt failed:", exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
