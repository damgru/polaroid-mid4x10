#!/usr/bin/env python3
"""Exercise the local AOSP ARM runtime in QEMU. No runtime blobs are distributed."""
import argparse
import re
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

from smoke import smoke
from input_params import ladder


def runtime_files(aosp, tmp):
    apex = aosp / "prebuilts/runtime/mainline/runtime/apex/com.android.runtime-arm.apex"
    image = tmp / "runtime.img"
    with zipfile.ZipFile(apex) as package:
        image.write_bytes(package.read("apex_payload.img"))
    for source in ("bin/linker", "lib/bionic/libc.so", "lib/bionic/libdl.so"):
        name = Path(source).name
        subprocess.run(["debugfs", "-R", f"dump /{source} {name}", image],
                       cwd=tmp, check=True, stderr=subprocess.PIPE)
        if not (tmp / name).is_file():
            raise SystemExit(f"Cannot extract {source}")


def bootstrap_files(product, tmp):
    for relative in ("bin/bootstrap/linker", "lib/bootstrap/libc.so", "lib/bootstrap/libdl.so"):
        src = product / "system" / relative
        if not src.is_file() or src.is_symlink():
            raise SystemExit(f"Missing regular product binary: {src}")
        data = src.read_bytes()
        if data[:6] != b"\x7fELF\x01\x01" or data[16:20] != b"\x03\x00\x28\x00":
            raise SystemExit(f"Expected little-endian ARM32 ET_DYN: {src}")
        (tmp / src.name).write_bytes(data)


def radio_files(out):
    for path in ("lib/crypto/libarc4.ko", "lib/crc/crc-ccitt.ko",
                 "drivers/bluetooth/btrtl.ko", "drivers/bluetooth/hci_uart.ko",
                 "drivers/staging/rtl8723bs/r8723bs.ko"):
        module = out / path
        yield module.name, 0o100400, module.read_bytes()


