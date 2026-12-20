"""Compile both display user lookup paths from a private AOSP checkout."""
import argparse
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
DISPLAY = Path("services/core/java/com/android/server/display/DisplayManagerService.java")


def lookup(text):
    method = text.index("    private Display.Mode getStoredUserPreferredModeLocked(")
    start = text.index("\n", method) + 1
    end = text.index("        DisplayMode userPreferredDisplayMode =", start)
    return text[start:end]


def check(aosp, work):
    base = aosp / "frameworks/base"
    jdk = aosp / "prebuilts/jdk/jdk21/linux-x86/bin"
    manager = (base / "core/java/android/os/UserManager.java").read_text()
    if not re.search(r"public int getUserSerialNumber\(@UserIdInt int userId\) \{\s*"
                     r"(?://[^\n]*\n\s*)*if \(userId == UserHandle.USER_SYSTEM\) \{\s*"
                     r"return UserHandle.USER_SERIAL_SYSTEM;\s*\}", manager):
        raise ValueError("Review the system user serial contract before applying this patch")
    source = work / DISPLAY
    source.parent.mkdir(parents=True)
    shutil.copyfile(base / DISPLAY, source)
    before = source.read_text()
    subprocess.run(["git", "apply", "--whitespace=error", HERE / "early-user.patch"], cwd=work, check=True)
    after = source.read_text()
    if after.replace(lookup(after), lookup(before), 1) != before:
        raise ValueError("Unexpected change outside the preferred display mode lookup")
    exercise = (HERE / "Exercise.java.in").read_text()
    (work / "Exercise.java").write_text(exercise.replace("@BEFORE@", lookup(before))
                                      .replace("@AFTER@", lookup(after)))
    opts = ["-XX:-UsePerfData", "-XX:ActiveProcessorCount=1", "-Xmx128m", f"-Djava.io.tmpdir={work}"]
    subprocess.run([jdk / "javac", *["-J" + arg for arg in opts], "Exercise.java"],
                   cwd=work, check=True, timeout=60)
    subprocess.run([jdk / "java", *opts, "-ea", "Exercise"], cwd=work, check=True, timeout=30)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("aosp", type=Path)
    with tempfile.TemporaryDirectory() as directory:
        check(parser.parse_args().aosp.resolve(), Path(directory))
