#!/usr/bin/env python3
"""Build a private Android 17 APK for the MediaStore Downloads round trip."""
import argparse
from pathlib import Path

if __package__:
    from .build_webview_probe import build_fixture
else:
    from build_webview_probe import build_fixture


def build(aosp, product, out):
    source = Path(__file__).resolve().parents[1] / "ram/download_probe"
    build_fixture(aosp, product, out, source, "MidDownload.apk", "Pattern.java", lambda jdk: None, {})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("aosp", "product", "out"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    build(args.aosp, args.product, args.out)
