#!/usr/bin/env python3
"""Observe the unmodified system.img handoff on a disposable QEMU SD snapshot."""
import argparse
import os
from pathlib import Path
import struct
import subprocess
import tempfile

from check_space import expanded_size
from check_stock import read_local, require
from ram.sd_card import MIB, copy_sparse
from ram.smoke import run_guest
from ram.system_disk import hwsim_options, input_modules
from sd_boot import pack_card, stock_layout, verify_full_ram, virtual_tree


def raw_system(image, tmp):
    size = expanded_size(image)
    require(size <= 2 << 30, "image exceeds the Polaroid system slot")
    raw = image
    with image.open("rb") as source:
        magic, _, _, _, _, block, blocks, chunks, _ = struct.unpack("<I4H4I", source.read(28))
        if magic == 0xed26ff3a:
            # Check input and output bounds before passing a local build to AOSP libsparse.
            length = image.stat().st_size
            require(chunks <= blocks + 1, "unexpected sparse chunk count")
            for _ in range(chunks):
                header = source.read(12)
                require(len(header) == 12, "short sparse chunk header")
                kind, _, count, total = struct.unpack("<HHII", header)
                require(count <= blocks, "sparse chunk exceeds system extent")
                data = {0xcac1: count * block, 0xcac2: 4, 0xcac3: 0, 0xcac4: 4}.get(kind)
                require(data is not None and total == 12 + data and (count == 0) == (kind == 0xcac4),
                        "invalid sparse chunk")
                require(source.seek(data, 1) <= length, "short sparse payload")
                blocks -= count
            require(not blocks and source.tell() == length, "inconsistent sparse length")
            raw = tmp / "expanded.raw"
            with raw.open("xb"):
                pass
            subprocess.run(["simg2img", image.resolve(), raw], check=True)
            require(raw.stat().st_size == size, "unexpected simg2img output size")
    with raw.open("rb") as source:
        source.seek(1024 + 56)
        require(source.read(2) == b"\x53\xef", "expected an ext4 system image")
    subprocess.run(["e2fsck", "-fn", raw.resolve()], check=True, stdout=subprocess.PIPE,
                   stderr=subprocess.STDOUT)
    print(f"Checked {size} bytes of ext4 system with e2fsck")
    return raw


STAGES = (
    b"init first stage started!",
    b"found via partition UUID",
    b"EXT4-fs (mmcblk0p2): mounted filesystem ",
    b"__mount(source=/dev/block/by-name/system,target=/system,type=ext4)=0: Success",
    b"Switching root to '/system'",
    b"Loading SELinux policy",
    b"policy capability functionfs_seclabel=1",
    b"init second stage started!",
    b"ueventd: ueventd started!",
)


def check_metadata(log):
    switch = log.find(b"Switching root to '/system'")
    mount = log.find(b"__mount(source=/dev/block/by-name/mid4x10-meta,target=/metadata,type=ext4)=0: Success")
    kernel = log.find(b"EXT4-fs (mmcblk0p4): mounted filesystem")
    require(0 <= kernel < mount < switch < log.find(b"Loading SELinux policy")
            and b" r/w " in log[kernel:mount].split(b"\n", 1)[0], "missing writable external metadata")
    require(b'Failed to create "/metadata/apex/config/mount_before_data"' not in log,
            "APEX metadata unavailable")


def check_handoff(log):
    verify_full_ram(log)
    require(b"smp: Brought up 1 node, 4 CPUs" in log, "missing secondary CPUs")
    pos = 0
    for stage in STAGES:
        start = log.find(stage, pos)
        require(start >= 0, f"missing stage: {stage.decode()}")
        pos = start + len(stage)
        if stage.startswith(b"EXT4-fs"):
            require(b" ro " in log[pos:].split(b"\n", 1)[0], "system was not read-only")
    # Stopping vold during a requested reboot also emits reboot_on_failure.
    before_shutdown = log.partition(b"Got shutdown_command 'reboot' Calling HandlePowerctlMessage()")[0]
    require(b"has 'reboot_on_failure' option and failed" not in before_shutdown,
            "guest service triggered a failure reboot")
    for error in (b"Kernel panic", b"InitFatalReboot", b"First stage mount skipped",
                  b"permissive=1", b"avc: denied", b"avc:  denied", b"CANNOT LINK EXECUTABLE",
                  b"received SIGSEGV", b"received SIGABRT",
                  b"reboot,bpfloader-failed",
                  b"__vm_enough_memory:"):
        require(error not in log, f"guest error: {error.decode()}")


