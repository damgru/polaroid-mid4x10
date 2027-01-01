#!/usr/bin/env python3
"""Exercise the Android 17 FUSE start wait and session map on a host JDK."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile


def extract(source, start, end):
    first = source.index(start)
    return source[first:source.index(end, first)]


def check(aosp, work):
    here = Path(__file__).resolve().parent
    jdk = aosp / "prebuilts/jdk/jdk21/linux-x86/bin"
    rel = Path("src/com/android/providers/media/fuse")
    dest = work / rel
    dest.mkdir(parents=True)
    for name in ("FuseDaemon.java", "ExternalStorageServiceImpl.java"):
        shutil.copyfile(aosp / "packages/providers/MediaProvider" / rel / name, dest / name)
    subprocess.run(["git", "apply", "--whitespace=error", here / "start.patch"], cwd=work, check=True)
    daemon = (dest / "FuseDaemon.java").read_text()
    service = (dest / "ExternalStorageServiceImpl.java").read_text()
    if "mService.onDaemonExit(getName(), this);" not in daemon:
        raise ValueError("exit must identify the daemon")
    constants = extract(daemon, "private static final int POLL_INTERVAL_MS", "private final Object mLock")
    wait = extract(daemon, "private static final long START_TIMEOUT_MS", "/** Waits for any running")
    remove = extract(service, "void onDaemonExit(", "public FuseDaemon onExitSession(")
    test = (here / "Exercise.java.in").read_text()
    (work / "Exercise.java").write_text(test.replace("@WAIT@", constants + wait)
                                       .replace("@REMOVE@", remove))
    subprocess.run([jdk / "javac", "Exercise.java"], cwd=work, check=True, timeout=30)
    subprocess.run([jdk / "java", "-ea", "Exercise"], cwd=work, check=True, timeout=15)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("aosp", type=Path)
    with tempfile.TemporaryDirectory() as tmp:
        check(parser.parse_args().aosp.resolve(), Path(tmp))
