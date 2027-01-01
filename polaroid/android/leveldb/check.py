#!/usr/bin/env python3
"""Exercise the Android 17 LevelDB open paths without mounting an image."""
from pathlib import Path
import argparse
import shutil
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("aosp", type=Path)
    parser.add_argument("--jni", action="store_true", help="also check failure reporting on Linux with a JDK")
    args = parser.parse_args()
    here = Path(__file__).resolve().parent
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        unit = work / "jni/FuseDaemon.cpp"
        unit.parent.mkdir()
        shutil.copyfile(args.aosp / "packages/providers/MediaProvider/jni/FuseDaemon.cpp", unit)
        subprocess.run(["git", "apply", "--whitespace=error", here / "parallel-open.patch"],
                       cwd=work, check=True)
        flags = []
        if args.jni:
            bridge = "com_android_providers_media_FuseDaemon.cpp"
            for name in ("FuseDaemon.h", bridge):
                shutil.copyfile(args.aosp / "packages/providers/MediaProvider/jni" / name,
                                unit.parent / name)
            subprocess.run(["git", "apply", "--whitespace=error", here / "report-failure.patch"],
                           cwd=work, check=True)
            jni = (unit.parent / bridge).read_text()
            start = jni.index("void com_android_providers_media_FuseDaemon_setup_volume_db_backup(")
            stop = jni.index("\n}", start) + 2
            (work / "bridge.inc").write_text(jni[start:stop])
            javac = Path(shutil.which("javac")).resolve()
            include = javac.parents[1] / "include"
            flags = ["-DTEST_JNI", "-shared", "-fPIC", "-I", include, "-I", include / "linux"]
            subprocess.run([javac, "-d", work, here / "Recovery.java"], cwd=work, check=True)
        text = unit.read_text()
        start = text.index("namespace {\n// Workers never touch the daemon")
        stop = text.index("std::string deriveVolumeName(", start)
        (work / "open.inc").write_text(text[start:stop])
        subprocess.run(["c++", "-std=c++20", "-pthread", "-Wall", "-Wextra", "-Werror",
                        *flags, "-I", work, here / "exercise.cpp", "-o", "exercise"],
                       cwd=work, timeout=60, check=True)
        command = ([javac.with_name("java"), "-Xcheck:jni", "-cp", work, "Recovery", work / "exercise"]
                   if args.jni else ["./exercise"])
        subprocess.run(command, cwd=work, timeout=15, check=True)


if __name__ == "__main__":
    main()