def private_log(path):
    require(not path.resolve().is_relative_to(Path(__file__).resolve().parents[1]),
            "keep VM outputs outside the repository")
    return os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600), "w+b")


def save_data(guest, destination, offset, size):
    require(guest.is_file() and not guest.is_symlink() and 0 < offset < offset + size <= guest.stat().st_size,
            "invalid guest data extent")
    with guest.open("rb") as source, private_log(destination) as output:
        source.seek(offset)
        output.truncate(size)
        copy_sparse(source, output, size)


def check_sensor_source(log, modules, pose=5):
    options = dict((name, data) for name, _, data in modules)["lib/modules/modules.options"]
    prefix = b"options mid4x10_input_test "
    params = [line[len(prefix):] for line in options.splitlines() if line.startswith(prefix)]
    require(type(pose) is int and 1 <= pose <= 6 and len(params) == 1
            and params[0].count(b"pose=") == 1 and params[0].endswith(b" pose=%d" % pose),
            "missing or unexpected fixed virtual pose")
    path = b"/lib/modules/mid4x10_input_test.ko"
    load = b"Loading module " + path + b" with args '"
    done = b"Loaded kernel module " + path
    require(log.count(load) == log.count(done) == 1 and
            0 <= log.find(load + params[0] + b"'") < log.find(done) < log.find(b"init: Switching root"),
            "missing or misordered first-stage virtual input module")


def check_hwsim(log, *, long_probe=False, slow_guest=False):
    switch = log.find(b"init: Switching root")
    names = (b"ccm", b"libarc4", b"mac80211", b"mac80211_hwsim")
    offsets = [log.find(b"Loaded kernel module /lib/modules/" + name + b".ko") for name in names]
    request = log.find(b"Loading module /lib/modules/mac80211_hwsim.ko with args 'radios=2'")
    timing = hwsim_options(long_probe, slow_guest)
    if timing:
        prefix = b"Loading module /lib/modules/mac80211.ko with args '"
        option = prefix + timing.encode() + b"'"
        require(log.count(prefix) == 1 and offsets[1] < log.find(option) < offsets[2],
                "missing diagnostic probe interval before mac80211 load")
    require(0 <= offsets[0] < request < offsets[3] < switch and 0 <= offsets[1] < offsets[2] < request,
            "missing or misordered simulated Wi-Fi modules before switch_root")


def check_rng(log):
    core = log.find(b"Loaded kernel module /lib/modules/rng-core.ko")
    rng = log.find(b"Loaded kernel module /lib/modules/virtio-rng.ko")
    require(0 <= core < rng < log.find(b"init: Switching root"),
            "missing first-stage virtual RNG modules")
    start = b"init: ... started service 'prng_seeder' has pid "
    require(log.count(start) == 1 and log.find(start) > log.find(b"init: Switching root"),
            "missing or repeated prng_seeder startup")
    require(not any(marker in log for marker in (
        b"prng_seeder: Hanging forever", b"prng_seeder: launch terminated",
        b"Service 'prng_seeder' (pid: ", b"Service 'prng_seeder' (pid ")),
        "prng_seeder failed or exited")


def check_usb_dummy(log):
    loaded = log.find(b"Loaded kernel module /lib/modules/dummy_hcd.ko")
    require(0 <= loaded < log.find(b"init: Switching root"),
            "missing first-stage virtual USB controller")


def check_vhci(log):
    loaded = log.find(b"Loaded kernel module /lib/modules/hci_vhci.ko")
    require(0 <= loaded < log.find(b"init: Switching root"),
            "missing first-stage Bluetooth VHCI module")


