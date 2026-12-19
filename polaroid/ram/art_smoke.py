#!/usr/bin/env python3
"""Run Android 17 ARM ART in a RAM-only VM using private product artifacts."""
import argparse
from pathlib import Path
import re
import subprocess
import tempfile
import zlib

if __package__:
    from .build import build
    from .mesa_files import dependencies
    from .smoke import run_guest
    from .system_disk import compile_probe
else:
    from build import build
    from mesa_files import dependencies
    from smoke import run_guest
    from system_disk import compile_probe

ART = "apex/com.android.art"
I18N = "apex/com.android.i18n"
TZDATA = "apex/com.android.tzdata"
BOOT = ("core-oj", "core-libart", "okhttp", "bouncycastle", "apache-xml")
PUBLIC = ("libc", "libdl", "libm", "liblog", "libz", "libicu", "libicui18n", "libicuuc")
LINKER = b"""dir.art = /apex/com.android.art/bin
dir.art = /system/bin
[art]
additional.namespaces = com_android_art,com_android_i18n
namespace.default.visible = true
namespace.default.isolated = true
namespace.default.search.paths = /system/lib
namespace.com_android_art.visible = true
namespace.com_android_art.isolated = true
namespace.com_android_art.links = default
namespace.com_android_art.link.default.allow_all_shared_libs = true
namespace.com_android_i18n.visible = true
namespace.com_android_i18n.isolated = true
namespace.com_android_i18n.links = default
namespace.com_android_i18n.link.default.allow_all_shared_libs = true
"""


def regular(root, name):
    path = root / name
    if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"Missing regular product input: {name}")
    return path


def libraries(root):
    paths = ("system/lib/bootstrap", ART + "/lib", I18N + "/lib",
             "apex/com.android.runtime/lib/bionic", "apex/com.android.os.statsd/lib", "system/lib")
    pending = [name + ".so" for name in (*PUBLIC, "libandroidicu", "libandroidio", "libart",
               "libartpalette-system", "libicu_jni", "libjavacore", "libnativehelper",
               "libopenjdk", "libopenjdkjvm", "libsigchain", "libdl_android")]
    seen = {"ld-android.so"}
    while pending:
        name = pending.pop()
        if name in seen:
            continue
        seen.add(name)
        for directory in paths:
            candidate = root / directory / name
            if candidate.is_file() and not candidate.is_symlink():
                path = regular(root, directory + "/" + name)
                pending.extend(dependencies(path))
                yield name, path
                break
        else:
            raise ValueError(f"Missing ARM runtime dependency: {name}")


def zygote_library(aosp, obj, libs, tmp):
    clang = aosp / "prebuilts/clang/host/linux-x86/clang-r584948b"
    libc = aosp / "bionic/libc"
    archive = regular(obj, "bionic/libc/libseccomp_policy/"
                      "android_arm_armv7-a-neon_cortex-a7_static_afdo-libandroid_runtime/libseccomp_policy.a")
    headers = [libc / path for path in ("include", "kernel/uapi", "kernel/uapi/asm-arm",
                                        "kernel/android/uapi", "seccomp/include")]
    headers.append(aosp / "libnativehelper/include_jni")
    output = tmp / "libzygote_probe.so"
    subprocess.run([clang / "bin/clang++", "--target=armv7a-linux-androideabi37",
                    "-mcpu=cortex-a7", "-mthumb", "-fPIC", "-shared", "-nostdlib",
                    "-nostdlibinc", "-nostdinc++", "-fuse-ld=lld", "-Oz",
                    "-Wl,--no-undefined,-soname," + output.name,
                    *(flag for path in headers for flag in ("-isystem", path)),
                    Path(__file__).with_name("zygote_probe.cpp"), archive,
                    *(libs[name + ".so"] for name in ("libbase", "liblog", "libc++", "libc", "libm", "libdl")),
                    clang / "lib/clang/22/lib/linux/libclang_rt.builtins-arm-android.a",
                    "-o", output], check=True)
    return output.read_bytes()


