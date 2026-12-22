"""RK3126 MiniLoader 2.25 ARM startup and storage selection, simulated I/O only."""
import os
import stat

from check_rkbin import pinned
from check_sd_selector import checked_loader, headers
from check_stock import read_local, require
from recover_boot_regions import FW_BASE, SLOT, STARTS

BASE = 0x63001000 - 0x3bc
NAND, EMMC, SD = 0x6300ff5c, 0x6300ffa0, 0x6300ffe4


def startup(inputs, *, ddr_record=None):
    """Begin with the vendor executable in initialized DRAM, after ROM and DDR."""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM
    from unicorn.arm_const import (UC_CPU_ARM_CORTEX_A7, UC_ARM_REG_CP_REG,
                                   UC_ARM_REG_CPSR, UC_ARM_REG_PC, UC_ARM_REG_SP)

    image = pinned(inputs, "rk312xminiloaderall.bin")
    cpu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_A7)
    cpu.mem_map(0x60000000, SLOT)
    cpu.mem_map(0x10080000, 4096)
    cpu.mem_map(0x63000000, 0x300000)
    if ddr_record is not None:
        from stock_relocation import PARAMS
        require(len(ddr_record) == 24, "unexpected DDR bank record length")
        cpu.mem_map(PARAMS, 4096)
        cpu.mem_write(PARAMS, ddr_record)
    cpu.mem_write(0x60000000, image)
    target = BASE + 0xc3d0
    cpu.emu_start(0x60000000, target, count=80000)
    require(cpu.reg_read(UC_ARM_REG_PC) == target and cpu.reg_read(UC_ARM_REG_CPSR) & 255 == 0xf3
            and cpu.reg_read(UC_ARM_REG_SP) == 0x632b4014, "unexpected MiniLoader Thumb entry")
    require(cpu.reg_read(UC_ARM_REG_CP_REG, (15, 0, 0, 12, 0, 0, 0)) == 0x10080000
            and cpu.mem_read(0x10080000, 224) == image[0x2dc:0x3bc], "wrong MiniLoader vectors")
    require(cpu.mem_read(0x63001000, 0xf0bc) == image[0x3bc:0xf478],
            "MiniLoader relocation mismatch")
    return cpu


class EmmcTimeout:
    """Let the pinned port-2 routine run, with only synthetic MMIO responses."""

    def __init__(self, cpu, fault):
        from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE

        self.fault = fault
        self.commands = []
        self.status = 0
        self.polls = 0
        self.return_pc = None
        self.pages = (0x10139000, 0x1013a000, 0x1021c000, 0x20000000, 0x20008000)
        for page in self.pages:
            cpu.mem_map(page, 4096)
        self.trace = cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, self.access,
                                  begin=0x1021c000, end=0x1021cfff)

    def access(self, cpu, access, address, size, value, _):
        from unicorn import UC_MEM_WRITE

        offset = address - 0x1021c000
        require(size == 4 and offset < 0x200, "unexpected eMMC controller access")
        if access == UC_MEM_WRITE:
            if offset == 0x2c:
                self.commands.append(value)
                # CMD_DONE, plus response timeout for commands expecting a reply.
                if self.fault == "response" and not value & (1 << 21):
                    self.status = 4 | (0x100 if value & (1 << 6) else 0)
            elif offset == 0x44:
                self.status &= ~value
            return
        if offset == 0x44:
            cpu.mem_write(address, self.status.to_bytes(4, "little"))
        elif offset in (0, 0x2c):
            current = int.from_bytes(cpu.mem_read(address, 4), "little")
            if offset == 0x2c and self.fault == "command":
                self.polls += 1
                return
            # Reset bits self-clear. The command start bit clears on acceptance.
            mask = 7 if offset == 0 else 1 << 31
            cpu.mem_write(address, (current & ~mask).to_bytes(4, "little"))

    def finish(self, cpu, result):
        clock = 0x80202000
        if self.fault == "command":
            require(result == 0x1000 and self.commands == [clock] and self.polls == 3004,
                    "unexpected stuck eMMC command sequence")
        else:
            # CMD0 then three attempts each at CMD8, CMD5, CMD55 and CMD1.
            requests = (0xa0002148, 0xa0002045, 0xa0002177, 0xa0002041)
            probe = [0xa0008100] + [cmd for cmd in requests for _ in range(3)]
            require(result == 0x20 and self.commands == ([clock] * 3 + probe) * 3,
                    "unexpected eMMC response timeout sequence")
        cpu.hook_del(self.trace)
        for page in self.pages:
            cpu.mem_unmap(page, 4096)


