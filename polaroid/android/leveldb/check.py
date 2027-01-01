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
    parser.add_argument("--public-jni", action="store_true", help="compare public volume errors before and after the fix")
    parser.add_argument("--leveldb", type=Path, help="also test real public store locks using a host libleveldb.a")
    parser.add_argument("--thread-cpu", action="store_true", help="include optional per-worker CPU clocks")
    parser.add_argument("--sync-times", action="store_true", help="time Sync calls with the real LevelDB library")
    args = parser.parse_args()
    if args.sync_times and not args.leveldb:
        parser.error("--sync-times requires --leveldb")
    args.thread_cpu |= args.sync_times
    args.aosp = args.aosp.resolve()
    for public in (("original", "fixed") if args.public_jni else (None,)):
        exercise(args.aosp, args.jni or args.public_jni, public, thread_cpu=args.thread_cpu)
    if args.leveldb:
        exercise(args.aosp, False, "fixed", args.leveldb.resolve(), thread_cpu=args.thread_cpu,
                 sync_times=args.sync_times)


def exercise(aosp, with_jni, public, library=None, *, thread_cpu=False, sync_times=False):
    here = Path(__file__).resolve().parent
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        unit = work / "jni/FuseDaemon.cpp"
        unit.parent.mkdir()
        shutil.copyfile(aosp / "packages/providers/MediaProvider/jni/FuseDaemon.cpp", unit)
        subprocess.run(["git", "apply", "--whitespace=error", here / "parallel-open.patch"],
                       cwd=work, check=True)
        flags = []
        if with_jni or library:
            bridge = "com_android_providers_media_FuseDaemon.cpp"
            for name in ("FuseDaemon.h", bridge):
                shutil.copyfile(aosp / "packages/providers/MediaProvider/jni" / name,
                                unit.parent / name)
            subprocess.run(["git", "apply", "--whitespace=error", here / "report-failure.patch"],
                           cwd=work, check=True)
            if public == "fixed":
                subprocess.run(["git", "apply", "--whitespace=error", here / "public-failure.patch"],
                               cwd=work, check=True)
        subprocess.run(["git", "apply", "--whitespace=error", here / "open-times.patch"],
                       cwd=work, check=True)
        if with_jni:
            jni = (unit.parent / bridge).read_text()
            start = jni.index("void com_android_providers_media_FuseDaemon_setup_volume_db_backup(")
            stop = jni.index("\n}", start) + 2
            if public:
                public_start = jni.index("void com_android_providers_media_FuseDaemon_setup_public_volume_db_backup(")
                stop = jni.index("\n}", public_start) + 2
            (work / "bridge.inc").write_text(jni[start:stop])
            javac = Path(shutil.which("javac")).resolve()
            include = javac.parents[1] / "include"
            flags = ["-DTEST_JNI", "-shared", "-fPIC", "-I", include, "-I", include / "linux"]
            if public:
                flags.extend(["-DTEST_PUBLIC", "-I", aosp / "libnativehelper/header_only_include"])
                if public == "fixed":
                    flags.append("-DFIXED_PUBLIC")
            subprocess.run([javac, "-d", work, here / "Recovery.java"], cwd=work, check=True)
        if thread_cpu:
            subprocess.run(["git", "apply", "--whitespace=error", here / "thread-cpu.patch"],
                           cwd=work, check=True)
            flags.append("-DTEST_CPU")
        if sync_times:
            subprocess.run(["git", "apply", "--whitespace=error", here / "sync-times.patch"],
                           cwd=work, check=True)
            flags.extend(["-DTEST_SYNC", "-fno-rtti"])
        text = unit.read_text()
        start = text.index("namespace {\n// Workers never touch the daemon")
        stop = text.index("std::string deriveVolumeName(", start)
        methods = text[start:stop]
        if library:
            prefix = '"/data/media/"'
            if methods.count(prefix) != 1:
                raise ValueError("unexpected recovery path")
            methods = methods.replace(prefix, '"./media/"')
            (work / "media/0/.transforms/recovery").mkdir(parents=True)
            flags.extend(["-DREAL_LEVELDB", "-DFIXED_PUBLIC", "-I", aosp / "external/leveldb/include"])
        (work / "open.inc").write_text(methods)
        subprocess.run(["c++", "-std=c++20", "-pthread", "-Wall", "-Wextra", "-Werror",
                        *flags, "-I", work, here / "exercise.cpp", *([library] if library else []), "-o", "exercise"],
                       cwd=work, timeout=60, check=True)
        command = ([javac.with_name("java"), "-Xcheck:jni", "-cp", work, "Recovery", work / "exercise"]
                   if with_jni else ["./exercise"])
        subprocess.run(command, cwd=work, timeout=15, check=True)


if __name__ == "__main__":
    main()
