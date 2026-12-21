"""Compile the Rockchip Crypto v1 read callbacks for a disposable ARM guest."""
import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile

# rockchip-linux/kernel 77168c8d5ab82399f65a80e9f807b50ba37cf483
SHA256 = "75be16cc6bec87d422c50b733902a11354685c6ff2faa91d5ae7ca170f7ce8b4"
READ = b"MID4X10 RNG: seeder read 64 bytes via Crypto v1"
PASS = b"MID4X10 RNG: PM refused, 3 timeouts, buffer untouched, PM balanced"


def callbacks(raw):
    if hashlib.sha256(raw).hexdigest() != SHA256:
        raise ValueError("Unexpected Rockchip driver revision")
    # Keep the original copyright, definitions and read path only.
    start = raw.index(b"static int rk_rng_init(")
    read = raw.index(b"static int rk_rng_read(")
    end = raw.index(b"static int crypto_v2_read(")
    return raw[:start] + raw[read:end]


def needs_core(build, kernel, module):
    if not kernel.samefile(build / "arch/arm/boot/zImage") or not module.samefile(
            build / "virt-rng/virtio-rng.ko"):
        raise ValueError("Use the kernel and virtual transport from the fault test build")
    config = set((build / ".config").read_text().splitlines())
    if not {"CONFIG_ARM=y", "CONFIG_PM=y", "CONFIG_MODULES=y"} <= config:
        raise ValueError("Fault test needs ARM, runtime PM and modules")
    if "# CONFIG_HW_RANDOM is not set" in config:
        return True
    if {"CONFIG_HW_RANDOM=y", "# CONFIG_HW_RANDOM_VIRTIO is not set"} <= config:
        return False
    raise ValueError("Expected standalone virtual RNG transport")


def build_fault(build, vendor):
    return _build(build, vendor, False)


def build_guest(build, vendor):
    return _build(build, vendor, True)


def _build(build, vendor, guest):
    name = "rk_rng_guest" if guest else "rk_rng_fault"
    code = callbacks(vendor.read_bytes())
    build = build.resolve(strict=True)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "vendor-read.h").write_bytes(code)
        (root / "Makefile").write_text(f"obj-m := {name}.o\n")
        shutil.copyfile(Path(__file__).resolve().parents[1] / "kernel" / f"{name}.c",
                        root / f"{name}.c")
        extra = []
        if guest and "# CONFIG_HW_RANDOM is not set" in (build / ".config").read_text().splitlines():
            extra.append(f"KBUILD_EXTRA_SYMBOLS={build}/virt-rng/Module.symvers")
        subprocess.run(["make", "-s", "-C", build / "source", f"O={build}", f"M={root}",
                        "ARCH=arm", "LLVM=1", *extra, "modules"], check=True)
        module = root / f"{name}.ko"
        imports = subprocess.check_output(["nm", "-u", module])
        if guest:
            if b"devm_hwrng_register" not in imports or b"platform_driver_register" in imports:
                raise ValueError("Unexpected virtual provider imports")
        elif any(symbol in imports for symbol in (b"hwrng_register", b"ioremap", b"platform_driver_register")):
            raise ValueError("Unexpected hardware access or provider registration")
        return module.read_bytes()
