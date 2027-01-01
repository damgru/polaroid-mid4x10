#!/usr/bin/env python3
"""Exercise the actual Android 17 scanner constructor and MIME dispatch on a host JVM."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
SCANNER = Path("src/com/android/providers/media/scan/ModernMediaScanner.java")


def check(aosp, work):
    jdk = aosp / "prebuilts/jdk/jdk21/linux-x86/bin"
    unit = work / SCANNER
    unit.parent.mkdir(parents=True)
    shutil.copyfile(aosp / "packages/providers/MediaProvider" / SCANNER, unit)
    subprocess.run(["git", "apply", "--whitespace=error", HERE / "defer-drm.patch"],
                   cwd=work, check=True)
    source = unit.read_text()
    start = source.index("    private final Context mContext;")
    fields = source[start:source.index("    private OemMetadataServiceWrapper", start)]
    start = source.index("    public ModernMediaScanner(")
    init = source[start:source.index("    @Override", start)]
    start = source.index("            String actualMimeType;")
    visit = source[start:source.index("            int actualMediaType =", start)]
    template = (HERE / "Exercise.java.in").read_text()
    (work / "Exercise.java").write_text(template.replace("@FIELDS@", fields)
                                       .replace("@INIT@", init).replace("@VISIT@", visit))
    opts = ["-XX:-UsePerfData", "-XX:ActiveProcessorCount=2", "-Xmx128m", f"-Djava.io.tmpdir={work}"]
    subprocess.run([jdk / "javac", *["-J" + opt for opt in opts], "--release", "17",
                    "Exercise.java"], cwd=work, check=True, timeout=30)
    subprocess.run([jdk / "java", *opts, "-ea", "Exercise"], cwd=work, check=True, timeout=30)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("aosp", type=Path)
    with tempfile.TemporaryDirectory() as tmp:
        check(parser.parse_args().aosp.resolve(), Path(tmp))