def check_loopback(log):
    timer = log.find(b"Loaded kernel module /lib/modules/snd-timer.ko")
    loop = log.find(b"Loaded kernel module /lib/modules/snd-aloop.ko")
    require(0 <= timer < loop < log.find(b"init: Switching root"),
            "missing first-stage ALSA timer or loopback module")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("build", "product", "stock_dtb", "boot", "recovery", "stock_layout", "log"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--bootconfig", action="store_true", help="discover the SD card via the initrd bootconfig")
    parser.add_argument("--virtio-rng", action="store_true", help="provide a virtual entropy device to prng_seeder")
    parser.add_argument("--usb-dummy", action="store_true",
                        help="QEMU only: connect a guest-local virtual USB host and gadget")
    parser.add_argument("--bluetooth-vhci", action="store_true", help="load the VM Bluetooth transport only")
    parser.add_argument("--touch-source", type=Path, metavar="FIRMWARE",
                        help="QEMU only: arm one host-triggered Silead gesture using verified firmware")
    parser.add_argument("--sensor-source", action="store_true",
                        help="load the QEMU input test module at accelerometer pose 5 by default")
    parser.add_argument("--sensor-pose", type=int, choices=range(1, 7),
                        help="select one fixed orientation for --sensor-source")
    timing = parser.add_mutually_exclusive_group()
    timing.add_argument("--hwsim-slow-guest", action="store_true",
                        help="diagnostic only: allow 50 beacon intervals and 15000 ms for hwsim probes")
    timing.add_argument("--hwsim-long-probe", action="store_true",
                        help="diagnostic only: allow 3000 ms for mac80211 probes on the slow hwsim VM")
    parser.add_argument("--wifi-hwsim", action="store_true", help="load two virtual radios on the VM kernel")
    parser.add_argument("--audio-loopback", action="store_true",
                        help="load an ALSA loopback card at index 0 in the VM ramdisk")
    parser.add_argument("--metadata", action="store_true", help="add the dedicated 64 MiB external metadata volume")
    parser.add_argument("--image", type=Path, help="override PRODUCT/system.img")
    parser.add_argument("--save-data", type=Path, help="save private guest /data on QEMU exit, before checks")
    parser.add_argument("--save-timeout-data", type=Path,
                        help="separate private output for an unclean /data snapshot on timeout only")
    parser.add_argument("--timeout", type=int, default=180, help="maximum guest runtime in seconds")
    parser.set_defaults(data_mib=4096, full_ram=True)
    args = parser.parse_args()
    if args.hwsim_slow_guest and not args.wifi_hwsim:
        parser.error("--hwsim-slow-guest requires --wifi-hwsim")
    if args.hwsim_long_probe and not args.wifi_hwsim:
        parser.error("--hwsim-long-probe requires --wifi-hwsim")
    if args.sensor_pose is not None and not args.sensor_source:
        parser.error("--sensor-pose requires --sensor-source")
    require(args.timeout > 0, "expected positive timeout")
    paths = [path.resolve() for path in (args.log, args.save_data, args.save_timeout_data) if path]
    require(len(paths) == len(set(paths)), "expected distinct VM output paths")
    with tempfile.TemporaryDirectory() as directory:
        tmp = Path(directory)
        raw = raw_system(args.image or args.product / "system.img", tmp)
        modules = input_modules(args.build, stream=args.sensor_source, sensor_pose=args.sensor_pose,
                                audio_loopback=args.audio_loopback,
                                touch=args.touch_source, touch_once=bool(args.touch_source),
                                hwsim_long_probe=args.hwsim_long_probe, hwsim_slow_guest=args.hwsim_slow_guest,
                                wifi_hwsim=args.wifi_hwsim, bluetooth_vhci=args.bluetooth_vhci,
                                virtio_rng=args.virtio_rng, usb_dummy=args.usb_dummy)
        card, kernel, payload, cmdline = pack_card(args, tmp, raw, modules)
        inspect = interrupted = None
        if args.save_data or args.save_timeout_data:
            # Trust only the original checked layout, never a guest-written partition table.
            layout = stock_layout(read_local(args.stock_layout, 4096))

            def export_to(destination):
                def export(original, guest):
                    save_data(guest, destination, layout.data, args.data_mib * MIB)
                return export

            if args.save_data:
                inspect = export_to(args.save_data)
            if args.save_timeout_data:
                interrupted = export_to(args.save_timeout_data)

        with private_log(args.log) as capture:
            log = run_guest(kernel, payload, 1024, cmdline, system_disk=card, cpus=4, sd=True,
                            dtb=virtual_tree(tmp / "virt.dtb"), timeout=args.timeout, capture=capture,
                            inspect_card=inspect, inspect_timeout=interrupted, virtio_rng=args.virtio_rng,
                            touch_once=bool(args.touch_source))
        if args.touch_source:
            from check_touch_probe import fixture
            require(fixture(log), "missing host-triggered Silead replay")
        if args.virtio_rng:
            check_rng(log)
        if args.usb_dummy:
            check_usb_dummy(log)
        if args.bluetooth_vhci:
            check_vhci(log)
        if args.sensor_source:
            check_sensor_source(log, modules, args.sensor_pose or 5)
        if args.wifi_hwsim:
            check_hwsim(log, long_probe=args.hwsim_long_probe, slow_guest=args.hwsim_slow_guest)
        if args.audio_loopback:
            check_loopback(log)
        if args.bootconfig:
            require(b"Load bootconfig:" in log, "kernel did not load SD bootconfig")
        if args.metadata:
            check_metadata(log)
        check_handoff(log)
        print("Read-only SD handoff reached second-stage init and ueventd. Framework boot is unverified.")


if __name__ == "__main__":
    main()
