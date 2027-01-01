"""Build the isolated AIDL camera provider and its ARM Binder client."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import tempfile

from probe_toolchain import toolchain


def build(aosp, mesa, product, out):
    here = Path(__file__).resolve().parent
    obj, flags = toolchain(aosp, mesa, product, out)
    # The vendor linker namespace cannot resolve the system libjpeg.so.
    jpeg = obj / "external/libjpeg-turbo/libjpeg/android_vendor_arm_armv7-a-neon_cortex-a7_static/libjpeg.a"
    if not jpeg.is_file():
        raise ValueError(f"Build the Soong vendor archive first: {jpeg}")
    registry = aosp / "frameworks/native/libs/fakeservicemanager"
    headers = [mesa / "deps/include/libdrm", registry / "include", aosp / "system/media/camera/include"]
    headers.extend(aosp / path for path in (
        "external/libjpeg-turbo", "hardware/libhardware/include_all", "external/minigbm", "system/core/libsync/include",
        "frameworks/native/libs/arect/include", "frameworks/native/libs/nativebase/include",
        "frameworks/native/libs/nativewindow/include"))
    generated = []
    for path, version in (("camera/provider", 4), ("camera/device", 4), ("camera/common", 1),
                          ("camera/metadata", 3), ("graphics/common", 7), ("common", 2),
                          ("common/fmq", 1)):
        module = "android.hardware." + path.replace("/", ".") + f"-V{version}-ndk-source"
        gen = obj / "hardware/interfaces" / path / "aidl" / module / "gen"
        if not (gen / "include").is_dir():
            raise ValueError(f"Missing Soong headers for {module}")
        headers.append(gen / "include")
        if path in ("camera/provider", "camera/device", "camera/common"):
            generated.extend(sorted((gen / "android").rglob("*.cpp")))
    flags.extend(flag for path in headers for flag in ("-isystem", path))
    flags.append("-DBINDER_STABILITY_SUPPORT")
    libs = [product / "system/lib" / (name + ".so") for name in (
        "android.hardware.common-V2-ndk", "android.hardware.common.fmq-V1-ndk",
        "android.hardware.graphics.common-V7-ndk", "libcamera_metadata",
        "libhardware", "libfmq", "libbase", "libbinder_ndk", "libbinder", "libcutils", "liblog", "libutils")]
    name = "libmid4x10_camera_provider.so"
    with tempfile.TemporaryDirectory(dir=out) as work:
        def compile_source(item):
            i, source = item
            dest = Path(work) / f"{i}.o"
            cmd = [f for f in flags if f not in ("-fuse-ld=lld", "-Wl,--no-undefined")]
            if source.suffix == ".c":
                cmd[0] = cmd[0].with_name("clang")
                cmd = [f for f in cmd if f not in ("-std=c++20", "-fno-rtti", "-nostdinc++")]
            subprocess.run([*cmd, "-c", source, "-o", dest], check=True)
            return dest

        guest = here.parent / "ram/camera_registry"
        provider = [here / "MidCameraMetadata.c", here / "MidCameraJpeg.c",
                    here / "MidCameraDevice.cpp", here / "MidCameraProvider.cpp"]
        probe = [registry / "FakeServiceManager.cpp", here.parent / "ram/camera_provider_probe.cpp"]
        sources = [*generated, *provider, *probe, guest / "service.cpp", guest / "discovery.cpp"]
        with ThreadPoolExecutor(max_workers=4) as pool:
            objects = dict(zip(sources, pool.map(compile_source, enumerate(sources)), strict=True))

        def link(output, options, inputs):
            subprocess.run([*flags, *options, *(objects[path] for path in (*generated, *inputs)),
                            "-Wl,--as-needed", "-Wl,--exclude-libs,libjpeg.a", jpeg, *libs, "-o", Path(work) / output], check=True)

        service = "android.hardware.camera.provider-V4-service"
        client = "mid4x10-camera-discovery"
        link(name, ["-shared", "-Wl,-soname," + name], [*provider, *probe])
        link(service, ["-pie"], [*provider, guest / "service.cpp"])
        link(client, ["-pie"], [guest / "discovery.cpp"])
        for output in (name, service, client):
            (Path(work) / output).replace(out / output)
        for fragment in ("camera.xml", "camera.rc"):
            (out / fragment).write_bytes((guest / fragment).read_bytes())



if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("aosp", "mesa", "product", "out"):
        parser.add_argument(key, type=Path)
    build(**vars(parser.parse_args()))
