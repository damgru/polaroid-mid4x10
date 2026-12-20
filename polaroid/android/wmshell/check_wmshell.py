#!/usr/bin/env python3
"""Compare AOSP's actual ShellExecutor and provider before and after the VM-only patch."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
SHELL = Path("libs/WindowManager/Shell/src/com/android/wm/shell")
MODULE = SHELL / "dagger/WMShellConcurrencyModule.java"


def provider(path, name):
    text = path.read_text()
    start = text.index("    public static Choreographer provideShellMainChoreographer(")
    end = text.index("\n    }", start) + len("\n    }")
    imports = [line for line in text.splitlines() if line.startswith("import java.util.concurrent.")]
    return ("import com.android.wm.shell.common.ShellExecutor;\n" + "\n".join(imports)
            + "\nclass " + name + " {\n" + text[start:end] + "\n}\n")


def check(aosp, work):
    base = aosp / "frameworks/base"
    jdk = aosp / "prebuilts/jdk/jdk21/linux-x86/bin"
    (work / MODULE).parent.mkdir(parents=True)
    shutil.copyfile(base / MODULE, work / MODULE)
    (work / "Before.java").write_text(provider(work / MODULE, "Before"))
    subprocess.run(["git", "apply", "--unidiff-zero", "--whitespace=error", HERE / "wmshell-vm.patch"],
                   cwd=work, check=True)
    (work / "After.java").write_text(provider(work / MODULE, "After"))
    shutil.copyfile(base / SHELL / "common/ShellExecutor.java", work / "ShellExecutor.java")
    (work / "BoostExecutor.java").write_text(
        "package com.android.wm.shell.common;\n"
        "public interface BoostExecutor extends java.util.concurrent.Executor {}\n")
    shutil.copyfile(HERE / "Exercise.java.in", work / "Exercise.java")
    opts = ["-XX:-UsePerfData", "-XX:ActiveProcessorCount=2", "-Xmx192m", f"-Djava.io.tmpdir={work}"]
    subprocess.run([jdk / "javac", *["-J" + arg for arg in opts], "-d", "classes",
                    *sorted(work.glob("*.java"))], cwd=work, check=True, timeout=60)
    subprocess.run([jdk / "java", *opts, "-ea", "-cp", "classes", "Exercise"],
                   cwd=work, check=True, timeout=70)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("aosp", type=Path)
    with tempfile.TemporaryDirectory() as directory:
        check(parser.parse_args().aosp.resolve(), Path(directory))
