"""Rebuild one private Android 17 ARM allocation library using the existing Soong inputs."""
import argparse
import hashlib
from pathlib import Path
import shlex
import subprocess


SOURCE = "external/minigbm/cros_gralloc/cros_gralloc_driver.cc"
DIGEST = "98e9054d5f98c3d107c25be6ac240c0b4bb858717860657641479595d3ec3103"
LIB = "libminigbm_gralloc.so"


def build(aosp, dest, *, render=False):
    if dest.is_relative_to(aosp) or dest.is_relative_to(Path(__file__).resolve().parents[2]):
        raise ValueError("use a new private directory outside the source trees")
    if hashlib.sha256((aosp / SOURCE).read_bytes()).hexdigest() != DIGEST:
        raise ValueError("unexpected minigbm source")
    base = ("out-mid4x10/soong/.intermediates/external/minigbm/libminigbm_gralloc/"
            "android_vendor_arm_armv7-a-neon_cortex-a7_shared/")
    obj = base + "obj/external/minigbm/cros_gralloc/cros_gralloc_driver.o"
    target = base + "unstripped/" + LIB
    commands = subprocess.check_output(["prebuilts/build-tools/linux-x86/bin/ninja", "-f",
                                        "out-mid4x10/combined-polaroid_mid4x10.ninja",
                                        "-t", "commands", target], cwd=aosp, text=True)
    compile_cmd, = [shlex.split(line) for line in commands.splitlines() if line.endswith(" " + SOURCE)]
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
    src = dest / "cros_gralloc_driver.cc"
    src.write_bytes((aosp / SOURCE).read_bytes())
    subprocess.run(["git", "apply", "--unidiff-zero", "-p2",
                    Path(__file__).with_name("mid4x10-lvds-gralloc.patch").resolve()], cwd=dest, check=True)
    if render:
        base_dir = Path(__file__).resolve().parent
        patch = (base_dir / "mid4x10-vkms-render.patch").read_bytes()
        patch = (patch.replace(b"VKMS only exposes", b"The Rockchip display controller has")
                 .replace(b'"vkms"', b'"rockchip"').replace(b"VKMS", b"Rockchip"))
        subprocess.run(["git", "apply", "--unidiff-zero", "-p2", "-"], cwd=dest, input=patch, check=True)
        compile_cmd.extend(["-iquote", str(base_dir / "vkms")])
    outputs = {obj: str(dest / "driver.o"), obj + ".d": str(dest / "driver.d"),
               SOURCE: str(src), target: str(dest / LIB)}
    compile_cmd.extend(["-iquote", str(Path(SOURCE).parent), f"-ffile-prefix-map={dest}=private-gralloc"])
    pos = link_cmd.index("@" + target + ".rsp")
    link_cmd[pos:pos + 1] = rsp
    for cmd in (compile_cmd, link_cmd):
        subprocess.run([outputs.get(arg, arg) for arg in cmd], cwd=aosp, check=True)
    strip = Path(link_cmd[0]).with_name("llvm-strip")
    subprocess.run([strip, "--strip-unneeded", dest / LIB], cwd=aosp, check=True)
    binary = (dest / LIB).read_bytes()
    if (b"QEMU Rockchip render client: guarded PRIME imports" in binary) != render:
        raise ValueError("unexpected render client selection")
    if b"Failed to release Rockchip master" not in binary:
        raise ValueError("missing Rockchip master handling")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("aosp", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--render", action="store_true", help="VM-only Rockchip render node imports")
    args = parser.parse_args()
    build(args.aosp.resolve(), args.output.resolve(), render=args.render)