def display_flags(tree):
    def cell(key):
        return int(subprocess.check_output(
            ["fdtget", "-tu", tree, "/panel/panel-timing", key]))

    if any(cell(key + "-active") for key in ("hsync", "vsync", "pixelclk", "de")):
        raise ValueError("unexpected panel polarity")
    values = {"CLOCK_KHZ": cell("clock-frequency") // 1000}
    for axis, key in (("h", "WIDTH"), ("v", "HEIGHT")):
        values[key] = edge = cell(axis + "active")
        for field, part in (("START", "front-porch"), ("END", "sync-len"), ("TOTAL", "back-porch")):
            edge += cell(axis + part)
            values[axis.upper() + field] = edge
    if (values["WIDTH"], values["HEIGHT"], values["CLOCK_KHZ"]) != (1024, 600, 39600):
        raise ValueError("unexpected panel mode")
    return [f"-DPANEL_{name}={value}" for name, value in values.items()]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("aosp", type=Path)
    parser.add_argument("kernel", type=Path)
    parser.add_argument("--first-stage", action="store_true", help="check early Android mounts")
    parser.add_argument("--product", type=Path, help="use PRODUCT_OUT bootstrap binaries")
    parser.add_argument("--vq0", type=Path, help="private stock firmware directory for VHCI")
    parser.add_argument("--rom", type=int, choices=(0, 1), help="simulated VQ0 ROM revision")
    parser.add_argument("--bluetooth-delay", action="store_true",
                        help="test patched Android management wait with late VHCI attachment")
    parser.add_argument("--bluetooth", action="store_true", help="Android H4 and Linux VHCI in QEMU")
    counters = parser.add_mutually_exclusive_group()
    counters.add_argument("--wakelock-test", type=Path, help="QEMU-only extended atomic tests with --network")
    counters.add_argument("--counter-test", type=Path, help="QEMU-only Linux counter_test.ko with --network")
    parser.add_argument("--wifi-hwsim", type=Path, help="load two simulated radios from a VM kernel build")
    parser.add_argument("--network-rcu", action="store_true", help="also test Android NetworkStats synchronization")
    parser.add_argument("--network", action="store_true", help="Android network ABI and isolated QEMU DHCP")
    parser.add_argument("--radio", type=Path, help="QEMU only: load radio modules from kernel output")
    parser.add_argument("--radio-gpio", action="store_true", help="test simulated AXP192 outputs")
    parser.add_argument("--sensors", type=Path, help="QEMU only: STK8312 AIDL service probe directory")
    parser.add_argument("--power-key", type=Path, help="QEMU only: PL061 module for a power key pulse with --input")
    parser.add_argument("--adc-window", action="store_true", help="test patched Polaroid ADC windows with --input")
    parser.add_argument("--input", type=Path, help="QEMU only: SD input build with simulated ADC and STK8312")
    parser.add_argument("--health-loop", action="store_true", help="test automatic HealthLoop updates with --health")
    parser.add_argument("--health", type=Path, help="AOSP Health AIDL V5 test directory for --power")
    parser.add_argument("--apex", action="store_true", help="QEMU only: verify runtime APEX and EROFS")
    parser.add_argument("--usb-disconnect", action="store_true", help="use test-only DWC2 pull-up simulation")
    parser.add_argument("--usb", type=Path, help="QEMU only: USB build with dummy_hcd")
    parser.add_argument("--camera-fences", action="store_true", help="exercise sync_file fences on AIDL camera buffers")
    parser.add_argument("--camera-provider", type=Path, help="test AIDL V4 discovery and sessions on the virtual CIF node")
    parser.add_argument("--camera-gpio", action="store_true", help="test simulated AXP192 camera powerdown lines")
    parser.add_argument("--camera-preview", action="store_true", help="verify four captured frames with VKMS writeback")
    parser.add_argument("--camera-preview-png", type=Path, help="save the last VKMS camera writeback outside the tree")
    parser.add_argument("--camera-metadata", action="store_true", help="drive the JPEG probe with native Android request packets")
    parser.add_argument("--camera-paired", action="store_true", help="require paired JPEG and NV12 Binder outputs")
    parser.add_argument("--camera-jpeg", action="store_true", help="encode and decode captured VGA frames with Android libjpeg")
    parser.add_argument("--camera-gralloc", action="store_true", help="copy captured frames into Android gralloc buffers")
    parser.add_argument("--camera-client", action="store_true", help="test CIF from ARM Bionic with --camera")
    parser.add_argument("--camera-queue", action="store_true", help="require CIF videobuf2 tests with --camera")
    parser.add_argument("--camera-graph", action="store_true", help="require RK3126 CIF link with --camera")
    parser.add_argument("--camera", action="store_true", help="test GC0329 V4L2 with --input")
    parser.add_argument("--power", action="store_true", help="test simulated AXP192 supplies with --input")
    parser.add_argument("--touch-five", action="store_true", help="check 24-byte edge frames with --touch-raw")
    parser.add_argument("--touch-raw", action="store_true", help="exercise inverted raw axes with --touch-cycle")
    parser.add_argument("--touch-cycle", action="store_true", help="check suspended contacts with --touch")
    parser.add_argument("--touch", type=Path, help="QEMU only: verified private Silead table")
    parser.add_argument("--vkms-prime", action="store_true", help="QEMU only: built-in VKMS render node and DMA-BUF")
    parser.add_argument("--display", type=Path, help="QEMU only: VKMS with Polaroid display build")
    parser.add_argument("--dma-heap", action="store_true", help="use SD graphics build and PRIME buffers")
    parser.add_argument("--mesa", type=Path, help="staged Mesa vendor/lib directory")
    parser.add_argument("--minigbm", type=Path, help="directory with the ARM minigbm test library")
    parser.add_argument("--gralloc", action="store_true", help="use the CrOS HAL and Mesa metadata reader")
    parser.add_argument("--yv12", action="store_true", help="require both Binder AVC buffer layouts")
    parser.add_argument("--allocator", action="store_true", help="require a remote AIDL V3 allocation")
    parser.add_argument("--gralloc-first", action="store_true", help="allocate a frame before opening the KMS display")
    parser.add_argument("--import-frame", action="store_true", help="render directly into a DMA-BUF EGLImage")
    parser.add_argument("--native-window", action="store_true",
                        help="force pure swrast and check a synthetic EGL window with real gralloc buffers")
    parser.add_argument("--render", action="store_true", help="render a Mesa softpipe GLES2 frame to gralloc")
    parser.add_argument("--atomic", action="store_true", help="test DRM atomic commits and fences")
    parser.add_argument("--audio-xrun", action="store_true",
                        help="with --audio, force underruns on QEMU loopback instead of loading the board codec")
    parser.add_argument("--audio", type=Path, help="SD audio build with codec and ALSA loopback modules")
    video_mode = parser.add_mutually_exclusive_group()
    video_mode.add_argument("--video-chain", action="store_true", help="rotate two VISL slots over 32 pictures")
    video_mode.add_argument("--video-predict", action="store_true", help="submit a referenced P picture to VISL")
    video_mode.add_argument("--video-pair", action="store_true", help="reuse the VISL request for a second IDR")
    parser.add_argument("--video", type=Path, help="SD kernel build with Hantro and VISL test modules")
    parser.add_argument("--avc-chain", action="store_true", help="decode 32 pictures through AOSP libavc")
    parser.add_argument("--avc", type=Path, help="decode a generated frame with the AOSP libavc probe")
    args = parser.parse_args()
    if (args.vq0 is None) != (args.rom is None) or (args.vq0 and not args.bluetooth):
        parser.error("--vq0 and --rom must be used together with --bluetooth")
    if args.bluetooth_delay and not args.bluetooth:
        parser.error("--bluetooth-delay requires --bluetooth")
    if args.bluetooth and not (args.radio and args.first_stage and args.product):
        parser.error("--bluetooth requires --product, --first-stage and --radio")
    if args.wifi_hwsim and (not args.network or args.radio):
        parser.error("--wifi-hwsim requires --network without board radio probes")
    if args.network_rcu and not args.network:
        parser.error("--network-rcu requires --network")
    counter_module = args.wakelock_test or args.counter_test
    if counter_module and not args.network:
        parser.error("--counter-test and --wakelock-test require --network")
    if args.network and not (args.product and args.first_stage):
        parser.error("--network requires --product and --first-stage")
    if args.avc_chain and not args.avc:
        parser.error("--avc-chain requires --avc")
    if args.avc and not args.gralloc:
        parser.error("--avc requires --gralloc")
    if args.audio_xrun and not args.audio:
        parser.error("--audio-xrun requires --audio")
    if args.audio and (not args.product or not args.first_stage or args.radio):
        parser.error("--audio requires --product and --first-stage without radio probes")
    if args.video_chain and not args.video:
        parser.error("--video-chain requires --video")
    if args.video_predict and not args.video:
        parser.error("--video-predict requires --video")
    if args.video_pair and not args.video:
        parser.error("--video-pair requires --video")
    if args.video and (not args.product or not args.first_stage or args.radio):
        parser.error("--video requires --product and --first-stage without radio probes")
    if args.gralloc_first and not args.gralloc:
        parser.error("--gralloc-first requires --gralloc")
    if args.import_frame and not args.render:
        parser.error("--import-frame requires --render")
    if args.native_window and not args.render:
        parser.error("--native-window requires --render")
    if args.render and not args.gralloc:
        parser.error("--render requires --gralloc")
    if args.camera_preview_png:
        args.camera_preview = True
        target = args.camera_preview_png
        if (target.exists() or target.is_symlink() or not target.parent.is_dir() or
                target.resolve().is_relative_to(Path(__file__).resolve().parents[2])):
            parser.error("--camera-preview-png requires a new file outside the repository")
    if args.camera_preview:
        if not (args.camera_gralloc and args.product):
            parser.error("--camera-preview requires --camera-gralloc and --product")
        args.atomic = True
    if args.atomic and not args.gralloc:
        parser.error("--atomic requires --gralloc")
    if args.yv12 and not args.allocator:
        parser.error("--yv12 requires --allocator")
    if args.allocator and not args.gralloc:
        parser.error("--allocator requires --gralloc")
    if args.gralloc and not args.minigbm:
        parser.error("--gralloc requires --minigbm")
    if args.minigbm and not (args.dma_heap and args.mesa):
        parser.error("--minigbm requires --dma-heap and --mesa")
    if args.mesa and (args.radio or not args.first_stage or not args.product):
        parser.error("--mesa requires --product and --first-stage without radio probes")
    if args.vkms_prime and (not args.first_stage or args.display):
        parser.error("--vkms-prime requires --first-stage without --display")
    if args.dma_heap and not args.display:
        parser.error("--dma-heap requires --display")
    if args.display and (args.radio or not args.first_stage):
        parser.error("--display requires --first-stage and its own kernel without --radio")
    if args.touch_five and not args.touch_raw:
        parser.error("--touch-five requires --touch-raw")
    if args.touch_raw and not args.touch_cycle:
        parser.error("--touch-raw requires --touch-cycle")
    if args.touch_cycle and not args.touch:
        parser.error("--touch-cycle requires --touch")
    if args.touch:
        if not (args.radio and args.first_stage):
            parser.error("--touch requires --radio and --first-stage")
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        import extract_touch
        table = extract_touch.read_local(args.touch, 39072)
        extract_touch.validate(table)
    if args.radio_gpio and not args.radio:
        parser.error("--radio-gpio requires --radio")
    if args.power_key and (not args.input or args.network or args.touch):
        parser.error("--power-key requires --input without networking or touch")
    if args.adc_window and not args.input:
        parser.error("--adc-window requires --input")
    if args.input and (not args.first_stage or args.radio):
        parser.error("--input requires --first-stage without radio probes")
    sources = []
    if args.health_loop and not args.health:
        parser.error("--health-loop requires --health")
    if args.usb_disconnect and not args.usb:
        parser.error("--usb-disconnect requires --usb")
    if args.usb and (not args.product or not args.first_stage or args.input or args.radio):
        parser.error("--usb requires --product and --first-stage without input or radio probes")
    if args.camera_metadata:
        args.camera_jpeg = True
    if args.camera_paired:
        if not (args.camera_provider and args.camera_gralloc):
            parser.error("--camera-paired requires --camera-provider and --camera-gralloc")
        args.camera_jpeg = True
    if args.camera_jpeg:
        if not (args.camera and args.product):
            parser.error("--camera-jpeg requires --camera and --product")
        args.camera_client = True
        here = Path(__file__).resolve().parent
        sources.extend(["-DCAMERA_JPEG", "-I", args.aosp / "external/libjpeg-turbo",
                        here / "camera_jpeg_probe.c", here.parent / "android/MidCameraJpeg.c",
                        args.product / "system/lib/libjpeg.so"])
    if args.camera_metadata:
        sources.extend(["-DCAMERA_METADATA_TEST", "-I", args.aosp / "system/media/camera/include",
                        "-I", args.aosp / "system/core/libcutils/include",
                        here / "camera_metadata_probe.c", here.parent / "android/MidCameraMetadata.c",
                        args.product / "system/lib/libcamera_metadata.so"])
    if args.camera_gralloc:
        if not (args.camera and args.gralloc):
            parser.error("--camera-gralloc requires --camera and --gralloc")
        args.camera_client = True
        sources.append("-DCAMERA_GRALLOC")
    if args.camera_fences:
        if not (args.camera_provider and args.camera_gralloc):
            parser.error("--camera-fences requires --camera-provider and --camera-gralloc")
        sources.append("-DCAMERA_FENCES")
    if args.camera_provider:
        if not (args.camera and args.product and args.first_stage) or any((
                args.sensors, args.health, args.mesa and not args.camera_gralloc,
                args.audio, args.network, args.radio)):
            parser.error("--camera-provider requires --camera --product --first-stage in a dedicated guest")
        args.camera_client = True
        probe = args.camera_provider / "libmid4x10_camera_provider.so"
        provider_markers = (
            b"GC0329 AIDL V4 remote provider and device verified",
            b"GC0329 AIDL V4 exclusive camera session verified",
            b"GC0329 AIDL VGA preview buffers verified",
        )
        if args.camera_gralloc:
            provider_markers += (b"GC0329 Binder preview inline and FMQ pixels verified",
                                 b"GC0329 AIDL preview pixels and shutter verified",
                                 b"GC0329 AIDL twelve cached preview frames verified",
                                 b"GC0329 AIDL result FMQ and inline fallback verified",
                                 b"GC0329 AIDL asynchronous batch and flush verified",
                                 b"GC0329 AIDL close with two outstanding requests verified")
        if args.camera_gralloc and args.camera_jpeg:
            provider_markers += (b"GC0329 Binder JPEG cached BLOB and two qualities verified",)
        if args.camera_paired:
            provider_markers += (b"GC0329 Binder paired YUV and JPEG pixels and cache verified",)
        if args.camera_fences:
            provider_markers += (b"GC0329 AIDL fence wait and cancellation verified",)
        # The provider and remote test client are compiled into one external library.
        if not probe.is_file():
            parser.error("build the camera provider with build_camera_provider.py first")
        binary = probe.read_bytes()
        held = b"GC0329 V4L2 queue held across Binder session reopen verified"
        dropped = b"GC0329 Binder session release without close verified x8"
        for marker in (held, dropped):
            if marker in binary:
                provider_markers += (marker,)
        if any(marker not in binary for marker in provider_markers):
            parser.error("outdated camera probe, rerun build_camera_provider.py before QEMU")
        del binary
        sources.extend(["-DCAMERA_PROVIDER_TEST", probe])
    if args.camera_client:
        args.camera_queue = True
        sources.extend(["-DCAMERA_CLIENT", Path(__file__).with_name("camera_client.c")])
    if args.camera_queue:
        args.camera_graph = True
    if args.camera_gpio:
        if not args.camera:
            parser.error("--camera-gpio requires --camera")
        sources.append("-DCAMERA_GPIO_TEST")
    if args.camera_graph and not args.camera:
        parser.error("--camera-graph requires --camera")
    if args.camera:
        if not args.input:
            parser.error("--camera requires --input")
        sources.append("-DCAMERA_TEST")
    if args.power:
        if not args.input:
            parser.error("--power requires --input")
        sources.append("-DPOWER_TEST")
    if args.health:
        if not args.power or args.sensors or args.mesa or args.network or args.audio:
            parser.error("--health requires --power in a dedicated guest")
        probe = args.health / "libmid4x10_health_probe.so"
        sources.extend(["-DHEALTH_TEST", probe])
    if args.sensors:
        if not args.input or args.mesa or args.network or args.audio:
            parser.error("--sensors requires --input in a dedicated guest")
        probe = args.sensors / "libmid4x10_sensor_probe.so"
        sources.extend(["-DSENSOR_TEST", probe])
    if args.apex and not (args.product and args.first_stage):
        parser.error("--apex requires --first-stage and --product")
    if any((args.apex, args.usb, args.input, args.radio, args.display, args.vkms_prime,
            args.mesa, args.video, args.audio, args.network)):
        if not args.product:
            parser.error("module tests require --product")
        libc = args.aosp / "bionic/libc"
        headers = ["-nostdlibinc", "-isystem", libc / "include", "-isystem", libc / "kernel/uapi",
                   "-isystem", libc / "kernel/uapi/asm-arm", "-isystem", libc / "kernel/android/uapi"]
        sources.extend(headers)
    if args.vkms_prime:
        sources.extend(["-DVKMS_PRIME_TEST", Path(__file__).with_name("vkms_prime.c")])
    if args.input:
        if args.power_key:
            sources.append("-DPOWER_KEY_TEST")
        if args.adc_window:
            sources.append("-DADC_WINDOW_TEST")
        sources.extend(["-DINPUT_TEST", Path(__file__).with_name("input_probe.c"),
                        '-DLADDER="' + ladder(args.input / "rk3126-midb147pce51-sd.dtb", window=args.adc_window) + '"'])
    if args.avc:
        avc = args.avc / "libmid4x10_avc_probe.so"
        sources.extend(["-DAVC_CHAIN" if args.avc_chain else "-DAVC_TEST", avc])
    if args.audio:
        if args.audio_xrun:
            sources.append("-DAUDIO_XRUN")
        tiny = args.aosp / "external/tinyalsa_new"
        sources.extend(["-DAUDIO_TEST", Path(__file__).with_name("audio_probe.c"),
                        "-I", tiny / "include", "-Wno-macro-redefined",
                        tiny / "src/pcm.c", tiny / "src/pcm_hw.c", tiny / "src/pcm_plugin.c",
                        tiny / "src/snd_card_plugin.c"])
    if args.video:
        if args.video_pair:
            sources.append("-DVIDEO_PAIR")
        if args.video_chain:
            sources.append("-DVIDEO_CHAIN")
        if args.video_predict or args.video_chain:
            sources.append("-DVIDEO_PREDICT")
        sources.extend(["-DVIDEO_TEST", Path(__file__).with_name("video_probe.c")])
    if args.mesa:
        sources.extend(["-DMESA_TEST", Path(__file__).with_name("mesa_probe.c")])
    if args.radio:
        sources.extend(["-DRADIO_TEST", Path(__file__).with_name("radio_probe.c")])
    if args.display:
        sources.extend(["-DDISPLAY_TEST", Path(__file__).with_name("display_probe.c")])
        variant = "sd" if args.dma_heap else "display"
        sources.extend(display_flags(args.display / f"rk3126-midb147pce51-{variant}.dtb"))
        if args.dma_heap:
            sources.append("-DDMA_HEAP_TEST")
    if args.minigbm:
        mini = args.minigbm / "libmid4x10_minigbm_probe.so"
        sources.extend(["-DMINIGBM_TEST", "-I", args.aosp / "external/minigbm",
                        "-I", args.aosp / "external/libdrm/include/drm", mini])
    if args.gralloc_first:
        sources.append("-DGRALLOC_FIRST")
    if args.import_frame:
        sources.append("-DIMPORT_FRAME")
    if args.render:
        sources.extend(["-DRENDER_TEST", Path(__file__).with_name("render_probe.c"),
                        "-I", args.aosp / "frameworks/native/opengl/include",
                        args.mesa / "egl/libEGL_mid4x10.so", args.mesa / "egl/libGLESv2_mid4x10.so"])
    if args.native_window:
        for directory in ("system/core/libcutils/include", "system/core/libsystem/include",
                          "system/core/libutils/include", "system/libbase/include",
                          "hardware/libhardware/include", "hardware/libhardware/include_all",
                          "system/logging/liblog/include", "system/core/libsync/include",
                          "frameworks/native/libs/arect/include", "frameworks/native/libs/nativewindow/include",
                          "frameworks/native/libs/nativebase/include"):
            sources.extend(["-I", args.aosp / directory])
        sources.extend(["-DNATIVE_WINDOW_TEST", Path(__file__).with_name("window_probe.c"),
                        args.product / "system/lib/libhardware.so"])
    if args.camera_preview:
        sources.extend(["-DCAMERA_PREVIEW", Path(__file__).with_name("camera_preview.c"),
                        "-I", args.aosp / "external/libyuv/include", "-I", args.aosp / "external/zlib",
                        args.product / "system/lib/libyuv.so"])
        if args.camera_preview_png:
            sources.extend(["-DCAMERA_PREVIEW_PNG", args.product / "system/lib/libz.so"])
    if args.atomic:
        sources.append("-DATOMIC_TEST")
    if args.gralloc:
        sources.extend(["-DGRALLOC_TEST", args.minigbm / "libmid4x10_gralloc_probe.so"])
    if args.touch:
        if args.touch_cycle:
            sources.append("-DTOUCH_CYCLE")
        if args.touch_raw:
            sources.append("-DTOUCH_RAW")
        if args.touch_five:
            sources.append("-DTOUCH_FIVE")
        sources.extend(["-DTOUCH_TEST", Path(__file__).with_name("touch_probe.c")])
    if args.radio_gpio:
        sources.append("-DRADIO_GPIO_TEST")
    clang = args.aosp / "prebuilts/clang/host/linux-x86/clang-r584948/bin/clang"
    with tempfile.TemporaryDirectory() as directory:
        tmp = Path(directory)
        if args.apex:
            from apex_fixture import prepare
            fixtures = prepare(args.aosp, tmp)
            sources.extend(["-DAPEX_TEST", "-I", tmp, Path(__file__).with_name("apex_probe.c")])
        if args.product:
            bootstrap_files(args.product, tmp)
            print("Using product bootstrap runtime")
        else:
            runtime_files(args.aosp, tmp)
            print("Using prebuilt runtime APEX")
        if args.usb or args.bluetooth or args.network:
            cxx = [clang, "--target=armv7a-linux-androideabi37", "-mcpu=cortex-a7",
                   "-mthumb", "-fPIE", "-Oz", "-std=c++20", "-nostdinc++",
                   "-fno-exceptions", "-fno-rtti", "-isystem", clang.parent.parent / "include/c++/v1",
                   *headers]
        if args.usb:
            if args.usb_disconnect:
                sources.append("-DUSB_DISCONNECT")
            from usb_descriptors import compile_descriptors
            sources.extend(["-DUSB_TEST", Path(__file__).with_name("usb_probe.c"),
                            compile_descriptors(args.aosp, cxx, tmp)])
        if args.bluetooth or args.network_rcu:
            libs = args.product / "system/lib"
            probe_libs = [libs / "liblog.so", libs / "libc++.so", libs / "bootstrap/libm.so"]
            if args.network_rcu:
                probe_libs.append(libs / "libbase.so")
            sources.extend(probe_libs)
        if args.bluetooth:
            bt = args.aosp / "hardware/interfaces/bluetooth"
            hal = bt / "aidl/default"
            sources.append("-DBLUETOOTH_TEST")
            management = hal / "net_bluetooth_mgmt.cpp"
            if args.bluetooth_delay:
                patch = Path(__file__).resolve().parents[1] / "android/mid4x10-bluetooth-wait.patch"
                local = tmp / management.name
                local.write_bytes(management.read_bytes())
                subprocess.run(["patch", "-s", "--batch", "--forward", "--fuzz=0", "-p4"],
                               cwd=tmp, input=patch.read_bytes(), check=True)
                management = local
            for src in (management, bt / "hci/hci_packetizer.cc",
                        bt / "hci/h4_protocol.cc", Path(__file__).with_name("bluetooth_probe.cpp")):
                obj = tmp / (src.stem + ".o")
                defines = [f"-DVQ0_ROM={args.rom}"] if args.vq0 and src.name == "bluetooth_probe.cpp" else []
                if args.bluetooth_delay and src.name == "bluetooth_probe.cpp":
                    defines.append("-DDELAY_VHCI")
                subprocess.run([*cxx, *defines, "-I", hal, "-I", bt / "hci", "-I", args.aosp / "system/logging/liblog/include",
                                "-c", src, "-o", obj], check=True)
                sources.append(obj)
        if args.network:
            if args.wifi_hwsim:
                sources.append("-DWIFI_HWSIM")
            if counter_module:
                sources.append("-DCOUNTER_TEST")
            bpf = args.aosp / "packages/modules/Connectivity/bpf/syscall_wrappers/include"
            if args.network_rcu:
                cxx.extend(["-DNETWORK_RCU", "-I", bpf.parents[1] / "headers/include",
                            "-I", args.aosp / "system/logging/liblog/include"])
            subprocess.run([*cxx, "-I", bpf, "-I", args.aosp / "system/libbase/include",
                            "-c", Path(__file__).with_name("network_maps.cpp"),
                            "-o", tmp / "maps.o"], check=True)
            sources.extend(["-DNETWORK_TEST", Path(__file__).with_name("network_probe.c"), tmp / "maps.o"])
        if args.mesa or args.audio:
            sources.append(tmp / "libdl.so")
        subprocess.run([clang, "--target=armv7a-linux-androideabi37", "-mcpu=cortex-a7",
                        "-mthumb", "-fPIE", "-pie", "-nostdlib", "-fuse-ld=lld",
                        "-Wl,--dynamic-linker=/system/bin/linker", "-Oz",
                        Path(__file__).with_name("bionic_probe.c"), *sources, tmp / "libc.so",
                        "-o", tmp / "probe"], check=True)
        extra = [(d, 0o40755, b"") for d in ("system", "system/bin", "system/lib", "linkerconfig")]
        extra.append(("linkerconfig/ld.config.txt", 0o100644,
                      b"dir.probe = /system/bin\n[probe]\n"
                      b"namespace.default.isolated = true\n"
                      b"namespace.default.search.paths = /system/lib" +
                      (b":/vendor/lib:/vendor/lib/egl" if args.mesa else b"") +
                      (b":/vendor/lib/hw" if args.gralloc else b"") + b"\n"))
        if args.mesa:
            from mesa_files import mesa_files
            extra.extend(mesa_files(args.product, args.mesa, mini if args.minigbm else None,
                                    gralloc=args.gralloc))
        for name in ("bin/probe", "bin/linker", "lib/libc.so", "lib/libdl.so"):
            extra.append(("system/" + name, 0o100755, (tmp / Path(name).name).read_bytes()))
        if counter_module:
            extra.append(("counter_test.ko", 0o100400, counter_module.read_bytes()))
        if args.apex:
            extra.extend(fixtures)
        if args.usb:
            module = args.usb / "drivers/usb/gadget/udc/dummy_hcd.ko"
            if args.usb_disconnect:
                module = args.usb / "usb-loopback/dummy_hcd.ko"
            extra.append((module.name, 0o100400, module.read_bytes()))
        if args.avc:
            import h264_frame
            from mesa_files import dependencies
            dependencies(avc)
            extra.append(("vendor/lib/" + avc.name, 0o100755, avc.read_bytes()))
            extra.append(("baseline.h264", 0o100400, h264_frame.headers() + h264_frame.idr()))
            if args.avc_chain:
                for index in range(1, 32):
                    extra.append((f"predicted-{index}.h264", 0o100400, h264_frame.predicted(index)))
        if args.audio:
            modules = ["sound/core/snd-timer.ko", "sound/drivers/snd-aloop.ko"]
            if not args.audio_xrun:
                modules.append("mid4x10-codec/rk312x_codec.ko")
            for path in modules:
                module = args.audio / path
                extra.append((module.name, 0o100400, module.read_bytes()))
        if args.video:
            import h264_frame
            if args.video_chain:
                for index in range(32):
                    picture = h264_frame.predicted(index) if index else h264_frame.idr()
                    extra.append((f"frame-{index}.bin", 0o100400, picture))
            else:
                extra.append(("idr.bin", 0o100400, h264_frame.idr()))
            if args.video_pair:
                extra.append(("idr-next.bin", 0o100400, h264_frame.idr(1)))
            if args.video_predict:
                extra.append(("idr-next.bin", 0o100400, h264_frame.predicted()))
            for path in ("lib/fonts/font.ko", "drivers/media/common/v4l2-tpg/v4l2-tpg.ko",
                         "drivers/media/test-drivers/visl/visl.ko"):
                module = args.video / path
                extra.append((module.name, 0o100400, module.read_bytes()))
        if args.bluetooth:
            module = args.radio / "drivers/bluetooth/hci_vhci.ko"
            if args.vq0:
                import rtl_vq0
                firmware = rtl_vq0.files(args.vq0, args.rom)
                expected_stream = next(data for path, _, data in firmware if path == "expected.bin")
                extra.extend(firmware)
                module = args.radio / "vhci-test/mid4x10_vhci.ko"
            extra.append(("hci_vhci.ko", 0o100400, module.read_bytes()))
        if args.bluetooth or args.network_rcu:
            for lib in probe_libs:
                extra.append(("system/lib/" + lib.name, 0o100755, lib.read_bytes()))
        if args.wifi_hwsim:
            from system_disk import input_modules
            for path, mode, blob in input_modules(args.wifi_hwsim, wifi_hwsim=True):
                if path.endswith(".ko"):
                    extra.append((Path(path).name, 0o100400, blob))
        if args.radio:
            extra.extend(radio_files(args.radio))
        if args.radio_gpio:
            for name in ("mid4x10_gpio.ko", "mid4x10_gpio_test.ko"):
                extra.append((name, 0o100400, (args.radio / "axp192" / name).read_bytes()))
        if args.touch:
            for path in ("drivers/input/touchscreen/silead.ko", "touch-test/mid4x10_touch_test.ko"):
                module = args.radio / path
                extra.append((module.name, 0o100400, module.read_bytes()))
            extra.extend((d, 0o40755, b"") for d in ("lib", "lib/firmware", "lib/firmware/silead"))
            extra.append(("lib/firmware/silead/" + extract_touch.NAME, 0o100400, table))
        if args.display:
            build = args.display if args.dma_heap else args.display / "build"
            drm = build / "drivers/gpu/drm"
            modules = [] if args.dma_heap else [drm / "drm_shmem_helper.ko"]
            for module in [*modules, drm / "vkms/vkms.ko"]:
                extra.append((module.name, 0o100400, module.read_bytes()))
        if args.health_loop:
            extra.append(("filter.bin", 0o100400, (args.health / "filter.bin").read_bytes()))
        if args.sensors or args.health or args.camera_provider:
            from mesa_files import dependencies, system_libraries
            extra.append(("system/lib/" + probe.name, 0o100755, probe.read_bytes()))
            present = {Path(path).name for path, _, _ in extra if path.endswith(".so")}
            extra.extend(system_libraries(args.product, dependencies(probe), present))
        if args.camera_jpeg or args.camera_preview:
            from mesa_files import system_libraries
            present = {Path(path).name for path, _, _ in extra if path.endswith(".so")}
            libraries = ["libjpeg.so"] if args.camera_jpeg else []
            if args.camera_preview:
                libraries.extend(["libyuv.so", "libz.so"])
            if args.camera_metadata:
                libraries.append("libcamera_metadata.so")
            extra.extend(system_libraries(args.product, libraries, present))
        if args.input:
            if args.power:
                for name in ("mid4x10_power.ko", "mid4x10_power_test.ko"):
                    extra.append((name, 0o100400, (args.input / "axp192" / name).read_bytes()))
            if args.camera_gpio:
                for name in ("mid4x10_camera_gpio.ko", "mid4x10_camera_gpio_test.ko"):
                    extra.append((name, 0o100400, (args.input / "axp192" / name).read_bytes()))
            if args.camera:
                for name in ("mid4x10_gc0329.ko", "mid4x10_camera_test.ko"):
                    extra.append((name, 0o100400, (args.input / "camera" / name).read_bytes()))
            if args.power_key:
                extra.append(("gpio-pl061.ko", 0o100400, args.power_key.read_bytes()))
            module = args.input / "input-test/mid4x10_input_test.ko"
            extra.append((module.name, 0o100400, module.read_bytes()))
        log = smoke(args.kernel, True, memory=512, thumb=True, extra=extra,
                    first_stage=args.first_stage, network=args.network, vendor_firmware=bool(args.vq0),
                    health_loop=args.health_loop, power_key=bool(args.power_key))
        if b"WARNING: linker:" in log or b"linker: Warning:" in log:
            raise SystemExit(f"Linker warning: {log[-1200:]!r}")
        markers = [b"Bionic ARM child ready", b"Android child exited cleanly"]
        if args.vkms_prime:
            markers.extend([b"/dev/dri/card0 226:0 vkms PRIME import/export",
                            b"/dev/dri/renderD128 226:128 vkms PRIME import/export",
                            b"VKMS PRIME card0 -> renderD128 -> DMA-BUF mmap verified both ways, 2457600 bytes"])
        if args.vq0:
            count = len(expected_stream) // 252 + 1
            markers.append(f"VQ0 ROM {args.rom} firmware stream matched ({count} fragments)".encode())
        if args.bluetooth_delay:
            timing = re.findall(rb"VHCI delayed attach wall=(\d+) cpu=(\d+) ms", log)
            if len(timing) != 1:
                raise SystemExit(f"Missing unique Bluetooth timing: {timing}")
            wall, cpu = map(int, timing[0])
            print(f"VHCI delayed attach wall={wall} cpu={cpu} ms")
            if wall < 1500 or cpu * 10 >= wall:
                raise SystemExit("Expected delayed HCI registration using less than 10% of one CPU")
        if args.bluetooth:
            markers.append(b"Android HCI user channel H4 reset and ACL verified twice")
        if args.wakelock_test:
            markers.extend([b"Summary: 27 PASSED, 0 FAILED, [27/27 JIT'ed]",
                            b"MID4X10 atomic suite 27 verified"])
        elif counter_module:
            markers.append(b"Summary: 8 PASSED, 0 FAILED, [8/8 JIT'ed]")
        if args.wifi_hwsim:
            markers.append(b"Android ARM wlan0 and wlan1 active on distinct simulated PHYs")
        if args.network_rcu:
            markers.append(b"Android NetworkStats synchronizeKernelRCU returned 0")
        if args.network:
            markers.append(b"Android BPF maps, dual-stack TCP and isolated DHCP verified")
        if args.mesa:
            markers.append(b"Mesa EGL client and GLES1/GLES2 exports ready")
        if args.avc:
            markers.append(b"AOSP libavc decoded 640x480 H264 to gralloc NV12")
            if args.avc_chain:
                markers.append(b"AOSP libavc verified 32 H264 pictures and timestamps in gralloc NV12")
        if args.audio_xrun:
            rows = re.findall(rb"ALSA underrun ring=(\d+) repeats=(\d+)", log)
            if rows != [(b"4096", b"0"), (b"16384", b"0")]:
                raise SystemExit(f"Missing underrun evidence or stale playback (ring, repeats): {rows}")
            markers.append(b"ALSA forced underruns verified")
        elif args.audio:
            markers.append(b"tinyalsa stereo loopback verified at 44100 and 48000 Hz")
        if args.video:
            markers.append(b"VISL H264 request and NV12 DMA-BUF capture verified")
            if args.video_pair:
                markers.append(b"VISL reused one request and DMA-BUF for two timestamps")
            if args.video_chain:
                markers.append(b"VISL completed 32 H264 requests in two capture slots")
            if args.video_predict:
                markers.append(b"VISL accepted H264 reference and distinct capture slots")
        if args.radio:
            markers.append(b"RTL modules loaded, nl80211 and HCI ready")
        if args.radio_gpio:
            markers.append(b"MID4X10: simulated AXP192 GPIO tests passed")
        if args.touch:
            markers.append(b"Silead simulated press and release via evdev")
            if args.touch_raw:
                markers.append(b"Silead inverted raw axes verified")
            if args.touch_five:
                markers.append(b"Silead five positions in 24 bytes verified")
            if args.touch_cycle:
                markers.append(b"Silead pair released on suspend and fresh IDs after resume")
        if args.display:
            markers.append(b"virtual KMS 1024x600 page flip complete")
        if args.gralloc_first:
            markers.append(b"VKMS modeset after gralloc opened first")
        if args.import_frame:
            markers.append(b"DMA-BUF EGLImage framebuffer verified")
        if args.native_window:
            markers.append(b"ANativeWindow synthetic queue: 10 verified frames over 3 real gralloc buffers")
        if args.render:
            markers.append(b"Softpipe GLES2 1024x600 RGBA frame verified")
        if args.atomic:
            markers.append(b"DRM atomic test, modeset and fenced page flip verified")
        if args.allocator:
            markers.append(b"AIDL allocator V3 remote handle received after Binder transaction")
            if args.yv12:
                markers.append(b"AIDL YV12 384x240 and 384x192 Y/V/U layout verified")
        if args.gralloc:
            if (args.minigbm / "mapper.minigbm.so").exists():
                markers.extend(b"Mapper 5 verified " + size
                               for size in (b"1024x600", b"854x480", b"640x480"))
            markers.append(b"Mesa CrOS NV12 video and camera planes verified")
            markers.append(b"Mesa CrOS gralloc RGBA metadata verified")
        if args.minigbm:
            markers.append(b"minigbm PRIME framebuffer active")
        if args.dma_heap:
            markers.append(b"CMA DMA heap PRIME scanout complete")
        if args.sensors:
            from rotation import check_rotation
            if b"Sensor FMQ stalled reader passed 12 lifecycle cycles" not in log:
                raise SystemExit(f"Sensor lifecycle failure: {log[-900:]!r}")
            for line in log.splitlines():
                if line.startswith(b"Sensor stalled command"):
                    print(line.decode())
            check_rotation(args.aosp, log)
            markers.extend([b"Sensor AIDL V3 FMQ verified at 20 ms", b"Sensor AIDL V3 FMQ verified at 40 ms"])
        if args.input:
            if args.camera:
                if args.camera_gpio:
                    markers.append(b"simulated AXP192 camera GPIO tests passed")
                if args.camera_graph:
                    markers.append(b"GC0329 CIF graph verified")
                if args.camera_queue:
                    markers.append(b"GC0329 CIF vb2 queue verified")
                    sink = b"GC0329 CIF VGA sink retained across formats and restarts"
                    if sink in (args.input / "camera/mid4x10_camera_test.ko").read_bytes():
                        markers.append(sink)
                if args.camera_provider:
                    markers.extend(provider_markers)
                if args.camera_client:
                    markers.extend([b"Bionic V4L2 NV12M and NV16M bytes verified",
                                    b"CIF DMA-BUF reader verified four frames"])
                if args.camera_jpeg:
                    markers.append(b"CIF JPEG four VGA blobs decoded")
                    if args.camera_metadata:
                        markers.append(b"CIF Android request and result metadata verified")
                    if args.camera_gralloc:
                        markers.append(b"CIF JPEG gralloc BLOB reimport verified")
                        for line in log.splitlines():
                            if line.startswith((b"CIF JPEG allocation ", b"GC0329 JPEG quality=")):
                                print(line.decode())
                if args.camera_gralloc:
                    markers.append(b"CIF flexible gralloc import verified")
                recovery = b"GC0329 AXP192 peer exclusion and powerdown recovery verified"
                if recovery in (args.input / "camera/mid4x10_camera_test.ko").read_bytes():
                    markers.append(recovery)
                markers.append(b"GC0329 VGA YUYV verified: ID, read/write faults, two restarts")
            if args.health_loop:
                alarms = re.findall(rb"HealthLoop alarm ([0-9]+) seconds", log)
                if alarms != [b"60", b"600", b"60"]:
                    raise SystemExit(f"Unexpected HealthLoop alarm sequence {alarms}: {log[-1200:]!r}")
                markers.extend([b"HealthLoop automatic power_supply transitions verified",
                                b"HealthLoop alarm 60 seconds", b"HealthLoop alarm 600 seconds",
                                b"HealthLoop BPF attached", b"PL031 alarm IRQ and s2idle resume verified"])
            elif args.health:
                markers.append(b"Health AIDL V5 remote battery and charger transitions verified")
            if args.power:
                markers.append(b"AXP192 wakeup counters verified for battery, ac and usb")
                markers.append(b"AXP192 read-only power_supply verified")
            if args.power_key:
                markers.extend([b"MID4X10-power-key-ready", b"MID4X10-power-key-pass"])
            if args.adc_window:
                markers.append(b"ADC five stock window edges verified")
            markers.extend([b"ADC evdev keys and error release verified",
                            b"STK8312 signed XYZ and boottime samples verified"])
        if args.usb:
            expected = [b"CONFIGURED"]
            if args.usb_disconnect:
                expected.append(b"DISCONNECTED")
            states = re.findall(rb"^UDC (\w+)$", log, re.M)
            if states != [b"DISCONNECTED"] + expected * 5:
                raise SystemExit(f"Unexpected USB state events: {states}")
            print("UDC events verified in all five modes:", *[s.decode() for s in expected])
            markers.append(b"FunctionFS ADB MTP PTP high-speed AIO round trips passed")
        if args.apex:
            markers.append(b"Runtime APEX dm-verity ext4 and LZ4 EROFS verified")
        if any((args.apex, args.usb, args.input, args.radio_gpio, args.touch, args.display, args.video,
                args.audio, args.network, args.bluetooth, args.vkms_prime)):
            if b"WARNING: CPU:" in log or b"BUG:" in log:
                raise SystemExit(f"Kernel fault: {log[-1500:]!r}")
        if args.camera_preview:
            markers.append(b"CIF four VKMS preview writebacks verified")
        if args.camera_provider and args.camera_gralloc:
            elapsed = re.search(rb"GC0329 AIDL flush elapsed ([0-9]+) us", log)
            if elapsed:
                print(elapsed.group().decode())
        for marker in markers:
            if marker not in log:
                raise SystemExit(f"Missing {marker!r}: {log[-1200:]!r}")
            print(marker.decode())
        if args.camera_preview_png:
            from camera_preview_png import preview_png
            data = preview_png(log)
            with args.camera_preview_png.open("xb") as stream:
                stream.write(data)


if __name__ == "__main__":
    main()
