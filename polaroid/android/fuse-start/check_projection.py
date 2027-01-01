"""Compare the AOSP and deferred legacy projection lists using the AOSP JDK."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile


def extract(source, name, first):
    start = source.index(first)
    end = source.index("\n    public ArrayMap<String, String> getProjectionMap", start)
    definitions = source[start:end].replace("@VisibleForTesting", "")
    definitions = definitions.replace("Pattern.compile(", "track(")
    begin = source.index("if (getCallingPackageTargetSdkVersion() < Build.VERSION_CODES.Q) {\n"
                         "            qb.setProjectionAllowlist(")
    branch = source[begin:source.index("\n        }", begin) + len("\n        }")]
    return f"""
    static class {name} {{
        static final AtomicInteger count = new AtomicInteger();
        static Pattern track(String text) {{
            count.incrementAndGet();
            return Pattern.compile(text);
        }}
        {definitions}
        static List<Pattern> query(int sdk) {{
            Builder qb = new Builder();
            {branch.replace("getCallingPackageTargetSdkVersion()", "sdk")}
            return qb.list;
        }}
    }}
    """


def check(aosp, work):
    here = Path(__file__).resolve().parent
    jdk = aosp / "prebuilts/jdk/jdk21/linux-x86/bin"
    root = aosp / "packages/providers/MediaProvider"
    rel = Path("src/com/android/providers/media/MediaProvider.java")
    for path in (rel, Path("tests/src/com/android/providers/media/MediaProviderTest.java")):
        (work / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / path, work / path)
    stock = extract((work / rel).read_text(), "Stock", "    static final ArrayList<Pattern> sAllowlist")
    subprocess.run(["git", "apply", "--whitespace=error", here / "legacy-projection.patch"],
                   cwd=work, check=True)
    lazy = extract((work / rel).read_text(), "Lazy", "    private static final class LegacyProjection")
    test = (here / "ProjectionTest.java.in").read_text().replace("@IMPLEMENTATIONS@", stock + lazy)
    (work / "ProjectionTest.java").write_text(test)
    subprocess.run([jdk / "javac", "ProjectionTest.java"], cwd=work, check=True, timeout=30)
    subprocess.run([jdk / "java", "-ea", "ProjectionTest"], cwd=work, check=True, timeout=15)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("aosp", type=Path)
    with tempfile.TemporaryDirectory() as tmp:
        check(parser.parse_args().aosp.resolve(), Path(tmp))
