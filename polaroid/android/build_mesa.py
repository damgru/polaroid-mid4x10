#!/usr/bin/env python3
"""Build Android 17 ARMv7 Lima and kmsro outside the Soong tree."""
import argparse
import hashlib
import shutil
from pathlib import Path
import subprocess


def run(*args):
    subprocess.run(args, check=True)


def mesa_source(aosp, out, *, vm_softpipe, vm_lvds=False, vm_neon_pack=False):
    if vm_neon_pack and not vm_softpipe:
        raise ValueError("the ARMv7 packing experiment requires VM Softpipe")
    if vm_lvds and not vm_softpipe:
        raise ValueError("the simulated Rockchip display requires VM Softpipe")
    source = aosp / "external/mesa3d"
    if not vm_softpipe:
        return source
    # VKMS dumb buffers require the primary node. Keep this primary-node fallback out of tablet EGL.
    target = Path("src/egl/drivers/dri2/platform_android.c")
    digest = "192fa5b5c245b92834f0643b26d343a9c41795c0b296ce32e81d4baa3d7a6bee"
    if hashlib.sha256((source / target).read_bytes()).hexdigest() != digest:
        raise ValueError("Unexpected Mesa Android EGL source for the VKMS patch")
    for path, digest in (
        ("frontends/dri/dri2.c", "f3d23836144b82ec3454ca99cce4ef4f1631ec6b4260f35db68eb725994b5a4d"),
        ("drivers/softpipe/sp_screen.c", "486ac05b720c9deb2d317b11954a42c667934c7e94fe5ecc60d1e3c7ad6a722c"),
        ("frontends/dri/drisw.c", "442fb1f471c97cfb571731938f997e27253ac867ee3d4da05f8b6432cd0df414"),
        ("winsys/sw/dri/dri_sw_winsys.c", "1b8dd940007aea594188fcbcb23d4a3e5c7073a69067deb4481c02b6594b22d9"),
    ):
        file = source / "src/gallium" / path
        if not file.is_file() or hashlib.sha256(file.read_bytes()).hexdigest() != digest:
            raise ValueError("Unexpected Gallium source for the VM import patch")
    devices = source / "src/egl/main/egldevice.c"
    digest = "0551b751a7f2b47937a6f7b8e86f2d6cfcbbdf16dfda493b85bf1ee0ebf66d37"
    if not devices.is_file() or hashlib.sha256(devices.read_bytes()).hexdigest() != digest:
        raise ValueError("Unexpected Mesa EGL device enumeration source")
    options = source / "src/util/os_misc.c"
    digest = "14ddf4c7883f07f390d13464fba5dd53dba3f0db432f5899b500c9bc9414e74d"
    if not options.is_file() or hashlib.sha256(options.read_bytes()).hexdigest() != digest:
        raise ValueError("Unexpected Mesa option lookup source")
    if vm_neon_pack:
        generator = source / "src/util/format/u_format_pack.py"
        digest = "a4a2510d443c84059d25f2346c521d28d503c1744b76b2aa3079198ecc33f2bc"
        if not generator.is_file() or hashlib.sha256(generator.read_bytes()).hexdigest() != digest:
            raise ValueError("Unexpected Mesa RGBA pack generator")
    private = out / "mesa-source"
    shutil.copytree(source, private, ignore=shutil.ignore_patterns(".git"), symlinks=True)
    for name in ("mid4x10-vkms-egl.patch", "mid4x10-swrast-import.patch",
                 "mid4x10-vm-yv12.patch", "mid4x10-vm-mesa-options.patch"):
        run("git", "-C", private, "apply", "--unidiff-zero", Path(__file__).resolve().with_name(name))
    if vm_neon_pack:
        run("git", "-C", private, "apply", Path(__file__).resolve().with_name("mid4x10-vm-neon-pack.patch"))
    if vm_lvds:
        # Rockchip may be enumerated when libdrm can read its platform
        # uevent. For software EGL always use the guarded card0 path below:
        # the generic primary-node open can retain DRM master before HWC.
        egl = private / target
        data = egl.read_bytes()
        gate = b'if (!force_pure_swrast)'
        if data.count(b'"vkms"') != 2 or data.count(gate) != 1:
            raise ValueError("unexpected VM primary node fallback")
        data = data.replace(gate, b'if (!force_pure_swrast && !disp->Options.ForceSoftware)')
        egl.write_bytes(data.replace(b'"vkms"', b'"rockchip"'))
    return private


