#!/usr/bin/env python3
"""Exercise virtual PL011 IRQ and FIQ at the relocated MiniLoader Thumb entry."""
import argparse
import os
from pathlib import Path
import struct
import subprocess

from check_rkbin import pinned
from check_stock import require
from qemu_handoff import compare, request
from qemu_stock_reset import boot_monitor, mini_snapshot, verify_mini

# QEMU virt only. SPI 1 is interrupt ID 33 on its nonsecure PL011.
UART = 0x09000000
ENTRY = 0x6300d014


def symbols(work):
    nm = os.environ.get("CROSS_COMPILE", "arm-linux-gnueabihf-") + "nm"
    output = subprocess.check_output([nm, work / "out/core/tee.elf"], text=True)
    names = (".sm_ret_to_nsec", "sm_fiq_entry", "vector_fiq_entry", "interrupt_main_handler", "gic_data")
    result = {}
    for line in output.splitlines():
        fields = line.split()
        if len(fields) == 3 and fields[2] in names:
            address = int(fields[0], 16)
            require(fields[2] not in result and 0x68400000 <= address < 0x69200000,
                    "ambiguous virtual monitor symbol")
            result[fields[2]] = address
    require(len(result) == len(names), "missing virtual monitor symbols")
    return result


def stop(sock, pc, width=4):
    point = f"1,{pc:x},{width}"
    require(request(sock, "Z" + point) == b"OK", "cannot set interrupt breakpoint")
    reply = request(sock, "c", interrupt_after=3)
    require(reply.startswith((b"T05", b"S05")), "interrupt breakpoint not reached")
    regs = struct.unpack("<17I", bytes.fromhex(request(sock, "g").decode()))
    require(regs[15] == pc, "wrong interrupt PC")
    require(request(sock, "z" + point) == b"OK", "cannot clear interrupt breakpoint")
    return regs


def check_resume(before, after, literal):
    # The only nonsecure instruction between stops is LDR r5, [pc, #192].
    require(len(before) == 17 and before[16] & 255 == 0xb3, "wrong Thumb entry state")
    expected = list(before)
    expected[5] = literal
    expected[15] = ENTRY + 2
    require(before[15] == ENTRY and tuple(expected) == after, "incorrect MiniLoader resume state")


def observe(sock, image, sym, fiq):
    def read(address):
        data = request(sock, f"m{address:x},4")
        require(len(data) == 8, "virtual register unavailable")
        return struct.unpack("<I", bytes.fromhex(data.decode()))[0]

    def write(address, value):
        data = struct.pack("<I", value).hex()
        require(request(sock, f"M{address:x},4:{data}") == b"OK", "virtual register write failed")

    # Stop at the monitor's MCR to SCR, before its exception return.
    ret = sym[".sm_ret_to_nsec"] + 20
    regs = stop(sock, ret)
    compare(sock, ret, bytes.fromhex("110f01ee"))
    require(regs[16] & 31 == 0x16 and regs[0] == 5, "expected SCR.NS and SCR.FIQ without SCR.FW")
    cpu, dist = read(sym["gic_data"]), read(sym["gic_data"] + 4)
    require((cpu, dist) == (0x6b010000, 0x6b000000) and read(cpu) == 11 and read(dist) == 3,
            "unexpected virtual GIC configuration")
    group, enable, priority = dist + 0x84, dist + 0x104, dist + 0x420
    require(read(group) == 0xffffffff and read(enable) == 0 and read(priority) == 0,
            "virtual UART interrupt already configured")
    if fiq:
        write(group, 0xfffffffd)
    write(priority, 0x1000 if fiq else 0x9000)
    write(cpu + 4, 0xf0)
    write(enable, 2)
    require(read(enable) == 2 and bool(read(group) & 2) != fiq, "wrong virtual interrupt group")

    before = mini_snapshot(sock, image)
    compare(sock, ENTRY, bytes.fromhex("304d"))
    literal = read(ENTRY + 4 + 192)
    write(UART + 0x38, 32)
    write(UART, 65)
    require(read(UART + 0x40) == 32, "missing PL011 TX interrupt")
    if fiq:
        regs = stop(sock, sym["sm_fiq_entry"])
        require(regs[16] & 255 == 0xd6 and regs[14] == ENTRY + 4, "wrong monitor FIQ return link")
        regs = stop(sock, sym["sm_fiq_entry"] + 24)
        require(regs[1] == 5 and regs[14] == ENTRY, "unexpected interrupted SCR or resume PC")
        stop(sock, sym["vector_fiq_entry"])
        handler = sym["interrupt_main_handler"]
        regs = stop(sock, handler + 14, 2)
        compare(sock, handler + 8, bytes.fromhex("dc68c4f30901"))
        require(regs[1] == 33 and read(dist + 0x304) == 2, "wrong acknowledged interrupt")
        regs = stop(sock, ret)
        require(regs[0] == 5 and read(enable) == 0 and read(dist + 0x304) == 0,
                "unhandled FIQ was not masked and deactivated")
    after = stop(sock, ENTRY + 2, 2)
    check_resume(before, after, literal)
    if not fiq:
        require(read(0x08000204) == 2 and read(0x08010018) == 33, "masked IRQ did not remain pending")


def check_console(secure, fiq):
    errors = [line for line in secure.splitlines() if line.startswith("E/TC:")]
    require((len(errors) == 1 and errors[0].endswith("Mask unhandled interrupt (null):33"))
            if fiq else not errors, "unexpected monitor interrupt report")


def run(work, qemu, inputs):
    image = pinned(inputs, "rk312xminiloaderall.bin")
    sym = symbols(work)
    for fiq in (False, True):
        def verify(trace, secure):
            verify_mini(trace, secure)
            check_console(secure, fiq)

        boot_monitor(work, image, lambda sock: observe(sock, image, sym, fiq), verify,
                     qemu=qemu.resolve(), vectors=True)
        print("PASS OP-TEE masked unhandled FIQ 33 and resumed Thumb" if fiq else
              "PASS IRQ 33 remained pending at MiniLoader Thumb entry")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("work", "qemu", "inputs"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    run(args.work, args.qemu, args.inputs)
