#!/usr/bin/env python3
"""Build a QEMU-only AVC probe with local four- and optional 32-picture Baseline streams."""
import argparse
from pathlib import Path
import re
import subprocess
import sys
import tempfile

if __package__:
    from .build_webview_probe import build_fixture
else:
    from build_webview_probe import build_fixture

SOURCE = Path(__file__).resolve().parents[1] / "ram/codec_probe"
APK = "MidCodecProbe.apk"


def fixture():
    # Four moving quadrants in I420. Each transition changes all three planes.
    raw = bytearray()
    for frame in range(4):
        for plane, width in enumerate((320, 160, 160)):
            for row in range(2):
                half = b"".join(bytes([32 + 48 * ((frame + plane + row * 2 + col) % 4)])
                                * (width // 2) for col in range(2))
                raw.extend(half * (96 if not plane else 48))

    def ffmpeg(data, *args):
        return subprocess.run(["ffmpeg", "-v", "error", "-xerror", "-threads", "1", *args, "pipe:1"],
                              input=data, stdout=subprocess.PIPE, check=True).stdout

    encoded = ffmpeg(raw, "-f", "rawvideo", "-pixel_format", "yuv420p", "-video_size", "320x192",
                     "-framerate", "10", "-i", "pipe:0", "-c:v", "libx264", "-threads", "1",
                     "-profile:v", "baseline", "-qp", "1", "-x264-params",
                     "aud=1:scenecut=0:keyint=30:slices=1:no-deblock=1", "-f", "h264")
    # Keep one slice per access unit, no encoder metadata.
    assets = {}
    types = []
    for nal in re.split(b"\x00{2,}\x01", encoded)[1:]:
        kind = nal[0] & 31
        if kind in (7, 8, 5, 1):
            name = {7: "sps", 8: "pps"}.get(kind, "frame" + str(len(types) - 2))
            types.append(kind)
            assets[name] = b"\0\0\0\1" + nal
    if types != [7, 8, 5, 1, 1, 1]:
        raise ValueError("Expected SPS, PPS, IDR and three non-IDR slices")
    decoded = ffmpeg(b"".join(assets.values()), "-f", "h264", "-i", "pipe:0", "-pix_fmt", "yuv420p",
                     "-threads", "1", "-f", "rawvideo")
    if decoded != raw:
        raise ValueError("Host decode differed from synthetic pixels")
    return assets


def host_tests(jdk):
    with tempfile.TemporaryDirectory() as temp:
        subprocess.run([jdk / "javac", "-d", temp, SOURCE / "Frames.java",
                        SOURCE / "FramesTest.java"], check=True)
        subprocess.run([jdk / "java", "-ea", "-cp", temp, "org.mid4x10.codecprobe.FramesTest"], check=True)


def chain_assets():
    if not __package__:
        sys.path.insert(0, str(SOURCE.parents[1]))
    from ram import h264_frame
    sps, pps = h264_frame.headers().split(b"\x00\x00\x00\x01\x68")
    assets = {"chain-sps": sps, "chain-pps": b"\x00\x00\x00\x01\x68" + pps,
              "chain-frame0": h264_frame.idr()}
    for i in range(1, 32):
        assets[f"chain-frame{i}"] = h264_frame.predicted(i)
    return assets


def build(aosp, product, out, *, chain=False):
    assets = fixture()
    if chain:
        assets.update(chain_assets())
    build_fixture(aosp, product, out, SOURCE, APK, "Frames.java", host_tests, assets)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("aosp", "product", "out"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--chain", action="store_true", help="include the 640x480 IDR and 31 P pictures")
    args = parser.parse_args()
    build(args.aosp, args.product, args.out, chain=args.chain)
