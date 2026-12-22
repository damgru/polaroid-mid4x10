"""Private, read-only PARM compatibility test with a pinned ARM U-Boot in Unicorn."""
import hashlib
import struct

from check_sd_selector import BASE, BUILD, CONTROLLER_CODE, headers, storage_registers
from check_stock import read_local, require
from recover_boot_regions import BLOCK, FW_BASE, NAMES, STARTS, check_prefix
from loader_cmdline import command

GET_PARAM, CHECK_PARAM, CHECK_CRC, PARSE_PARAM = 0x8be0, 0x8b60, 0x6194, 0x8c70
BOOT_INFO = 0x4aa74
# Only normal storage selection, read, parameter handling and associated library routines.
CODE = CONTROLLER_CODE + ((0x13970, 0x13980), (0x10b98, 0x10bdc),
        (0x109a0, 0x10a14), (0x10a80, 0x10a90), (0x10b1c, 0x10b50), (0xfa68, 0xfa74),
        (0xf534, 0xf660), (0xf810, 0xf878), (0xf98c, 0xf9a8), (0x1077c, 0x107bc),
        (0x8814, 0x9408), (0x6194, 0x61e8), (0x2af18, 0x2c300))


def emmc_windows(backup, samples):
    """Prepare read-only physical sector windows and independent logical RockUSB samples."""
    prefix = read_local(backup / "mmcblk0.raw", STARTS[0] * BLOCK)
    check_prefix(prefix, read_local(samples / "sample-0", 4096))
    windows = {64: prefix[64 * BLOCK:68 * BLOCK], FW_BASE: prefix[FW_BASE * BLOCK:(FW_BASE + 128) * BLOCK]}
    references = {}
    for name in (b"boot", b"recovery"):
        idx = NAMES.index(name)
        path = backup / f"mmcblk0p{idx + 1}.raw"
        require(path.is_file() and path.stat().st_size == (STARTS[idx + 1] - STARTS[idx]) * BLOCK,
                "expected complete local partition capture")
        with path.open("rb") as stream:
            windows[STARTS[idx]] = stream.read(4096)
        sample = read_local(samples / f"sample-{STARTS[idx] - FW_BASE}", 4096)
        require(len(sample) == 4096 and sample.startswith(b"ANDROID!"), "invalid RockUSB header sample")
        references[name] = sample
    return windows, references


def probe(payload, sectors, *, stock=True, emmc=None):
    """Return parsed CMDLINE. Without either input stop after the no-card selection."""
    return selection(payload, sectors, stock=stock, emmc=emmc)[0]


