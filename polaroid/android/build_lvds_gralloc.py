"""Rebuild one private Android 17 ARM allocation library using the existing Soong inputs."""
import argparse
import hashlib
from pathlib import Path
import shlex
import subprocess


SOURCE = "external/minigbm/cros_gralloc/cros_gralloc_driver.cc"
DIGEST = "98e9054d5f98c3d107c25be6ac240c0b4bb858717860657641479595d3ec3103"
LIB = "libminigbm_gralloc.so"


def build(aosp, dest, *, render=False, mapper=False, lima=False, vkms_pair=False, rockchip_vkms=False, vkms=False,
          render_camera=False):
    if sum((render, mapper, lima, vkms_pair, rockchip_vkms, vkms, render_camera)) > 1:
        raise ValueError("choose a single library")
    render = render or render_camera
    split = lima or vkms_pair or rockchip_vkms
    if mapper:
        source = "external/minigbm/cros_gralloc/mapper_stablec/Mapper.cpp"
        digest = "1654d05e943bf07040285904173af8ca8adf710771fc2ecc79f7fa87a169a482"
        module = "cros_gralloc/mapper_stablec/mapper.minigbm"
        library = "mapper.minigbm.so"
        patch_name = "mid4x10-mapper-reserved.patch"
    else:
        source, digest, library = SOURCE, DIGEST, LIB
        module = "libminigbm_gralloc"
        patch_name = "mid4x10-vkms-gralloc.patch" if vkms else "mid4x10-lvds-gralloc.patch"
    if dest.is_relative_to(aosp) or dest.is_relative_to(Path(__file__).resolve().parents[2]):
        raise ValueError("use a new private directory outside the source trees")
    if hashlib.sha256((aosp / source).read_bytes()).hexdigest() != digest:
        raise ValueError("unexpected minigbm source")
    base = (f"out-mid4x10/soong/.intermediates/external/minigbm/{module}/"
            "android_vendor_arm_armv7-a-neon_cortex-a7_shared/")
    obj = base + "obj/" + str(Path(source).with_suffix(".o"))
    target = base + "unstripped/" + library
    commands = subprocess.check_output(["prebuilts/build-tools/linux-x86/bin/ninja", "-f",
                                        "out-mid4x10/combined-polaroid_mid4x10.ninja",
                                        "-t", "commands", target], cwd=aosp, text=True)
    if (split or render_camera) and "-DDRV_ROCKCHIP" in commands:
        raise ValueError("this VM requires the standard Rockchip dumb backend")
    compile_cmd, = [shlex.split(line) for line in commands.splitlines() if line.endswith(" " + source)]
    link_cmd = shlex.split(commands.splitlines()[-1])
    if compile_cmd[0] == "PWD=/proc/self/cwd":
        compile_cmd.pop(0)
    for cmd, output in ((compile_cmd, obj), (link_cmd, target)):
        if not cmd[0].endswith("/bin/clang++") or cmd[cmd.index("-o") + 1] != output:
            raise ValueError("unexpected Soong command")
    rsp = shlex.split((aosp / (target + ".rsp")).read_text())
    if rsp.count(obj) != 1 or compile_cmd[compile_cmd.index("-MF") + 1] != obj + ".d":
        raise ValueError("unexpected object or dependency layout")
    dest.mkdir()
    src = dest / Path(source).name
    src.write_bytes((aosp / source).read_bytes())
    subprocess.run(["git", "apply", "--unidiff-zero", "-p3" if mapper else "-p2",
                    Path(__file__).with_name(patch_name).resolve()], cwd=dest, check=True)
    if render or split or vkms:
        base_dir = Path(__file__).resolve().parent
        patch = (base_dir / "mid4x10-vkms-render.patch").read_bytes()
        if not vkms:
            compile_cmd.append("-DMID4X10_ROCKCHIP_GRALLOC")
            patch = (patch.replace(b"VKMS only exposes", b"The Rockchip display controller has")
                     .replace(b'"vkms"', b'"rockchip"').replace(b"VKMS", b"Rockchip"))
        subprocess.run(["git", "apply", "--unidiff-zero", "-p2", "-"], cwd=dest, input=patch, check=True)
        compile_cmd.extend(["-iquote", str(base_dir / "vkms")])
        if render_camera:
            compile_cmd.append("-DMID4X10_VM_CAMERA_DUMB")
            marker = b"QEMU Rockchip render client: guarded PRIME imports"
            data = src.read_bytes()
            backend = b'if (drv && !strcmp(drv_get_name(drv), "rockchip")) {'
            usage = b"descriptor->droid_usage, resolved_use_flags))"
            if data.count(backend) != 1 or data.count(usage) != 2 or data.count(marker) != 1:
                raise ValueError("unexpected camera allocator layout")
            src.write_bytes(data.replace(marker, marker + b" with camera NV12 and 512 KiB JPEG")
                            .replace(backend, backend + b"\n        vm_camera_backend(drv);")
                            .replace(usage, b"descriptor->droid_usage, resolved_use_flags, descriptor->droid_format))"))
        if split:
            data = src.read_bytes()
            create = b"drv = drv_create(fd, NULL);"
            marker = b"QEMU Rockchip render client"
            if data.count(create) != 1 or data.count(marker) != 1:
                raise ValueError("unexpected render client initialization")
            role = b"VKMS split test" if vkms_pair else b"Lima render client"
            if rockchip_vkms:
                role = b"Rockchip to VKMS test"
                compile_cmd.append("-DMID4X10_TEST_ROCKCHIP_VKMS")
            src.write_bytes(data.replace(b'#include "vm_import.h"', b'#include "lima_client.h"\n#include "vm_import.h"')
                            .replace(create, b"drv = mid4x10_driver(fd);").replace(marker, role))
            compile_cmd.extend(["-iquote", str(base_dir)])
            if vkms_pair:
                compile_cmd.append("-DMID4X10_TEST_VKMS_PAIR")
    outputs = {obj: str(dest / "driver.o"), obj + ".d": str(dest / "driver.d"),
               source: str(src), target: str(dest / library)}
    compile_cmd.extend(["-iquote", str(Path(source).parent), f"-ffile-prefix-map={dest}=private-gralloc"])
    pos = link_cmd.index("@" + target + ".rsp")
    link_cmd[pos:pos + 1] = rsp
    for cmd in (compile_cmd, link_cmd):
        subprocess.run([outputs.get(arg, arg) for arg in cmd], cwd=aosp, check=True)
    strip = Path(link_cmd[0]).with_name("llvm-strip")
    subprocess.run([strip, "--strip-unneeded", dest / library], cwd=aosp, check=True)
    if mapper:
        if b"AIMapper_loadIMapper" not in (dest / library).read_bytes():
            raise ValueError("missing Mapper5 entry point")
        return
    binary = (dest / LIB).read_bytes()
    for tag, enabled in ((b"QEMU VKMS render client", vkms), (b"QEMU Rockchip render client", render),
                         (b"Lima render client", lima),
                         (b"VKMS split test", vkms_pair), (b"Rockchip to VKMS test", rockchip_vkms)):
        if (tag + b": guarded PRIME imports" in binary) != enabled:
            raise ValueError("unexpected render client selection")
    if (b"guarded PRIME imports with camera NV12 and 512 KiB JPEG" in binary) != render_camera:
        raise ValueError("unexpected camera layout")
    device = b"VKMS" if vkms else b"Rockchip"
    if b"Failed to release " + device + b" master" not in binary:
        raise ValueError("missing DRM master handling")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("aosp", type=Path)
    parser.add_argument("output", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--vkms", action="store_true", help="VM-only VKMS allocator and guarded render client")
    mode.add_argument("--lima", action="store_true", help="Rockchip allocator and Lima import clients")
    mode.add_argument("--vkms-pair", action="store_true", help="test both node roles on VKMS only")
    mode.add_argument("--rockchip-vkms", action="store_true", help="VM-only Rockchip export to VKMS")
    mode.add_argument("--mapper", action="store_true", help="rebuild Mapper5 with the reserved region fix")
    mode.add_argument("--render-camera", action="store_true", help="VM-only Rockchip dumb NV12 and 512 KiB JPEG buffers")
    mode.add_argument("--render", action="store_true", help="VM-only Rockchip render node imports")
    args = parser.parse_args()
    build(args.aosp.resolve(), args.output.resolve(), render=args.render, mapper=args.mapper, render_camera=args.render_camera,
          lima=args.lima, vkms_pair=args.vkms_pair, rockchip_vkms=args.rockchip_vkms, vkms=args.vkms)
