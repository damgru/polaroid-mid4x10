#!/usr/bin/env python3
"""Compare the stock and patched Android 17 recovery cache during a detach."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile


def methods(source):
    def section(start, end):
        first = source.index(start)
        return source[first:source.index(end, first)]

    return "\n".join((
        section("    private Set<String> mSetupCompleteVolumes", "    // Flag only used"),
        section("    synchronized void setupVolumeDbBackupAndRecovery", "\n    /**"),
        section("    public void onDetachVolume(", "    public void deleteLevelDbBackupForStaleVolumes"),
    ))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("aosp", type=Path)
    args = parser.parse_args()
    here = Path(__file__).resolve().parent
    template = (here / "DetachTest.java").read_text()
    with tempfile.TemporaryDirectory() as name:
        work = Path(name)
        unit = Path("src/com/android/providers/media/DatabaseBackupAndRecovery.java")
        (work / unit.parent).mkdir(parents=True)
        shutil.copyfile(args.aosp / "packages/providers/MediaProvider" / unit, work / unit)
        for mode in ("stock", "fixed"):
            if mode == "fixed":
                subprocess.run(["git", "apply", here / "detach.patch"], cwd=work, check=True)
            body = methods((work / unit).read_text())
            (work / "DetachTest.java").write_text(template.replace("// METHODS", body))
            subprocess.run(["javac", "-d", mode, "DetachTest.java"], cwd=work, check=True)
            subprocess.run(["java", "-ea", "-cp", mode, "DetachTest", mode, work / "stores"],
                           cwd=work, check=True, timeout=30)


if __name__ == "__main__":
    main()
