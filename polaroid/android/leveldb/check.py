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
    args = parser.parse_args()
    here = Path(__file__).resolve().parent
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        unit = work / "jni/FuseDaemon.cpp"
        unit.parent.mkdir()
        shutil.copyfile(args.aosp / "packages/providers/MediaProvider/jni/FuseDaemon.cpp", unit)
        subprocess.run(["git", "apply", "--whitespace=error", here / "parallel-open.patch"],
                       cwd=work, check=True)
        text = unit.read_text()
        start = text.index("namespace {\n// Workers never touch the daemon")
        stop = text.index("std::string deriveVolumeName(", start)
        (work / "open.inc").write_text(text[start:stop])
        subprocess.run(["c++", "-std=c++20", "-pthread", "-Wall", "-Wextra", "-Werror",
                        "-I", work, here / "exercise.cpp", "-o", "exercise"],
                       cwd=work, timeout=60, check=True)
        subprocess.run(["./exercise"], cwd=work, timeout=15, check=True)


if __name__ == "__main__":
    main()