def selection(payload, sectors, *, stock=True, emmc=None, failed_sectors=None, gpt_window=None,
              relocated_vm=None, sd_disk=None, fifo=("reset", "reset"), emmc_images=None):
    """Return parsed CMDLINE and the actual driver word and SD mode for bootrk replay."""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_BLOCK, UC_PROT_READ, UC_PROT_WRITE, UC_PROT_EXEC
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                                   UC_ARM_REG_SP, UC_ARM_REG_PC, UC_ARM_REG_LR)
    REGS = UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3
    require(hashlib.sha256(payload).hexdigest() == BUILD, "unsupported loader")
    boot_sd = sectors is not None
    require(emmc is None or (not boot_sd and stock), "eMMC control needs absent SD and stock PARM")
    if emmc_images is not None:
        require(emmc is not None and set(emmc_images) == {b"boot", b"recovery"},
                "eMMC fallback needs both image references")
    failed = failed_sectors is not None
    require(not failed or (emmc is not None and type(failed_sectors) is int and 0 <= failed_sectors <= 4),
            "failed SD control requires eMMC and 0 to 4 sectors")
    # A regular data card answers the controller successfully. The selector
    # sees only the four sectors at LBA 64, outside the primary GPT entries.
    data_card = gpt_window is not None
    require(not data_card or (emmc is not None and not failed and isinstance(gpt_window, bytes)
                              and gpt_window == bytes(4 * BLOCK)), "expected blank GPT selector window and eMMC")
    prefix = [(0, 64, 4)] if failed or data_card else []
    device = 0 if boot_sd else 2
    if sd_disk is not None:
        require(boot_sd and not stock and emmc is None, "stored selector needs Android SD")
        position = sd_disk.tell()
        size = sd_disk.seek(0, 2)
        sd_disk.seek(position)
        require(size % BLOCK == 0 and FW_BASE < size // BLOCK <= 0xffffffff, "invalid SD capacity")
        sd_sectors = size // BLOCK
        windows, references = {}, {}
    elif emmc is None:
        windows = {64: headers()[2 if boot_sd else 0], FW_BASE: sectors}
        references = {}
    else:
        windows, references = emmc_windows(*emmc)
        sectors = windows[FW_BASE]
    if sectors is not None:
        require(len(sectors) == 128 * BLOCK, "expected 128 PARM sectors")
        expected = command(sectors[:4096], original=stock)
    if relocated_vm is None:
        vm = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        rw = UC_PROT_READ | UC_PROT_WRITE
        vm.mem_map(BASE, 0x45000, UC_PROT_READ | UC_PROT_EXEC)
        vm.mem_map(BASE + 0x45000, 0x13b000, rw)
        vm.mem_map(0x20008000, 4096, rw)  # Simulated GRF
        vm.mem_write(BASE, payload)
        code, stack, buf = BASE, BASE + 0xff000, BASE + 0x100000
    else:
        from stock_relocation import DEST
        from qemu_external import STACK
        require(boot_sd and not stock, "relocated storage requires Android SD")
        vm, code, stack, buf = relocated_vm, DEST, STACK, BASE + 0x200000
    stop = code + 0x44000
    vm.reg_write(UC_ARM_REG_SP, stack)
    reads, phases, events, devices = [], [], [], []

    present = bool(boot_sd or prefix)
    statuses, sd_tags = [], []
    request = (0, buf, 128)

    def word(off):
        return struct.unpack("<I", vm.mem_read(code + off, 4))[0]

    def step(v, address, length, _):
        off = address - code
        if off in (GET_PARAM, CHECK_PARAM, CHECK_CRC, PARSE_PARAM):
            phases.append(off)
        if off == 0x1077c:
            require(tuple(v.reg_read(r) for r in REGS[:3]) == request, "wrong logical read request")
        if off in (0x10ba0, 0x13978):
            statuses.append(v.reg_read(UC_ARM_REG_R0))
        if off == 0xf4ac:
            devices.append(v.reg_read(UC_ARM_REG_R0))
        if any(lo <= off < hi for lo, hi in CODE):
            return
        a, b, c, d = (v.reg_read(r) for r in REGS)
        result = 0
        if off == 0xf3b8:  # Successful interrupt setup.
            require(a in (0, 2), "unknown MMC controller")
            result = 1
        elif off == 0xecdc and a == 0:
            host, = struct.unpack("<I", v.mem_read(b, 4))
            require(host == devices[-1], "wrong MMC probe")
            result = int(host == 0 and not present)
        elif off == 0xecdc and a == 7 and sd_disk is not None:
            # The pinned controller query returns the physical sector count
            # in the second word of the SD host request.
            require(bytes(v.mem_read(b, 8)) == bytes(8), "unexpected SD capacity query")
            v.mem_write(b + 4, struct.pack("<I", sd_sectors))
        elif off == 0xeb2c:  # SD/MMC controller read
            reads.append((a, b, c))
            if sd_disk is not None:
                # Read both transfers at the time the stock driver requests them.
                require(a == 0 and ((b, c) == (64, 4) or (b - FW_BASE, d, c) == request),
                        "unexpected stored SD read")
                sd_disk.seek(b * BLOCK)
                data = sd_disk.read(c * BLOCK)
                if b == 64:
                    if data != headers()[2]:
                        from sd_idblock import verify_record
                        verify_record(sd_disk, data)
                else:
                    require(data == sectors, "SD parameter window changed")
                v.mem_write(d, data)
            elif data_card and a == 0:
                require(reads == prefix, "unexpected data card read")
                v.mem_write(d, gpt_window)
            elif failed and a == 0:
                require(reads == prefix, "unexpected SD read after failure")
                v.mem_write(d, headers()[2][:failed_sectors * BLOCK].ljust(c * BLOCK, b"\0"))
                result = 1
            else:
                require(a == device, "unexpected media identification")
                if (b, c) == (64, 4):
                    v.mem_write(d, windows[64])
                else:
                    require((b - FW_BASE, d, c) == request, "unexpected physical read geometry")
                    data = windows.get(b)
                    require(data is not None and len(data) == c * BLOCK, "missing sector window")
                    v.mem_write(d, data)
            if (a, b, c) == (0, 64, 4):
                sd_tags.append(bytes(v.mem_read(d, 4)))
        elif off == 0x1d1f4:  # memalign
            require((a, b) == (64, 524288), "unexpected allocation")
            result = buf
            events.append("alloc")
        elif off == 0x1c480:  # free
            require(a == buf, "unexpected release")
            events.append("free")
        elif off not in (0xecdc, 0xea84, 0xead4, 0x10970, 0x1be94):  # Capacity, host setup, flash info, console.
            raise ValueError(f"unexpected call during PARM test at {off:#x}")
        v.reg_write(UC_ARM_REG_R0, result)
        v.reg_write(UC_ARM_REG_PC, v.reg_read(UC_ARM_REG_LR))

    hook = vm.hook_add(UC_HOOK_BLOCK, step)

    def call(off, *args):
        for r, value in zip(REGS, args):
            vm.reg_write(r, value)
        vm.reg_write(UC_ARM_REG_LR, stop)
        vm.emu_start(code + off, stop, timeout=3000000, count=1500000)
        require(vm.reg_read(UC_ARM_REG_PC) == stop and vm.reg_read(UC_ARM_REG_SP) == stack,
                "incomplete loader call")
        return vm.reg_read(UC_ARM_REG_R0)

    with storage_registers(vm, code, fifo) as verify:
        require(call(0x13970) == 0 and statuses == [0, 0], "storage initialization failed")
        require(len(sd_tags) == int(present), "unexpected SD identification reads")
        verify(present, not boot_sd, False, sd_tags[0] if present else b"", word(0x83788))
    require(call(0x10b1c) == 0, "unexpected update mode")
    state = word(word(0x83e80) - code), word(0x83788)
    if not boot_sd:
        mode = 0 if not failed_sectors else (2 if failed_sectors == 1 else 1)
        require(call(0x10a80) == 2 and devices == [0, 2] and state[1] == mode
                and reads == prefix + [(2, 64, 4)] and not phases and not events, "eMMC fallback control")
        if emmc is None:
            print("absent SD: simulated eMMC selected. Stopped before PARM.")
            return None, state
    else:
        require(call(0x10a80) == 4 and devices == [0] and word(0x83788) == 1, "expected normal SD")
    if sd_disk is not None:
        # Ask the original ARM getter for its firmware-relative capacity.
        usable = call(0xf98c, 0)
        require(usable == sd_sectors - FW_BASE, "wrong U-Boot logical SD capacity")
        print(f"PASS U-Boot SD sectors: physical {sd_sectors}, firmware-relative {usable}")
    require(call(0x9374) == 0, "load_disk_partitions failed")
    require(reads == prefix + [(device, 64, 4), (device, FW_BASE, 128)], "unexpected sector reads")
    require(events == ["alloc", "free"], "scratch mismatch")
    require(phases == [GET_PARAM, CHECK_PARAM, CHECK_CRC, PARSE_PARAM], "missing loader phase")
    line = bytes(vm.mem_read(code + BOOT_INFO + 0x30, 1024)).split(b"\0")[0]
    require(line == expected, "unexpected parsed CMDLINE")
    require(word(BOOT_INFO + 0x10070) == len(NAMES), "partition count")
    if emmc_images is not None:
        scratch = BASE + 0x200000
        vm.mem_map(scratch, 32 << 20, rw)
    for idx, name in enumerate(NAMES):
        key = buf + 0x80000 - 128
        vm.mem_write(key, name + b"\0")
        part = call(0x9320, key)  # get_disk_partition
        require(part == code + BOOT_INFO + 0x10074 + 80 * idx, "partition lookup")
        start, size = struct.unpack("<II", vm.mem_read(part, 8))
        require(start + FW_BASE == STARTS[idx], "partition LBA")
        if idx + 1 < len(NAMES):
            require(size == STARTS[idx + 1] - STARTS[idx], "fixed partition size")
        if name in references:
            # Use StorageReadLba with the parser's logical LBA. Never execute a partition.
            request = (start, BASE + 0xb0000, 4096 // BLOCK)
            require(call(0x1077c, *request) == 0, "eMMC header read failed")
            require(bytes(vm.mem_read(request[1], 4096)) == references[name], "RockUSB header mismatch")
            if emmc_images is not None:
                image = emmc_images[name]
                require(4096 < len(image) <= min(size * BLOCK, 32 << 20) and
                        len(image) % BLOCK == 0 and image.startswith(references[name]),
                        "invalid eMMC image reference")
                raw = read_local(emmc[0] / f"mmcblk0p{idx + 1}.raw", size * BLOCK)
                require(len(raw) == size * BLOCK, "short eMMC capture")
                windows[STARTS[idx]] = raw[:len(image)]
                request = (start, scratch, len(image) // BLOCK)
                require(call(0x1077c, *request) == 0, "eMMC image read failed")
                require(vm.mem_read(scratch, len(image)) == image, "eMMC image mismatch")
    if emmc is not None:
        expected_reads = []
        for name, sector in ((b"boot", 90112), (b"recovery", 114688)):
            expected_reads.append((2, sector, 8))
            if emmc_images is not None:
                expected_reads.append((2, sector, len(emmc_images[name]) // BLOCK))
        require(reads[len(prefix) + 2:] == expected_reads, "wrong eMMC reads")
        status = "failed SD:" if failed else "absent SD:"
        print("GPT data SD:" if data_card else status,
              "simulated eMMC PARM parsed, boot and recovery headers matched RockUSB samples.")
        return line, state
    vm.hook_del(hook)
    vm.ctl_remove_cache(code, code + 0x44000)
    print("stock" if stock else "android", "normal SD: LBA 8192 count 128, CRC+parser passed,"
          " CMDLINE matched, 13 starts and 12 fixed sizes verified")
    return line, state
