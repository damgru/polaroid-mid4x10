#!/usr/bin/env python3
"""Offline SDK and ABI preflight for a trusted private APK set. No installation."""
import argparse
from pathlib import Path
import re
import subprocess
from zipfile import ZipFile, BadZipFile

PACKAGES = {"chrome": "com.android.chrome", "youtube": "com.google.android.youtube"}


class PreflightError(ValueError):
    """Fixed diagnostic text without private path or manifest content."""


def require(condition, message):
    if not condition:
        raise PreflightError(message)


def metadata(path, aapt):
    require(path.is_file() and not path.is_symlink() and path.suffix == ".apk", "expected a local APK")
    result = subprocess.run([aapt, "dump", "badging", path.resolve()], timeout=60, capture_output=True)
    require(result.returncode == 0, "cannot inspect APK manifest")
    libraries = {}
    with ZipFile(path) as archive:
        for info in archive.infolist():
            match = re.fullmatch(r"lib/([^/]+)/([^/]+\.so)", info.filename)
            if not match:
                continue
            abi, name = match.groups()
            bucket = libraries.setdefault(abi, set())
            require(name not in bucket, "duplicate native library")
            bucket.add(name)
            if abi == "armeabi-v7a":
                with archive.open(info) as stream:
                    header = stream.read(20)
                require(len(header) == 20 and header[:7] == b"\x7fELF\x01\x01\x01"
                        and header[16:20] == b"\x03\x00\x28\x00", "expected ARM32 shared library")
    return result.stdout.decode("utf-8"), libraries


def preflight(package, records):
    splits, versions, minimums = set(), set(), set()
    arm = set()
    for report, libs in records:
        headers = re.findall(r"^package: (.*)$", report, re.M)
        require(len(headers) == 1, "missing or ambiguous APK package")
        fields = dict(re.findall(r"(\w+)='([^']*)'", headers[0]))
        require(fields.get("name") == package, "unexpected APK package")
        version = fields.get("versionCode", "")
        require(re.fullmatch(r"[0-9]+", version), "missing numeric version code")
        versions.add(version)
        split = fields.get("split", "")
        require(split not in splits, "duplicate base or split")
        splits.add(split)
        sdk = re.findall(r"^(?:minSdkVersion|sdkVersion):'([^']*)'", report, re.M)
        require(len(sdk) <= 1 and (split or sdk), "missing or ambiguous minimum SDK")
        if sdk:
            require(re.fullmatch(r"[0-9]+", sdk[0]) and 0 < int(sdk[0]) <= 37,
                    "minimum SDK not supported by Android 17")
            minimums.add(int(sdk[0]))
        if libs:
            require("armeabi-v7a" in libs, "native APK lacks ARMv7 libraries")
            require(not arm.intersection(libs["armeabi-v7a"]), "duplicate ARMv7 library across APKs")
            arm.update(libs["armeabi-v7a"])
    require("" in splits and len(versions) == 1, "need one base and matching split versions")
    require(arm, "no direct ARMv7 library evidence; check missing splits or shared libraries")
    return versions.pop(), max(minimums), len(arm)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--aapt2", type=Path, required=True)
    parser.add_argument("app", choices=PACKAGES)
    parser.add_argument("apks", type=Path, nargs="+")
    args = parser.parse_args()
    try:
        version, sdk, count = preflight(PACKAGES[args.app], (metadata(p, args.aapt2) for p in args.apks))
    except PreflightError as error:
        parser.exit(1, f"APK preflight failed. {error}\n")
    except (OSError, ValueError, BadZipFile, RuntimeError, subprocess.SubprocessError) as error:
        parser.exit(1, f"APK preflight failed ({type(error).__name__})\n")
    print(f"{args.app} versionCode={version} minSdk={sdk} ARMv7 libraries={count}")
    print("Signatures, dependencies, installability, launch and playback remain unverified.")
