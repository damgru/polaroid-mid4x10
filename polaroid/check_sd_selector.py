#!/usr/bin/env python3
"""Exercise the stock U-Boot media selector in an isolated ARM emulator, with synthetic media."""
import argparse
from contextlib import contextmanager
import hashlib
from pathlib import Path
import struct

from check_stock import read_local, require
from recover_boot_regions import BLOCK, FW_BASE, HEADER, SLOT, check_slot

BASE = 0x60000000
# Addresses refer only to this December 2015 build. Refuse other code.
BUILD = "b2fc84ed5aac267e3936d66efebee4c0327ccfbd8eab7fad85bb34f13d3ddc36"
MEDIA = {0: "SD", 2: "eMMC"}


def load(path):
    return checked_loader(read_local(path, 4 * SLOT))


def checked_loader(data):
    require(len(data) == 4 * SLOT, "expected a complete U-Boot partition")
    slot = data[:SLOT]
    require(data == slot * 4, "expected the four matching locally recovered slots")
    check_slot(slot)
    size, = struct.unpack_from("<I", slot, 20)
    payload = slot[HEADER:HEADER+size]
    require(hashlib.sha256(payload).hexdigest() == BUILD, "unsupported storage routines")
    return payload


CONTROLLER_CODE = ((0xf4ac, 0xf534), (0x87c0, 0x87d0), (0x1b68, 0x1d4c),
                   (0xd90c, 0xd924), (0xd2f0, 0xd35c))


@contextmanager
def storage_registers(cpu, code, fifo):
    """Observe the same storage callback before and after ARM relocation."""
    from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
    from unicorn.arm_const import UC_ARM_REG_R0

    grf, hosts, resets, returns = [], [], [], []
    controllers = (0x10214000, 0x1021c000)
    require(len(fifo) == 2 and all(state in ("empty", "reset", "stuck") for state in fifo),
            "invalid FIFO model")
    states = dict(zip(controllers, fifo))
    polls = {}

    def controller_read(vm, access, address, size, value, _):
        base = address & ~4095
        require(size == 4 and address in (base, base + 0x48), "unexpected MMC register read")
        if address == base + 0x48:
            hosts.append(base)
            polls[base] = 0
            value = 4 if states[base] == "empty" else 0
        else:
            polls[base] += 1
            # CTRL is initially clear. After a reset request, expose
            # one busy poll before completion or keep it busy.
            busy = polls[base] == 2 or (polls[base] > 2 and states[base] == "stuck")
            value = 2 if busy else 0
        vm.mem_write(address, struct.pack("<I", value))

    def controller_write(vm, access, address, size, value, _):
        require(address in states and size == 4 and value == 2, "unexpected MMC control write")
        resets.append(address)

    def register_write(vm, access, address, size, value, _):
        require(size == 4, "unexpected GRF access width")
        grf.append((address - 0x20008000, value))

    def reset_return(vm, address, size, _):
        base = hosts[-1]
        returns.append(base)
        count, result = {"empty": (0, 0), "reset": (3, 0), "stuck": (10002, 0x1000)}[states[base]]
        require((polls[base], vm.reg_read(UC_ARM_REG_R0)) == (count, result),
                "unexpected FIFO reset outcome")

    def verify(present, emmc, emmc_init_error, tag, mode):
        # Every attempt checks both DW FIFOs, including eMMC on an SD-only
        # boot. A controller initialization failure retries twice.
        attempts = (1 if present else 3) + ((3 if emmc_init_error else 1) if emmc else 0)
        require(returns == hosts == list(controllers) * attempts and
                resets == [host for host in hosts if states[host] != "empty"], "unexpected FIFO sequence")
        # GRF writes use high-half masks. PB6..7 and PC0..5 are the SD
        # group. None of these writes target the GPIO0_A3, GPIO0_D6 or GPIO1_A SDIO pins.
        expected_grf = [(0x140, 0x01000000), (0xbc, 0xf0005000), (0xc0, 0x0fff0555)]
        if present and tag != struct.pack("<I", 0xfcdc8c3b):
            expected_grf.extend([(0x140, 0x01000100), (0xc0, 0x00f000a0)])
        # The outer callback restores UART whenever the mode is zero,
        # even if the driver actually selected SD with an unknown mode.
        if mode == 0:
            expected_grf.append((0xc0, 0x00f000a0))
        require(grf == expected_grf, "unexpected storage pin selection")

    hooks, pages = [], []
    try:
        for base in controllers:
            cpu.mem_map(base, 4096)
            pages.append(base)
            for access, fn in ((UC_HOOK_MEM_READ, controller_read), (UC_HOOK_MEM_WRITE, controller_write)):
                hooks.append(cpu.hook_add(access, fn, begin=base, end=base + 4095))
        hooks.append(cpu.hook_add(UC_HOOK_MEM_WRITE, register_write, begin=0x20008000, end=0x20008fff))
        hooks.append(cpu.hook_add(UC_HOOK_CODE, reset_return, begin=code + 0xd354, end=code + 0xd354))
        yield verify
    finally:
        for hook in hooks:
            cpu.hook_del(hook)
        for base in pages:
            cpu.mem_unmap(base, 4096)


