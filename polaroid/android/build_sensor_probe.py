#!/usr/bin/env python3
"""Build a standalone ARM service and a Binder test with Android 17 product libraries."""
import argparse
from pathlib import Path
import subprocess
from probe_toolchain import toolchain


def build(aosp, mesa, product, out):
    here = Path(__file__).resolve().parent
    obj, flags = toolchain(aosp, mesa, product, out)
    headers = []
    interfaces = obj / "hardware/interfaces"
    for module, name in (("sensors", "sensors-V3"), ("common", "common-V2"), ("common/fmq", "common.fmq-V1")):
        headers.append(interfaces / module / "aidl" / f"android.hardware.{name}-ndk-source/gen/include")
    variant = "android_arm_armv7-a-neon_cortex-a7_shared"
    sensors = "android.hardware.sensors-V3-ndk"
    libs = [interfaces / "sensors/aidl" / sensors / variant / (sensors + ".so")]
    libs += [product / "system/lib" / (name + ".so") for name in (
        "android.hardware.common-V2-ndk", "android.hardware.common.fmq-V1-ndk",
        "libfmq", "libbase", "libbinder_ndk", "libcutils", "liblog", "libutils")]
    flags.extend(flag for path in headers for flag in ("-isystem", path))
    subprocess.run([*flags, here.parent / "ram/sensor_discovery.cpp", "-pie", *libs,
                    "-o", out / "mid4x10-sensor-discovery"], check=True)
    flags.append(here / "mid4x10/sensors/Sensors.cpp")
    subprocess.run([*flags, "-pie", *libs, "-o", out / "android.hardware.sensors-service.mid4x10"], check=True)
    name = "libmid4x10_sensor_probe.so"
    perms = (here / "mid4x10/ueventd.rc").read_text().splitlines()
    attrs = [line.split()[1] for line in perms if "iio:device*" in line and
             line.startswith("/sys/") and line.split()[2:] == ["0600", "system", "system"]]
    attribute_flag = "-DSENSOR_ATTRS=" + ",".join(f'"{name}"' for name in attrs)
    registry = aosp / "frameworks/native/libs/fakeservicemanager"
    subprocess.run([*flags, "-DMID4X10_SENSOR_TEST", attribute_flag,
                    "-isystem", registry / "include", registry / "FakeServiceManager.cpp", "-shared", "-Wl,-soname," + name,
                    here.parent / "ram/sensor_probe.cpp", *libs, product / "system/lib/libbinder.so",
                    "-o", out / name], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("aosp", "mesa", "product", "out"):
        parser.add_argument(key, type=Path)
    build(**vars(parser.parse_args()))