def configure(aosp, product, out):
    clang = aosp / "prebuilts/clang/host/linux-x86/clang-r584948"
    libc = aosp / "bionic/libc"
    crt = product.parents[2] / "soong/.intermediates/bionic/libc"
    lib = out / "sysroot/usr/lib"
    lib.mkdir(parents=True, exist_ok=True)
    for name in ("crtbegin_so", "crtend_so", "crtbegin_dynamic", "crtend_android"):
        source = crt / name / "android_arm_armv7-a-neon_cortex-a7" / (name + ".o")
        link(lib, source)
    for name in ("c", "dl", "c++", "log", "z", "cutils"):
        folder = product / "system/lib"
        if name in ("c", "dl"):
            folder /= "bootstrap"
        link(lib, folder / f"lib{name}.so")
    # Soong links these before it populates the product image.
    for module in ("bionic/libm/libm", "hardware/libhardware/libhardware", "system/core/libsync/libsync",
                   "frameworks/native/libs/nativewindow/libnativewindow"):
        # Match Soong vendor stubs for EGL and ARM compiler runtime imports.
        variant = "android_vendor" if module.endswith(("/libnativewindow", "/libm")) else "android"
        folder = crt.parents[1] / module / f"{variant}_arm_armv7-a-neon_cortex-a7_shared"
        link(lib, folder / (Path(module).name + ".so"))

    pc = lib / "pkgconfig"
    pc.mkdir(exist_ok=True)
    for name, headers in {
        "cutils": ["system/core/libcutils/include", "system/core/libsystem/include",
                   "system/core/libutils/include", "system/libbase/include"],
        "log": ["system/logging/liblog/include"],
        "sync": ["system/core/libsync/include"],
        "nativewindow": ["frameworks/native/libs/arect/include",
                         "frameworks/native/libs/nativewindow/include",
                         "frameworks/native/libs/nativebase/include",
                         "frameworks/native/libs/nativewindow/include-private"],
        "hardware": ["hardware/libhardware/include", "hardware/libhardware/include_all"],
        "zlib": ["external/zlib"],
    }.items():
        flags = " ".join("-I" + str(aosp / path) for path in headers)
        version = "1.3.2" if name == "zlib" else "37"
        library = "z" if name == "zlib" else name
        (pc / f"{name}.pc").write_text(
            f"Name: {name}\nDescription: Android platform\nVersion: {version}\n"
            f"Libs: -l{library}\nCflags: {flags}\n")

    args = ["--target=armv7a-linux-androideabi37", "-mcpu=cortex-a7", "-mthumb",
            "--sysroot=" + str(out / "sysroot")]
    c = ["-nostdlibinc", "-ffunction-sections", "-fdata-sections"]
    for path in ("include", "kernel/uapi", "kernel/uapi/asm-arm", "kernel/android/uapi"):
        c.extend(["-isystem", str(libc / path)])
    cpp = ["-nostdinc++", "-isystem", str(clang / "android_libc++/platform/arm/include/c++/v1"),
           "-isystem", str(clang / "include/c++/v1"), *c]
    config = out / "arm.ini"
    config.write_text(f"""[binaries]
c = {[str(clang / "bin/clang"), *args]}
cpp = {[str(clang / "bin/clang++"), *args]}
ar = '{clang}/bin/llvm-ar'
strip = '{clang}/bin/llvm-strip'
pkg-config = 'pkg-config'

[host_machine]
system = 'android'
cpu_family = 'arm'
cpu = 'cortex-a7'
endian = 'little'

[properties]
needs_exe_wrapper = true
pkg_config_libdir = ['{pc}', '{out}/deps/lib/pkgconfig']

[built-in options]
c_args = {c}
cpp_args = {cpp}
c_link_args = ['-fuse-ld=lld', '-Wl,--gc-sections']
cpp_link_args = ['-fuse-ld=lld', '-Wl,--gc-sections']
""")
    return config


