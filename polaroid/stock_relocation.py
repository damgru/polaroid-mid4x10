"""Private simulated RK3126 identification and stock loader relocation."""
import struct

from check_sd_selector import BASE
from check_stock import require
from qemu_external import INITRD, STACK
from stock_clocks import GD

TOP = 0x68000000
PARAMS = 0x62000000
DEST = 0x65949000
COPY = 0x4a640
END = 0xa6edc
NEW_GD = 0x65748a48
BOARD = NEW_GD + 216
# Skip unrelated pre-DRAM callbacks (progress, peripherals, environment,
# console) and the RAM-size print. Keep the actual reservation callbacks.
SKIP = (0x1379c, 0x9ac, 0x14dd0, 0x13770, 0x27914, 0x1c1b8, 0x2adc4, 0x930, 0x13a0c, 0x13758, 0x137f4)


def expected_image(source):
    image = bytearray(source[:COPY])
    entries = source[COPY:0x50398]
    require(len(entries) == 2987 * 8, "truncated relocation table")
    for ptr, kind in struct.iter_unpack("<II", entries):
        require(kind == 23 and BASE <= ptr <= BASE + COPY - 4 and ptr % 4 == 0,
                "unexpected ARM relative relocation")
        old, = struct.unpack_from("<I", image, ptr - BASE)
        struct.pack_into("<I", image, ptr - BASE, old + DEST - BASE)
    return image + bytes(END - COPY)


def exercise(cpu, payload, rom, *, single_bank=False, live_mini=False):
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0,
                                   UC_ARM_REG_R1, UC_ARM_REG_R9, UC_ARM_REG_SP)

    # Complete the low 128 MiB bank only. OP-TEE memory stays unmapped.
    if live_mini:
        # Keep the relocated MiniLoader, its buffers and stack intact.
        cpu.mem_map(BASE + 0x100000, 0x63000000 - BASE - 0x100000)
        cpu.mem_map(0x63300000, TOP - 0x10000 - 0x63300000)
    else:
        cpu.mem_map(BASE + 0x100000, TOP - 0x10000 - BASE - 0x100000)
    for page in (0x10103000, 0x10128000, 0x1012f000):
        cpu.mem_map(page, 4096)
    cpu.mem_write(0x10103ff0, struct.pack("<I", rom))
    record = struct.pack("<II4Q", 2, 0, BASE, 0x69400000, 0x8400000, 0x36c00000)
    if single_bank:
        record = struct.pack("<IIQQ", 1, 0, BASE, 1 << 30)
    cpu.mem_write(PARAMS, record)
    skipped = []

    def stub(uc, pc, size, data):
        skipped.append(pc - BASE)
        uc.reg_write(UC_ARM_REG_R0, 0)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    for offset in SKIP:
        cpu.hook_add(UC_HOOK_CODE, stub, begin=BASE + offset, end=BASE + offset)
    cpu.emu_start(BASE + 0x8fc, BASE + 0x5914, count=50000)
    require(tuple(skipped) == SKIP and cpu.reg_read(UC_ARM_REG_PC) == BASE + 0x5914,
            "incomplete board initialization")
    gd = cpu.mem_read(GD, 216)
    require(cpu.mem_read(NEW_GD, 216) == gd, "global data copy mismatch")
    for offset, value in ((0, BOARD), (0x20, 0x9dc00000), (0x30, TOP), (0x34, DEST),
                          (0x38, TOP - BASE), (0x3c, END), (0x44, STACK + 640),
                          (0x48, DEST - BASE), (0x4c, NEW_GD), (0x88, 0x31260000),
                          (0x8c, 0xa0000000), (0xcc, INITRD), (0xd4, 0x659f0000)):
        require(struct.unpack_from("<I", gd, offset)[0] == value, f"wrong global data at {offset:#x}")
    banks = struct.pack("<II4Q", BASE, TOP - BASE, BASE, 0x8400000, 0x69400000, 0x36c00000)
    if single_bank:
        banks = struct.pack("<IIQQ", BASE, TOP - BASE, BASE, 1 << 30) + bytes(16)
    require(cpu.mem_read(PARAMS, len(record)) == record and cpu.mem_read(BOARD + 0x48, 40) == banks,
            "unexpected relocated memory banks")
    # The successful RAM size probe stores zero at the first word of RAM.
    source = cpu.mem_read(BASE, len(payload))
    require(source == bytes(4) + payload[4:], "unexpected source change after RAM probe")
    require(cpu.reg_read(UC_ARM_REG_R0) == DEST and cpu.reg_read(UC_ARM_REG_LR) == DEST + 0x58d4,
            "unexpected copy destination or continuation")
    cpu.mem_write(DEST - 4, b"\xa5" * (END + 8))
    cpu.emu_start(BASE + 0x5914, DEST + 0x139f8, count=1000000)
    require(cpu.reg_read(UC_ARM_REG_PC) == DEST + 0x139f8 and cpu.reg_read(UC_ARM_REG_R0) == NEW_GD and
            cpu.reg_read(UC_ARM_REG_R9) == NEW_GD and cpu.reg_read(UC_ARM_REG_R1) == DEST and
            cpu.reg_read(UC_ARM_REG_SP) == STACK + 640, "wrong relocated board entry")
    guard = b"\xa5" * 4
    require(cpu.mem_read(DEST - 4, END + 8) == guard + expected_image(source) + guard,
            "unexpected relocated code, BSS or guard")
    return cpu


def linux_jump(cpu):
    """Sample the final call separately, with an already loaded image descriptor."""
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_LR,
                                   UC_ARM_REG_PC, UC_ARM_REG_SP)
    from qemu_external import ENTRY

    end = DEST + 0x139f8
    cpu.reg_write(UC_ARM_REG_LR, end)
    cpu.emu_start(DEST + 0x10be4, end, count=32)
    require(cpu.reg_read(UC_ARM_REG_PC) == end and cpu.reg_read(UC_ARM_REG_R0) == 0,
            "relocated board descriptor failed")
    calls = []

    def stub(uc, pc, size, data):
        calls.append(pc - DEST)
        if pc == DEST + 0x1ba54:
            key = uc.reg_read(UC_ARM_REG_R0)
            require(DEST <= key < DEST + COPY and uc.mem_read(key, 7) == b"machid\0",
                    "unexpected relocated environment key")
        uc.reg_write(UC_ARM_REG_R0, 0)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    # No machid override. Suppress progress, console and hardware shutdown.
    expected = [0x1ba54, 0x10d2c, 0x1be94, 0x10d2c, 0x295a0, 0x734]
    for offset in set(expected):
        cpu.hook_add(UC_HOOK_CODE, stub, begin=DEST + offset, end=DEST + offset)
    images = STACK + 0x130
    cpu.mem_write(images + 0x60, struct.pack("<I", ENTRY))
    cpu.mem_write(images + 0x6c, struct.pack("<II", 0x65600000, 79866))
    cpu.reg_write(UC_ARM_REG_SP, STACK)
    cpu.reg_write(UC_ARM_REG_R0, images)
    cpu.reg_write(UC_ARM_REG_R1, 0)
    cpu.emu_start(DEST + 0x5a94, ENTRY, count=256)
    regs = tuple(cpu.reg_read(reg) for reg in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                                              UC_ARM_REG_LR, UC_ARM_REG_PC))
    require(calls == expected and regs == (0, 3066, 0x65600000, DEST + 0x5b34, ENTRY),
            "unexpected relocated Linux jump")
    return regs
