#!/usr/bin/env python3
"""Build a test-only Android 17 APK for the virtual GC0329."""
import argparse
from pathlib import Path
import sys

SOURCE = Path(__file__).resolve().parent
sys.path.insert(0, str(SOURCE.parent))
from build_webview_probe import build_fixture, java_tests


def host_tests(jdk):
    java_tests(jdk, SOURCE, "org.mid4x10.camera2probe", "Frames")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("aosp", "product", "out"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    build_fixture(args.aosp, args.product, args.out, SOURCE, "MidCamera2Probe.apk",
                  "Frames.java", host_tests, {})
