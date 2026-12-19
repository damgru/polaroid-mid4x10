#!/usr/bin/env python3
"""Build AOSP Health V5 with the actual ARM32 product libraries for a Binder guest."""
import argparse
from pathlib import Path
import subprocess
from concurrent.futures import ThreadPoolExecutor
from probe_toolchain import toolchain


def build(aosp, mesa, product, out):
    obj, flags = toolchain(aosp, mesa, product, out)
    health = aosp / "hardware/interfaces/health"
    tools = Path(flags[0]).parent
    # Compile only the stock AOSP power_supply socket filter, without maps.
    subprocess.run([tools / "clang", "-target", "bpfel", "-O2", "-Wall", "-Werror", "-nostdlibinc",
                    "-isystem", "bionic/libc/include", "-isystem", "bionic/libc/kernel/uapi",
                    "-isystem", "bionic/libc/kernel/uapi/asm-arm64", "-isystem", "bionic/libc/kernel/android/uapi",
                    "-I", "system/core/libcutils/include", "-I", "system/bpf/include/bpf",
                    "-I", "system/bpf/include/defs", "-c", health / "utils/libhealthloop/filterPowerSupplyEvents.c",
                    "-o", out / "filter.o"], check=True, cwd=aosp)
    subprocess.run([tools / "llvm-objcopy", "--dump-section", "skfilter/power_supply=filter.bin",
                    "filter.o", "filter.copy"], cwd=out, check=True)
    gen = obj / "hardware/interfaces/health/aidl/android.hardware.health-V5-ndk-source/gen"
    registry = aosp / "frameworks/native/libs/fakeservicemanager"
    hidl = out / "hidl"
    # Compile legacy type headers outside the live Soong output.
    for version in ("1.0", "2.0", "2.1"):
        subprocess.run([obj.parents[1] / "host/linux-x86/bin/hidl-gen", "-L", "c++-headers",
                        "-o", hidl, "-randroid.hardware:hardware/interfaces",
                        "-randroid.hidl:system/libhidl/transport", "android.hardware.health@" + version],
                       cwd=aosp, check=True)
    headers = [gen / "include", hidl, registry / "include",
               obj / "system/libhidl/transport/base/1.0/android.hidl.base@1.0_genc++_headers/gen"]
    headers += [aosp / path for path in (
        "system/core/property_service/libpropertyinfoserializer/include",
        "external/fmtlib/include", "system/core/healthd/include", "system/libhidl/base/include", "system/libhidl/transport/include",
        "frameworks/native/services/batteryservice/include", "hardware/interfaces/health/aidl/include",
        "hardware/interfaces/health/aidl/default/include", "hardware/interfaces/health/utils/libhealthloop/include",
        "packages/modules/Connectivity/bpf/headers/include", "packages/modules/Connectivity/bpf/syscall_wrappers/include")]
    flags.extend(flag for path in headers for flag in ("-isystem", path))
    hal = health / "aidl/default"
    loop = health / "utils/libhealthloop"
    sources = [aosp / "system/core/healthd/BatteryMonitor.cpp", loop / "HealthLoop.cpp", loop / "utils.cpp",
               hal / "HalHealthLoop.cpp", hal / "Health.cpp", hal / "LinkedCallback.cpp", hal / "health-convert.cpp",
               health / "aidl/android/hardware/health/translate-ndk.cpp", registry / "FakeServiceManager.cpp",
               *sorted((gen / "android/hardware/health").glob("*.cpp")),
               Path(__file__).resolve().parents[1] / "ram/health_probe.cpp"]

    def compile_source(src):
        target = out / (src.stem + ".o")
        # Match the platform warning profile on unmodified upstream sources.
        warnings = [] if src.name == "health_probe.cpp" else ["-Wno-c99-designator", "-Wno-sign-compare",
            "-Wno-vla-cxx-extension", "-Wno-unused-but-set-parameter", "-Wno-missing-field-initializers"]
        subprocess.run([*flags, "-Wno-unused-command-line-argument", "-Wno-unused-parameter",
                        *warnings, "-ffunction-sections", "-fdata-sections", "-c", src, "-o", target], check=True)
        return target

    with ThreadPoolExecutor(max_workers=3) as pool:
        objects = list(pool.map(compile_source, sources))
    libs = [product / "system/lib" / (name + ".so") for name in (
        "libbase", "libbinder", "libbinder_ndk", "libcutils", "liblog", "libutils", "libhidlbase")]
    for library in ("libpropertyinfoserializer", "libpropertyinfoparser"):
        libs.append(obj / "system/core/property_service" / library / library /
                    "android_arm_armv7-a-neon_cortex-a7_static" / (library + ".a"))
    name = "libmid4x10_health_probe.so"
    subprocess.run([*flags, *objects, "-shared", "-Wl,--gc-sections", "-Wl,-soname," + name,
                    *libs, "-o", out / name], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("aosp", "mesa", "product", "out"):
        parser.add_argument(key, type=Path)
    build(**{k: v.resolve() for k, v in vars(parser.parse_args()).items()})
