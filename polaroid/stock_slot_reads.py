"""Serve the relocated bootrk controller requests from a private SD image."""
import struct

from check_sd_parm import selection
from check_stock import BLOCK, BOOT, PAGE, align, require
from qemu_external import ENTRY, INITRD, STACK
from recover_boot_regions import FW_BASE, NAMES, STARTS
from stock_relocation import DEST

HEADER = 0x60300000
BOOT_LBA = STARTS[NAMES.index(b"boot")]


def read_slot(vm, payload, disk, parameter, storage, kernel, initrd):
    from unicorn import UC_HOOK_BLOCK
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                                   UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_PC, UC_ARM_REG_LR, UC_ARM_REG_SP)

    disk.seek(FW_BASE * BLOCK)
    parsed = selection(payload, disk.read(128 * BLOCK), stock=False, relocated_vm=vm)
    require(parsed == (parameter, storage), "relocated SD selection differs from linked parser")
    require(kernel and initrd and PAGE + align(len(kernel)) + align(len(initrd)) <= BOOT,
            "payloads do not fit boot slot")
    kernel_lba = BOOT_LBA + PAGE // BLOCK
    ramdisk_lba = kernel_lba + align(len(kernel)) // BLOCK
    expected = [(BOOT_LBA, 4, HEADER), (kernel_lba, (len(kernel) + BLOCK - 1) // BLOCK, ENTRY),
                (ramdisk_lba, (len(initrd) + BLOCK - 1) // BLOCK, INITRD)]
    reads = []
    allocated = False
    retry = False

    def step(cpu, pc, size, unused):
        nonlocal allocated, retry
        off = pc - DEST
        if off not in (0x1d1f4, 0xeb2c, 0xf534, 0x1858c, 0x18698):
            return
        a, b, c, d = (cpu.reg_read(reg) for reg in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3))
        if off == 0x1d1f4:
            require(not allocated and (a, b) == (64, 4 * BLOCK), "unexpected header allocation")
            allocated = True
            result = HEADER
        elif off == 0xf534:
            # A failed transfer makes the stock reader reinitialize SD.
            # Model a successful controller reset without touching hardware.
            require(a == 0 and retry, "unexpected SD reset")
            retry = False
            result = 0
        elif off == 0xeb2c:
            require(a == 0 and not retry and len(reads) < 3 and (b, c, d) == expected[len(reads)],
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
                if not reads:
                    require(struct.unpack_from("<I", data, 8)[0] == len(kernel) and
                            struct.unpack_from("<I", data, 16)[0] == len(initrd) and
                            struct.unpack_from("<I", data, 36)[0] == PAGE, "unexpected bootrk header sizes")
                cpu.mem_write(d, data)
                reads.append((b, c, d))
                result = 0
        else:
            raise ValueError("stock bootrk rejected Android slot")
        cpu.reg_write(UC_ARM_REG_R0, result)
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    # Supply the boot partition name. Execute get_disk_partition, header
    # validation, address overrides, StorageReadLba and the SD LBA bias.
    vm.mem_write(HEADER - 64, b"boot\0")
    vm.reg_write(UC_ARM_REG_R5, HEADER - 64)
    hook = vm.hook_add(UC_HOOK_BLOCK, step)
    try:
        vm.emu_start(DEST + 0x18508, DEST + 0x186a4, count=50000)
    finally:
        vm.hook_del(hook)
        vm.ctl_remove_cache(DEST, DEST + 0x44000)
    require(vm.reg_read(UC_ARM_REG_PC) == DEST + 0x186a4 and vm.reg_read(UC_ARM_REG_SP) == STACK and
            vm.reg_read(UC_ARM_REG_R4) == HEADER and allocated and reads == expected,
            "incomplete bootrk read sequence")
    require(vm.mem_read(ENTRY, len(kernel)) == kernel and vm.mem_read(INITRD, len(initrd)) == initrd,
            "bootrk payload differs from verified slot")
    print("PASS relocated bootrk simulated SD reads (LBA, sectors):", [(b, c) for b, c, _ in reads])
    return HEADER
