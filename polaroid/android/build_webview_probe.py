#!/usr/bin/env python3
"""Build a QEMU-only Android 17 WebView diagnostic or test its pixel matcher on the host."""
import argparse
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
import zipfile


SOURCE = Path(__file__).resolve().parents[1] / "ram/webview_probe"
APK = "MidWebProbe.apk"


def java_tests(jdk, source, package, helper):
    with tempfile.TemporaryDirectory() as temp:
        subprocess.run([jdk / "javac", "-d", temp, source / f"{helper}.java",
                        source / f"{helper}Test.java"], check=True)
        subprocess.run([jdk / "java", "-ea", "-cp", temp, f"{package}.{helper}Test"], check=True)


def host_tests(jdk):
    java_tests(jdk, SOURCE, "org.mid4x10.webprobe", "Tiles")


def build(aosp, product, out):
    build_fixture(aosp, product, out, SOURCE, APK, "Tiles.java", host_tests, {})


def build_fixture(aosp, product, out, source, apk, helper, tests, assets):
    if out.is_symlink():
        raise ValueError("Output must be a new directory")
    aosp, product, out = aosp.resolve(), product.resolve(), out.resolve()
    if len(product.parents) < 3 or product.parent.parts[-2:] != ("target", "product"):
        raise ValueError("Expected OUT_DIR/target/product/DEVICE")
    tree = product.parents[2]
    if any(out.is_relative_to(root) for root in (source.parents[2], aosp, tree)):
        raise ValueError("Choose a new directory outside the sources and product output")
    out.mkdir(mode=0o700)
    jdk = aosp / "prebuilts/jdk/jdk21/linux-x86/bin"
    sdk = aosp / "prebuilts/sdk/tools"
    host = tree / "host/linux-x86"
    api = (tree / "soong/.intermediates/frameworks/base/api/android_stubs_current"
           / "android_common/turbine-combined/android_stubs_current.jar")
    tests(jdk)
    with tempfile.TemporaryDirectory(dir=out) as temp:
        work = Path(temp)
        classes = work / "classes"
        classes.mkdir()
        java = [jdk / "java", "-XX:ActiveProcessorCount=1", "-Xmx512m", f"-Djava.io.tmpdir={work}"]

        def run(*cmd, env=None):
            subprocess.run(cmd, check=True, cwd=work, env=env)

        run(jdk / "javac", "-J-XX:ActiveProcessorCount=1", "-Xlint:-options", "-source", "8",
            "-target", "8", "-bootclasspath", f"{sdk}/core-lambda-stubs.jar:{api}",
            "-d", classes, source / "Probe.java", source / helper)
        # This D8 supports up to 36. The public stubs, framework and APK require API 37.
        run(*java, "-cp", host / "framework/d8.jar", "com.android.tools.r8.D8", "--min-api", "36",
            "--thread-count", "1", "--lib", api, "--output", ".", *sorted(classes.rglob("*.class")))
        run(host / "bin/aapt2", "link", "-I", product / "system/framework/framework-res.apk",
            "--manifest", source / "AndroidManifest.xml", "-o", "base.apk")
        with zipfile.ZipFile(work / "base.apk", "a") as archive:
            archive.write(work / "classes.dex", "classes.dex")
            for name, data in assets.items():
                archive.writestr("assets/" + name, data)
        run(host / "bin/zipalign", "4", "base.apk", "aligned.apk")
        # A fresh VM gets a fresh signer. The key stays in the temporary directory.
        signing = dict(os.environ, PROBE_PASS=secrets.token_hex(24))
        run(jdk / "keytool", "-genkeypair", "-noprompt", "-storetype", "PKCS12",
            "-keystore", "fixture.p12", "-alias", "fixture", "-storepass:env", "PROBE_PASS",
            "-keyalg", "RSA", "-keysize", "2048", "-validity", "365", "-dname", "CN=VMProbe",
            env=signing)
        signer = [*java, "-jar", sdk / "linux/lib/apksigner.jar"]
        run(*signer, "sign", "--ks", "fixture.p12", "--ks-pass", "env:PROBE_PASS",
            "--v4-signing-enabled", "false", "--out", apk, "aligned.apk", env=signing)
        run(*signer, "verify", "--verbose", apk)
        run(host / "bin/zipalign", "-c", "4", apk)
        (work / apk).rename(out / apk)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--canvas", action="store_true", help="build MidWebCanvas.apk for post-failure diagnosis")
    parser.add_argument("--host-only", action="store_true", help="use a host JDK from JAVA_HOME or PATH")
    for key in ("aosp", "product", "out"):
        parser.add_argument(key, type=Path, nargs="?")
    args = parser.parse_args()
    paths = (args.aosp, args.product, args.out)
    if (args.host_only and (any(paths) or args.canvas)) or (not args.host_only and not all(paths)):
        parser.error("provide either --host-only or AOSP PRODUCT OUT")
    try:
        if args.host_only:
            host_tests(Path(os.environ["JAVA_HOME"]) / "bin" if os.environ.get("JAVA_HOME") else Path())
        elif args.canvas:
            build_fixture(*paths, SOURCE, "MidWebCanvas.apk", "Tiles.java", host_tests,
                          {"canvas.marker": b"1"})
        else:
            build(*paths)
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        parser.error(str(error))
