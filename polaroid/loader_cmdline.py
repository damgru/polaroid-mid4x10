"""Private, in-memory PARM conversion and ARM normal SD boot arguments."""
import struct

from check_sd_selector import BASE
from check_stock import require
from recover_boot_regions import check_layout, checked_payload, rockchip_crc

LEGACY = b"initrd=0x62000000,0x00800000"
OEM = (b"console=ttyFIQ0 androidboot.baseband=N/A androidboot.selinux=permissive "
       b"androidboot.hardware=rk30board androidboot.console=ttyFIQ0 init=/init ")


def command(record, *, original):
    require(len(record) == 4096, "invalid PARM size")
    payload = checked_payload(record, b"PARM")
    check_layout(payload)
    line, = [line[8:] for line in payload.splitlines() if line.startswith(b"CMDLINE:")]
    table = line.split()[-1]
    require(table.startswith(b"mtdparts=rk29xxnand:") and
            line == (OEM if original else b"") + LEGACY + b" " + table and len(line) < 1024,
            "unsupported PARM command line")
    return line


def android_record(record):
    """Retain the loader's rd geometry and table. Android settings come from XBC."""
    line = command(record, original=True)
    data = checked_payload(record, b"PARM")
    edited = b"".join(b"CMDLINE:" + part[8 + len(OEM):] if part.startswith(b"CMDLINE:") else part
                      for part in data.splitlines(keepends=True))
    result = (struct.pack("<4sI", b"PARM", len(edited)) + edited +
              struct.pack("<I", rockchip_crc(edited))).ljust(4096, b"\0")
    require(command(result, original=False) == line[len(OEM):], "bad Android SD parameter record")
    return result


def sd_arguments(vm, line, ramdisk, size, stack, gd, *, storage=None, code=BASE, scratch=None, selected=False):
    """Run bootrk from the normal boot branch up to setenv, stopping before hardware access."""
    from unicorn import UC_PROT_READ, UC_PROT_WRITE
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R6, UC_ARM_REG_R7,
                                   UC_ARM_REG_R8, UC_ARM_REG_R11, UC_ARM_REG_PC, UC_ARM_REG_SP)
    require(0 < len(line) < 1024 and all(32 <= x < 127 for x in line), "invalid loader input")
    rw = UC_PROT_READ | UC_PROT_WRITE
    # Linked data and BSS, no executable scratch memory.
    vm.mem_protect(code + 0x4a000, 0x11000, rw)
    vm.mem_protect(code + 0x83000, 4096, rw)
    vm.mem_protect(code + 0xa5000, 4096, rw)

    # Replay only the driver fields and SD status observed in normal boot.
    # Older SD callers model the same controller 0 and BOOT_FROM_SD0 pair.
    driver, mode = storage if storage is not None else (0x00040000, 1)
    require((driver == 0x00040000 and mode == 1) or
            (driver == 0x00020002 and mode in (0, 1, 2) and line.startswith(OEM)),
            "unexpected normal boot storage state")
    medium = b"storagemedia=sd" if driver == 0x00040000 else b"storagemedia=emmc"
    # The linked harness uses spare global data. In the actual relocated
    # descriptor those words are live stack pointers, so use separate space.
    driver_data = gd + 64 if scratch is None else scratch
    if selected:
        active, = struct.unpack("<I", vm.mem_read(code + 0x83e80, 4))
        require(active == code + 0x45db0 and vm.mem_read(active, 8) == struct.pack("<II", driver, 1)
                and vm.mem_read(code + 0x83788, 4) == struct.pack("<I", mode)
                and vm.mem_read(code + 0x4aaa4, len(line) + 1) == line + b"\0",
                "lost relocated SD selection")
    else:
        vm.mem_write(code + 0x4aaa4, line + b"\0")
        vm.mem_write(code + 0x83e80, struct.pack("<I", driver_data))
        vm.mem_write(driver_data, struct.pack("<I", driver))
        vm.mem_write(code + 0x83788, struct.pack("<I", mode))
        vm.mem_write(gd + 0x20, struct.pack("<I", 0x9dc00000))
    vm.mem_write(driver_data + 4, b"\xff" * 4)
    vm.reg_write(UC_ARM_REG_R6, driver_data + 4)
    vm.reg_write(UC_ARM_REG_R7, size)
    vm.reg_write(UC_ARM_REG_R8, 0)
    vm.reg_write(UC_ARM_REG_R11, ramdisk)
    vm.reg_write(UC_ARM_REG_R0, 1)  # boot name differs from recovery
    vm.emu_start(code + 0x189c0, code + 0x18b04, timeout=2_000_000, count=2_000_000)
    require(vm.reg_read(UC_ARM_REG_PC) == code + 0x18b04 and vm.reg_read(UC_ARM_REG_SP) == stack and
            vm.mem_read(vm.reg_read(UC_ARM_REG_R0), 9) == b"bootargs\0" and
            vm.reg_read(UC_ARM_REG_R1) == code + 0xa59a8, "incomplete ARM argument builder")
    result = bytes(vm.mem_read(code + 0xa59a8, 1024)).split(b"\0")[0]
    expected = [word for word in line.split() if word != LEGACY]
    words = result.split()
    require(len(result) < 1023 and words[:-3] == expected and
            words[-3:-1] == [medium, b"uboot_logo=0x02000000@0x9dc00000"] and
            words[-1].startswith(b"loader.timestamp="), "unexpected ARM storage arguments")
    return result.decode("ascii")
