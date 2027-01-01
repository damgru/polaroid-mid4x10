"""Compile the VM-only WindowManager sample against a fake delayed callback queue."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile


def check(aosp, work):
    here = Path(__file__).resolve().parent
    jdk = aosp / "prebuilts/jdk/jdk21/linux-x86/bin"
    rel = Path("services/core/java/com/android/server/wm/WindowManagerService.java")
    source = work / rel
    source.parent.mkdir(parents=True)
    shutil.copyfile(aosp / "frameworks/base" / rel, source)
    for patch in ("rotation-times.patch", "config-sample.patch"):
        subprocess.run(["git", "apply", "--whitespace=error", here / patch], cwd=work, check=True)
    text = source.read_text()
    start = text.index("    private static final class ConfigSample ")
    end = text.index("    private void updateRotationUnchecked", start)
    begin = text.index("final ConfigSample probe =", end)
    finish = text.index("configMs +=", begin)
    wrapper = text[begin:finish].replace("com.android.internal.os.BackgroundThread.getHandler()", "queue")
    template = (here / "ConfigTest.java.in").read_text()
    (work / "ConfigTest.java").write_text(
        template.replace("@PROBE@", text[start:end]).replace("@WRAPPER@", wrapper))
    subprocess.run([jdk / "javac", "ConfigTest.java"], cwd=work, check=True, timeout=30)
    subprocess.run([jdk / "java", "-ea", "ConfigTest"], cwd=work, check=True, timeout=15)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("aosp", type=Path)
    with tempfile.TemporaryDirectory() as tmp:
        check(parser.parse_args().aosp.resolve(), Path(tmp))
