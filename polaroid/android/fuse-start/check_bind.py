"""Reproduce late Android 17 storage calls and verify the framework-only fix."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile


def check(aosp, work):
    here = Path(__file__).resolve().parent
    jdk = aosp / "prebuilts/jdk/jdk21/linux-x86/bin"
    rel = Path("services/core/java/com/android/server/storage/StorageUserConnection.java")
    source = work / rel
    source.parent.mkdir(parents=True)
    shutil.copyfile(aosp / "frameworks/base" / rel, source)
    for variant in ("stock", "patched"):
        if variant == "patched":
            subprocess.run(["git", "apply", "--whitespace=error", here / "bind.patch"],
                           cwd=work, check=True)
        text = source.read_text()
        start = text.index("        private void waitForAsyncVoid(")
        end = text.index("        public void endSession(", start)
        methods = text[start:end]
        template = (here / "BindTest.java.in").read_text()
        (work / "BindTest.java").write_text(template.replace("@METHODS@", methods))
        subprocess.run([jdk / "javac", "BindTest.java"], cwd=work, check=True, timeout=30)
        subprocess.run([jdk / "java", "-ea", "BindTest", variant], cwd=work, check=True, timeout=15)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("aosp", type=Path)
    with tempfile.TemporaryDirectory() as tmp:
        check(parser.parse_args().aosp.resolve(), Path(tmp))
