#!/usr/bin/env python3
"""Exercise the actual AOSP DropBox lookup with an unpublished service on a host JVM."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
AMS = Path("services/core/java/com/android/server/am/ActivityManagerService.java")


def lookup(text):
    start = text.index("        final DropBoxManager dbox;", text.index("    public void addErrorToDropBox("))
    end = text.index("        if (dbox == null) return;", start)
    return text[start:end] + "        if (dbox == null) return;"


def check(aosp, work):
    base = aosp / "frameworks/base"
    jdk = aosp / "prebuilts/jdk/jdk21/linux-x86/bin"
    (work / AMS).parent.mkdir(parents=True)
    shutil.copyfile(base / AMS, work / AMS)
    before = (work / AMS).read_text()
    subprocess.run(["git", "apply", "--whitespace=error", HERE / "early-dropbox.patch"],
                   cwd=work, check=True)
    after = (work / AMS).read_text()
    if after.replace(lookup(after), lookup(before), 1) != before:
        raise ValueError("Unexpected change outside the DropBox lookup")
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