def replay(inputs, record, *, emmc=True, sd_error=None, emmc_error=False, emmc_fault=None, tail=bytes(8192),
           card=None, overlay=None, failed=0, stored=False, transfer=False, on_reset=None,
           ddr_record=None):
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import (UC_ARM_REG_R0 as R0, UC_ARM_REG_R1 as R1,
                                   UC_ARM_REG_R2 as R2, UC_ARM_REG_R3 as R3,
                                   UC_ARM_REG_PC as PC, UC_ARM_REG_SP as SP,
                                   UC_ARM_REG_LR as LR)

    require(not (stored and overlay is not None), "cannot overlay a populated card")
    require(on_reset is None or transfer, "reset callback requires transfer")
    scan = stored or overlay is not None
    require(not scan or card is not None, "missing card for MiniLoader scan")
    require(0 <= failed <= 4, "invalid copy failure count")
    if transfer:
        require(stored and failed < 4, "transfer needs a readable stored copy")
        card.seek(STARTS[0] * 512)
        partition = card.read(4 * SLOT)
        expected_code = checked_loader(partition)
    require(emmc_fault in (None, "command", "response"), "unknown MiniLoader eMMC fault")
    require(emmc_fault is None or (emmc and not emmc_error), "conflicting eMMC fault models")
    cpu = startup(inputs, ddr_record=ddr_record)
    controller = EmmcTimeout(cpu, emmc_fault) if emmc_fault else None
    if transfer or controller:
        cpu.mem_map(0x20044000, 4096)
    if transfer:
        # Unprovisioned virtual efuse controller and a 24 MHz downcounter.
        # No physical fuse values or live peripherals are used.
        cpu.mem_map(0x20090000, 4096)
        saved = cpu.mem_read(0x60000010, 504)
    # The U-Boot destination still contains the original MiniLoader on failure.
    before = cpu.mem_read(0x60000000, 328604) if scan else None
    stop = 0x632ff000
    reads = []
    probes = []
    attempts = []
    slots = []

    def word(address):
        return int.from_bytes(cpu.mem_read(address, 4), "little")

    def hook(vm, address, size, context):
        offset = address - BASE
        port = vm.reg_read(R0)
        result = 0
        if controller and address == controller.return_pc:
            controller.finish(vm, port)
            controller.return_pc = None
            return
        if (transfer or controller) and offset == 0xc4a:
            # Accelerate only the port-2 waits. Keep transfer timing intact.
            step = 24000 if controller and controller.return_pc else 24
            ticks = (word(0x20044008) - step) & 0xffffffff
            vm.mem_write(0x20044008, ticks.to_bytes(4, "little"))
            return
        if controller and controller.return_pc and offset == 0x3c00:
            # Execute the lower command dispatcher during eMMC init only.
            return
        if offset == 0x9838:  # no NAND on this board
            probes.append("nand")
            result = 1
        elif offset == 0x3f34:  # controller initialization
            probes.append(port)
            if port == 2 and controller:
                controller.return_pc = vm.reg_read(LR) & ~1
                return
            result = int((port == 2 and not emmc) or (port == 0 and sd_error == "init"))
        elif offset == 0x3ae8:  # sector read
            sector, count, buf = (vm.reg_read(r) for r in (R1, R2, R3))
            if sector >= 16384:
                require(port == 0, "unexpected medium for U-Boot read")
                require(count in (4, 642), "unexpected U-Boot sector count")
                if count == 642:
                    require(buf == 0x60000000, "wrong U-Boot destination")
                slots.append(sector)
                require(card is not None, "missing SD backing")
                start = (sector - 16384) * 512
                if count == 642 and start < failed * SLOT:
                    vm.reg_write(R0, 1)
                    vm.reg_write(PC, vm.reg_read(LR))
                    return
                if overlay is not None:
                    data = overlay[start:start + count * 512]
                else:
                    card.seek(sector * 512)
                    data = card.read(count * 512)
                require(len(data) == count * 512, "short MiniLoader read")
                if transfer:
                    require(data == partition[start:start + len(data)], "changed SD transfer input")
                vm.mem_write(buf, data)
                vm.reg_write(R0, 0)
                vm.reg_write(PC, vm.reg_read(LR))
                return
            reads.append((port, sector, count))
            require((sector, count) in [(64, 4), (8064, 16)], "unexpected probe read")
            result = int(port == 0 and sector == sd_error)
            if port == 2 and sector == 64 and emmc_error:
                result = 1
            if not result:
                data = record if port == 0 and sector == 64 else bytes(count * 512)
                if port == 0 and sector == 8064:
                    data = tail
                require(len(data) == count * 512, "short MiniLoader read")
                vm.mem_write(buf, data)
        elif offset == 0x46bc and not transfer:  # simulate return to caller without booting
            attempts.append(word(0x63010028))
            result = 0xffffffff
        elif offset == 0x4720 and not scan:
            raise ValueError("unexpected LOADER header on diagnostic card")
        elif offset == 0x3b70:
            raise ValueError("unexpected storage write")
        elif offset not in (0x3c00, 0xcac, 0xce0, 0x8e0, 0xb9be, 0x87e):
            return
        vm.reg_write(R0, result)
        vm.reg_write(PC, vm.reg_read(LR))

    trace = cpu.hook_add(UC_HOOK_CODE, hook)
    if transfer:
        # Keep the vendor startup stack and caller-owned descriptor.
        # Execute flag initialization, then resume after board setup in
        # normal boot mode (no forced download request).
        cpu.emu_start(BASE + 0xc3d1, BASE + 0xc3da, count=10)
        require(cpu.reg_read(PC) == BASE + 0xc3da and (word(0x63010038) & 255) == 0,
                "unexpected MiniLoader startup flag")
        cpu.emu_start(BASE + 0xc41f, BASE + 0x46bc, count=500000 if controller else 20000)
        require(cpu.reg_read(PC) == BASE + 0x46bc and cpu.reg_read(LR) == BASE + 0xc449
                and cpu.reg_read(SP) == 0x632b4014, "missing normal MiniLoader boot call")
        require(word(0x63000000) == 0x6301003c and word(0x63010040) == 4,
                "missing MiniLoader SD handoff")
    else:
        # Resume in the storage routine, omitting platform setup after Thumb entry.
        for offset in (0xc370, 0xc310):
            cpu.reg_write(LR, stop | 1)
            cpu.emu_start(BASE + offset + 1, stop, count=500000 if controller else 10000)
            require(cpu.reg_read(PC) == stop, "storage call did not return")
            if offset == 0xc370:
                require(cpu.reg_read(R0) == 0, "storage init failed")
    require(probes == ["nand", 2, 0], "unexpected probe order")
    if controller:
        require(controller.return_pc is None and not word(EMMC + 4)
                and all(port == 0 for port, _, _ in reads), "unexpected eMMC fallback")
    chosen = word(0x63010028)
    kind = word(0x63010040) if transfer else cpu.reg_read(R0)
    if card is not None:
        if scan:
            require((chosen, kind, word(SD + 4)) == (SD, 4, 1), "MiniLoader did not select SD")
        # Stop before payload validation or execution. Retry failed sector reads.
        end = BASE + (0x474e if scan and failed < 4 else 0x4716)
        if not transfer:
            cpu.reg_write(SP, stop - 8192)
        # For the transfer test include the vendor prologue that saves
        # the 504-byte parameter area before overwriting the old code.
        start = cpu.reg_read(PC) | 1 if transfer else BASE + 0x46e3
        cpu.emu_start(start, end, count=200000)
        require(cpu.reg_read(PC) == end, "wrong scan exit")
        if scan:
            expected = []
            for i in range(4):
                start = 16384 + i * 2048
                expected.append(start)
                if i == failed:
                    expected.append(start + 4)
                    break
                expected.extend([start + 4] * 3 + [start + 1024])
            require(slots == expected, "wrong U-Boot copy or retry sequence")
            after = cpu.mem_read(0x60000000, len(before))
            if failed == 4:
                require(after == before, "failed reads changed U-Boot destination")
                return None
            if transfer:
                require(after == expected_code, "unexpected U-Boot before transfer")
                cpu.hook_del(trace)
                transfer_to_reset(cpu, end, hook, after, saved)
                if on_reset is not None:
                    on_reset(cpu, bytes(after))
            return bytes(after)
        require(slots == list(range(16384, 24576, 1024)), "incomplete empty scan")
    cpu.emu_start(BASE + 0xc445, BASE + 0xc462, count=100)
    require(cpu.reg_read(PC) == BASE + 0xc462, "unexpected retry exit")
    require(attempts == ([SD, EMMC] if chosen == SD else [chosen]), "wrong fallback")
    return (chosen, kind, word(EMMC + 4), word(SD + 4), reads)


