#!/usr/bin/env python3
"""Build a second, independently signed Android 17 app to read a picker grant."""
import argparse
from pathlib import Path

if __package__:
    from .build_webview_probe import build_fixture
else:
    from build_webview_probe import build_fixture


def build(aosp, product, out):
    source = Path(__file__).resolve().parents[1] / "ram/picker_probe"
    pattern = source.parent / "download_probe/Pattern.java"
    build_fixture(aosp, product, out, source, "MidPicker.apk", pattern, lambda jdk: None, {})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("aosp", "product", "out"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    build(args.aosp, args.product, args.out)
