#!/usr/bin/env python3
"""Exercise the patched picker factory and WorkManager gate on a host JVM."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
MEDIA = Path("src/com/android/providers/media")
PICKER = MEDIA / "photopicker/PickerDataLayer.java"
INITIALIZER = MEDIA / "WorkManagerInitializer.java"
PROVIDER = MEDIA / "MediaProvider.java"


def check(aosp, work, out):
    base = aosp / "packages/providers/MediaProvider"
    jdk = aosp / "prebuilts/jdk/jdk21/linux-x86/bin"
    for path in (PICKER, INITIALIZER, PROVIDER):
        (work / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(base / path, work / path)
    subprocess.run(["git", "apply", "--whitespace=error", HERE / "defer-work.patch"],
                   cwd=work, check=True)
    if out:
        jars = out.resolve() / "soong/.intermediates"
        media = jars / "packages/providers/MediaProvider"
        classpath = [
            media / "MediaProvider/android_common_apex31/combined/MediaProvider.jar",
            media / "apex/framework/framework-mediaprovider.impl/android_common_apex31/combined/framework-mediaprovider.jar",
            jars / "frameworks/base/framework-minus-apex/android_common/combined/framework.jar",
            jars / "libcore/core-libart/android_common_apex31/combined/core-libart.jar",
            jars / "tools/platform-compat/java/android/compat/annotation/app-compat-annotations/android_common/javac/app-compat-annotations.jar",
            aosp / "prebuilts/sdk/current/module-lib/android.jar",
            aosp / "prebuilts/r8/keepanno-annotations.jar",
        ]
        for jar in classpath:
            if not jar.is_file():
                raise FileNotFoundError(jar)
        subprocess.run([jdk / "javac", "-J-Xmx512m", "-J-XX:ActiveProcessorCount=2",
                        "-J-XX:-UsePerfData", f"-J-Djava.io.tmpdir={work}", "-proc:none",
                        "--release", "17", "-classpath", os.pathsep.join(map(str, classpath)),
                        "-d", "classes", PICKER, INITIALIZER, PROVIDER],
                       cwd=work, check=True, timeout=90)
        print("PASS MediaProvider, PickerDataLayer and WorkManagerInitializer compilation", flush=True)
    picker = (work / PICKER).read_text()
    if picker.count("getSyncManager().sync") != 3 or "mSyncManager.sync" in picker:
        raise ValueError("Check grid, album and proactive sync call sites")
    if "WorkManager.getInstance(getContext())" in (work / PROVIDER).read_text():
        raise ValueError("MediaServiceV2 test still assumes eager initialization")
    start = picker.index("    private final Context mContext;")
    end = picker.index("\n    }", picker.index("    private PickerSyncManager getSyncManager()")) + 6
    init = (work / INITIALIZER).read_text()
    getter = init.index("WorkManager getWorkManager(")
    gate = init[init.rindex("    public static ", 0, getter):init.index("\n    }", getter) + 6]
    source = (HERE / "Exercise.java.in").read_text()
    (work / "Exercise.java").write_text(source.replace("@PICKER@", picker[start:end])
                                       .replace("@GATE@", gate))
    opts = ["-XX:-UsePerfData", "-XX:ActiveProcessorCount=2", "-Xmx128m", f"-Djava.io.tmpdir={work}"]
    subprocess.run([jdk / "javac", *["-J" + arg for arg in opts], "Exercise.java"],
                   cwd=work, check=True, timeout=60)
    subprocess.run([jdk / "java", *opts, "-ea", "Exercise"], cwd=work, check=True, timeout=30)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("aosp", type=Path)
    parser.add_argument("--out", type=Path, help="also compile all three files against this Soong output")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        check(args.aosp.resolve(), Path(directory), args.out)
