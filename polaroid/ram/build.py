#!/usr/bin/env python3
"""Build a reproducible ARMv7 initramfs without privileged device creation."""
import argparse
import gzip
from pathlib import Path
import subprocess
import tempfile


def archive(init, extra=()):
    data = bytearray()

    def add(ino, name, mode, body=b"", major=0, minor=0):
        name = name.encode() + b"\0"
        fields = (ino, mode, 0, 0, 1, 0, len(body), 0, 0, major, minor, len(name), 0)
        data.extend(b"070701" + b"".join(b"%08x" % v for v in fields))
        for part in (name, body):
            data.extend(part)
            data.extend(bytes(-len(data) % 4))

    add(1, "dev", 0o40755)
    add(2, "dev/console", 0o20600, major=5, minor=1)
    add(3, "proc", 0o40555)
    add(4, "init", 0o100755, init)
    for index, (name, mode, body) in enumerate(extra, 5):
        add(index, name, mode, body)
    add(5 + len(extra), "TRAILER!!!", 0)
    data.extend(bytes(-len(data) % 512))
    return gzip.compress(data, compresslevel=9, mtime=0)


def build(thumb=False, extra=(), first_stage=False, *, stock_disk=False, recovery_diagnostic=False,
          recovery_sd=False, sd_wait=False, panel=False, snapshot=None, camera_snapshot=False,
          iomux_snapshot=False, irq_snapshot=False):
    if irq_snapshot:
        if iomux_snapshot or not snapshot or b"parmtype=irq_pins:bool" not in snapshot.split(b"\0"):
            raise ValueError("IRQ snapshot requires its own compatible GRF module")
        iomux_snapshot = True
    if iomux_snapshot and (camera_snapshot or not snapshot or b"name=mid4x10_iomux\0" not in snapshot):
        raise ValueError("IOMUX requires the standalone GRF module")
    if not iomux_snapshot and snapshot and b"name=mid4x10_iomux\0" in snapshot:
        raise ValueError("use the IOMUX profile with the GRF module")
    if camera_snapshot and (not snapshot or b"parmtype=camera:bool\0" not in snapshot):
        raise ValueError("camera snapshot requires a camera-capable snapshot module")
    if snapshot is not None and (not sd_wait or panel or not snapshot):
        raise ValueError("the snapshot requires its own SD wait archive and module")
    if panel and not sd_wait:
        raise ValueError("the panel diagnostic requires SD wait")
    if sd_wait and (recovery_diagnostic or first_stage or stock_disk or extra):
        raise ValueError("SD wait requires the standalone diskless USB probe")
    if recovery_diagnostic and (stock_disk or first_stage or extra):
        raise ValueError("recovery diagnostic requires a standalone archive")
    if recovery_sd and not recovery_diagnostic:
        raise ValueError("recovery SD diagnostic requires recovery diagnostic PID 1")
    with tempfile.TemporaryDirectory() as tmp:
        binary = Path(tmp) / "init"
        subprocess.run(["clang", "--target=armv7a-linux-gnueabi",
                        *(["-mthumb", "-fomit-frame-pointer"] if thumb else ["-marm"]),
                        *(["-DSD_WAIT_SNAPSHOT"] if snapshot is not None else []),
                        *(["-DIRQ_SNAPSHOT"] if irq_snapshot else []),
                        *(["-DIOMUX_SNAPSHOT"] if iomux_snapshot else []),
                        *(["-DCAMERA_SNAPSHOT"] if camera_snapshot else []),
                        *(["-DSD_WAIT_PANEL"] if panel else []),
                        *(["-DSD_WAIT"] if sd_wait else []),
                        *(["-DRECOVERY_DIAGNOSTIC"] if recovery_diagnostic else []),
                        *(["-DRECOVERY_SD_DIAGNOSTIC"] if recovery_sd else []),
                        *(["-DFIRST_STAGE_TEST"] if first_stage else []),
                        *(["-DSTOCK_DISK_TEST"] if stock_disk else []),
                        *(["-DANDROID_TEST"] if extra else []),
                        "-mfloat-abi=soft", "-ffreestanding", "-fno-stack-protector",
                        "-fno-pie", "-nostdlib", "-static", "-fuse-ld=lld",
                        "-Wl,--build-id=none,-s,-z,max-page-size=4096",
                        "-Oz", "-Wall", "-Wextra", "-Werror",
                        Path(__file__).with_name("init.c"), "-o", binary], check=True)
        if snapshot is not None:
            extra = (("sys", 0o40555, b""), ("mid4x10_snapshot.ko", 0o100400, snapshot))
        if recovery_sd:
            extra = (("sys", 0o40555, b""),)
        return archive(binary.read_bytes(), extra)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--thumb", action="store_true", help="use Thumb-2 for PID 1")
    parser.add_argument("--snapshot-module", type=Path, help="build standalone diagnostic USB wait archive")
    parser.add_argument("--camera-snapshot", action="store_true", help="read AXP192 camera pins with --snapshot-module")
    parser.add_argument("--irq-snapshot", action="store_true", help="read PMIC and RTC IRQ mux and bias")
    parser.add_argument("--iomux-snapshot", action="store_true", help="read mux fields with the GRF module")
    args = parser.parse_args()
    module = args.snapshot_module.read_bytes() if args.snapshot_module else None
    try:
        payload = build(thumb=args.thumb, sd_wait=module is not None, snapshot=module,
                        camera_snapshot=args.camera_snapshot, iomux_snapshot=args.iomux_snapshot,
                        irq_snapshot=args.irq_snapshot)
    except ValueError as exc:
        parser.error(str(exc))
    with args.output.open("xb") as out:
        out.write(payload)
    print(f"ARMv7 initramfs: {len(payload)} bytes")
