#!/usr/bin/env python3
"""Exercise the Android 17 WebView zygote patch on private copies with AOSP JDK 21."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
PATCH = HERE / "webview-retry.patch"
CORE = Path("core/java/android")
FILES = ("webkit/WebViewZygote.java", "os/Process.java", "os/ZygoteProcess.java")

# Only model the OS interfaces touched by the production methods under test.
STUBS = {
    "android.annotation.Nullable": "@interface Nullable {}",
    "android.annotation.NonNull": "@interface NonNull {}",
    "com.android.internal.annotations.GuardedBy": "@interface GuardedBy { String value(); }",
    "com.android.internal.os.Zygote": """
        class Zygote {
            public static int getMemorySafetyRuntimeFlagsForSecondaryZygote(Object a, Object b) {
                return 1;
            }
        }""",
    "android.util.Log": """
        class Log {
            public static void w(Object... args) {}
            public static void e(Object... args) {}
        }""",
    "android.text.TextUtils": """
        class TextUtils {
            public static String join(String s, String[] a) { return String.join(s, a); }
        }""",
    "android.os.UserHandle": """
        class UserHandle {
            public static int getSharedAppGid(int i) { return i; }
            public static int getAppId(int i) { return i; }
        }""",
    "android.os.Build": """
        class Build {
            public static String[] SUPPORTED_ABIS = {"armeabi-v7a"};
            public static int HW_TIMEOUT_MULTIPLIER = 50;
        }""",
    "android.os.Parcel": """
        class Parcel {
            public static Parcel obtain() { return new Parcel(); }
            public void recycle() {}
            public byte[] marshall() { return new byte[1]; }
        }""",
    "android.content.pm.ApplicationInfo": """
        class ApplicationInfo {
            public int uid = 42;
            public String primaryCpuAbi = "armeabi-v7a";
            public void writeToParcel(android.os.Parcel p, int flags) {}
        }""",
    "android.content.pm.PackageInfo": """
        class PackageInfo {
            public ApplicationInfo applicationInfo = new ApplicationInfo();
            public String packageName = "demo";
        }""",
    "android.os.ChildZygoteProcess": """
        class ChildZygoteProcess {
            private final int pid;
            private final ZygoteProcess proc = new ZygoteProcess();
            public ChildZygoteProcess(int pid) { this.pid = pid; }
            public int getPid() { return pid; }
            public ZygoteProcess getZygoteProcessAsManaged() { return proc; }
        }""",
}


def check_protocol(base):
    """Stop if the matching AOSP senders or managed AppZygote call site have changed."""
    contracts = {
        "com/android/internal/os/WebViewZygoteInit.java":
            "socketOut.writeInt(preloadSucceeded ? 1 : 0);",
        "com/android/internal/os/AppZygoteInit.java":
            "socketOut.writeInt(loader != null ? 1 : 0);",
        "android/os/AppZygote.java": "mZygote.getZygoteProcess().preloadApp(mAppInfo, abi);",
    }
    for source, line in contracts.items():
        lines = (base / "core/java" / source).read_text().splitlines()
        if line not in (item.strip() for item in lines):
            raise ValueError(f"Review the preload protocol in {source}")


def materialize(work, patched):
    """Compile the full WebViewZygote and transplant socket and launch methods verbatim."""
    src = work / "src"
    for name, body in STUBS.items():
        package = name.rsplit(".", 1)[0]
        dest = src / (name.replace(".", "/") + ".java")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(f"package {package};\npublic {body.strip()}\n")

    webkit = src / "android/webkit"
    webkit.mkdir()
    shutil.copyfile(work / CORE / FILES[0], webkit / "WebViewZygote.java")
    shutil.copyfile(HERE / "Exercise.java.in", webkit / "Exercise.java")

    process = (work / CORE / "os/Process.java").read_text()
    start = process.index("    public static ProcessStartResult startWebView(")
    end = process.index("\n    }", start) + len("\n    }")
    wrapper = """package android.os;
import android.annotation.*;
import android.webkit.WebViewZygote;
public class Process {
    public static final int FIRST_ISOLATED_UID = 1, WEBVIEW_ZYGOTE_UID = 2;
    public static final int ZYGOTE_POLICY_FLAG_EMPTY = 0;
    public static final ZygoteProcess ZYGOTE_PROCESS = new ZygoteProcess();
    public static void killProcess(int pid) { ZygoteProcess.events.add("kill" + pid); }
    public static class ProcessStartResult {}
"""
    (src / "android/os/Process.java").write_text(wrapper + process[start:end] + "\n}\n")

    zygote = (work / CORE / "os/ZygoteProcess.java").read_text()
    field = ("private static final int DEFAULT_PRELOAD_TIMEOUT_MS" if patched else
             "public static volatile int sAppZygotePreloadTimeoutMs")
    begin = zygote.index(field)
    fields = zygote[begin:zygote.index("\n    /**", begin)]
    begin = zygote.index("    public boolean preloadApp(")
    end = zygote.index("\n    /**\n     * Instructs the zygote to preload the default", begin)
    wrapper = (HERE / "ZygoteProcess.java.in").read_text()
    actual = wrapper.replace("// INSERT_PRELOAD", fields + "\n" + zygote[begin:end])
    (src / "android/os/ZygoteProcess.java").write_text(actual)


def run(base, jdk, work, patched):
    for name in FILES:
        dest = work / CORE / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(base / CORE / name, dest)
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["TMPDIR"] = str(work)

    def invoke(*args):
        subprocess.run(args, cwd=work, env=env, check=True, timeout=60)

    if patched:
        invoke("git", "apply", "--whitespace=error-all", PATCH)
    materialize(work, patched)
    opts = ["-XX:ActiveProcessorCount=1", "-XX:+UseSerialGC", "-XX:-UsePerfData",
            "-Xmx192m", f"-Djava.io.tmpdir={work}"]
    invoke(jdk / "javac", *["-J" + arg for arg in opts], "-d", "classes",
           *sorted((work / "src").rglob("*.java")))
    invoke(jdk / "java", *opts, "-ea", "-cp", "classes", "android.webkit.Exercise",
           "patched" if patched else "baseline")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--aosp", type=Path, required=True, help="unpatched Android 17 tree")
    parser.add_argument("--tmpdir", type=Path, default=Path("/tmp"),
                        help="existing scratch directory outside both trees")
    args = parser.parse_args()
    aosp = args.aosp.resolve()
    scratch = args.tmpdir.resolve()
    if not scratch.is_dir() or any(scratch.is_relative_to(root)
                                   for root in (HERE.parents[2], aosp)):
        parser.error("choose an existing scratch directory outside both trees")
    base = aosp / "frameworks/base"
    jdk = aosp / "prebuilts/jdk/jdk21/linux-x86/bin"
    check_protocol(base)
    for patched in (False, True):
        with tempfile.TemporaryDirectory(prefix="webview-", dir=scratch) as out:
            run(base, jdk, Path(out), patched)


if __name__ == "__main__":
    main()
