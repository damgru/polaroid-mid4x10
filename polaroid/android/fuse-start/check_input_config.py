"""Replay the platform display input loop before and after the SD optimization."""
import argparse
from pathlib import Path
import subprocess
import tempfile


def loop(text):
    method = text.index("void computeScreenConfiguration(Configuration config)")
    start = text.index("config.touchscreen = Configuration.TOUCHSCREEN_NOTOUCH;", method)
    end = text.index("// Determine whether a hard keyboard", start)
    return text[start:end]


def check(aosp, work):
    here = Path(__file__).resolve().parent
    jdk = aosp / "prebuilts/jdk/jdk21/linux-x86/bin"
    rel = Path("services/core/java/com/android/server/wm/DisplayContent.java")
    original = (aosp / "frameworks/base" / rel).read_text()
    source = work / rel
    source.parent.mkdir(parents=True)
    source.write_text(original)
    subprocess.run(["git", "apply", "--whitespace=error", here / "input-config.patch"],
                   cwd=work, check=True)
    template = (here / "InputConfigTest.java.in").read_text()
    (work / "InputConfigTest.java").write_text(
        template.replace("@BEFORE@", loop(original)).replace("@AFTER@", loop(source.read_text())))
    subprocess.run([jdk / "javac", "InputConfigTest.java"], cwd=work, check=True, timeout=30)
    subprocess.run([jdk / "java", "-Xmx96m", "-ea", "InputConfigTest"], cwd=work, check=True, timeout=30)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("aosp", type=Path)
    with tempfile.TemporaryDirectory() as tmp:
        check(parser.parse_args().aosp.resolve(), Path(tmp))