def transfer_to_reset(cpu, end, hook, payload, saved):
    """Continue the vendor image check and stop before board initialization."""
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R8,
                                   UC_ARM_REG_PC, UC_ARM_REG_LR, UC_ARM_REG_SP, UC_ARM_REG_CPSR)
    from qemu_stock_reset import RESET_PATH

    entry = 0x60000000
    # MiniLoader originally ran at this address. Evict its translations.
    cpu.ctl_remove_cache(entry, entry + SLOT)
    for offset in (0xc4a, 0xcac):  # timer read and console only
        cpu.hook_add(UC_HOOK_CODE, hook, begin=BASE + offset, end=BASE + offset)
    cpu.emu_start(end | 1, entry, count=10000000)
    reg = cpu.reg_read
    require(reg(UC_ARM_REG_PC) == entry and reg(UC_ARM_REG_LR) == BASE + 0x47a7
            and reg(UC_ARM_REG_R0) == 0 and reg(UC_ARM_REG_R1) == entry
            and reg(UC_ARM_REG_CPSR) & 0xff == 0xd3, "wrong MiniLoader ARM transfer")
    actual = cpu.mem_read(entry, len(payload))
    require(actual == payload[:16] + saved + payload[520:], "wrong U-Boot parameters")

    # Drop the translated stop at entry before starting the reset vector.
    cpu.ctl_remove_cache(entry, entry + SLOT)
    cpu.mem_map(0x67ff0000, 0x10000)
    steps = []
    trace = cpu.hook_add(UC_HOOK_CODE, lambda vm, pc, size, ctx: steps.append(pc - entry))
    cpu.emu_start(entry, entry + 0xf08, count=100)
    cpu.hook_del(trace)
    require(tuple(steps) == RESET_PATH and reg(UC_ARM_REG_PC) == entry + 0xf08,
            "unexpected U-Boot reset path")
    require(reg(UC_ARM_REG_R8) == 0x67ffff28 and reg(UC_ARM_REG_SP) == 0x67ffff20
            and reg(UC_ARM_REG_LR) == entry + 0x77c
            and int.from_bytes(cpu.mem_read(0x67ffff24, 4), "little") == entry + 0x534,
            "wrong U-Boot board setup stack")


