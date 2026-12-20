#!/usr/bin/env python3
"""Build a QEMU-only SensorManager probe for the simulated STK8312 (pose=5 or ROTATE pose=2)."""
import argparse
from pathlib import Path

if __package__:
    from .build_webview_probe import build_fixture, java_tests
else:
    from build_webview_probe import build_fixture, java_tests

SOURCE = Path(__file__).resolve().parents[1] / "ram/sensor_manager_probe"
APK = "MidSensorProbe.apk"


def host_tests(jdk):
    java_tests(jdk, SOURCE, "org.mid4x10.sensorprobe", "Samples")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("aosp", "product", "out"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    build_fixture(args.aosp, args.product, args.out, SOURCE, APK, "Samples.java", host_tests, {})
