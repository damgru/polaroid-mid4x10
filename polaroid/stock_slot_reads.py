"""Serve the relocated bootrk controller requests from a private SD image."""
import struct

from check_sd_parm import selection
from check_stock import BLOCK, BOOT, PAGE, RECOVERY, align, require
from qemu_external import ENTRY, INITRD, STACK
from recover_boot_regions import FW_BASE, NAMES, STARTS
from stock_relocation import BASE, DEST, NEW_GD, TOP

HEADER = 0x60300000
RECOVERY_LBA = STARTS[NAMES.index(b"recovery")]
BOOT_LBA = STARTS[NAMES.index(b"boot")]


def read_slot(vm, payload, disk, parameter, storage, kernel, initrd, *, resource=None, selector_record=False,
              recovery=False):
    from unicorn import UC_HOOK_BLOCK
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                                   UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6,
                                   UC_ARM_REG_PC, UC_ARM_REG_LR, UC_ARM_REG_SP)

    require(not recovery or (selector_record and resource is not None),
            "recovery requires SD preboot and reference resource")
    slot, capacity = (RECOVERY_LBA, RECOVERY) if recovery else (BOOT_LBA, BOOT)
    disk.seek(FW_BASE * BLOCK)
    parsed = selection(payload, disk.read(128 * BLOCK), stock=False, relocated_vm=vm,
                       sd_disk=disk if selector_record else None)
    require(parsed == (parameter, storage), "relocated SD selection differs from linked parser")
    if selector_record:
        from stock_preboot import preboot
        preboot(vm, disk, recovery=recovery)
    # Recovery calls bootrk inside preboot with a live nested stack.
    stack = vm.reg_read(UC_ARM_REG_SP) - 640 if recovery else STACK
    require(kernel and initrd and PAGE + align(len(kernel)) + align(len(initrd)) <= capacity,
            "payloads do not fit boot slot")
    kernel_lba = slot + PAGE // BLOCK
    ramdisk_lba = kernel_lba + align(len(kernel)) // BLOCK
    expected = [(slot, 4, HEADER), (kernel_lba, (len(kernel) + BLOCK - 1) // BLOCK, ENTRY),
                (ramdisk_lba, (len(initrd) + BLOCK - 1) // BLOCK, INITRD)]
    allocations = [(HEADER, 4 * BLOCK)]
    stop = 0x186a4
    if resource is not None:
        tree, target = resource
        require(40 <= len(tree) <= 0x20000 and tree[:8] == struct.pack(">II", 0xd00dfeed, len(tree)),
                "invalid reference DTB")
        second = ramdisk_lba + align(len(initrd)) // BLOCK
        count = (len(tree) + BLOCK - 1) // BLOCK
        require(second + 3 + count <= slot + capacity // BLOCK, "DTB outside boot slot")
        # A second header buffer, a two-sector index and the DTB itself.
        # The RSCE header uses a 64-byte aligned temporary on the stock stack.
        other, index = HEADER + 4096, HEADER + 8192
        allocations.extend([(other, 4 * BLOCK), (index, 2 * BLOCK), (target, count * BLOCK)])
        expected.extend([(slot, 4, other), (second, 1, (stack - 0x380 + 63) & ~63),
                         (second + 1, 2, index), (second + 3, count, target)])
        stop = 0x186d4
    reads = []
    allocated = 0
    released = False
    retry = False

    def step(cpu, pc, size, unused):
        nonlocal allocated, released, retry
        off = pc - DEST
        if off not in (0x1d1f4, 0x1c480, 0xeb2c, 0xf534, 0x1858c, 0x18698, 0x1be94, 0x1be54):
            return
        a, b, c, d = (cpu.reg_read(reg) for reg in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3))
        if off == 0x1d1f4:
            require(allocated < len(allocations) and (a, b) == (64, allocations[allocated][1]),
                    "unexpected bootrk allocation")
            result = allocations[allocated][0]
            allocated += 1
        elif off == 0x1c480:
            require(resource is not None and not released and a == index, "unexpected RSCE release")
            released = True
            result = 0
        elif off == 0xf534:
            # A failed transfer makes the stock reader reinitialize SD.
            # Model a successful controller reset without touching hardware.
            require(a == 0 and retry, "unexpected SD reset")
            retry = False
            result = 0
        elif off == 0xeb2c:
            require(a == 0 and not retry and len(reads) < len(expected) and (b, c, d) == expected[len(reads)],
                    "unexpected bootrk sector request")
            try:
                disk.seek(b * BLOCK)
                data = disk.read(c * BLOCK)
            except OSError:
                data = b""
            if len(data) != c * BLOCK:
                # Never report partial data as a successful sector transfer.
                retry = True
                result = 1
            else:
                if b == slot:
                    require(struct.unpack_from("<I", data, 8)[0] == len(kernel) and
                            struct.unpack_from("<I", data, 16)[0] == len(initrd) and
                            struct.unpack_from("<I", data, 36)[0] == PAGE, "unexpected bootrk header sizes")
                    if resource is not None:
                        length, = struct.unpack_from("<I", data, 24)
                        require(3 * BLOCK + len(tree) <= length and
                                (second - slot) * BLOCK + align(length) <= capacity,
                                "invalid bootrk resource extent")
                cpu.mem_write(d, data)
                reads.append((b, c, d))
                result = 0
        else:
            raise ValueError("stock bootrk rejected Android slot")
        cpu.reg_write(UC_ARM_REG_R0, result)
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    if selector_record:
        start_bootrk(vm, recovery=recovery)
    else:
        vm.mem_write(HEADER - 64, b"boot\0")
        vm.reg_write(UC_ARM_REG_R5, HEADER - 64)
    hook = vm.hook_add(UC_HOOK_BLOCK, step)
    try:
        vm.emu_start(DEST + 0x18508, DEST + stop, count=50000)
    finally:
        vm.hook_del(hook)
        vm.ctl_remove_cache(DEST, DEST + 0x44000)
    require(vm.reg_read(UC_ARM_REG_PC) == DEST + stop and vm.reg_read(UC_ARM_REG_SP) == stack and
            vm.reg_read(UC_ARM_REG_R4) == HEADER and allocated == len(allocations) and reads == expected,
            "incomplete bootrk read sequence")
    require(vm.mem_read(ENTRY, len(kernel)) == kernel and vm.mem_read(INITRD, len(initrd)) == initrd,
            "bootrk payload differs from verified slot")
    if resource is not None:
        descriptor = struct.unpack("<III", vm.mem_read(stack + 0x124, 12))
        require(released and descriptor == (second + 3 - FW_BASE, len(tree), target) and
                vm.reg_read(UC_ARM_REG_R6) == target, "wrong bootrk DTB descriptor")
        require(vm.mem_read(target, len(tree)) == tree, "RSCE tree differs from packed board tree")
        print(f"PASS relocated ARM loaded {len(tree)} DTB bytes from RSCE before VM edits")
    print("PASS relocated bootrk simulated SD reads (LBA, sectors):", [(b, c) for b, c, _ in reads])
    return HEADER


def start_bootrk(vm, *, recovery=False):
    """Continue the BCB call or invoke the default command without environment overrides."""
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                                   UC_ARM_REG_R5, UC_ARM_REG_R8, UC_ARM_REG_R9,
                                   UC_ARM_REG_PC, UC_ARM_REG_LR, UC_ARM_REG_SP)

    if recovery:
        require(vm.reg_read(UC_ARM_REG_PC) == DEST + 0x18474 and vm.reg_read(UC_ARM_REG_SP) == STACK - 1632,
                "missing recovery call frame")
    else:
        command = DEST + 0x3f745
        require(vm.mem_read(command, 15) == b"bootcmd=bootrk\0", "unexpected default boot command")
        argv = HEADER - 64
        vm.mem_write(argv, struct.pack("<II", command + 8, 0))
        vm.reg_write(UC_ARM_REG_SP, STACK + 640)
        vm.reg_write(UC_ARM_REG_R0, 0)
        vm.reg_write(UC_ARM_REG_R1, 0)
        vm.reg_write(UC_ARM_REG_R2, 1)
        vm.reg_write(UC_ARM_REG_R3, argv)
    stack = vm.reg_read(UC_ARM_REG_SP) - 640
    name = b"recovery\0" if recovery else b"boot\0"
    keys = []

    def getenv(cpu, address, size, data):
        key = bytes(cpu.mem_read(cpu.reg_read(UC_ARM_REG_R0), 16)).split(b"\0")[0]
        keys.append(key)
        cpu.reg_write(UC_ARM_REG_R0, 0)
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    hook = vm.hook_add(UC_HOOK_CODE, getenv, begin=DEST + 0x1ba54, end=DEST + 0x1ba54)
    try:
        vm.emu_start(DEST + 0x18474, DEST + 0x18508, count=10000)
    finally:
        vm.hook_del(hook)
        vm.ctl_remove_cache(DEST, DEST + 0x44000)
    # The loader keeps both nested stack reservations as distinct entries.
    memory = struct.pack("<4I", 1, 0, BASE, TOP - BASE)
    reserved = struct.pack("<8I", 3, 0, BASE, 56 << 20, stack - 65536, TOP - stack + 65536,
                           stack - 4096, TOP - stack + 4096)
    require(vm.mem_read(stack + 0x1c0, 160) == memory.ljust(80, b"\0") + reserved.ljust(80, b"\0"),
            "unexpected bootrk memory reservations")
    require(keys == [b"bootm_low", b"bootm_size", b"bootm_low"] and
            vm.reg_read(UC_ARM_REG_PC) == DEST + 0x18508 and vm.reg_read(UC_ARM_REG_SP) == stack and
            vm.reg_read(UC_ARM_REG_R9) == NEW_GD and vm.reg_read(UC_ARM_REG_R8) == 0 and
            vm.mem_read(vm.reg_read(UC_ARM_REG_R5), len(name)) == name, "unexpected bootrk defaults")
    print("PASS relocated bootrk:", "BCB recovery" if recovery else "default boot",
          "partition, one memory bank and three reservations")