def runtime_files(aosp, root, d8, tmp, zygote=None):
    java = aosp / "prebuilts/jdk/jdk21/linux-x86/bin"
    names = ["ArtProbe"]
    flags = []
    if zygote:
        names.append("ZygoteProbe")
        core = regular(zygote, "libcore/core-libart/android_common_apex31/javac/core-libart.jar")
        annotations = regular(zygote, "libcore/framework-api-annotations-lib/android_common/"
                              "turbine-combined/framework-api-annotations-lib.jar")
        flags = ["-cp", f"{core}:{annotations}"]
    subprocess.run([java / "javac", "--release", "11", "-d", tmp, *flags,
                    *(Path(__file__).with_name(name + ".java") for name in names)], check=True)
    # This checkout's D8 supports min-api through 36. The VM comes from Android 17.
    subprocess.run([java / "java", "-cp", d8, "com.android.tools.r8.D8", "--min-api", "36",
                    "--output", tmp / "probe.jar", *(tmp / (name + ".class") for name in names)], check=True)
    libs = dict(libraries(root))
    files = {
        "system/etc/public.libraries.txt": "".join(name + ".so\n" for name in PUBLIC).encode(),
        "linkerconfig/ld.config.txt": LINKER,
        "probe.jar": (tmp / "probe.jar").read_bytes(),
    }
    if zygote:
        files["system/lib/libzygote_probe.so"] = zygote_library(aosp, zygote, libs, tmp)
    for name in [ART + "/bin/dalvikvm32", *(f"{ART}/javalib/{jar}.jar" for jar in BOOT),
                 I18N + "/javalib/core-icu4j.jar", TZDATA + "/etc/icu/icu_tzdata.dat",
                 TZDATA + "/etc/tz/tzdata", TZDATA + "/etc/tz/tz_version"]:
        files[name] = regular(root, name).read_bytes()
    icu, = (root / I18N / "etc/icu").glob("icudt*l.dat")
    files[str(icu.relative_to(root))] = regular(root, icu.relative_to(root)).read_bytes()
    files.update(("system/lib/" + name, path.read_bytes()) for name, path in libs.items())
    return files


def payload(aosp, root, d8, tmp, zygote=None):
    files = runtime_files(aosp, root, d8, tmp, zygote)
    files["system/bin/linker"] = regular(root, "system/bin/bootstrap/linker").read_bytes()
    system = tmp / "system"
    (system / "lib/bootstrap").mkdir(parents=True)
    (system / "bin").mkdir()
    (system / "lib/bootstrap/libc.so").write_bytes(files["system/lib/libc.so"])
    compile_probe(system, aosp, "probe", "art_launch.c", ["-DZYGOTE_TEST"] if zygote else [])
    files["system/bin/probe"] = (system / "bin/probe").read_bytes()
    dirs = {"data", "data/local", "data/local/tmp", "data/dalvik-cache", "data/dalvik-cache/arm",
            "system/framework", "apex/com.android.runtime", ART + "/lib", "tmp"}
    for name in files:
        dirs.update(str(parent) for parent in Path(name).parents if parent != Path("."))
    extra = [(d, 0o40755, b"") for d in sorted(dirs)]
    extra.extend((name, 0o100755, data) for name, data in files.items())
    return build(thumb=True, extra=extra, first_stage=True)


def verify_children(log, workload):
    parent = re.search(rb"ART parent ([1-9][0-9]*) preload complete", log)
    if not parent or log.count(b"ART filter ") != 3:
        raise ValueError("Expected one preloaded ART parent and three filtered children")
    seen = {parent[1]}
    offset = parent.end()
    for uid, policy in ((1000, b"system"), (10001, b"app"), (10002, b"app")):
        segment = log[offset:]
        child = re.search(rb"ART filter " + policy + rb" pid ([1-9][0-9]*)\n", segment)
        if not child or child[1] in seen:
            raise ValueError(f"Missing distinct filtered child for UID {uid}")
        pid = child[1]
        seen.add(pid)
        begin = segment.find(b"ART child " + pid + f" uid {uid} started".encode(), child.end())
        finish = segment.find(b"ART child " + pid + b" finished")
        reaped = segment.find(b"ART parent " + parent[1] + b" reaped " + pid + b"\n")
        if not 0 <= begin < finish < reaped:
            raise ValueError(f"Incomplete fork lifecycle for UID {uid}")
        body = segment[begin:finish]
        for marker in (*workload, b"JIT added (kind=Osr) void ZygoteProbe.warmUp()",
                       b"Jumping to void ZygoteProbe.warmUp()"):
            if marker not in body:
                raise ValueError(f"Missing {marker!r} in child UID {uid}")
        offset += reaped
    if log.find(b"VM exit 0\n") <= offset:
        raise ValueError("Parent exited before all children finished")


def verify(log, *, zygote=False):
    expected = bytearray(16384)
    expected[::64] = bytes((2047 + i) % 256 for i in range(256))
    workload = (b"VM Dalvik CPU armv7l", b"Explicit concurrent copying GC freed",
                f"ART ARM32 worker GC file CRC32 {zlib.crc32(expected)}".encode())
    if zygote:
        verify_children(log, workload)
    else:
        workload += (b"JIT added (kind=Osr) void ArtProbe.", b"Jumping to void ArtProbe.")
    for marker in (*workload, b"VM exit 0\n", b"Android child exited cleanly", b"reboot: Restarting system"):
        if marker not in log:
            raise ValueError(f"Missing {marker!r}: {log[-1000:]!r}")
    if re.search(rb"MEMBARRIER_CMD_.*failed|Fatal signal|Kernel panic|WARNING: CPU:|Failed to setpriority", log):
        raise ValueError("ART or kernel failure")


