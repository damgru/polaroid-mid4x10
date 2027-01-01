#!/usr/bin/env python3
"""Replay the RTL8723BS tests against an exact-capacity private DW radio image."""
import argparse
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

from board_sd import board_modules
from check_stock import BLOCK, BOOT, PAGE, align, read_local, require
from qemu_early import verify_slot
from ram.system_disk import first_stage
from sd_guard import guard_layout


def check_payload(slot, kernel, payload, uid):
    require(len(slot) == BOOT and slot.startswith(b"ANDROID!"), "invalid SD boot slot")
    kernel_size, _, size = struct.unpack_from("<III", slot, 8)
    start = PAGE + align(kernel_size)
    require(struct.unpack_from("<I", slot, 36)[0] == PAGE and start + size <= BOOT,
            "invalid SD boot component layout")
    verify_slot(kernel, payload, uid, slot[PAGE:PAGE + kernel_size], slot[start:start + size])


def checked_modules(card, build, product, radio, *, silead=None, power=False):
    layout = guard_layout(card)
    uid = layout["sd_uuids"][0]
    start, count = layout["sd_extents"][:2]
    sectors, remainder = divmod(card.stat().st_size, BLOCK)
    require(count * BLOCK == BOOT and not remainder, "unexpected SD boot size or card alignment")
    with card.open("rb") as stream:
        stream.seek(start * BLOCK)
        slot = stream.read(BOOT)
    modules = board_modules(build, None, radio, silead=silead, power=power)
    init = read_local(product / "ramdisk/init", 8 << 20)
    payload = first_stage(init, sd=True, metadata=True, extra=modules,
                          sd_guard_uuid=uid, sd_sectors=sectors, **layout)
    kernel = read_local(build / "arch/arm/boot/zImage", BOOT)
    check_payload(slot, kernel, payload, uid)
    # The complete compressed archive matched byte for byte. Test the stripped
    # input used to reproduce it, leaving the original build and card untouched.
    return {path: data for path, _, data in modules if path.endswith(".ko")}


def check_card(card, build, product, radio):
    return checked_modules(card, build, product, radio)["lib/modules/r8723bs.ko"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--netd", type=Path, metavar="AOSP",
                        help="also boot the matching SD kernel to test Android idle and quota events")
    parser.add_argument("--power", action="store_true", help="include board AXP192 monitor")
    parser.add_argument("--silead", type=Path, metavar="FIRMWARE",
                        help="reproduce the board-only Silead module and firmware as well")
    parser.add_argument("--wifi-worker", action="store_true",
                        help="include --wifi-drain and check command worker restart after exit")
    parser.add_argument("--wifi-drain", action="store_true",
                        help="include --wifi-reserve and replay shutdown of the command queue")
    parser.add_argument("--wifi-reserve", action="store_true",
                        help="include --wifi-opmode and require reservation before disconnect")
    parser.add_argument("--wifi-opmode", action="store_true",
                        help="include --wifi-mode and check setopmode command failures")
    parser.add_argument("--wifi-mode", action="store_true",
                        help="include rejoin and interface mode rollback on refused disconnect")
    parser.add_argument("--rejoin", action="store_true",
                        help="include disconnect checks and retry station selection after queue refusal")
    parser.add_argument("--disconnect", action="store_true",
                        help="require allocation-free direct disconnect and queued command cleanup")
    parser.add_argument("--h5-ack", action="store_true", help="include H5 and verify Bluetooth fragment replies")
    parser.add_argument("--h5-linked", action="store_true", help="include readback and replay the linked UART code")
    parser.add_argument("--h5-readback", action="store_true", help="include H5 and serdev baud fallback tests")
    parser.add_argument("--h5", action="store_true", help="also require Bluetooth H5 power and UART fixes")
    for name in ("card", "build", "product", "radio"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    if args.h5_linked:
        args.h5_readback = True
    modules = checked_modules(args.card, args.build, args.product, args.radio, silead=args.silead, power=args.power)
    eth = args.build.resolve() / "net/ethernet/eth.o"
    require(eth.is_file(), "need the full kernel output including net/ethernet/eth.o")
    print("PASS matching zImage and complete guarded radio ramdisk", flush=True)
    if args.netd:
        here = Path(__file__).resolve().parent
        subprocess.run([here / "kernel/check-rk312x.sh", "android-network", args.build], check=True)
        for flags in ([], ["--quota2"]):
            subprocess.run([sys.executable, "-B", here / "ram/idletimer.py", *flags,
                            args.netd, args.product, args.build / "arch/arm/boot/zImage"], check=True)
    with tempfile.TemporaryDirectory() as tmp:
        wifi = Path(tmp) / "r8723bs.ko"
        wifi.write_bytes(modules["lib/modules/r8723bs.ko"])
        env = dict(os.environ, WIFI_ARM_MODULE=str(wifi.resolve()), WIFI_ARM_ETH=str(eth))
        tests = ["test_wifi_resume", "test_wifi_address", "test_wifi_probe", "test_wifi_scan",
                 "test_wifi_join", "test_wifi_assoc"]
        env.pop("WIFI_REQUIRE_RESERVE", None)
        env.pop("WIFI_REQUIRE_WORKER", None)
        if args.wifi_worker:
            env["WIFI_REQUIRE_WORKER"] = "1"
        drain = args.wifi_drain or args.wifi_worker
        if drain or args.wifi_reserve:
            env["WIFI_REQUIRE_RESERVE"] = "1"
        opmode = args.wifi_opmode or args.wifi_reserve or drain
        mode = args.wifi_mode or opmode
        if args.disconnect or args.rejoin or mode:
            tests.append("test_wifi_disconnect")
        if args.rejoin or mode:
            tests.append("test_wifi_rejoin")
        if mode:
            tests.append("test_wifi_mode")
        if opmode:
            tests.append("test_wifi_opmode")
        if drain:
            tests.append("test_wifi_drain")
        env.pop("H5_TTY_OBJECT", None)
        env.pop("H5_LINKED_BUILD", None)
        if args.h5_linked:
            env["H5_LINKED_BUILD"] = str(args.build.resolve())
        if args.h5_readback:
            tty = args.build.resolve() / "drivers/tty/serdev/serdev-ttyport.o"
            require(tty.is_file(), "need serdev-ttyport.o from the same kernel build")
            env["H5_TTY_OBJECT"] = str(tty)
            tests.append("test_serdev_baud")
        if args.h5_ack:
            rtl = Path(tmp) / "btrtl.ko"
            rtl.write_bytes(modules["lib/modules/btrtl.ko"])
            env["BTRTL_ARM_OBJECT"] = str(rtl.resolve())
            tests.append("test_btrtl_ack")
        if args.h5 or args.h5_readback or args.h5_ack:
            uart = Path(tmp) / "hci_uart.ko"
            uart.write_bytes(modules["lib/modules/hci_uart.ko"])
            env.update(H5_ARM_OBJECT=str(uart.resolve()), H5_UART_CHECK="1")
            tests.append("test_h5_power")
        subprocess.run([sys.executable, "-B", "-m", "unittest", "-v", *tests],
                       cwd=Path(__file__).resolve().parent, env=env, check=True)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
