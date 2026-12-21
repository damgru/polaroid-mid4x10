"""Replay the private relocated loader's preboot decision on a diagnostic SD image."""
import struct

from check_stock import BLOCK, require
from qemu_external import STACK
from recover_boot_regions import NAMES, STARTS
from stock_relocation import DEST

# The legacy misc command begins one 16 KiB page into the partition.
MISC = STARTS[NAMES.index(b"misc")] + 32
PMU, USB, ADC = 0x100a0000, 0x10180000, 0x2006c000


def preboot(vm, disk, *, reboot=0, sample=1023, vbus=False, recovery=False):
    from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
    from unicorn.arm_const import (UC_ARM_REG_R0 as R0, UC_ARM_REG_R1 as R1, UC_ARM_REG_R2 as R2,
                                   UC_ARM_REG_R3 as R3, UC_ARM_REG_PC as PC, UC_ARM_REG_LR as LR,
                                   UC_ARM_REG_SP as SP)

    def put(address, value):
        vm.mem_write(address, struct.pack("<I", value))

    def word(address):
        return struct.unpack("<I", vm.mem_read(address, 4))[0]

    # Keep the actual driver pointer, partition descriptors and mode left
    # by StorageInit and load_disk_partitions. No synthetic driver state.
    driver = word(DEST + 0x83e80)
    require(word(driver) == 0x40000 and word(DEST + 0x83788) == 1, "expected normal SD selection")
    require(vm.reg_read(SP) == STACK, "unexpected preboot stack")
    for page in (PMU, USB, ADC):
        vm.mem_map(page, 4096)
    put(PMU + 0x38, reboot)
    put(USB, int(vbus) << 19)
    path, samples, reads, phy = [], [], [], []

    def grf(cpu, access, addr, size, value, unused):
        require((access, addr, size, cpu.reg_read(PC)) ==
                (UC_MEM_READ, 0x2000817c, 4, DEST + 0x2881c) and not phy and not word(addr) & 1,
                "unexpected preboot GRF access")
        phy.append(addr)

    # Skip fastboot setup, serial prints, ADC delays and display/power checks.
    skipped = (0x18318, 0x1be94, 0x2219c, 0x2b5b4, 0xbb08, 0x230d4, 0x230ac, 0xba6c)
    stops = (0xba70, 0xbec8, 0xbab4, 0x19754, 0x18474, 0xa4ac, 0x107c0)
    expected = (0xbb74, 0x10b1c, 0xbca0, 0xc0b0, 0xa3d8, 0xa430, 0xa4dc, 0xa5d8)

    def step(cpu, pc, size, unused):
        offset = pc - DEST
        if recovery and offset == 0x18474:
            cpu.emu_stop()
            return
        if offset in stops:
            raise ValueError(f"unexpected alternate boot route at {offset:#x}")
        if offset in expected:
            path.append(offset)
            return
        if offset == 0x86fc:
            state = word(ADC + 8)
            require(state in (0, 0x2a), "unexpected ADC channel")
            if state:
                samples.append(sample)
                put(ADC, sample)
                put(ADC + 8, state | 0x40)
        elif offset == 0xeb2c:
            device, lba, count, address = (cpu.reg_read(reg) for reg in (R0, R1, R2, R3))
            require(not reads and (device, lba, count) == (0, MISC, 3) and
                    STACK - 2048 <= address <= STACK - count * BLOCK, "unexpected misc transfer")
            disk.seek(lba * BLOCK)
            data = disk.read(count * BLOCK)
            require(len(data) == count * BLOCK, "short misc transfer")
            reads.append(data)
            cpu.mem_write(address, data)
        elif offset not in skipped:
            return
        cpu.reg_write(R0, 0)
        cpu.reg_write(PC, cpu.reg_read(LR))

    hook = vm.hook_add(UC_HOOK_CODE, step)
    phy_hook = vm.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, grf, begin=0x20008000, end=0x20008fff)
    try:
        # Initialize the three key descriptors before the power key probe.
        vm.emu_start(DEST + 0xb8f0, DEST + 0xb9a4, count=100)
        require(vm.reg_read(PC) == DEST + 0xb9a4, "incomplete key initialization")
        vm.reg_write(SP, STACK)
        done = DEST + 0x44000
        vm.reg_write(LR, done)
        vm.emu_start(DEST + 0xbf50, done, count=5000)
        require(phy and len(samples) == 30, "unexpected preboot inputs")
        if recovery:
            require(vm.reg_read(PC) == DEST + 0x18474 and vm.reg_read(LR) == DEST + 0xa494 and
                    tuple(path) == expected[:-2], "expected recovery bootrk call")
            require(reads == [b"boot-recovery".ljust(3 * BLOCK, b"\0")], "unexpected recovery BCB")
            argv = vm.reg_read(R3)
            require(vm.reg_read(SP) == STACK - 1632 and argv == STACK - 1632 and
                    (vm.reg_read(R0), vm.reg_read(R1), vm.reg_read(R2)) == (0, 0, 2) and
                    vm.mem_read(word(argv), 7) == b"bootrk\0" and
                    vm.mem_read(word(argv + 4), 9) == b"recovery\0", "wrong recovery arguments")
        else:
            require(vm.reg_read(PC) == done and vm.reg_read(SP) == STACK and
                    tuple(path) == expected, "unexpected preboot decision")
            require(reads == [bytes(3 * BLOCK)], "expected blank diagnostic misc command")
        require(word(DEST + 0x83e80) == driver and word(DEST + 0x83788) == 1,
                "preboot changed SD selection")
    finally:
        vm.hook_del(hook)
        vm.hook_del(phy_hook)
        vm.ctl_remove_cache(DEST, DEST + 0x44000)
        for page in (PMU, USB, ADC):
            vm.mem_unmap(page, 4096)
    if recovery:
        print(f"PASS relocated SD preboot: recovery command from LBA {MISC}")
        return
    print(f"PASS relocated SD preboot: idle keys and blank misc at LBA {MISC}, no recovery request")