def exercise(payload, card, *, present=True, read_error=False, disk=None, expected=None, failed_sectors=0,
             emmc_init_error=False, fifo=("empty", "empty")):
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                                   UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_LR)

    require(hashlib.sha256(payload).hexdigest() == BUILD and len(card) == 4 * BLOCK,
            "unexpected emulator input")
    require(type(failed_sectors) is int and 0 <= failed_sectors <= 4 and
            (not failed_sectors or (present and read_error)), "invalid failed transfer length")
    cpu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    cpu.mem_map(BASE, 0x100000)
    cpu.mem_write(BASE, payload)
    cpu.mem_map(0x20008000, 4096)  # Simulated GRF, no hardware access.
    cpu.reg_write(UC_ARM_REG_SP, BASE + 0xff000)
    init, reads, messages = [], [], []
    status, reports = [], []
    if emmc_init_error:
        # The third driver follows a pointer supplied by an earlier stage.
        # Model a readable but unrecognized descriptor, never a real address.
        cpu.mem_map(0x63000000, 4096)
        cpu.mem_write(0x63000000, struct.pack("<I", 0x63000100))
    sentinel = BASE + 0xffff0

    def word(offset):
        return struct.unpack("<I", cpu.mem_read(BASE + offset, 4))[0]

    def step(vm, address, size, _):
        off = address - BASE
        if off == 0xfd24:
            init.append("descriptor")
        if off in (0x10ba0, 0x13978):
            status.append(vm.reg_read(UC_ARM_REG_R0))
        if (0xfd24 <= off < 0xfd78 or 0x10b98 <= off < 0x10bdc or 0x13970 <= off < 0x13980):
            return
        # StorageInit, SdmmcInit, SdmmcBootReadLBA and the read-only
        # media flag, SD mode and update predicate routines.
        if (0x10a80 <= off < 0x10a90 or 0xfa68 <= off < 0xfa74 or 0x10b1c <= off < 0x10b50):
            return
        if (0x109a0 <= off < 0x10a14 or 0xf534 <= off < 0xf660 or 0xf810 <= off < 0xf878):
            return
        a, b, c, d = (vm.reg_read(reg) for reg in
                      (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3))
        result = 0
        if off == 0xf4ac:
            init.append(MEDIA[a])
        if any(lo <= off < hi for lo, hi in CONTROLLER_CODE):
            return
        if off == 0x2b3a4:  # memset
            require(b == 0 and c in (11, 20), "unexpected clear")
            vm.mem_write(a, bytes(c))
            result = a
        elif off == 0xf3b8:  # Successful interrupt setup.
            require(a in MEDIA, "unknown interrupt source")
            result = 1
        elif off == 0xecdc and a == 0:
            device = struct.unpack("<I", vm.mem_read(b, 4))[0]
            require(MEDIA[device] == init[-1], "wrong controller probe")
            result = int((device == 0 and not present) or (device == 2 and emmc_init_error))
        elif off == 0xeb2c:  # Sector read
            reads.append((MEDIA[a], b, c))
            if b == 64 and c == 4:
                result = int(a == 0 and read_error)
                # A failed transfer can leave a prefix in the destination.
                # Model the rest as zero, independently of the return code.
                count = failed_sectors if result else (c if a == 0 else 0)
                vm.mem_write(d, card[:count * BLOCK].ljust(c * BLOCK, b"\0"))
            else:
                require(1 <= c <= 128 and d == BASE + 0xb0000, "unexpected read range")
                data = bytes(c * BLOCK)
                if disk is not None:
                    require(a == 0, "unexpected fallback during SD readback")
                    disk.seek(b * BLOCK)
                    data = disk.read(c * BLOCK)
                    require(len(data) == c * BLOCK, "short simulated SD read")
                vm.mem_write(d, data)
        elif off == 0x1be94:
            message = bytes(vm.mem_read(a, 32)).split(b"\0")[0].strip()
            if message in (b"storage init fail!", b"storage init OK!"):
                reports.append(message)
            else:
                require(message in (b"SDCard Boot.", b"SDCard Update."), "unknown mode")
                messages.append(message)
        elif off not in (0xecdc, 0xea84, 0xead4, 0x10970):  # Capacity, host setup and flash info
            raise ValueError("unexpected call outside storage selection")
        vm.reg_write(UC_ARM_REG_R0, result)
        vm.reg_write(UC_ARM_REG_PC, vm.reg_read(UC_ARM_REG_LR))

    cpu.hook_add(UC_HOOK_CODE, step)

    def call(offset, result=0):
        cpu.reg_write(UC_ARM_REG_LR, sentinel)
        cpu.emu_start(BASE + offset, sentinel, count=1100000 if "stuck" in fifo else 1500)
        require(cpu.reg_read(UC_ARM_REG_PC) == sentinel and cpu.reg_read(UC_ARM_REG_R0) == result,
                f"unexpected storage result at {offset:#x}")

    # The outer board callback always returns zero. Capture both nested
    # returns before the caller overwrites them, and check the active driver.
    with storage_registers(cpu, BASE, fifo) as verify:
        call(0x13970)
        tag = card[:4] if not read_error or failed_sectors else b""
        verify(present, "eMMC" in init, emmc_init_error, tag, word(0x83788))
    if init == ["SD", "eMMC", "descriptor"]:
        require(status == [0xffffffff, 0xffffffff] and reports == [b"storage init fail!"],
                "missing storage initialization failure")
        require(word(0x83e80) == BASE + 0x45e38 and word(0x45e38) == 0xffff
                and word(0x45e3c) == 0, "missing inactive driver")
        require(disk is None and expected is None, "no active storage for readback")
        probes = reads.copy()
        call(0x10a80, 0)
        call(0x10b1c, 0)
        require(reads == probes, "inactive media query issued a read")
        return None, init, probes, word(0x83788), messages
    require((not emmc_init_error or init == ["SD"]) and
            status == [0, 0] and reports == [b"storage init OK!"],
            "unexpected storage initialization path")
    driver = word(0x83e80) - BASE
    selected = MEDIA[word(driver) & 0xffff]
    require(word(driver + 4) == 1 and word(driver + 24) == BASE + 0xf810, "invalid selected driver")
    # Check what the next stage actually sees, independently of console
    # strings. These flags describe the driver selected by U-Boot.
    probes = reads.copy()
    call(0x10a80, {"SD": 4, "eMMC": 2}[selected])
    call(0x10b1c, int(selected == "SD" and word(0x83788) == 2))
    require(reads == probes, "media query unexpectedly accessed storage")

    def read(sector, count):
        cpu.reg_write(UC_ARM_REG_R0, word(driver) & 0xffff)
        cpu.reg_write(UC_ARM_REG_R1, sector)
        cpu.reg_write(UC_ARM_REG_R2, BASE + 0xb0000)
        cpu.reg_write(UC_ARM_REG_R3, count)
        call(0xf810)
        require(reads[-1] == (selected, FW_BASE + sector, count), "wrong firmware offset")
        return cpu.mem_read(BASE + 0xb0000, count * BLOCK)

    # A tag with a nonstandard mode leaves SD selected after UART2
    # steals DAT0/DAT1. Do not let the sector stub hide that conflict.
    if selected == "SD" and word(0x83788) == 0:
        require(disk is None and expected is None, "SD data pins restored to UART2")
        return selected, init, probes, 0, messages
    if expected is None:
        for sector in (0, 81920, 106496, 606208):
            read(sector, 1)
    else:
        require(disk is not None, "missing simulated SD backing")
        for sector, data in expected:
            require(len(data) > 0 and len(data) % BLOCK == 0, "invalid reference length")
            for pos in range(0, len(data), 128 * BLOCK):
                part = data[pos:pos + 128 * BLOCK]
                require(read(sector + pos // BLOCK, len(part) // BLOCK) == part, "SD data mismatch")
    return selected, init, probes, word(0x83788), messages


def headers():
    # Minimal selector records, without DDR code, ID block payloads or private data.
    blank = bytes(4 * BLOCK)
    record = bytearray(blank)
    struct.pack_into("<I", record, 0, 0xfcdc8c3b)
    update = bytes(record)
    struct.pack_into("<I", record, BLOCK + 104, 1)
    return blank, update, bytes(record)


def check_card(loader, disk, parameter, slot, system, *, selector_record=False):
    payload = load(loader)
    blank, _, boot = headers()
    disk.seek(64 * BLOCK)
    window = disk.read(len(blank))
    if selector_record:
        require(window == boot, "expected the complete normal SD selector record")
    else:
        require(window == blank, "test card must have a blank loader area")
        require(exercise(payload, window)[0] == "eMMC", "unexpected blank-card selection")
    result = exercise(payload, window if selector_record else boot, disk=disk,
                      expected=((0, parameter), (81920, slot), (606208, system)))
    require(result == ("SD", ["SD"], [("SD", 64, 4)], 1, [b"SDCard Boot."]), "wrong SD mode")
    print("Stock selector emulation read PARM, boot slot and system header using",
          "the stored SD record" if selector_record else "a RAM-only SD marker")


def audit(payload):
    blank, update, boot = headers()
    sd, emmc = ("SD", 64, 4), ("eMMC", 64, 4)
    unavailable = ["SD", "eMMC", "descriptor"]
    for present in (False, True):
        result = exercise(payload, blank, present=present, emmc_init_error=True)
        require(result == (None, unavailable, [sd] if present else [], 0, []),
                "unexpected driver with no usable media")
    for count in range(5):
        result = exercise(payload, boot, read_error=True, failed_sectors=count, emmc_init_error=True)
        mode, messages = (0, []) if not count else (
            (2, [b"SDCard Update."]) if count == 1 else (1, [b"SDCard Boot."]))
        require(result == (None, unavailable, [sd], mode, messages),
                f"unexpected active media after {count} transferred sectors and eMMC failure")
    for card, mode, message in ((boot, 1, b"SDCard Boot."), (update, 2, b"SDCard Update.")):
        result = exercise(payload, card, emmc_init_error=True)
        require(result == ("SD", ["SD"], [sd], mode, [message]), "working SD reached fallback")
    print("eMMC unavailable: seven inactive results despite callback success, two SD selections")
    # The selector may report a mode even when the failed SD read made
    # it choose eMMC. Check both the driver and its update predicate.
    for count in range(1, 5):
        result = exercise(payload, boot, read_error=True, failed_sectors=count)
        mode, message = (2, b"SDCard Update.") if count == 1 else (1, b"SDCard Boot.")
        require(result == ("eMMC", ["SD", "eMMC"], [sd, emmc], mode, [message]),
                f"unexpected fallback after {count} transferred sectors")
        print(f"failed read, sectors transferred={count}: eMMC, mode {mode}, update predicate false")
    for name, card, options, expected in (
        ("absent", blank, {"present": False}, ("eMMC", ["SD", "eMMC"], [emmc], 0, [])),
        ("blank", blank, {}, ("eMMC", ["SD", "eMMC"], [sd, emmc], 0, [])),
        ("read failure", boot, {"read_error": True}, ("eMMC", ["SD", "eMMC"], [sd, emmc], 0, [])),
        ("unknown", boot[:616] + struct.pack("<I", 2) + boot[620:], {}, ("SD", ["SD"], [sd], 0, [])),
        ("update", update, {}, ("SD", ["SD"], [sd], 2, [b"SDCard Update."])),
        ("boot", boot, {}, ("SD", ["SD"], [sd], 1, [b"SDCard Boot."])),
    ):
        result = exercise(payload, card, **options)
        require(result == expected, f"unexpected media result for {name}")
        detail = "UART2 restored, no readback" if name == "unknown" else "firmware offsets verified"
        print(f"{name}: {result[0]}, mode {result[3]}, {detail}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("loader", type=Path)
    audit(load(parser.parse_args().loader))
