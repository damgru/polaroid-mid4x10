#!/usr/bin/env python3
"""Build a test-only API 37 BLE scan client for the isolated VHCI guest."""
import argparse
from pathlib import Path

if __package__:
    from .build_webview_probe import build_fixture, java_tests
else:
    from build_webview_probe import build_fixture, java_tests

SOURCE = Path(__file__).resolve().parents[1] / "ram/ble_probe"
APK = "MidBleProbe.apk"


def host_tests(jdk):
    java_tests(jdk, SOURCE, "org.mid4x10.bleprobe", "Beacon")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("aosp", "product", "out"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    build_fixture(args.aosp, args.product, args.out, SOURCE, APK, "Beacon.java", host_tests, {})
