#!/usr/bin/env python3
"""Build a QEMU-only Android 17 WebView diagnostic or test its pixel matcher on the host."""
import argparse
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile


SOURCE = Path(__file__).resolve().parents[1] / "ram/webview_probe"
APK = "MidWebProbe.apk"


def java_tests(jdk, source, package, helper):
    with tempfile.TemporaryDirectory() as temp:
        subprocess.run([jdk / "javac", "-d", temp, source / f"{helper}.java",
                        source / f"{helper}Test.java"], check=True)
        subprocess.run([jdk / "java", "-ea", "-cp", temp, f"{package}.{helper}Test"], check=True)


def host_tests(jdk):
    java_tests(jdk, SOURCE, "org.mid4x10.webprobe", "Tiles")


def video_fixture(*, srgb=False, opus=False):
    # 4 seconds at 2 fps. Two long holds tolerate dropped intermediate frames.
    colors = ((81, 90, 240), (145, 54, 34), (41, 240, 110), (210, 16, 146))
    raw = bytearray()
    for frame in range(8):
        for plane, width in enumerate((160, 80, 80)):
            for row in range(2):
                half = b"".join(bytes([colors[(frame // 4 + row * 2 + col) % 4][plane]])
                                * (width // 2) for col in range(2))
                raw.extend(half * (24 if plane else 48))
    ffmpeg = ["ffmpeg", "-v", "error", "-xerror", "-threads", "1"]
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "fixture.webm"
        color = ["-vf", "setparams=color_primaries=bt709:color_trc=iec61966-2-1"] if srgb else []
        audio = []
        if opus:
            # The pitch changes with the tile order. Preserve the VP9 timestamps
            # even though Opus pre-skip starts the audio packets before zero.
            audio = ["-f", "lavfi", "-i",
                     "sine=f=440:r=48000:d=2[a];sine=f=880:r=48000:d=2[b];[a][b]concat=n=2:v=0:a=1",
                     "-c:a", "libopus", "-b:a", "32k", "-flags:a", "+bitexact", "-avoid_negative_ts", "disabled"]
        subprocess.run([*ffmpeg, "-f", "rawvideo", "-pixel_format", "yuv420p",
                        "-video_size", "160x96", "-framerate", "2", "-i", "pipe:0", *audio,
                        "-c:v", "libvpx-vp9", "-threads", "1", "-lossless", "1",
                        "-g", "4", "-auto-alt-ref", "0", "-lag-in-frames", "0",
                        "-colorspace", "smpte170m", "-color_range", "tv", *color,
                        "-fflags", "+bitexact", "-flags:v", "+bitexact", path],
                       input=raw, check=True)
        # WebM already frames each packet. Avoid FFmpeg 8.0.1 re-parsing
        # the Opus stream on probe flush, which reports a spurious header error.
        demux = ["-fflags", "+noparse+nofillin"] if opus else []
        decoded = subprocess.check_output([*ffmpeg, *demux, "-i", path, "-threads", "1",
                                           "-pix_fmt", "yuv420p", "-f", "rawvideo", "pipe:1"])
        if decoded != raw:
            raise ValueError("Host VP9 decode differed from synthetic frames")
        if opus:
            pcm = subprocess.check_output([*ffmpeg, *demux, "-i", path, "-map", "0:a:0", "-f", "s16le", "pipe:1"])
            if len(pcm) != 4 * 48000 * 2:
                raise ValueError("Host Opus decode differed from four seconds of mono PCM")
        return {"fixture.webm": path.read_bytes(), "video.js": (SOURCE / "video.js").read_bytes()}


def build(aosp, product, out, *, video=False, video_debug=False, video_repeat=False, video_window=False,
          video_window_control=False, video_window_software=False, video_window_play=False,
          video_window_frame=False, video_window_viewport=False, video_window_srgb=False,
          video_window_http=False, video_window_opus=False, video_window_peer=False):
    video_window_opus = video_window_opus or video_window_peer
    video_window_http = video_window_http or video_window_opus
    video_window_srgb = video_window_srgb or video_window_http
    video_window_viewport = video_window_viewport or video_window_srgb
    if video_window_viewport and (video_window_frame or video_window_play or video_window_control
                                  or video_window_software):
        raise ValueError("use separate profiles for viewport and other window experiments")
    video_window = video_window or video_window_viewport
    if video_window_frame and video_window_play:
        raise ValueError("Select one first-frame trigger")
    video_window_play = video_window_play or video_window_frame
    if video_window_play and (video_window_software or video_window_control):
        raise ValueError("Play-first and layer controls are separate profiles")
    if video_window_software and video_window_control:
        raise ValueError("Software video and Canvas control are separate profiles")
    video_window = video_window or video_window_control or video_window_software or video_window_play
    if video_repeat and video_window:
        raise ValueError("Window sampling requires a single playback")
    video_debug = video_debug or video_repeat or video_window
    assets = {}
    if video_window_opus:
        if video_window_peer:
            assets = {"video.js": (SOURCE / "video.js").read_bytes(), "peer.marker": b"1"}
        else:
            assets = video_fixture(srgb=True, opus=True)
        assets["opus.marker"] = b"1"
    elif video or video_debug:
        assets = video_fixture(srgb=True) if video_window_srgb else video_fixture()
    if video_debug:
        assets["video.marker"] = b"1"
    if video_window:
        assets["window.marker"] = b"1"
    if video_window_viewport:
        assets["viewport.marker"] = b"1"
    if video_window_http:
        assets["http.marker"] = b"1"
    if video_window_frame:
        assets["frame.marker"] = b"1"
    elif video_window_play:
        assets["play.marker"] = b"1"
    if video_window_software:
        assets["software.marker"] = b"1"
    if video_window_control:
        assets["control.marker"] = b"1"
    if video_repeat:
        assets["repeat.marker"] = b"1"
    build_fixture(aosp, product, out, SOURCE, APK, "Tiles.java", host_tests, assets)


def build_fixture(aosp, product, out, source, apk, helper, tests, assets, *, split_builder=None):
    if out.is_symlink():
        raise ValueError("Output must be a new directory")
    aosp, product, out = aosp.resolve(), product.resolve(), out.resolve()
    if len(product.parents) < 3 or product.parent.parts[-2:] != ("target", "product"):
        raise ValueError("Expected OUT_DIR/target/product/DEVICE")
    tree = product.parents[2]
    if any(out.is_relative_to(root) for root in (source.parents[2], aosp, tree)):
        raise ValueError("Choose a new directory outside the sources and product output")
    out.mkdir(mode=0o700)
    jdk = aosp / "prebuilts/jdk/jdk21/linux-x86/bin"
    sdk = aosp / "prebuilts/sdk/tools"
    host = tree / "host/linux-x86"
    api = (tree / "soong/.intermediates/frameworks/base/api/android_stubs_current"
           / "android_common/turbine-combined/android_stubs_current.jar")
    tests(jdk)
    extra = []
    http = source == SOURCE and "http.marker" in assets
    if source == SOURCE:
        extra.append(source / "Loopback.java")
    if http:
        java_tests(jdk, SOURCE, "org.mid4x10.webprobe", "Loopback")
    with tempfile.TemporaryDirectory(dir=out) as temp:
        work = Path(temp)
        classes = work / "classes"
        classes.mkdir()
        java = [jdk / "java", "-XX:ActiveProcessorCount=1", "-Xmx512m", f"-Djava.io.tmpdir={work}"]

        def run(*cmd, env=None):
            subprocess.run(cmd, check=True, cwd=work, env=env)

        run(jdk / "javac", "-J-XX:ActiveProcessorCount=1", "-Xlint:-options", "-source", "8",
            "-target", "8", "-bootclasspath", f"{sdk}/core-lambda-stubs.jar:{api}",
            "-d", classes, source / "Probe.java", source / helper, *extra)
        # This D8 supports up to 36. The public stubs, framework and APK require API 37.
        run(*java, "-cp", host / "framework/d8.jar", "com.android.tools.r8.D8", "--min-api", "36",
            "--thread-count", "1", "--lib", api, "--output", ".", *sorted(classes.rglob("*.class")))
        manifest = source / "AndroidManifest.xml"
        resources = []
        if http:
            ns = "{http://schemas.android.com/apk/res/android}"
            doc = ET.parse(manifest)
            config = "loopback"
            permissions = ["INTERNET"]
            if "peer.marker" in assets:
                config = "peer"
                permissions.extend(["ACCESS_LOCAL_NETWORK", "ACCESS_NETWORK_STATE"])
            doc.find("application").set(ns + "networkSecurityConfig", "@xml/" + config)
            for name in permissions:
                doc.getroot().insert(1, ET.Element("uses-permission", {ns + "name": "android.permission." + name}))
            manifest = work / "AndroidManifest.xml"
            doc.write(manifest)
            (work / "xml").mkdir()
            resource = f"xml/{config}.xml"
            (work / resource).write_bytes((source / (config + ".xml")).read_bytes())
            run(host / "bin/aapt2", "compile", resource, "-o", ".")
            resources.append(f"xml_{config}.xml.flat")
        run(host / "bin/aapt2", "link", "-I", product / "system/framework/framework-res.apk",
            "--manifest", manifest, "-o", "base.apk", *resources)
        with zipfile.ZipFile(work / "base.apk", "a") as archive:
            archive.write(work / "classes.dex", "classes.dex")
            for name, data in assets.items():
                archive.writestr("assets/" + name, data)
        packages = {"base.apk": apk}
        if split_builder:
            packages.update(split_builder(run, work, host, product))
        # A fresh VM gets a fresh signer. The key stays in the temporary directory.
        signing = dict(os.environ, PROBE_PASS=secrets.token_hex(24))
        run(jdk / "keytool", "-genkeypair", "-noprompt", "-storetype", "PKCS12",
            "-keystore", "fixture.p12", "-alias", "fixture", "-storepass:env", "PROBE_PASS",
            "-keyalg", "RSA", "-keysize", "2048", "-validity", "365", "-dname", "CN=VMProbe",
            env=signing)
        signer = [*java, "-jar", sdk / "linux/lib/apksigner.jar"]
        for raw, target in packages.items():
            aligned = "aligned-" + raw
            run(host / "bin/zipalign", "4", raw, aligned)
            run(*signer, "sign", "--ks", "fixture.p12", "--ks-pass", "env:PROBE_PASS",
                "--v4-signing-enabled", "false", "--out", target, aligned, env=signing)
            run(*signer, "verify", "--verbose", target)
            run(host / "bin/zipalign", "-c", "4", target)
        for target in packages.values():
            (work / target).rename(out / target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--video", action="store_true", help="include the optional VP9 WebM fixture")
    modes.add_argument("--video-debug", action="store_true", help="trace and kick-start the local VP9 fixture")
    modes.add_argument("--video-window", action="store_true", help="check the VP9 window through PixelCopy")
    modes.add_argument("--video-window-software", action="store_true",
                       help="draw the video WebView layer in software and verify the actual window")
    modes.add_argument("--video-window-play", action="store_true",
                       help="play immediately and hold the first VP9 frame on the playing event")
    modes.add_argument("--video-window-frame", action="store_true",
                       help="hold the first VP9 frame on requestVideoFrameCallback")
    modes.add_argument("--video-window-viewport", action="store_true",
                       help="sample video at device width with a magenta page background")
    modes.add_argument("--video-window-peer", action="store_true",
                       help="play VP9 and Opus only from the isolated Wi-Fi ARM peer, without a local clip")
    modes.add_argument("--video-window-opus", action="store_true",
                       help="play unmuted VP9 and Opus over loopback HTTP and check active media playback")
    modes.add_argument("--video-window-http", action="store_true",
                       help="require a complete loopback HTTP range response for sRGB window playback")
    modes.add_argument("--video-window-srgb", action="store_true",
                       help="viewport trial with explicit BT.709 primaries and sRGB transfer metadata")
    modes.add_argument("--video-window-control", action="store_true",
                       help="compare a failed first video frame with visible Canvas, never accept playback")
    modes.add_argument("--video-repeat", action="store_true", help="recreate WebView and replay the VP9 fixture")
    modes.add_argument("--canvas", action="store_true", help="build MidWebCanvas.apk for post-failure diagnosis")
    modes.add_argument("--host-only", action="store_true", help="use a host JDK from JAVA_HOME or PATH")
    for key in ("aosp", "product", "out"):
        parser.add_argument(key, type=Path, nargs="?")
    args = parser.parse_args()
    paths = (args.aosp, args.product, args.out)
    if (args.host_only and any(paths)) or (not args.host_only and not all(paths)):
        parser.error("provide either --host-only or AOSP PRODUCT OUT")
    try:
        if args.host_only:
            host_tests(Path(os.environ["JAVA_HOME"]) / "bin" if os.environ.get("JAVA_HOME") else Path())
        elif args.canvas:
            build_fixture(*paths, SOURCE, "MidWebCanvas.apk", "Tiles.java", host_tests,
                          {"canvas.marker": b"1"})
        else:
            build(*paths, video=args.video, video_debug=args.video_debug, video_repeat=args.video_repeat,
                  video_window=args.video_window, video_window_control=args.video_window_control,
                  video_window_software=args.video_window_software, video_window_play=args.video_window_play,
                  video_window_frame=args.video_window_frame, video_window_viewport=args.video_window_viewport,
                  video_window_srgb=args.video_window_srgb, video_window_http=args.video_window_http,
                  video_window_opus=args.video_window_opus, video_window_peer=args.video_window_peer)
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        parser.error(str(error))