def enable_sd(root, aosp, product, d8, *, mounted=False):
    with tempfile.TemporaryDirectory() as tmp:
        files = runtime_files(aosp, product, d8, Path(tmp))
    paths = {"probe.jar": "system/framework/probe.jar",
             "linkerconfig/ld.config.txt": "system/etc/ld.config.txt",
             ART + "/bin/dalvikvm32": "system/bin/dalvikvm32"}
    for name, data in files.items():
        if mounted and name.startswith((I18N + "/", TZDATA + "/")):
            continue
        dest = root / paths.get(name, "system/framework/" + name if name.startswith("apex/") else name)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            if dest.read_bytes() != data:
                raise ValueError(f"Inconsistent ART dependency: {name}")
            continue
        dest.write_bytes(data)
        dest.chmod(0o755 if dest.name == "dalvikvm32" else 0o644)
    if mounted:
        from ram.apex_fixture import stage_mounts
        config = root / "system/etc/ld.config.txt"
        config.write_bytes(LINKER.replace(b"[art]", b"dir.art = /vendor/bin\n[art]").replace(
            b"namespace.default.search.paths = /system/lib",
            b"namespace.default.search.paths = /apex/com.android.runtime/lib/bionic:/system/lib\n"
            b"namespace.default.permitted.paths = /apex/com.android.i18n/lib"))
        stage_mounts(root / "system", aosp)
    for path in (root / "system").rglob("*"):
        if not path.is_symlink() and path.is_dir():
            path.chmod(0o755)
    rc = root / "system/etc/init/hw/init.rc"
    jars = ":".join(f"/system/framework/{ART}/javalib/{jar}.jar" for jar in BOOT)
    base = "" if mounted else "/system/framework"
    probe_args = " mounted" if mounted else ""
    rc.write_text(rc.read_text() + f"""
on post-fs-data
    mkdir /data/local 0751 root root encryption=None
    mkdir /data/local/tmp 0771 shell shell encryption=None
    mkdir /data/dalvik-cache 0771 root root encryption=None

on early-boot
    exec_start art-test

service art-test /system/bin/dalvikvm32 -Xms8m -Xmx64m -Xusejit:true -Ximage:/nonexistent/boot.art -cp /system/framework/probe.jar ArtProbe{probe_args}
    user shell
    group shell
    seclabel u:r:shell:s0
    setenv ANDROID_ROOT /system
    setenv ANDROID_DATA /data
    setenv ANDROID_ART_ROOT /system/framework/{ART}
    setenv ANDROID_I18N_ROOT {base}/{I18N}
    setenv ANDROID_TZDATA_ROOT {base}/{TZDATA}
    setenv ANDROID_RUNTIME_ROOT {base}/apex/com.android.runtime
    setenv TMPDIR /data/local/tmp
    setenv BOOTCLASSPATH {jars}:{base}/{I18N}/javalib/core-icu4j.jar
    disabled
    oneshot
""")


def verify_sd(log, *, mounted=False):
    starts = list(re.finditer(rb"SVC_EXEC service 'art-test' pid ([1-9][0-9]*) "
                              rb"\(uid 2000 gid 2000[+]0 context u:r:shell:s0\) started", log))
    if len(starts) != 1 or not re.search(
            rb"Service 'art-test' \(pid " + starts[0][1] + rb"\) exited with status 0 ",
            log[starts[0].end():]):
        raise ValueError("Expected one shell ART service and successful exit")
    if mounted:
        devices = re.findall(rb"EXT4-fs \(loop([0-9]+)\): mounted filesystem [^ ]+ ro ",
                             log[:starts[0].start()])
        if len(set(devices)) < 3 or re.search(rb"CANNOT LINK EXECUTABLE|received SIGSEGV", log):
            raise ValueError("Missing read-only APEX mounts or failed runtime startup")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("aosp", "product", "d8_jar", "kernel"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--zygote", type=Path, metavar="INTERMEDIATES",
                        help="exercise ART fork hooks using Soong's .intermediates directory")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        image = payload(args.aosp, args.product, args.d8_jar, Path(tmp), args.zygote)
        verify(run_guest(args.kernel, image, 512, cpus=4), zygote=bool(args.zygote))
    if args.zygote:
        print("ART system and two application forks with Bionic seccomp filters passed")
    print("ARM32 ART JIT, on-stack replacement, concurrent copying GC and Java file CRC passed")