def link(lib, source):
    dest = lib / source.name
    if not source.is_file():
        raise FileNotFoundError(source)
    dest.symlink_to(source)


def check_drivers(unstripped, *, vm_softpipe):
    symbols = subprocess.check_output(["nm", "--defined-only", unstripped], text=True)
    for symbol in ("lima_drm_screen_create", "lima_drm_screen_create_renderonly",
                   "kmsro_drm_screen_create"):
        if f" {symbol}\n" not in symbols:
            raise ValueError(f"Missing driver function: {symbol}")
    if (" softpipe_create_screen\n" in symbols) != vm_softpipe:
        raise ValueError("Unexpected Mesa softpipe selection")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("aosp", "product", "out"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--vm-softpipe", action="store_true",
                        help="also build software GLES for the disposable ARM guest")
    parser.add_argument("--vm-lvds", action="store_true",
                        help="select the simulated Rockchip primary node instead of VKMS with --vm-softpipe")
    parser.add_argument("--vm-neon-pack", action="store_true",
                        help="try ARMv7 NEON RGBA8 conversion in the private --vm-softpipe build")
    args = parser.parse_args()
    if args.vm_neon_pack and not args.vm_softpipe:
        parser.error("--vm-neon-pack requires --vm-softpipe")
    if args.vm_lvds and not args.vm_softpipe:
        parser.error("--vm-lvds requires --vm-softpipe")
    drivers = "lima,softpipe" if args.vm_softpipe else "lima"
    aosp, product, out = args.aosp.resolve(), args.product.resolve(), args.out.resolve()
    for tree in (aosp, Path(__file__).resolve().parents[2], product.parents[2]):
        if out.is_relative_to(tree):
            parser.error("Use a new directory outside the sources and product output")
    if any(ch.isspace() or ord(ch) in (34, 39, 92) for path in (aosp, product, out) for ch in str(path)):
        parser.error("Use paths without whitespace, quotes or backslashes")
    out.mkdir()
    mesa = mesa_source(aosp, out, vm_softpipe=args.vm_softpipe, vm_lvds=args.vm_lvds,
                       vm_neon_pack=args.vm_neon_pack)
    config = configure(aosp, product, out)
    common = ["--cross-file", config, "--buildtype=minsize", "--wrap-mode=nodownload",
              "--libdir=lib", "-Dauto_features=disabled"]
    run("meson", "setup", out / "drm", aosp / "external/libdrm", *common,
        "--prefix", out / "deps", "-Ddefault_library=static", "-Dtests=false", "-Dudev=false")
    run("ninja", "-C", out / "drm", "-j3", "install")
    run("meson", "setup", out / "mesa", mesa, *common,
        "--prefix=/vendor", "-Dplatforms=android", "-Dplatform-sdk-version=37",
        f"-Dgallium-drivers={drivers}", "-Dvulkan-drivers=", "-Dopengl=false",
        "-Degl=enabled", "-Dgles1=enabled", "-Dgles2=enabled", "-Dglx=disabled",
        "-Degl-lib-suffix=_mid4x10", "-Dgles-lib-suffix=_mid4x10")
    run("ninja", "-C", out / "mesa", "-j3")
    unstripped = out / "mesa/src/gallium/targets/dri/libgallium_dri.so"
    check_drivers(unstripped, vm_softpipe=args.vm_softpipe)
    run("meson", "install", "-C", out / "mesa", "--no-rebuild", "--strip",
        "--destdir", out / "stage")
    lib = out / "stage/vendor/lib"
    egl = lib / "egl"
    egl.mkdir()
    for name in ("EGL", "GLESv1_CM", "GLESv2"):
        driver = lib / f"lib{name}_mid4x10.so"
        driver.rename(egl / driver.name)


if __name__ == "__main__":
    main()
