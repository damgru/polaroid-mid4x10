"""Compare the original and modified SettingsLib methods on a host JVM."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
SOURCE = Path("packages/SettingsLib/src/com/android/settingslib/bluetooth/BluetoothUtils.java")


def method(path):
    code = path.read_text()
    start = code.index("    private static boolean isAudioSharingSupported()")
    return code[start:code.index("\n    }", start) + 6]


def check(aosp, tmp):
    jdk = aosp / "prebuilts/jdk/jdk21/linux-x86/bin"
    target = tmp / SOURCE
    target.parent.mkdir(parents=True)
    shutil.copyfile(aosp / "frameworks/base" / SOURCE, target)
    before = method(target)
    subprocess.run(["git", "apply", "--whitespace=error-all", HERE / "settingslib-lazy-leaudio.patch"],
                   cwd=tmp, check=True)
    source = (HERE / "Test.java.in").read_text().replace("    // BASE", before)
    (tmp / "Test.java").write_text(source.replace("    // PATCHED", method(target)))
    options = ["-XX:ActiveProcessorCount=1", "-XX:+UseSerialGC", "-XX:-UsePerfData",
               f"-Djava.io.tmpdir={tmp}", "-Xmx192m"]
    subprocess.run([jdk / "javac", *["-J" + arg for arg in options], "-proc:none",
                    "-Xlint:all", "-Werror", "Test.java"], cwd=tmp, check=True, timeout=30)
    subprocess.run([jdk / "java", *options, "-cp", ".", "Test"], cwd=tmp, check=True, timeout=30)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("aosp", type=Path)
    with tempfile.TemporaryDirectory() as work:
        check(parser.parse_args().aosp.resolve(), Path(work))
