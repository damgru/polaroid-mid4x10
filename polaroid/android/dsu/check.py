"""Check the real Android 17 boot receiver on JDK 21 and optional product JARs."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile


def check(aosp, out, work):
    here = Path(__file__).resolve().parent
    jdk = aosp / "prebuilts/jdk/jdk21/linux-x86/bin"
    rel = Path("src/com/android/dynsystem/BootCompletedReceiver.java")
    source = work / rel
    source.parent.mkdir(parents=True)
    shutil.copyfile(aosp / "frameworks/base/packages/DynamicSystemInstallationService" / rel, source)
    for variant in ("stock", "patched"):
        if variant == "patched":
            subprocess.run(["git", "apply", "--whitespace=error", here / "idle.patch"], cwd=work, check=True)
        text = source.read_text()
        start = text.index("    public void onReceive(")
        end = text.index("\n    }", start) + len("\n    }")
        template = (here / "ReceiverTest.java.in").read_text()
        (work / "ReceiverTest.java").write_text(template.replace("@RECEIVER@", text[start:end]))
        subprocess.run([jdk / "javac", "ReceiverTest.java"], cwd=work, check=True, timeout=30)
        subprocess.run([jdk / "java", "-ea", "ReceiverTest", variant], cwd=work, check=True, timeout=15)
    if out:
        root = out / "soong/.intermediates/frameworks/base"
        framework = root / "framework-minus-apex/android_common/combined/framework.jar"
        app = "DynamicSystemInstallationService"
        service = root / f"packages/{app}/{app}/android_common/combined/{app}.jar"
        subprocess.run([jdk / "javac", "-proc:none", "-cp", f"{framework}:{service}",
                        "-d", work, source], cwd=work, check=True, timeout=60)
        print("PASS complete receiver against Android product classes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("aosp", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        check(args.aosp.resolve(), args.out.resolve() if args.out else None, Path(tmp))