def populate_uboot(disk, selector, inputs, *, idblock=None):
    """Populate U-Boot and optionally the SD boot block in a new private file."""
    require(stat.S_ISREG(os.fstat(disk.fileno()).st_mode), "expected regular diagnostic file")
    partition = read_local(selector, 4 * SLOT)
    expected = checked_loader(partition)
    disk.seek(64 * 512)
    record = disk.read(2048)
    require(record == headers()[2], "expected SD boot selector")
    disk.seek(8064 * 512)
    tail = disk.read(8192)
    require(tail == bytes(8192), "unexpected SD metadata")
    start = STARTS[0] * 512
    require(start + len(partition) == STARTS[1] * 512, "U-Boot extent mismatch")
    disk.seek(start)
    require(disk.read(len(partition)) == bytes(len(partition)), "occupied U-Boot extent")
    pinned(inputs, "rk312xminiloaderall.bin")
    if idblock is not None:
        from sd_idblock import verify, verify_record
        verify(idblock)
        prefix_size = (FW_BASE - 64) * 512
        disk.seek(64 * 512)
        require(disk.read(prefix_size) == record.ljust(prefix_size, b"\0"), "occupied SD boot area")
        disk.seek(64 * 512)
        require(disk.write(idblock) == len(idblock), "short SD ID block write")
        disk.seek(64 * 512)
        record = disk.read(2048)
        verify_record(disk, record)
        print("PASS normal-mode SD ID block at sector 64 with DDR and MiniLoader payloads")
    disk.seek(start)
    require(disk.write(partition) == len(partition), "short U-Boot write")
    disk.seek(start)
    require(disk.read(len(partition)) == partition, "U-Boot readback failed")
    return expected


def replay_stored(disk, inputs, expected, *, on_reset=None, on_fallback=None):
    """Read the final media again after any GPT relocation, before ARM startup."""
    require(stat.S_ISREG(os.fstat(disk.fileno()).st_mode), "expected regular diagnostic file")
    disk.seek(64 * 512)
    record = disk.read(2048)
    if on_fallback is not None or record != headers()[2]:
        from sd_idblock import verify_record
        verify_record(disk, record)
    disk.seek(8064 * 512)
    tail = disk.read(8192)
    require(tail == bytes(8192), "unexpected final SD metadata")
    for failed in range(5):
        payload = replay(inputs, record, tail=tail, card=disk, stored=True, failed=failed,
                         transfer=failed < 4, on_reset=on_reset if failed == 0 else None)
        require(payload == (expected if failed < 4 else None), "wrong SD payload")
        if failed == 0:
            first = payload
    if on_fallback is not None:
        payload = replay(inputs, record, tail=tail, card=disk, stored=True, failed=3,
                         transfer=True, emmc_fault="response", on_reset=on_fallback)
        require(payload == expected, "wrong fallback payload")
        print("PASS MiniLoader eMMC response timeout and fourth SD copy reached U-Boot")
    print("PASS MiniLoader SD reads, ARM transfer and reset from four U-Boot copies and exhausted retry path")
    return first


def store_uboot(disk, selector, inputs, *, idblock=None, on_reset=None):
    expected = populate_uboot(disk, selector, inputs, idblock=idblock)
    return replay_stored(disk, inputs, expected, on_reset=on_reset)
