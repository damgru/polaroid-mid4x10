#!/usr/bin/env python3
"""Exercise ARM early initrd reservation and XBC parsing and optional GIC setup in QEMU."""
import argparse
from contextlib import ExitStack
import json
from functools import partial
from pathlib import Path
import re
import struct
import subprocess
import tempfile
from uuid import UUID

from check_appended import symbols
from check_boot_memory import RAM, check_build
from check_radio import cells
from check_stock import BOOT, check_board, read_local, require
from qemu_external import ENTRY, modeled_layout
from qemu_handoff import IMAGE, compare, request, run
from ram.build import archive
from sd_boot import board_tree, pack_card, sd_bootconfig

UID = "01234567-89ab-cdef-0123-456789abcdef"
# Negative control only: model a stale initrd argument surviving firmware fixups.
STALE = (ENTRY, 8 << 20)
MIB = 1024**2
PAGE_BYTES = 4096


def rockchip_fdt(tree, before_initrd, r2, base, size):
    """Model the reference U-Boot reserve map for a packed, empty-map v17 tree."""
    require(len(tree) >= 56, "short FDT")
    magic, total, dt, strings, reserve, version, _, _, names, nodes = struct.unpack_from(">10I", tree)
    require(magic == 0xd00dfeed and version == 17 and reserve == 40 and dt == 56
            and tree[40:56] == bytes(16) and dt + nodes == strings
            and strings + names == total == len(tree), "expected packed FDT with empty reserve map")
    require(r2 % PAGE_BYTES == 0 and 56 <= before_initrd <= total and size > 0, "bad FDT layout")
    # fdt_shrink_to_minimum reserves a page-rounded blob before fdt_initrd.
    # image_setup_libfdt then increases totalsize by FDT_RAMDISK_OVERHEAD.
    span = (before_initrd + 5 * 16 + PAGE_BYTES - 1) & -PAGE_BYTES
    expanded = span + 0x80
    entries = struct.pack(">4Q", r2, span, base, size)
    require(total + len(entries) <= expanded, "FDT exceeds initrd fixup space")
    require(r2 + expanded <= base or base + size <= r2, "expanded FDT overlaps initrd")
    # Keep the original terminator, structure block and string table intact.
    result = bytearray(tree[:reserve] + entries + tree[reserve:])
    struct.pack_into(">3I", result, 4, expanded, dt + len(entries), strings + len(entries))
    return bytes(result).ljust(expanded, b"\0"), span


def regions(read, address):
    # Linux 7.3.9 ARM, !LPAE, !NUMA. One memblock_type and its region array.
    count, capacity, total, pointer, _ = struct.unpack("<5I", read(address, 20))
    require(0 < count <= capacity <= 128 and pointer >= 0xc0000000, "bad memblock type")
    result = []
    for offset in range(count):
        start, size, flags = struct.unpack("<3I", read(pointer + offset * 12, 12))
        require(0 < size <= 1024 * MIB and (not result or start >= result[-1][1]), "bad memblock region")
        result.append((start, start + size, flags))
    require(sum(end - start for start, end, _ in result) == total, "memblock total mismatch")
    return result


def page_set(ranges):
    # Disjoint byte reservations can still share the same 4 KiB page.
    return {p for start, end, _ in ranges
            for p in range(start // PAGE_BYTES, (end + PAGE_BYTES - 1) // PAGE_BYTES)}


# Rockchip loaderimage default address. Size is synthetic, not a firmware ABI.
TRUST_BASE = RAM + 132 * MIB
TRUST_SIZE = 16 * MIB


def snapshot(read, word, syms, mib, label, trust_gap=False, trust_nomap=False):
    require(not trust_nomap or (mib == 1024 and not trust_gap), "conflicting trust memory profiles")
    end = RAM + mib * MIB
    ceiling = min(end, 0x90000000)
    memory = regions(read, syms["memblock"] + 8)
    expected = [(RAM, end, 0)] if mib == 512 else [
        (RAM, 0x9dc00000, 0), (0x9dc00000, 0x9fc00000, 4), (0x9fc00000, end, 0)]
    if trust_gap:
        expected[:1] = [(RAM, TRUST_BASE, 0), (TRUST_BASE + TRUST_SIZE, expected[0][1], 0)]
    if trust_nomap:
        expected[:1] = [(RAM, TRUST_BASE, 0), (TRUST_BASE, TRUST_BASE + TRUST_SIZE, 4),
                        (TRUST_BASE + TRUST_SIZE, expected[0][1], 0)]
    require(memory == expected, f"wrong RAM map or MEMBLOCK_NOMAP window {memory} expected {expected}")
    require(word("arm_lowmem_limit") == word("max_low_pfn") * PAGE_BYTES == ceiling
            and word("max_pfn") * PAGE_BYTES == end, "unexpected low/high memory split")
    reserved = regions(read, syms["memblock"] + 28)
    require(all(RAM <= a < b <= end for a, b, _ in reserved), "reservation outside board RAM")
    blocked = page_set(reserved)
    nomap = page_set([item for item in memory if item[2] & 4])
    require(not blocked.intersection(nomap), "unexpected reservation inside no-map window")
    used = blocked | nomap
    if trust_gap:
        excluded = page_set([(TRUST_BASE, TRUST_BASE + TRUST_SIZE, 0)])
        require(not used.intersection(excluded), "Linux reservation in trust gap")
        used |= excluded
        print(f"{label}: excluded {len(excluded)} pages at {TRUST_BASE:#x}")
    low = (ceiling - RAM) // PAGE_BYTES - sum(p * PAGE_BYTES < ceiling for p in used)
    free = mib * MIB // PAGE_BYTES - len(used)
    print(f"{label}: RAM={mib}MiB no-map={len(nomap)*4}KiB "
          f"reserved={sum(b - a for a, b, _ in reserved)}B ({len(blocked)*4}KiB by page), "
          f"unreserved={free*4}KiB low={low*4}KiB high={(free-low)*4}KiB")
    return free


GIC = "/interrupt-controller@10139000"
GIC_REG = (0x10139000, 0x1000, 0x1013a000, 0x1000, 0x1013c000, 0x2000, 0x1013e000, 0x2000)


def gic_tree(path, stock, remap):
    require(cells(path, GIC, "reg") == GIC_REG, "unexpected GIC registers")
    if stock is not None:
        require(cells(stock, GIC, "reg") == GIC_REG[:4], "unexpected stock GIC registers")
    if remap:
        # Temporary DTB only. Change the distributor and CPU interface bases.
        reg = (0x08000000, 0x1000, 0x08010000, 0x1000) + GIC_REG[4:]
        subprocess.run(["fdtput", "-tu", path, GIC, "reg", *map(str, reg)], check=True)
        require(cells(path, GIC, "reg") == reg, "GIC remap failed")


def pci_tree(path):
    """Expose just slot 1 INTA of QEMU virt,highmem=off on the temporary board tree."""
    pci = "/pcie@3f000000"
    gic, = cells(path, GIC, "phandle")
    require(cells(path, GIC, "#address-cells") == (0,), "unexpected GIC interrupt map")
    subprocess.run(["fdtput", "-c", path, pci], check=True)
    for key, value in (("compatible", "pci-host-ecam-generic"), ("device_type", "pci")):
        subprocess.run(["fdtput", "-ts", path, pci, key, value], check=True)
    subprocess.run(["fdtput", path, pci, "dma-coherent"], check=True)
    # The board root uses one address cell. Reserve a small non-overlapping
    # subrange of the virt PCI MMIO window and use GIC SPI 4 without MSI.
    for key, values in {
        "#size-cells": (2,), "#address-cells": (3,), "#interrupt-cells": (1,),
        "reg": (0x3f000000, 0x1000000), "bus-range": (0, 15), "linux,pci-domain": (0,),
        "ranges": (0x2000000, 0, 0x30000000, 0x30000000, 0, 0x1000000),
        "interrupt-map-mask": (0x1800, 0, 0, 7),
        "interrupt-map": (0x800, 0, 0, 1, gic, 0, 4, 4),
    }.items():
        subprocess.run(["fdtput", "-tu", path, pci, key, *map(str, values)], check=True)


def check_gic(remap, count, mask):
    # Unmapped PCI MMIO reads as all ones on virt. Even that installs a handler!
    expected = (288, 1) if remap else (1020, 255)
    require((count, mask) == expected, f"unexpected GIC IDs={count} CPU0 mask={mask:#x}")


RATE = 24000000


def check_timer(path):
    require(cells(path, "/timer", "clock-frequency") == (RATE,) and
            cells(path, "/timer", "interrupts")[:6] == (1, 13, 0xf04, 1, 14, 0xf04),
            "unexpected ARM timer clock or physical PPIs")


def virt_sched_clock(path):
    # Only the temporary tablet-system tree. virt has no RK timer MMIO:
    # registering the second 24 MHz timer would replace ARM sched_clock
    # with a constant even though jiffies and CLOCK_MONOTONIC advance.
    node = "/timer@20044020"
    require(cells(path, node, "reg") == (0x20044020, 0x20), "unexpected RK timer registers")
    status = ["fdtget", "-ts", "-d", "okay", path, node, "status"]
    require(subprocess.check_output(status).strip() == b"okay", "expected active second RK timer")
    subprocess.run(["fdtput", "-ts", path, node, "status", "disabled"], check=True)
    require(subprocess.check_output(status).strip() == b"disabled", "RK clocksource still active")


def check_sched_clock(start, end):
    require(0 < start < end, f"scheduler clock did not advance: {start} -> {end} ns")


def virt_psci_tree(path, *, single=False, secure=False, quad=False, isolated=False):
    if isolated:
        require(secure and subprocess.check_output(
            ["fdtget", "-l", path, "/cpus"]).split() == [b"cpu@f00"], "expected isolated boot CPU")
    require(not quad or (secure and not single), "quad requires the secure SMP monitor")
    def dt(option, *args):
        subprocess.run(["fdtput", option, path, *map(str, args)], check=True)

    for i in range(1 if isolated else 4):
        old = f"/cpus/cpu@f0{i}"
        require(cells(path, old, "reg") == (0xf00 + i,), "unexpected original CPU ID")
        dt("-r", old)
    # No Rockchip-specific PMU or phandles to removed cores on virt.
    if not isolated:
        dt("-r", "/arm-pmu")
        dt("-d", "/cpus", "enable-method")
    for i in reversed(range(1 if single else 4 if quad else 2)):
        name = f"/cpus/cpu@{i}"
        dt("-c", name)
        dt("-ts", name, "device_type", "cpu")
        dt("-ts", name, "compatible", "arm,cortex-a7")
        if not single:
            dt("-ts", name, "enable-method", "psci")
        dt("-tu", name, "reg", i)
    if single:
        return  # The single-core OP-TEE monitor has no PSCI.
    dt("-c", "/psci")
    dt("-ts", "/psci", "compatible", "arm,psci-0.2")
    dt("-ts", "/psci", "method", "smc" if secure else "hvc")


def cpu_user_ns(syms, read):
    # ARM32, CONFIG_HZ_PERIODIC, !NO_HZ_COMMON (linux/kernel_stat.h):
    # CPUTIME_USER and CPUTIME_NICE are the first two u64 counters.
    offsets = struct.unpack("<2I", read(syms["__per_cpu_offset"], 8))
    require(offsets[0] != offsets[1], "shared per-CPU storage")
    totals = []
    for offset in offsets:
        address = (syms["kernel_cpustat"] + offset) & 0xffffffff
        totals.append(sum(struct.unpack("<2Q", read(address, 16))))
    return totals


def check_user_time(before, after):
    require(len(before) == len(after) == 2 and all(b > a for a, b in zip(before, after)),
            "expected Android user time on both CPUs")


def check_tick(hwirq, irq, ppi, before, after):
    require(hwirq == 30 and irq == ppi != 0, "expected nonsecure physical PPI 14")
    require((after - before) % (1 << 32) == 1, "expected one periodic tick")


INIT_PC = 0x20000


def probe_init():
    # Standalone ARM EABI /init. Stop at the branch after the getpid syscall.
    asm = """
        .syntax unified
        .arm
        .global _start
        _start:
            mov r7, #20
            svc #0
            mov r5, r0
            movw r6, #0x147
            movt r6, #0x3126
            b .
    """
    with tempfile.TemporaryDirectory() as tmp:
        binary = Path(tmp) / "init"
        subprocess.run(["clang", "--target=armv7a-linux-gnueabi", "-marm", "-nostdlib",
                        "-static", "-fuse-ld=lld", "-x", "assembler", "-", "-o", binary,
                        f"-Wl,--build-id=none,-Ttext={INIT_PC:#x},-z,max-page-size=4096"],
                       input=asm, text=True, check=True)
        return binary.read_bytes()


def check_pid1(packet):
    # QEMU ARM core registers, followed by CPSR (no legacy FPA block).
    require(len(packet) == 68, "unsupported QEMU register layout")
    regs = struct.unpack("<17I", packet)
    require(regs[15] == INIT_PC + 20 and regs[16] & 0x3f == 0x10,
            "not at the ARM user-mode marker")
    require(regs[0] == regs[5] == 1 and regs[6] == 0x31260147 and regs[7] == 20,
            "unexpected getpid result or init marker")


def android_entry(data):
    # 32-bit, little-endian ARM ET_EXEC. The product uses a Thumb entry.
    require(len(data) >= 52 and data[:7] == b"\x7fELF\1\1\1" and
            struct.unpack_from("<HH", data, 16) == (2, 40), "expected an ARM first-stage executable")
    entry, = struct.unpack_from("<I", data, 24)
    require(0x10000 < entry < 0xc0000000 and entry & 1, "unexpected Thumb entry")
    return entry - 1


MOUNTS = ((b"tmpfs", b"/dev"), (b"devpts", b"/dev/pts"), (b"proc", b"/proc"),
          (b"sysfs", b"/sys"), (b"selinuxfs", b"/sys/fs/selinux"), (b"tmpfs", b"/mnt"),
          (b"tmpfs", b"/debug_ramdisk"), (b"tmpfs", b"/second_stage_resources"))
FIRST_STAGE = (b"init: init first stage started!", b"init: Wait for boot partition returned after ",
               b"BlockDevInitializer::InitBootDevicesFromPartUuid(): boot partition not found after polling timeout.",
               b"init: Failed to create devices required for first stage mount")


def check_first_stage(log):
    require(b"First stage mount skipped" not in log and b"Kernel panic" not in log,
            "unexpected recovery or panic")
    offset = 0
    for marker in FIRST_STAGE:
        index = log.find(marker, offset)
        require(index >= 0, "missing or out-of-order Android first-stage message")
        offset = index + len(marker)
    delay = log.split(FIRST_STAGE[1], 1)[1].split(b"ms", 1)[0]
    require(delay.isdigit() and 4 <= len(delay) <= 6 and int(delay) >= 9900, "short boot partition wait")
    return int(delay)


SD_MOUNTS = ((b"/dev/block/mmcblk0p4", b"/metadata", 0x406),
             (b"/dev/block/mmcblk0p2", b"/system", 0x401))


def check_sd(log, match):
    markers = (b"mmc0: SDHCI controller on PCI [0000:00:01.0]", b"mmcblk0: p1 p2 p3 p4")
    for marker in markers:
        require(marker in log, "missing synthetic GPT card")
    found = b" found via partition UUID"
    if not match:
        require(found not in log and b"EXT4-fs (mmcblk0p" not in log, "wrong UUID accepted")
        return check_first_stage(log)
    require(not any(msg in log for msg in (*FIRST_STAGE[2:], b"Kernel panic", b"First stage mount skipped")),
            "unexpected first-stage failure")
    offset = 0
    for marker in (FIRST_STAGE[0], b"init: Boot device 3f000000.pcie/", found,
                   b"EXT4-fs (mmcblk0p4): mounted filesystem", b"EXT4-fs (mmcblk0p2): mounted filesystem"):
        index = log.find(marker, offset)
        require(index >= 0, "missing or out-of-order synthetic card evidence")
        offset = index + len(marker)


def vkms_entries(build, module):
    """Package one local QEMU-only module. Never touch the board module tree."""
    require(not module.is_symlink() and module.name == "vkms.ko", "expected a private vkms.ko")
    data = read_local(module, 2 * MIB)
    release = (build / "include/config/kernel.release").read_bytes().strip()
    require(len(data) > 52 and data[:7] == b"\x7fELF\1\1\1" and
            struct.unpack_from("<HH", data, 16) == (1, 40) and b"name=vkms\0" in data and
            b"vermagic=" + release + b" " in data and b"MID4X10 VKMS" in data,
            "wrong instrumented ARM VKMS module")
    return [("lib", 0o40755, b""), ("lib/modules", 0o40755, b""),
            ("lib/modules/vkms.ko", 0o100644, data),
            ("lib/modules/modules.dep", 0o100644, b"vkms.ko:\n"),
            ("lib/modules/modules.load", 0o100644, b"vkms.ko\n"),
            ("lib/modules/modules.options", 0o100644, b"")]


def virt_rng_tree(path):
    # QEMU virt bus 0, as exposed in the guest DT with highmem=off.
    node = "/virtio_mmio@a000000"
    subprocess.run(["fdtput", "-c", path, node], check=True)
    subprocess.run(["fdtput", "-ts", path, node, "compatible", "virtio,mmio"], check=True)
    subprocess.run(["fdtput", path, node, "dma-coherent"], check=True)
    for prop, values in (("reg", (0x0a000000, 0x200)), ("interrupts", (0, 16, 1))):
        subprocess.run(["fdtput", "-tu", path, node, prop, *map(str, values)], check=True)
        require(cells(path, node, prop) == values, "unexpected virtual RNG transport")


def guest_modules(build, vkms=None, rng=None, *, radio=None, h5=None, health=None, usb=False, builtin_rng=False,
                  pmic_state=None, camera=False):
    require(pmic_state is None or health is not None, "PMIC state requires a bus module")
    require(h5 is None or radio is not None, "H5 requires the radio fixture")
    entries = vkms_entries(build, vkms) if vkms is not None else []
    if usb:
        from ram.system_disk import input_modules
        entries.extend(input_modules(build, usb_dummy=True))
    if health is not None:
        from monitor_slot import health_modules
        # A standalone LVDS guest has neither VKMS nor virtio-rng to
        # create the parent directories before the module in newc.
        if not entries:
            entries.extend([("lib", 0o40755, b""), ("lib/modules", 0o40755, b""),
                            ("lib/modules/modules.options", 0o100644, b"")])
        entries.extend(health_modules(build, health, pmic_state=pmic_state))
    if camera:
        from monitor_slot import compact_radio_modules
        from ram.system_disk import input_modules
        modules = input_modules(build, camera_cif=True, camera_clock=True)
        entries.extend(compact_radio_modules(build, modules))
    if radio is not None:
        from monitor_slot import radio_modules
        entries.extend(radio_modules(build, radio, h5=h5))
    if rng is None:
        return merge_modules(entries)
    from ram.system_disk import input_modules
    require(rng.name == "virt-rng" and rng.is_dir() and not rng.is_symlink(),
            "expected private virt-rng directory")
    if builtin_rng:
        require(not (rng / "rng-core.ko").exists() and not (rng / "rng-core.ko").is_symlink(),
                "unexpected duplicate RNG core")
    for filename in (("virtio-rng.ko",) if builtin_rng else ("rng-core.ko", "virtio-rng.ko")):
        path = rng / filename
        require(not path.is_symlink() and path.is_file() and 52 < path.stat().st_size <= 2 * MIB,
                "expected a local ARM RNG module")
    release = (build / "include/config/kernel.release").read_bytes().strip()
    entries = input_modules(rng.parent, virtio_rng=True, builtin_rng=builtin_rng) + entries
    for path, mode, data in entries:
        if path.endswith(("rng-core.ko", "virtio-rng.ko")):
            name = Path(path).stem.replace("-", "_").encode()
            require(data[:7] == b"\x7fELF\1\1\1" and struct.unpack_from("<HH", data, 16) == (1, 40)
                    and b"name=" + name + b"\0" in data and b"vermagic=" + release + b" " in data,
                    "wrong ARM RNG module")
    return merge_modules(entries)


def merge_modules(entries):
    combined = {}
    for path, mode, data in entries:
        key = path, mode
        combined[key] = combined.get(key, b"") + data
    return [(path, mode, data) for (path, mode), data in combined.items()]


def crypto_modules(build, vendor, emulator):
    from ram.rng_fault import build_guest
    from ram.rockchip_boot import monitor_env

    config = set((build / ".config").read_text().splitlines())
    require({"CONFIG_HW_RANDOM=y", "# CONFIG_HW_RANDOM_VIRTIO is not set",
             "CONFIG_PM=y", "CONFIG_MODULES=y", "CONFIG_ARM=y"} <= config,
            "virtual Crypto v1 requires built-in hwrng core and runtime PM")
    subprocess.run([Path(__file__).with_name("kernel") / "check-rk312x.sh", "android", build], check=True)
    # Verify the emulator before adding a virtual MMIO property to the test DT.
    with tempfile.TemporaryDirectory() as folder:
        tree = Path(folder) / "probe.dtb"
        subprocess.run([emulator, "-M", f"virt,secure=on,gic-version=2,highmem=off,dumpdtb={tree}",
                        "-nodefaults", "-display", "none", "-nic", "none", "-cpu", "cortex-a7"],
                       env=monitor_env(emulator, crypto=True), check=True, timeout=10)
        require(cells(tree, "/chosen", "mid4x10,virtual-crypto-v1") == (0x0b000000,),
                "missing virtual Crypto v1 window")
    name = "rk_rng_guest.ko"
    return [("lib", 0o40755, b""), ("lib/modules", 0o40755, b""),
            ("lib/modules/modules.options", 0o100644, b""),
            ("lib/modules/" + name, 0o100644, build_guest(build, vendor)),
            ("lib/modules/modules.dep", 0o100644, (name + ":\n").encode()),
            ("lib/modules/modules.load", 0o100644, (name + "\n").encode())]


def check_crypto_rng(log):
    from ram.rng_fault import READ
    module = b"Loaded kernel module /lib/modules/rk_rng_guest.ko"
    start = b"init: ... started service 'prng_seeder' has pid "
    require(b"virtio-rng" not in log and b"rng-core.ko" not in log and
            log.count(module) == log.count(start) == 1 and
            0 <= log.find(module) < log.find(b"init: Switching root") < log.find(start) and
            log.count(READ) == log.count(b"MID4X10 RNG: seeder read ") == 3 and
            log.find(start) < log.find(READ) <= log.rfind(READ) <
            log.find(b"started service 'surfaceflinger' has pid "),
            "expected three seeder reads from virtual Crypto v1 before SurfaceFlinger")
    check_seeder_alive(log)


def seeder_timeout(log):
    if b"Timed out opening hwrng /dev/hw_random" in log:
        return "prng_seeder timed out on /dev/hw_random"
    if b"Timed out initializing conditioner" in log:
        return "prng_seeder opened /dev/hw_random but timed out initializing the conditioner"
    return None


def check_withheld_rng(log, trace):
    markers = (b"Loaded kernel module /lib/modules/virtio-rng.ko",
               b"init: Switching root",
               b"init: ... started service 'prng_seeder' has pid ",
               b"prng_seeder: Hanging forever because setup failed: Timed out initializing conditioner")
    require(not trace.exists(), "unexpected virtual RNG trace")
    previous = -1
    for marker in markers:
        position = log.find(marker)
        require(position > previous and log.count(marker) == 1, "unexpected RNG control sequence")
        previous = position


def check_vm_rng(log, *, builtin_rng=False):
    core = log.find(b"Loaded kernel module /lib/modules/rng-core.ko")
    rng = log.find(b"Loaded kernel module /lib/modules/virtio-rng.ko")
    root = log.find(b"init: Switching root")
    start = rb"init: \.\.\. started service 'prng_seeder' has pid (\d+)"
    starts = list(re.finditer(start, log))
    valid_core = core == -1 if builtin_rng else 0 <= core < rng
    require(valid_core and starts and 0 <= rng < root < starts[0].start(), "missing RNG modules or seeder start")
    require(len({m[1] for m in starts}) == 1, "repeated prng_seeder start")
    check_seeder_alive(log)


def check_seeder_alive(log):
    require(not seeder_timeout(log) and not any(marker in log for marker in (
        b"prng_seeder: Hanging forever", b"prng_seeder: launch terminated",
        b"Service 'prng_seeder' (pid")),
        "prng_seeder failed or exited")


def check_dw_seeder(log, jitter=False):
    # Repeated snapshots may contain the same PID. A restart is a failure.
    starts = set(re.findall(rb"init: \.\.\. started service 'prng_seeder' has pid (\d+)", log))
    if jitter:
        # Early PID messages can roll out of the ring before the first sample.
        require(len(starts) <= 1 and b"jent-init conditioned 192 bytes" in log and
                b"jent-init client received 496 bytes and EOF" in log, "missing jitter exchange or restart")
    else:
        require(len(starts) == 1, "missing or repeated DW prng_seeder start")
    require(b"cannot execv('/system/bin/prng_seeder')" not in log, "prng_seeder exec denied")
    check_seeder_alive(log)


def check_monitor_jitter(log, trace):
    require(not trace.exists() and not any(marker in log for marker in (
        b"virtio-rng", b"rk_rng_guest.ko", b"MID4X10 RNG: seeder read ")),
        "unexpected virtual RNG in jitter guest")
    check_dw_seeder(log, jitter=True)
    events = (b"init: Switching root", b"init: ... started service 'prng_seeder' has pid ",
              b"jent-init conditioned 192 bytes", b"jent-init client received 496 bytes and EOF",
              b"jent-init reseeded after 256 requests",
              b"jent-init completed 257 connections with 496 bytes and EOF each",
              b"started service 'surfaceflinger' has pid ")
    previous = -1
    for event in events:
        pos = log.find(event)
        require(pos > previous and log.count(event) == 1, "missing, duplicate or late jitter event")
        previous = pos
    for command in (rb"jitter_client", rb"exec [0-9]+ \(/system/bin/vdc keymaster earlyBootEnded\)"):
        exits = re.findall(rb"init: Service '" + command + rb"' \(pid [0-9]+\) exited with status ([0-9]+)",
                           log[:previous])
        require(exits == [b"0"], "missing clean jitter client or earlyBootEnded exit")
    require(b"Service 'keystore2' (pid " not in log, "keystore2 exited during jitter boot")


def check_vm_display(log):
    require(b"[drm] Initialized vkms 1.0.0 for vkms on minor 0" in log and
            b"Loaded kernel module /lib/modules/vkms.ko" in log, "missing VKMS initialization")
    for service, interface in ((b"vendor.graphics.allocator", b"graphics.allocator.IAllocator/default"),
                               (b"vendor.hwcomposer-3", b"graphics.composer3.IComposer/default")):
        pid = re.search(rb"started service '" + re.escape(service) + rb"' has pid (\d+)", log)
        require(pid and re.search(rb"servicemanager: Caller\(pid=" + pid[1] +
                                  rb",uid=1000,sid=[^\x00\n]{1,80}\) Found android.hardware\." +
                                  re.escape(interface) + rb" in device VINTF manifest", log),
                "missing graphics HAL lookup")
        require(b"init: Service '" + service + b"'" not in log, "graphics HAL exited")
    require(b"started service 'surfaceflinger' has pid " in log and
            b"started service 'zygote' has pid " in log, "missing SurfaceFlinger or zygote start")


def check_vm_process_exits(sample, services=(b"vendor.graphics.allocator", b"vendor.hwcomposer-3",
                                            b"surfaceflinger", b"zygote")):
    """Stop a long graphics trial as soon as its original service is lost."""
    for service in services:
        require(b"init: Service '" + service + b"'" not in sample, service.decode() + " exited")


def check_graphics_services(log, *, animation=False):
    """Match service PIDs across overlapping kernel snapshots."""
    seen = set()
    for service, domain, interface in (
            (b"vendor.graphics.allocator", b"hal_graphics_allocator_default", b"graphics.allocator.IAllocator/default"),
            (b"vendor.hwcomposer-3", b"hal_graphics_composer_default", b"graphics.composer3.IComposer/default"),
            (b"surfaceflinger", None, None), (b"zygote", None, None)):
        starts = set(re.findall(rb"started service '" + re.escape(service) + rb"' has pid ([1-9]\d*)\b", log))
        require(len(starts) == 1 and not seen.intersection(starts), "missing or repeated " + service.decode())
        check_vm_process_exits(log, (service,))
        seen.update(starts)
        if animation and service == b"surfaceflinger":
            callers = set(re.findall(rb"Processed ctl\.start for 'bootanim' from pid: ([1-9]\d*) "
                                     rb"\(/system/bin/surfaceflinger\)", log))
            require(callers == starts, "missing or conflicting bootanim requester")
        if interface:
            pid, = starts
            require(re.search(rb"servicemanager: Caller\(pid=" + pid + rb",uid=1000,sid=u:r:" +
                              domain + rb":s0\) Found android.hardware\." + re.escape(interface) +
                              rb" in device VINTF manifest", log), "missing graphics HAL lookup")

    if animation:
        pids = set(re.findall(rb"started service 'bootanim' has pid ([1-9]\d*)\b", log))
        require(len(pids) == 1 and not seen.intersection(pids), "missing or repeated bootanim")
        require(not re.search(rb"init: Service 'bootanim' [^\0\n]*?(?:received SIG|exited with status [1-9])", log),
                "bootanim failed")


def check_vm_system_server(log, size):
    """Match both VINTF requests within a single overlapping kernel sample."""
    require(size > 0 and log and len(log) % (size + 1) == 0, "incomplete VM kernel sample")
    caller = rb"servicemanager: Caller\(pid=([1-9]\d*),uid=1000,sid=u:r:system_server:s0\) "
    servers = set(re.findall(caller, log))
    require(len(servers) == 1, "missing or repeated system_server")
    pid, = servers
    require(not re.search(rb"started service '[^'\0\n]+' has pid " + pid + rb"\b", log),
            "system_server reused an init service PID")
    prefix = b"servicemanager: Caller(pid=" + pid + b",uid=1000,sid=u:r:system_server:s0) Found android.hardware."
    lookups = [prefix + name + b"/default in device VINTF manifest." for name in (b"power.IPower", b"health.IHealth")]
    complete = False
    for start in range(0, len(log), size + 1):
        require(log[start] == 0, "missing VM sample delimiter")
        sample = log[start + 1:start + 1 + size]
        if all(item in sample for item in lookups):
            complete = True
    require(complete, "missing system_server power and health lookups in one sample")
    return pid


def check_vm_audio(log):
    """Repeated copies of a kernel ring must describe one audioserver."""
    check_vm_process_exits(log, (b"audioserver",))
    pids = set(re.findall(rb"init: \.\.\. started service 'audioserver' has pid ([1-9]\d*)\b", log))
    require(len(pids) == 1, "missing or repeated audioserver")


def check_vm_dump_activity(log):
    """Reject an observed dump helper even when the guest lost the report."""
    require(not re.search(rb"init: Untracked process \(pid: [1-9]\d* name: \(crash_dump(?:32|64)\)", log),
            "guest crash dump helper observed")


def check_vm_boot_property(log, size):
    """Match the init property action and bootanim exit, not a user broadcast."""
    require(size > 0 and log and len(log) % (size + 1) == 0, "incomplete VM kernel sample")
    pids = set(re.findall(rb"started service 'bootanim' has pid ([1-9]\d*)\b", log))
    require(len(pids) == 1, "missing or repeated bootanim")
    pid, = pids
    exited = b"init: Service 'bootanim' (pid " + pid + b") exited with status 0 oneshot service took "
    action = rb"init: processing action \(sys\.boot_completed=1\) from \(/system/etc/init/hw/init\.rc:\d+\)"
    complete = False
    for start in range(0, len(log), size + 1):
        require(log[start] == 0, "missing VM sample delimiter")
        sample = log[start + 1:start + 1 + size]
        if exited in sample and re.search(action, sample):
            complete = True
    require(complete, "missing bootanim exit and init boot property in one sample")


VM_WAKE_SAMPLES = 480
VM_SAMPLES = {"vm-keystore": 12, "vm-health-charge": 24, "vm-health-discharge": 24, "vm-health-cycle": 30,
              "vm-graphics": 36, "vm-animation": 105,
              "vm-system-server": 300, "vm-boot-property": 360}


class TabletBlocked(RuntimeError):
    """Reached Android second stage but observed a service failure."""


def policy_capability(log):
    """Treat repeated kernel ring samples as one observation, never infer missing values."""
    values = set(re.findall(rb"SELinux: +policy capability memfd_class=([01])(?![0-9])", log))
    require(len(values) <= 1, "conflicting SELinux memfd_class observations")
    return next(iter(values)).decode() if values else "unobserved"


def service_state(log):
    require(b"Kernel panic" not in log and b"First stage mount skipped" not in log,
            "unexpected panic or recovery")
    if b"init: init second stage started!" not in log:
        return None
    if not (b"EXT4-fs (mmcblk0p3): mounted filesystem" in log and
            b"servicemanager:" in log and b"logd.auditd: start" in log):
        return None
    # Snapshots overlap. Repeated sightings of one crash do not prove a loop.
    aborted = set(re.findall(rb"init: Service 'keystore2' \(pid ([0-9]+)\) received SIGABRT", log))
    if len(aborted) >= 2 and b"Waited one second for android.security.maintenance" in log:
        return "blocked"
    return "services"


def varied_frames(log):
    # The kernel ring buffer can contain stale bytes after the 8-digit
    # checksum. Repeated snapshots of a slot count only once.
    return set(re.findall(rb"MID4X10 VKMS 1024x600 planes=[1-9]\d* varied=1 crc=([0-9a-f]{8})", log))


def check_seeder_exec(read, path, argv):
    """Check only this daemon's ARM32 argument vector, never log guest strings."""
    from ram.seeder_smoke import RETRY
    exe = b"/system/bin/prng_seeder"
    if read(path, len(exe) + 1) != exe + b"\0":
        return False
    expected = [exe, *RETRY.encode().split()]
    for index, value in enumerate(expected):
        ptr, = struct.unpack("<I", read(argv + 4 * index, 4))
        require(ptr and read(ptr, len(value) + 1) == value + b"\0",
                "missing or unexpected prng_seeder argument")
    require(read(argv + 4 * len(expected), 4) == bytes(4), "extra prng_seeder argument")
    return True


def trace_seeder(sock, syms, read, stop):
    def regs():
        return struct.unpack_from("<14I", bytes.fromhex(request(sock, "g").decode()))

    # ARM switch_to() updates CPU0's current task on each context switch.
    offset, = struct.unpack("<I", read(syms["__per_cpu_offset"], 4))
    current = (syms["__entry_task"] + offset) & 0xffffffff

    def task():
        ptr, = struct.unpack("<I", read(current, 4))
        require(ptr >= 0xc0000000, "missing current kernel task")
        return ptr

    # At boot, ueventd or another early-init service can execute first.
    for _ in range(32):
        stop(syms["sys_execve"])
        caller = task()
        entry = regs()
        # Wait until Linux has faulted in the userspace argument pages.
        # The syscall return PC is shared by unrelated system calls. Use
        # the exec-specific return and match the calling kernel stack.
        ret = stop(syms["bprm_execve"])
        sp = regs()[13]
        require(task() == caller and sp < entry[13], "different task entered bprm_execve")
        match = check_seeder_exec(read, entry[0], entry[1])
        stop(ret)
        result = regs()
        require(task() == caller and result[13] == sp, "different task returned from bprm_execve")
        if match:
            require(result[0] == 0, "prng_seeder exec failed")
            print("Confirmed prng_seeder exec with 5000 ms timeout and 100 ms retry interval")
            return
    raise ValueError("missing early prng_seeder exec")


def exec_second_stage(sock, syms, read, stop):
    for stage in (b"selinux_setup", b"second_stage"):
        ret = stop(syms["sys_execve"])
        path, argv = struct.unpack_from("<2I", bytes.fromhex(request(sock, "g").decode()))
        argument, = struct.unpack("<I", read(argv + 4, 4))
        require(read(path, 17) == b"/system/bin/init\0" and
                read(argument, len(stage) + 1) == stage + b"\0", "unexpected Android init handoff")
        stop(ret)
        require(request(sock, "g").startswith(b"00000000"), "Android execve failed")
    print("Executed /system/bin/init selinux_setup and second_stage")


def second_stage(sock, syms, read, stop, base, size, vkms=False, vkms_seconds=None,
                 check_seeder=False, dw_services=None, audio_trace=None):
    wake = dw_services == "vm-wake"
    check_data = wake or dw_services == "vm-check-data"
    if check_data:
        dw_services = "vm-boot-property"
    if dw_services == "vm-boot-property":
        # A file-backed snapshot can take longer to reach the next exec
        # under host I/O contention. Keep the guest clock and checks intact.
        previous = sock.gettimeout()
        try:
            sock.settimeout(120)
            exec_second_stage(sock, syms, read, stop)
        finally:
            sock.settimeout(previous)
    else:
        exec_second_stage(sock, syms, read, stop)
    if check_seeder:
        trace_seeder(sock, syms, read, stop)
    # Read-only samples of the guest log. Keep the reboot and panic guards armed.
    log = bytearray()
    services = rng = False
    state = None
    samples = (vkms_seconds or 150) // 5 if vkms else 12
    samples = VM_WAKE_SAMPLES if wake else VM_SAMPLES.get(dw_services, samples)
    require(audio_trace is None or wake, "audio tracing needs a VM wake run")
    steps = 10 if audio_trace is not None else 1
    for _ in range(samples):
        for _step in range(steps):
            reply = request(sock, "c", interrupt_after=5 / steps)
            require(reply.startswith((b"T02", b"S02")), "unexpected stop during Android startup")
            if audio_trace is not None:
                audio_trace.record(read, syms)
        log.extend(b"\0")
        log.extend(b"".join(read(base + i, 1024) for i in range(0, size, 1024)))
        if dw_services in ("vm-system-server", "vm-boot-property"):
            check_vm_process_exits(log[-size:])
        if not rng and (failure := seeder_timeout(log)):
            print("Warning:", failure)
            rng = True
        state = service_state(log)
        if state and not services:
            print("SELinux policy capability memfd_class=" + policy_capability(log))
            print("Android second stage confirmed: data partition mounted, servicemanager and logd observed")
            services = True
        if state == "blocked":
            break
    if dw_services == "jitter" or dw_services in VM_SAMPLES:
        check_dw_seeder(log, jitter=True)
        print("PASS DW Android init jitter 192 bytes, client received 496 bytes and EOF")
    if state == "blocked":
        raise TabletBlocked("BLOCKED: repeated keystore2 SIGABRT while waiting for android.security.maintenance")
    if dw_services in VM_SAMPLES:
        from check_vm_keystore import check_vm_snapshots
        check_vm_snapshots(log, size)
        print("PASS VM-only AOSP software KeyMint, Gatekeeper, keystore2 and earlyBootEnded")
    if dw_services == "vm-health-cycle":
        from check_sd_health import verify_pmic_cycle
        verify_pmic_cycle(log, size)
        print("PASS AXP192 Health HAL saw unplug and reconnect in one boot")
    elif dw_services in ("vm-health-charge", "vm-health-discharge"):
        from check_sd_health import verify_pmic_snapshots
        discharge = dw_services == "vm-health-discharge"
        verify_pmic_snapshots(log, size, discharge=discharge)
        print("PASS AXP192 via Android Health HAL:",
              "56%, 3850 mV, -251000 uA, AC and USB offline" if discharge else
              "97%, 4127 mV, +434000 uA, AC and USB online")
    elif dw_services in VM_SAMPLES and dw_services != "vm-keystore":
        animation = dw_services in ("vm-animation", "vm-system-server", "vm-boot-property")
        check_graphics_services(log, animation=animation)
        if animation:
            print("PASS bootanim service start requested by SurfaceFlinger")
        print("PASS LVDS allocator and composer HAL lookups, SurfaceFlinger and Zygote starts")
    if dw_services in ("vm-system-server", "vm-boot-property"):
        check_vm_system_server(log, size)
        print("PASS one system_server PID requested the power and health HALs")
    if dw_services == "vm-boot-property":
        check_vm_boot_property(log, size)
        print("PASS bootanim exited normally and init processed sys.boot_completed=1")
        if check_data:
            check_vm_audio(log)
            print("PASS one audioserver PID without a sampled exit")
            check_vm_dump_activity(log)
            print("PASS no crash dump helper seen in sampled init records")
    if dw_services == "services":
        check_dw_seeder(log)
    require(services, "missing second-stage services or data partition")
    if vkms:
        check_vm_display(log)
        print("VKMS loaded, both graphics HAL lookups, zygote and SurfaceFlinger starts observed")
        if vkms_seconds is not None:
            count = len(varied_frames(log))
            require(count >= 2, "missing two distinct nonuniform 1024x600 VKMS samples")
            print(f"Observed {count} distinct nonuniform 1024x600 VKMS checksums")
        elif b"MID4X10 VKMS 1024x600" in log:
            print("Observed a 1024x600 VKMS composition sample")
        else:
            print("No VKMS composition sample observed")
    return log


def check_dw_host(log, *, populated=False, dma=False):
    """Match only the isolated microSD host with the private QEMU register model."""
    host = b"dwmmc_rockchip 10214000.mmc: "
    # The SPI is fixed at 14 in the board tree. Linux allocates a logical
    # IRQ dynamically depending on which devices have already registered.
    controllers = re.findall(re.escape(host) + rb"DW MMC controller at irq [1-9][0-9]*,32 bit host data width,256 deep fifo", log)
    require(len(controllers) == 1, "unexpected DesignWare controller registration")
    mode = b"Using external DMA controller." if dma else b"Using PIO mode."
    if dma:
        provider = b"dma-pl330 20078000.dma-controller: Loaded driver for PL330"
        require(log.count(provider) == 1 and log.index(provider) < log.find(host + mode),
                "missing PL330 registration before SD probe")
        for marker in (b"Using PIO mode.", b"Unable to initialize DMA Controller.",
                       b"Failed to get external DMA channel.", b"Failed to config edmac.",
                       b"Can't prepare slave sg."):
            require(host + marker not in log, "SD DMA failure or fallback")
    else:
        require(host + b"Using external DMA controller." not in log, "unexpected external SD DMA")
    markers = (b"rockchip-gpio 20084000.gpio: probed /pinctrl/gpio@20084000",
               host + mode, host + b"Version ID is 240a",
               controllers[0],
               host + b"Got CD GPIO")
    cursor = 0
    for marker in markers:
        require(log.count(marker) == 1 and log.find(marker, cursor) >= 0,
                "missing or unexpected RK3126 SD probe sequence")
        cursor = log.index(marker, cursor) + len(marker)
    require(log.find(b"mmc_host mmc0: Bus speed = ", cursor) >= 0, "missing SD clock setup")
    errors = (b"Timeout resetting block", b"WARNING: drivers/mmc/", b"mmc_host mmc1:",
              b"1021c000.mmc", b"10218000.mmc", b"SDHCI controller on PCI",
              b"I/O error, dev mmcblk", b"mmc0: error", b"mmcblk1")
    if not populated:
        errors += (b"mmcblk", b"mmc0: new ")
    require(not any(text in log for text in errors), "unexpected SD errors, media or additional controller")


def check_empty_slot(log):
    check_dw_host(log)


def sd_size_label(sectors):
    # Linux string_get_size reduces to whole MiB before rounding to three significant digits.
    gib, mib = divmod(sectors // 2048, 1024)
    precision = 2 if gib < 10 else 1
    scale = 10 ** precision
    total = gib * scale + (mib * scale + 512) // 1024
    return f"{total // scale}.{total % scale:0{precision}d} GiB".encode()


def dw_medium(log, *, dma, gib, sectors):
    check_dw_host(log, populated=True, dma=dma)
    require(not any(msg in log for msg in (*FIRST_STAGE[2:], b"Kernel panic", b"First stage mount skipped")),
            "unexpected DW card first-stage failure")
    require(gib in (4, 8), "unsupported DW guest size")
    label = sd_size_label(sectors if sectors is not None else gib << 21)
    card = re.search(rb"mmcblk0: mmc0:([0-9a-f]{4}) QEMU! " + re.escape(label), log)
    # Linux mmc/core/sd.c sets extended capacity at C_SIZE >= 0xffff.
    kind = b"SDXC" if sectors is not None and sectors >= (1 << 26) else b"SDHC"
    require(card and b"mmc0: new high speed " + kind + b" card" in log[:card.start()],
            f"missing {kind.decode()} card")
    partitions = log.find(b"mmcblk0: p1 p2 p3 p4", card.end())
    require(partitions >= 0, "missing DW card partitions")
    return card[1], partitions


def check_dw_power(log, mode):
    driver = b"Loaded kernel module /lib/modules/mid4x10_power.ko"
    bus = b"Loaded kernel module /lib/modules/mid4x10_bus_test.ko"
    require(log.count(driver) == 1 and b"mid4x10_power_test.ko" not in log, "wrong AXP192 monitor load")
    require(b"MID4X10 PMIC write" not in log and b"MID4X10 PMIC invalid transfer" not in log,
            "unexpected PMIC transaction")
    if mode == "board":
        require(bus not in log and b"AXP20x variant" not in log, "unexpected PMIC probe")
        return
    require(mode == "test" and log.count(bus) == 1 and log.index(bus) < log.index(driver), "wrong PMIC bus load")
    for marker in (b"AXP20x variant AXP192 found", b"AXP20X driver loaded", b"MID4X10 PMIC voltage read",
                   b"MID4X10 PMIC charge read", b"MID4X10 PMIC discharge read"):
        require(marker in log, "missing PMIC evidence " + marker.decode())


def check_dw_card(log, *, dma=False, gib=4, sectors=None, radio=False, silead=False, power=None):
    address, cursor = dw_medium(log, dma=dma, gib=gib, sectors=sectors)
    device = b"init: Boot device 10214000.mmc/mmc_host/mmc0/mmc0:" + address + b" found via partition UUID"
    for marker in (FIRST_STAGE[0], device,
                   b"EXT4-fs (mmcblk0p4): mounted filesystem", b"EXT4-fs (mmcblk0p2): mounted filesystem"):
        pos = log.find(marker, cursor)
        require(pos >= 0, "missing or out-of-order DW card evidence")
        if power and marker == device:
            check_dw_power(log[cursor:pos], power)
        if silead and marker == device:
            loaded = re.findall(rb"Loaded kernel module /lib/modules/silead\.ko(?=[\r\n\0]|$)", log[cursor:pos])
            require(len(loaded) == 1 and b"mid4x10_touch_test.ko" not in log,
                    "missing or ambiguous first-stage board Silead load")
        if radio and marker == device:
            from ram.system_disk import verify_radio_modules
            verify_radio_modules(log[cursor:pos])
        cursor = pos + len(marker)


def check_sd_wait(sleep, read, stop, registers):
    for _ in range(100):
        ret = stop(sleep)
        delay, remain = registers()[:2]
        require(remain == 0 and read(delay, 8) == struct.pack("<II", 0, 100000000),
                "unexpected SD enumeration interval")
        stop(ret)
        require(registers()[0] == 0, "SD enumeration sleep failed")


def trace_sd_guard(sock, syms, read, stop, case):
    """Observe PID 1 directly because the hardware DT has no virtual console."""
    def registers():
        return struct.unpack_from("<5I", bytes.fromhex(request(sock, "g").decode()))

    def watch(name, enable=True):
        op = "Z" if enable else "z"
        require(request(sock, f"{op}1,{syms[name]:x},4") == b"OK", "cannot watch SD guard")

    require(case in ("stock-emmc", "wrong-uuid", "wrong-card", "short-data", "missing-card",
                     "wrong-capacity", "wrong-data-uuid", "accept"),
            "unknown SD guard case")
    watch("sys_reboot")
    watch("sys_execve")
    watch("sys_pause")
    watch("sys_mount")
    for fs, path in ((b"proc", b"/proc"), (b"sysfs", b"/sys")):
        if fs == b"sysfs" and case in ("stock-emmc", "wrong-uuid"):
            break
        ret = stop(syms["sys_mount"], armed=True)
        source, target, kind, flags, data = registers()
        require((flags, data) == (15, 0), "unsafe guard mount flags")
        stop(ret)
        require(registers()[0] == 0, "SD guard mount failed")
        # The static guard may fault in its strings during the first mount.
        for addr, expected in ((source, fs), (target, path), (kind, fs)):
            require(read(addr, len(expected) + 1) == expected + b"\0", "unexpected guard mount")
        watch("sys_mount")
        missing = fs == b"sysfs" and case == "missing-card"
        if missing:
            watch("sys_umount")
            check_sd_wait(syms["sys_nanosleep_time32"], read, stop, registers)
            watch("sys_nanosleep_time32")
            print("PASS PID 1 completed 100 SD enumeration waits of 100 ms")
        ret = stop(syms["sys_umount"], armed=missing)
        addr, flags = registers()[:2]
        require(read(addr, len(path) + 1) == path + b"\0" and flags == 0, "unexpected guard unmount")
        stop(ret)
        require(registers()[0] == 0, "SD guard unmount failed")
    if case != "accept":
        stop(syms["sys_pause"], armed=True)
        print(f"PASS SD guard {case}: PID 1 paused before Android or block mounts")
        return
    stop(syms["sys_execve"], armed=True)
    name, argv = registers()[:2]
    arg0, = struct.unpack("<I", read(argv, 4))
    require(read(name, 14) == b"/init.android\0" and read(arg0, 6) == b"/init\0",
            "wrong Android init handoff")
    stop(syms["load_elf_binary"])
    for name in ("sys_mount", "sys_pause", "sys_reboot"):
        watch(name, False)
    print("PASS SD guard: read-only proc and sysfs removed before Android exec")


def check_dw_touch(log):
    markers = (b"Loaded kernel module /lib/modules/silead.ko",
               b"mid4x10: firmware profile 0x3670, axes 800x480, 4884 writes",
               b"mid4x10: resume retained firmware, IRQ restored",
               b"mid4x10: resume reloaded firmware, IRQ restored",
               b"mid4x10: reset failed, IRQ masked",
               b"mid4x10: next resume restored IRQ after reset error",
               b"mid4x10: 5 four-byte resume writes at 0xbc",
               b"Loaded kernel module /lib/modules/mid4x10_touch_test.ko")
    offset = 0
    for marker in markers:
        index = log.find(marker, offset)
        require(index >= 0, "missing DW touch evidence: " + marker.decode())
        offset = index + len(marker)
    print("PASS Silead firmware, IRQ recovery and four-byte resume writes on virtual I2C")


def android_mounts(entry, sock, syms, read, word, stop, sd_match=None, tablet=False, vkms=False,
                   vkms_seconds=None, check_seeder=False, dw_mode=None, lvds=False, dw_dma=False, vm_render=False,
                   audio_trace=None, dw_gib=4, dw_sectors=None, dw_touch=False, dw_radio=False, dw_silead=False, dw_power=None):
    require(request(sock, f"Z1,{syms['sys_reboot']:x},4") == b"OK", "cannot guard reboot")
    stop(entry)
    regs = struct.unpack("<17I", bytes.fromhex(request(sock, "g").decode()))
    require(regs[16] & 0x3f == 0x30, "expected Thumb user mode")
    for fs, path in MOUNTS:
        ret = stop(syms["sys_mount"])
        source, target, kind = struct.unpack_from("<3I", bytes.fromhex(request(sock, "g").decode()))
        for addr, expected in ((source, fs), (target, path), (kind, fs)):
            require(read(addr, len(expected) + 1) == expected + b"\0", "unexpected early mount")
        stop(ret)
        require(request(sock, "g").startswith(b"00000000"), "early mount failed")
    print(f"Android /init: Thumb entry={entry:#x}, {len(MOUNTS)} successful mounts")
    # Read the kernel log in memory. The board tree has no QEMU serial console.
    base, size = word("log_buf"), word("log_buf_len")
    require(base >= 0xc0000000 and 1024 <= size <= 1024 * 1024 and size % 1024 == 0,
            "unexpected kernel log buffer")
    if sd_match or dw_mode:
        for device, path, flags in SD_MOUNTS:
            ret = stop(syms["sys_mount"])
            args = struct.unpack_from("<4I", bytes.fromhex(request(sock, "g").decode()))
            for addr, value in zip(args, (device, path, b"ext4")):
                require(read(addr, len(value) + 1) == value + b"\0", "unexpected SD mount")
            require(args[3] == flags, "unexpected SD mount flags")
            if dw_dma:
                stop(syms["dw_mci_edmac_start_dma"])
                controller = request(sock, "g")[:8]
                stop(syms["pl330_irq_handler"])
                stop(syms["dw_mci_dmac_complete_dma"])
                require(controller != b"00000000" and request(sock, "g")[:8] == controller,
                        "SD DMA completion on a different host")
                print("PASS PL330 interrupt and DW DMA completion during", path.decode())
            stop(ret)
            require(request(sock, "g").startswith(b"00000000"), "SD mount failed")
        log = b"".join(read(base + i, 1024) for i in range(0, size, 1024))
        if dw_mode:
            check_dw_card(log, dma=dw_dma, gib=dw_gib, sectors=dw_sectors, radio=dw_radio, silead=dw_silead, power=dw_power)
            if dw_power:
                print("PASS first-stage AXP192 monitor", dw_power)
            if dw_silead:
                print("PASS first-stage Silead driver loaded without a simulated controller")
            if dw_radio:
                print("PASS first-stage RTL8723BS SDIO and UART driver loads before switch-root")
            if lvds:
                from sd_panel import check_drm
                check_drm(log)
                if dw_touch:
                    check_dw_touch(log)
                if vm_render:
                    require(b"MID4X10 QEMU Rockchip render node enabled" in log,
                            "missing VM Rockchip render node")
                    print("PASS isolated Rockchip render node enabled")
                print("PASS Rockchip DRM minor 0 with VOP, LVDS and simulated MMU registers")
            mode = "PL330" if dw_dma else "PIO"
            print(f"PASS RK3126 DW-MMC {mode}, matched SD UUID, /metadata rw and /system ro")
            if dw_mode in ("services", "jitter", "vm-check-data", "vm-wake") or dw_mode in VM_SAMPLES:
                return second_stage(sock, syms, read, stop, base, size, dw_services=dw_mode,
                                    audio_trace=audio_trace)
            return exec_second_stage(sock, syms, read, stop)
        check_sd(log, True)
        if tablet:
            print("Matched boot partition UUID. Mounted temporary /metadata rw and copied /system ro.")
            try:
                return second_stage(sock, syms, read, stop, base, size, vkms, vkms_seconds, check_seeder)
            except ValueError:
                # A guard can trip before the second init exec. Report only
                # a known fatal marker, never the guest command line or log.
                log = b"".join(read(base + i, 1024) for i in range(0, size, 1024))
                if b"security_setenforce(false) failed" in log:
                    raise TabletBlocked("BLOCKED: init failed to switch SELinux to permissive") from None
                raise
        print("Matched boot partition UUID. Mounted synthetic /metadata rw and /system ro.")
        return
    for _ in range(24):
        ret = stop(syms["devkmsg_write"])
        stop(ret)
        log = b"".join(read(base + i, 1024) for i in range(0, size, 1024))
        if FIRST_STAGE[-1] in log:
            if sd_match is False:
                delay = check_sd(log, False)
                print(f"Wrong boot UUID rejected after {delay}ms with the same four SD partitions.")
                return
            delay = check_first_stage(log)
            print(f"Android first stage started. No boot partition UUID match after {delay}ms without a disk.")
            return
    raise ValueError("Android did not reach the diskless failure")


def observe(sock, syms, base, blob, stale, mib=None, remap=None, timer=False, pid1=False, entry=None,
            uid=UID, sd_match=None, tablet=False, vkms=False, vkms_seconds=None, dual=False, rng=False,
            fdt_reservation=None, trust_gap=False, boot_cpu_only=False, guard_case=None,
            check_seeder=False, builtin_rng=False, trust_nomap=False, board_cmdline=None, empty_slot=False,
            dw_mode=None, lvds=False, dw_dma=False, vm_render=False, audio_trace=None, dw_gib=4, dw_sectors=None,
            check_panic_stop=False, dw_touch=False, dw_radio=False, dw_silead=False, dw_power=None):
    def read(address, size):
        data = bytes.fromhex(request(sock, f"m{address:x},{size:x}").decode())
        require(len(data) == size, "short kernel memory read")
        return data

    def word(key):
        return struct.unpack("<I", read(syms[key], 4))[0]

    def stop(address, *, armed=False):
        if not armed:
            require(request(sock, f"Z1,{address:x},4") == b"OK", "cannot set breakpoint")
        require(request(sock, "c").startswith((b"T05", b"S05")), "missing stop")
        regs = struct.unpack_from("<16I", bytes.fromhex(request(sock, "g").decode()))
        require(regs[15] == address, f"unexpected stop at {regs[15]:#x}")
        require(request(sock, f"z1,{address:x},4") == b"OK", "cannot clear breakpoint")
        return regs[14]  # LR at function entry

    def physical():
        return word("phys_initrd_start"), word("phys_initrd_size")

    require(request(sock, f"z1,{IMAGE:x},4") == b"OK", "cannot resume past Image")
    require(request(sock, f"Z1,{syms['init_IRQ']:x},4") == b"OK", "cannot guard IRQ init")
    for key in ("__mmap_switched", "setup_arch", "setup_machine_fdt", "parse_early_param"):
        stop(syms[key])
    if board_cmdline is not None:
        # boot_command_line is __initdata. Check it before free_initmem.
        compare(sock, syms["boot_command_line"], board_cmdline.encode("ascii") + b"\0")
    require(physical() == (base, len(blob)), "ARM did not import the FDT initrd")
    ret = stop(syms["reserve_initrd_mem"])
    start, size = STALE if stale else (base, len(blob))
    require(physical() == (start, size), "unexpected early parameter precedence")
    stop(ret)
    begin = start - RAM + 0xc0000000
    require((word("initrd_start"), word("initrd_end")) == (begin, begin + size),
            "unexpected virtual initrd reservation")
    if mib:
        ret = stop(syms["dma_contiguous_reserve"])
        ranges = regions(read, syms["memblock"] + 28)
        before = page_set(ranges)
        if fdt_reservation:
            r2, span = fdt_reservation
            for addr, length in ((r2, span), (base, len(blob))):
                require(any(lo <= addr and addr + length <= hi for lo, hi, _ in ranges),
                        "missing Rockchip FDT or initrd reservation before CMA")
            print(f"Rockchip memreserve: FDT={r2:#x}+{span}, initrd={base:#x}+{len(blob)}")
        stop(ret)
        after = page_set(regions(read, syms["memblock"] + 28))
        top = 0x80000000 if mib == 512 else 0x9dc00000
        expected = page_set([(top - 24 * MIB, top, 0)])
        require(before <= after and after - before == expected, "unexpected CMA extent")
        print(f"CMA pages reserved at [{top - 24 * MIB:#x}, {top:#x})")
    ret = stop(syms["setup_boot_config"])
    stop(ret)
    nodes = word("xbc_node_num")
    length = word("xbc_data_size")
    if stale:
        require(nodes == length == 0 and word("initrd_end") == begin + size,
                "unexpected XBC from stale address")
    else:
        raw, = struct.unpack_from("<I", blob, len(blob) - 20)
        require(nodes == 5 and 0 < length <= raw and word("initrd_end") == begin + size - 20 - raw,
                "XBC not parsed or trailer not trimmed")
        data = read(word("xbc_data"), length)
        require(b"mid4x10\0" in data and uid.encode() + b"\0" in data, "missing XBC values")
    print(f"FDT initrd={base:#x}, reserved={start:#x}+{size}, XBC nodes={nodes}, bytes={length}")
    if mib:
        initial = snapshot(read, word, syms, mib, "post-XBC", trust_gap, trust_nomap)
        require(word("_totalram_pages") == 0, "unexpected early managed pages")
        stop(syms["init_IRQ"], armed=True)
        if check_panic_stop:
            require(word("panic_timeout") == 0, "automatic restart after Android SD kernel panic")
            print("Verified panic_timeout=0 after kernel parameter parsing")
        final = snapshot(read, word, syms, mib, "pre-IRQ", trust_gap, trust_nomap)
        require(final == word("_totalram_pages") <= initial, "unexpected managed page count")
        print(f"Pre-IRQ managed={final*4}KiB, additional reservation={(initial-final)*4}KiB")


    if remap is not None:
        for key in ("panic", "time_init"):
            require(request(sock, f"Z1,{syms[key]:x},4") == b"OK", "cannot guard IRQ test")
        require(word("handle_arch_irq") == word("gic_cnt") == 0, "IRQ handler already installed")
        stop(syms["irqchip_init"])
        stop(syms["gic_dist_config"])
        # ARM r1 is the number of IDs derived by Linux from GICD_TYPER.
        count = struct.unpack_from("<I", bytes.fromhex(request(sock, "g").decode()), 4)[0]
        stop(syms["gic_cpu_config"])
        stop(syms["tick_init"])
        require(word("handle_arch_irq") and word("gic_cnt") == 1, "GIC not registered")
        mask = read(syms["gic_cpu_map"], 1)[0]
        check_gic(remap, count, mask)
        stop(syms["time_init"], armed=True)
        label = "virt" if remap else "unmapped control"
        print(f"GIC {label}: IDs={count} CPU0 mask={mask:#x}, reached time_init")
        if timer and remap:
            require(request(sock, f"Z1,{syms['rest_init']:x},4") == b"OK", "cannot guard rest_init")

            def args():
                return struct.unpack_from("<2I", bytes.fromhex(request(sock, "g").decode()))

            for key in ("of_clk_init", "rk3128_common_clk_init", "timer_probe", "arch_timer_of_init",
                        "arch_timer_register", "arch_timer_starting_cpu", "arch_timer_set_next_event_phys"):
                stop(syms[key])
            cycles, event = args()
            require(cycles == RATE // 100 and event != 0, "unexpected physical timer interval")
            stop(syms["arch_counter_register"])

            def counter():
                ret = stop(syms["arch_counter_get_cntpct"])
                stop(ret)
                low, high = args()
                return low + (high << 32)

            t1 = counter()
            t2 = counter()
            require(0 < t1 < t2 and word("arch_timer_read_counter") == syms["arch_counter_get_cntpct"],
                    "physical ARM counter did not advance")
            print(f"CNTPCT: {t1} -> {t2}")
            for _ in range(1 if tablet else 2):
                ret = stop(syms["rk_timer_init"])
                stop(syms["rk_timer_probe"])
                stop(ret)
                require(args()[0] == 0, "Rockchip timer driver registration failed")
            stop(syms["random_init"])
            require(word("arch_timer_rate") == RATE and word("arch_timer_uses_ppi") == 0,
                    "expected 24 MHz physical timer")
            before = word("jiffies")
            stop(word("handle_arch_irq"))
            stop(syms["generic_handle_domain_irq"])
            hwirq = args()[1]
            stop(syms["handle_percpu_devid_irq"])
            stop(syms["arch_timer_handler_phys"])
            irq, dev = args()
            stop(syms["tick_handle_periodic"])
            require(dev == event == args()[0], "clock event device changed")
            ret = stop(syms["tick_periodic"])
            require(args()[0] == 0, "not the boot CPU")
            stop(ret)
            after = word("jiffies")
            ppi, = struct.unpack("<I", read(syms["arch_timer_ppi"] + 4, 4))
            check_tick(hwirq, irq, ppi, before, after)
            print(f"ARM timer: {RATE} Hz, {cycles} cycles, hwirq={hwirq} IRQ={irq}, CPU0 jiffies +1")
            if pid1:
                stop(syms["rest_init"], armed=True)
                for key in ("kernel_init", "kernel_init_freeable", "smp_prepare_cpus"):
                    stop(syms[key])
                limit = args()[0]
                expected = 4 if mib == 1024 else 1
                require(limit == (0 if boot_cpu_only else expected), "unexpected CPU limit")
                for key in ("smp_init", "do_basic_setup", "do_initcalls", "populate_rootfs",
                            "do_populate_rootfs"):
                    stop(syms[key])
                    # Sample before the driver initcalls. Waiting for two
                    # scheduler calls after load_elf_binary can miss /init's
                    # entry entirely when exec returns within a single tick.
                    # The DW board DT keeps timer1. Older emulator builds
                    # ticked jiffies while sched_clock stayed constant.
                    if (tablet or dw_mode) and key == "do_initcalls":
                        def sched_ns():
                            ret = stop(syms["sched_clock"])
                            stop(ret)
                            low, high = args()
                            return low + (high << 32)

                        start, end = sched_ns(), sched_ns()
                        check_sched_clock(start, end)
                        source = "DW" if dw_mode else "ARM"
                        print(f"QEMU {source} sched_clock: {start} -> {end} ns")
                    if dual and key == "smp_init":
                        stop(syms["psci_boot_secondary"])
                        require(args()[0] == 1, "expected PSCI start of CPU1")
                        stop(syms["secondary_start_kernel"])
                ret = stop(syms["unpack_to_rootfs"])
                require(args()[0] == syms["__initramfs_start"], "expected built-in CPIO first")
                stop(ret)
                ret = stop(syms["unpack_to_rootfs"])
                require(args() == (begin, size - 20 - raw), "wrong external CPIO extent")
                stop(ret)
                require(args()[0] == 0, "external CPIO unpack failed")
                for key in ("console_on_rootfs", "free_initmem", "run_init_process"):
                    stop(syms[key])
                require(read(args()[0], 6) == b"/init\0", "unexpected init program")
                if dual:
                    require(struct.unpack("<2I", read(syms["__cpu_logical_map"], 8)) == (0, 1)
                            and word("nr_cpu_ids") == 2 and word("__cpu_possible_mask") ==
                            word("__cpu_present_mask") == word("__cpu_online_mask") == 3,
                            "unexpected dual CPU topology")
                    print("QEMU PSCI: CPU0 and CPU1 online")
                else:
                    # The board CPU IDs start at 0xf00. QEMU virt starts at 0, so Linux
                    # falls back to one possible CPU (arch/arm/kernel/devtree.c).
                    require(word("__cpu_logical_map") == 0 and
                            word("nr_cpu_ids") == word("__cpu_possible_mask") ==
                            word("__cpu_present_mask") == word("__cpu_online_mask") == 1,
                            "unexpected QEMU CPU topology")
                    print(f"QEMU CPU fallback: maxcpus={limit}, possible=present=online=1")
                if empty_slot:
                    addr, span = word("log_buf"), word("log_buf_len")
                    require(addr >= 0xc0000000 and 1024 <= span <= MIB and span % 1024 == 0,
                            "unexpected kernel log buffer")
                    check_empty_slot(b"".join(read(addr + i, 1024) for i in range(0, span, 1024)))
                    print("PASS GPIO2 and empty RK3126 SD host mmc0, PIO mode with GPIO card detection")
                stop(syms["kernel_execve"])
                require(read(args()[0], 6) == b"/init\0", "unexpected exec target")
                stop(syms["load_elf_binary"])
                if guard_case:
                    trace_sd_guard(sock, syms, read, stop, guard_case)
                    if guard_case in ("wrong-capacity", "wrong-data-uuid"):
                        addr, span = word("log_buf"), word("log_buf_len")
                        require(addr >= 0xc0000000 and 1024 <= span <= MIB and span % 1024 == 0,
                                "unexpected kernel log buffer")
                        log = b"".join(read(addr + i, 1024) for i in range(0, span, 1024))
                        dw_medium(log, dma=dw_dma, gib=dw_gib, sectors=dw_sectors)
                        require(FIRST_STAGE[0] not in log and b"EXT4-fs (mmcblk" not in log,
                                f"{guard_case} card reached Android or mounted ext4")
                        print(f"PASS {guard_case} control enumerated all four partitions")
                    if guard_case != "accept":
                        return
                if entry is not None:
                    if dual:
                        first = cpu_user_ns(syms, read)
                    result = android_mounts(entry, sock, syms, read, word, stop, sd_match,
                                            tablet, vkms, vkms_seconds, check_seeder, dw_mode, lvds, dw_dma, vm_render,
                                            audio_trace=audio_trace, dw_gib=dw_gib, dw_sectors=dw_sectors,
                                            dw_touch=dw_touch, dw_radio=dw_radio, dw_silead=dw_silead, dw_power=dw_power)
                    if dual:
                        require(word("__cpu_online_mask") == 3, "CPU went offline during Android startup")
                        last = cpu_user_ns(syms, read)
                        check_user_time(first, last)
                        print("QEMU user time (ns):", last[0] - first[0], last[1] - first[1])
                    if rng:
                        check_vm_rng(result, builtin_rng=builtin_rng)
                        print("RNG modules loaded before switch-root, no prng_seeder failure observed")
                    return result
                stop(INIT_PC)
                stop(syms["sys_getpid"])
                stop(INIT_PC + 20)
                check_pid1(bytes.fromhex(request(sock, "g").decode()))
                print("External initramfs: /init entered ARM user mode, getpid()=1")


def verify_slot(kernel, payload, uid, packed_kernel, packed_blob):
    require(packed_kernel == kernel, "slot kernel differs from checked build")
    require(packed_blob == sd_bootconfig(payload, uid), "slot initrd differs from first stage and GPT boot UUID")


def check_sd_medium(cmdline, log=None):
    """Match the normal SD handoff in /chosen and, when available, the guest kernel."""
    words = cmdline.split()
    require([w for w in words if w.partition("=")[0] == "storagemedia"] == ["storagemedia=sd"]
            and "--" not in words, "expected exactly one SD medium in loader arguments")
    if log is not None:
        lines = re.findall(rb"^\[ *[0-9.]+\] Kernel command line: (.+)$", log, re.M)
        require(len(lines) == 1 and lines[0].split() == cmdline.encode("ascii").split(),
                "kernel command line differs from loader arguments")


def check_render_pair(image, gralloc):
    """Match the two VM-only build variants before preparing the guest disk."""
    require(b"MID4X10 QEMU Rockchip render node enabled" in image, "missing VM render kernel")
    require(b"QEMU Rockchip render client: guarded PRIME imports" in gralloc, "missing VM render client")


def early(build, *, memory=False, full_stock=None, irq=False, timer=False, pid1=False, product=None,
          synthetic_sd=False, tablet_system=None, qemu_vkms=None, vkms_seconds=None, qemu_dual=False,
          qemu_rng=None, stock_slot=None, rockchip_fixups=False, loader_fdt=None, loader_args=None,
          trust_gap=False, qemu_monitor=None, qemu_radio=None, qemu_h5=None, qemu_vq0=False, qemu_rom=0,
          qemu_h5_client=None, qemu_monitor_graphics=None, qemu_monitor_framework=False,
          qemu_sd_guard=False, qemu_monitor_health=None, qemu_low_rate=False, qemu_monitor_usb=False,
          qemu_monitor_desktop=False, qemu_compact_heap=False, qemu_single_queue=False, qemu_media_speed=False,
          boot_cpu_only=False, qemu_storage_trace=False, qemu_wakeup_stats=False, qemu_quad=False,
          check_seeder=False, loader_entry=False, relocated_entry=False, same_monitor=False,
          selector_record=False, check_generic_uprobes=False, store_uboot=None, single_bank=False, sd_idblock=None,
          dw_monitor_qemu=None, dw_withhold_rng=False, dw_crypto_v1=None, check_all_uprobes=False,
          dw_jitter=None, dw_lvds=False, dw_lvds_mesa=None, dw_lvds_gralloc=None,
          dw_backlight=False, dw_brightness=False, dw_vm_runtime=False, dw_desktop=None, dw_lvds_mapper=None,
          dw_stock_preload=False, dw_early_home=False, dw_web_video=False, dw_fence_composer=None,
          dw_web_window=False, dw_require_render=False, dw_pmic_state=None, dw_camera2=None, dw_camera_jpeg=False,
          dw_camera_repeat=False, dw_camera_suite=False, dw_camera_query=False, dw_camera_paired=False,
          dw_camera_window=False, dw_camera_all=False):
    dw_camera_suite = dw_camera_suite or dw_camera_all
    require(not dw_camera_window or dw_camera_repeat, "Camera2 window requires --dw-camera-repeat")
    require(not dw_camera_paired or (dw_camera2 and not (dw_camera_suite or dw_camera_repeat or dw_camera_jpeg)),
            "paired capture requires --dw-camera2 without other modes")
    require(not dw_camera_query or dw_camera_suite, "Camera2 query requires --dw-camera-suite")
    require(not dw_camera_suite or (dw_camera2 and not dw_camera_repeat and not dw_camera_jpeg),
            "Camera2 suite requires --dw-camera2 without individual modes")
    require(not dw_camera_repeat or (dw_camera2 and not dw_camera_jpeg),
            "repeating preview requires --dw-camera2 without JPEG")
    require(not dw_camera_jpeg or dw_camera2, "JPEG requires --dw-camera2")
    require(not dw_camera2 or (dw_early_home and dw_desktop and dw_lvds and not dw_web_video),
            "Camera2 requires a dedicated early DW desktop with LVDS")
    if dw_camera2:
        require(qemu_monitor_usb and dw_require_render and dw_lvds_gralloc and dw_lvds_mapper,
                "Camera2 needs dummy USB split policy, render node, gralloc and Mapper5")
        marker = b"guarded PRIME imports with camera NV12"
        if dw_camera_jpeg or dw_camera_suite or dw_camera_paired:
            marker += b" and 512 KiB JPEG"
        require(marker in read_local(dw_lvds_gralloc, 8 << 20),
                "build the DW camera allocator with --render-camera")
    require(dw_pmic_state is None or (dw_pmic_state in ("charge", "discharge") and dw_desktop and dw_lvds),
            "PMIC state requires --dw-desktop with a bus module and --dw-lvds")
    require(not dw_require_render or (dw_desktop and dw_lvds_gralloc),
            "render check requires --dw-desktop and --dw-lvds-gralloc")
    require(not dw_web_window or dw_web_video, "window samples require --dw-web-video")
    require(not dw_fence_composer or dw_desktop, "fence composer requires --dw-desktop")
    dw_dual = bool(dw_monitor_qemu and qemu_dual)
    require(not dw_dual or (not boot_cpu_only and not qemu_quad and dw_lvds),
            "dual DW needs LVDS without --boot-cpu-only or --qemu-quad")
    dw_quad = bool(dw_monitor_qemu and qemu_quad)
    require(not dw_quad or (not boot_cpu_only and dw_lvds),
            "quad DW needs LVDS without --boot-cpu-only")
    # Keep the stored board slot isolated. Only the virtual tree in RAM
    # gains secondary CPUs and PSCI after the resource reader verifies the slot.
    isolated_slot = boot_cpu_only or dw_dual or dw_quad
    require(not dw_web_video or dw_early_home, "web video requires --dw-early-home")
    require(not dw_early_home or dw_desktop, "early home requires --dw-desktop")
    require(not dw_stock_preload or dw_desktop, "stock preload comparison requires --dw-desktop")
    require(not dw_lvds_mapper or (dw_desktop and dw_lvds_gralloc),
            "VM Mapper5 requires --dw-desktop and --dw-lvds-gralloc")
    require(not dw_desktop or (dw_vm_runtime and not qemu_monitor_health and not qemu_monitor_desktop),
            "DW desktop requires --dw-vm-runtime without the VKMS Health or desktop options")
    require(not dw_vm_runtime or (dw_brightness and dw_lvds_mesa),
            "DW VM runtime requires --dw-brightness and --dw-lvds-mesa")
    require(not dw_brightness or dw_backlight, "brightness sweep requires --dw-backlight")
    require(not dw_backlight or dw_lvds, "backlight check requires --dw-lvds")
    require(not dw_lvds_gralloc or dw_lvds_mesa, "Rockchip gralloc requires --dw-lvds-mesa")
    require(not dw_lvds_mesa or dw_lvds, "VM Rockchip Mesa requires --dw-lvds")
    require(not dw_lvds or (dw_monitor_qemu and dw_jitter and sd_idblock and stock_slot and
                            not qemu_vkms and not qemu_monitor_graphics),
            "LVDS requires DW jitter, SD loader and stock slot without VKMS")
    require(not dw_jitter or (dw_monitor_qemu and not dw_withhold_rng and not qemu_rng and not dw_crypto_v1
                              and not qemu_monitor_framework and not qemu_h5_client),
            "jitter requires an early DW monitor guest without other RNG providers")
    require(not dw_crypto_v1 or (dw_monitor_qemu and not dw_withhold_rng and not qemu_rng
                                 and not qemu_monitor_framework and not qemu_h5_client),
            "virtual Crypto v1 needs the early DW monitor guest without virtio RNG")
    require(not dw_withhold_rng or (dw_monitor_qemu and not qemu_monitor_framework and not qemu_h5_client),
            "withholding RNG requires the early DW monitor test")
    require(not (dw_monitor_qemu and qemu_monitor_usb) or dw_desktop,
            "DW USB requires --dw-desktop for the framework USB report")
    require(not dw_monitor_qemu or (single_bank and (qemu_rng or dw_crypto_v1 or dw_jitter) and qemu_monitor and same_monitor
                                    and qemu_sd_guard and isolated_slot),
            "DW monitor requires the guarded single-bank shared monitor, boot CPU and RNG selection")
    require(not single_bank or (not trust_gap and selector_record and store_uboot),
            "single bank requires stored U-Boot and selector without --trust-gap")
    require(sd_idblock is None or store_uboot, "SD ID block requires --store-uboot")
    require(store_uboot is None or (selector_record and stock_slot and loader_args == "android"),
            "stored U-Boot requires --selector-record, --stock-slot and --loader-args android")
    require(not (check_generic_uprobes or check_all_uprobes) or qemu_monitor, "uprobe check requires --qemu-monitor")
    require(not selector_record or (same_monitor and qemu_sd_guard and isolated_slot),
            "stored selector requires --same-monitor --qemu-sd-guard and boot CPU isolation or SMP DW")
    require(not same_monitor or relocated_entry, "same monitor needs --relocated-entry")
    require(not relocated_entry or (qemu_monitor and (not qemu_dual or dw_dual) and (not qemu_quad or dw_quad)),
            "relocated entry needs the single-core virtual monitor or SMP DW")
    loader_entry = loader_entry or relocated_entry
    require(not loader_entry or (loader_fdt and (not qemu_sd_guard or same_monitor)),
            "loader entry requires --loader-fdt and guarded entry needs --same-monitor")
    require(not check_seeder or (tablet_system and not qemu_dual and not qemu_sd_guard),
            "seeder exec trace requires single-core --tablet-system without the SD guard")
    require(not qemu_quad or (qemu_monitor and not qemu_dual), "quad requires a dedicated --qemu-monitor")
    require(not qemu_wakeup_stats or qemu_monitor_health or dw_desktop,
            "wakeup statistics require --qemu-monitor-health or --dw-desktop")
    require(not qemu_storage_trace or qemu_monitor_desktop, "storage trace requires --qemu-monitor-desktop")
    require(not boot_cpu_only or selector_record or ((pid1 or product is not None) and not qemu_monitor and not qemu_dual),
            "boot CPU isolation needs PID 1 without the virtual monitor or dual mode")
    require(not qemu_media_speed or qemu_monitor_desktop, "media speed requires --qemu-monitor-desktop")
    require(not qemu_single_queue or qemu_monitor_desktop, "single queue requires --qemu-monitor-desktop")
    require(not qemu_compact_heap or qemu_monitor_desktop, "compact heap requires --qemu-monitor-desktop")
    require(not qemu_monitor_desktop or qemu_monitor_health, "SD desktop requires --qemu-monitor-health")
    require(not qemu_monitor_usb or qemu_monitor_health or dw_desktop,
            "virtual USB requires --qemu-monitor-health or --dw-desktop")
    require(not qemu_low_rate or qemu_monitor_framework or (dw_brightness and dw_lvds_mesa),
            "low-rate animation needs monitor framework or LVDS brightness with VM Mesa")
    if qemu_monitor_health:
        require(qemu_monitor_framework and qemu_radio, "Health needs monitor framework and virtual radio")
    require(not qemu_sd_guard or qemu_monitor or
            (boot_cpu_only and tablet_system and stock_slot and loader_args == "android" and trust_gap),
            "SD guard requires the virtual monitor or isolated Android SD slot with trust gap")
    require(not qemu_monitor_framework or qemu_monitor_graphics,
            "monitor framework requires --qemu-monitor-graphics")
    require(qemu_monitor_graphics is None or qemu_monitor, "monitor graphics requires --qemu-monitor")
    require(qemu_h5_client is None or qemu_vq0, "H5 client requires --qemu-vq0")
    require(qemu_h5_client is None or qemu_monitor_graphics,
            "H5 client needs --qemu-monitor-graphics for stable SurfaceFlinger")
    require(qemu_rom in (0, 1) and (not qemu_rom or qemu_vq0), "ROM 1 requires --qemu-vq0")
    require(not qemu_vq0 or qemu_h5, "VQ0 requires --qemu-h5")
    require(qemu_h5 is None or qemu_radio, "H5 requires --qemu-radio")
    require(qemu_radio is None or qemu_monitor, "radio slot test requires --qemu-monitor")
    if qemu_monitor:
        require((trust_gap or single_bank) and loader_args == "android" and stock_slot and product and
                not (synthetic_sd or tablet_system or qemu_vkms),
                "virtual monitor needs the Android stock slot and trust gap")
        import monitor_slot
        from tee_image import stage
    require(not (trust_gap or single_bank) or (loader_fdt is not None and full_stock is not None),
            "trust gap requires --loader-fdt and --full-stock")
    parameter = storage = None
    if loader_args is not None:
        require(loader_args in ("stock", "android") and stock_slot and loader_fdt,
                "loader arguments need --stock-slot and --loader-fdt")
        from loader_cmdline import android_record
        from check_sd_parm import selection
        from sd_boot import parameter_slots
    if loader_fdt is not None:
        require(rockchip_fixups, "loader FDT relocation needs --rockchip-fixups")
        from check_fdt_relocation import LEGACY, relocate
        from check_sd_selector import load
        loader_code = load(loader_fdt)
    if vkms_seconds is not None:
        require(qemu_vkms is not None and 5 <= vkms_seconds <= 600 and vkms_seconds % 5 == 0,
                "VKMS timing needs --qemu-vkms and a multiple of 5 seconds from 5 to 600")
    require(qemu_vkms is None or tablet_system is not None, "VKMS needs --tablet-system")
    tablet = tablet_system is not None or qemu_monitor is not None
    require(stock_slot is None or tablet, "stock slot needs --tablet-system or --qemu-monitor")
    builtin_rng = False
    if qemu_rng is not None:
        require(tablet, "virtual RNG needs --tablet-system or --qemu-monitor")
        config = set((build / ".config").read_text().splitlines())
        builtin_rng = "CONFIG_HW_RANDOM=y" in config
        if builtin_rng:
            require("# CONFIG_HW_RANDOM_VIRTIO is not set" in config,
                    "built-in RNG core needs a separate virtual transport")
        require({"CONFIG_MODULES=y", "CONFIG_VIRTIO_MMIO=y"} <= config
                and (builtin_rng or "# CONFIG_HW_RANDOM is not set" in config),
                "unsupported virtual RNG profile")
    if qemu_dual or qemu_quad:
        require(tablet, "dual CPU test needs --tablet-system")
        config = set((build / ".config").read_text().splitlines())
        require({"CONFIG_SMP=y", "CONFIG_ARM_PSCI=y", "CONFIG_ARM_PSCI_FW=y", "CONFIG_HZ_PERIODIC=y"} <= config
                 and "CONFIG_NO_HZ_COMMON=y" not in config, "unsupported dual CPU profile")
        require(not qemu_quad or "CONFIG_NR_CPUS=4" in config, "expected four possible CPUs")
    require(not (synthetic_sd and tablet), "choose one SD mode")
    if tablet or synthetic_sd:
        require(product is not None and full_stock is not None, "synthetic SD requires --product and --full-stock")
        require({"CONFIG_PCI_HOST_GENERIC=y", "CONFIG_MMC_SDHCI_PCI=y", "CONFIG_MMC_BLOCK=y",
                 "CONFIG_EFI_PARTITION=y", "CONFIG_EXT4_FS=y"} <= set((build / ".config").read_text().splitlines()),
                "missing built-in PCI SD support")
    pid1 = pid1 or product is not None
    timer = timer or pid1
    irq = irq or timer
    kernel, _ = check_build(build)
    require({"CONFIG_BOOT_CONFIG_FORCE=y", "CONFIG_ARCH_ROCKCHIP=y",
             "CONFIG_BLK_DEV_INITRD=y", "# CONFIG_THUMB2_KERNEL is not set"}
            <= set((build / ".config").read_text().splitlines()), "unsupported hardware build")
    if full_stock is not None:
        check_board(read_local(full_stock, BOOT))
    mib = 1024 if full_stock else 512
    measure = irq or memory or full_stock is not None or rockchip_fixups
    if measure:
        config = set((build / ".config").read_text().splitlines())
        require({"CONFIG_HIGHMEM=y", "CONFIG_CMA_SIZE_MBYTES=24", "CONFIG_ARCH_KEEP_MEMBLOCK=y"}
                <= config and not {"CONFIG_NUMA=y", "CONFIG_PHYS_ADDR_T_64BIT=y"} & config,
                "unexpected memblock ABI")
    if timer:
        require("CONFIG_HZ=100" in config, "expected HZ=100")
        if full_stock is not None:
            check_timer(full_stock)
    syms = symbols(build / "vmlinux")
    if check_seeder:
        require("CONFIG_CURRENT_POINTER_IN_TPIDRURO=y" in config and
                {"__entry_task", "__per_cpu_offset", "bprm_execve"} <= syms.keys(),
                "seeder exec trace needs ARM current task tracking and bprm_execve")
    image = read_local(build / "arch/arm/boot/Image", 0x2000000)
    if dw_require_render:
        check_render_pair(image, read_local(dw_lvds_gralloc, 8 << 20))
    entry = None
    if product is not None:
        from ram.system_disk import first_stage
        init = read_local(product / "ramdisk/init", 8 * MIB)
        entry = android_entry(init)
        display = qemu_monitor_graphics[0] if qemu_monitor_graphics else qemu_vkms
        modules = guest_modules(build, display, qemu_rng, radio=qemu_radio, h5=qemu_h5,
                                health=qemu_monitor_health or dw_desktop, usb=qemu_monitor_usb, pmic_state=dw_pmic_state,
                                builtin_rng=builtin_rng, camera=bool(dw_camera2))
        if dw_crypto_v1:
            modules = merge_modules(crypto_modules(build, dw_crypto_v1, dw_monitor_qemu) + modules)
        payload = first_stage(init, sd=True, metadata=True, extra=modules)
    else:
        payload = archive(probe_init() if pid1 else b"unused").ljust(1260000, b"\0")
    with tempfile.TemporaryDirectory() as tmp, ExitStack() as guests:
        card, uid = None, UID
        if qemu_monitor:
            work, aosp, client = qemu_monitor
            graphics = qemu_monitor_graphics[1] if qemu_monitor_graphics else None
            tablet_system = stage(Path(tmp), aosp, product, client, graphics, h5_client=qemu_h5_client,
                                  vm_runtime=bool(qemu_monitor_health or dw_vm_runtime),
                                  preopt=bool(qemu_monitor_health or dw_brightness),
                                  low_rate=qemu_low_rate, usb=qemu_monitor_usb, vm_compact_heap=qemu_compact_heap,
                                  vm_single_queue=qemu_single_queue, vm_media_speed=qemu_media_speed,
                                  vm_wakeup=qemu_wakeup_stats, lvds_mesa=dw_lvds_mesa, lvds_gralloc=dw_lvds_gralloc,
                                  lvds_mapper=dw_lvds_mapper, fence_composer=dw_fence_composer)
            if dw_jitter:
                script = Path(__file__).resolve().parent / "ram/build-jitter-init.sh"
                subprocess.run(["bash", script, aosp.resolve(), dw_jitter.resolve(),
                                tablet_system.resolve(), "reseed"], cwd=tmp, check=True)
                tablet_system = Path(tmp) / "jitter/system.raw"
                subprocess.run(["e2fsck", "-fn", tablet_system], check=True)
            if dw_camera2:
                from prepare_vm_copy import prepare
                staged = Path(tmp) / "camera.raw"
                prepare(tablet_system, staged, vm_camera_probe=dw_camera2, vm_split_memfd=product)
                tablet_system = staged
        if tablet:
            from ram.sd_card import make_card
            require(not tablet_system.is_symlink() and tablet_system.is_file() and
                    tablet_system.stat().st_size == 2 << 30, "expected 2 GiB tablet system.raw")
            with tablet_system.open("rb") as source:
                source.seek(1024 + 56)
                require(source.read(2) == b"\x53\xef", "expected raw ext4")
            if stock_slot is None:
                card, uid = make_card(Path(tmp), tablet_system, data_size=1536 * MIB, metadata=True)
            else:
                boot, recovery, record = stock_slot
                if loader_args == "android":
                    edited = android_record(read_local(record, 4096))
                    record = Path(tmp) / "android.parm"
                    record.write_bytes(edited)
                options = argparse.Namespace(build=build, product=product, boot=boot, recovery=recovery,
                                             stock_layout=record, stock_dtb=full_stock, full_ram=True,
                                             firmware_banks=trust_gap or single_bank, single_bank=single_bank,
                                             boot_cpu_only=isolated_slot, lvds=dw_lvds,
                                             bootconfig=True, metadata=True, data_mib=1536, sd_guard=qemu_sd_guard,
                                             selector=loader_fdt if loader_args else None)
                card, packed_kernel, packed_blob, _ = pack_card(
                    options, Path(tmp), tablet_system, modules, selector_record=selector_record)
                if store_uboot is not None:
                    from check_mini_storage import store_uboot as populate
                    from sd_idblock import build as build_idblock
                    block = build_idblock(*sd_idblock) if sd_idblock else None
                    with card.open("r+b") as disk:
                        loader_code = populate(disk, loader_fdt, store_uboot, idblock=block)
                if loader_args:
                    with card.open("rb") as disk:
                        disk.seek(next(iter(parameter_slots())))
                        parameter, storage = selection(loader_code, disk.read(128 * 512),
                                                       stock=loader_args == "stock",
                                                       sd_disk=disk if selector_record else None)
                        require(storage == (0x00040000, 1), "expected normal ARM SD selection")
                table = json.loads(subprocess.check_output(["sfdisk", "--json", card]))["partitiontable"]
                uid = str(UUID(table["partitions"][0]["uuid"]))
                packed_kernel = read_local(packed_kernel, BOOT)
                if qemu_sd_guard:
                    from sd_guard import guard_layout
                    payload = first_stage(init, sd=True, metadata=True, extra=modules,
                                          sd_guard_uuid=uid, **guard_layout(card))
                verify_slot(kernel, payload, uid, packed_kernel, packed_blob)
                kernel = packed_kernel
        elif synthetic_sd:
            from ram.sd_card import make_card
            empty = Path(tmp) / "empty.ext4"
            with empty.open("xb") as file:
                file.truncate(16 * MIB)
            subprocess.run(["mkfs.ext4", "-q", "-b", "4096", "-L", "system", "-E", "root_owner=0:0", empty],
                           check=True)
            card, uid = make_card(Path(tmp), empty, metadata=True)
        path = Path(tmp) / "sd.dtb"
        if stock_slot is None:
            blob = sd_bootconfig(payload, uid)
            _, args = board_tree(build / "rk3126-midb147pce51-sd.dtb", path, uid,
                                 full_stock=full_stock, firmware_banks=trust_gap, boot_cpu_only=boot_cpu_only)
        else:
            blob = packed_blob
            # pack_card verified this exact tree against the embedded RSCE before VM fixups.
            args = subprocess.check_output(["fdtget", "-ts", path, "/chosen", "bootargs"], text=True).strip()
        args = " ".join(x for x in args.split() if not x.startswith("androidboot."))
        if not qemu_monitor and (qemu_vkms is not None or qemu_rng is not None):
            args += " printk.devkmsg=on"
        cases = ((False, False, None), (True, False, None), (False, True, None))

        def prepare_devices():
            nonlocal args
            if tablet:
                virt_sched_clock(path)
                if qemu_monitor:
                    virt_psci_tree(path, single=not (qemu_dual or qemu_quad), secure=True, quad=qemu_quad,
                                   isolated=selector_record)
                    args = monitor_slot.prepare(path, args, isolated=selector_record, dw_card=bool(dw_monitor_qemu),
                                                crypto=bool(dw_crypto_v1), power_test=bool(dw_desktop),
                                                radio=bool(qemu_radio), dual=qemu_dual,
                                                quad=qemu_quad, h5=qemu_h5 is not None, vq0=qemu_vq0, rom=qemu_rom)
                    if dw_pmic_state:
                        from sd_boot import virtual_pmic
                        from board_sd import check_power_tree
                        virtual_pmic(path)
                        check_power_tree(path, True)
                if qemu_rng is not None:
                    virt_rng_tree(path)
                if qemu_dual and not qemu_monitor:
                    virt_psci_tree(path)

        if timer:
            check_timer(path)
            if not relocated_entry:
                prepare_devices()
            cases = ((False, False, True),)
        elif irq:
            cases = ((False, False, False), (False, False, True))
        if rockchip_fixups:
            original = path.read_bytes()
        for move, stale, remap in cases:
            extra = " initrd=0x%x,0x%x" % STALE if stale else ""

            def prepare_tree(source):
                # Restore the pre-fixup tree on every pass.
                if source is not None:
                    path.write_bytes(source)
                if relocated_entry:
                    # Use the tree the ARM resource reader supplied to the
                    # allocator, then apply only the virtual hardware edits.
                    prepare_devices()
                if irq:
                    gic_tree(path, full_stock, remap and not dw_monitor_qemu)
                if dw_monitor_qemu:
                    from check_sd_routing import check_routing
                    check_routing(path, require_cd_gpio=True)
                elif card is not None:
                    pci_tree(path)
                cmdline = args if loader_fdt is not None else args + extra
                subprocess.run(["fdtput", "-ts", path, "/chosen", "bootargs", cmdline], check=True)
                return path.read_bytes()

            reservation = None
            jumps = []
            relocated = shared = None
            if same_monitor:
                from shared_monitor import start
                shared = guests.enter_context(start(Path(tmp), work, loader_fdt, build, card,
                                                    sd_payload=loader_code if store_uboot else None, single_bank=single_bank,
                                                    trace_rng=qemu_rng is not None and not dw_withhold_rng,
                                                    dw_qemu=dw_monitor_qemu, crypto=bool(dw_crypto_v1), lvds=dw_lvds,
                                                    brightness=dw_brightness, dual=dw_dual, quad=dw_quad,
                                                    withhold_rng=dw_withhold_rng or bool(dw_crypto_v1 or dw_jitter)))
                relocated = (shared.cpu, kernel, blob)
            elif relocated_entry:
                from qemu_stock_reset import run as reset_loader
                relocated_vm = reset_loader(work, loader_fdt, relocate=True)
                require(relocated_vm is not None, "missing relocated loader")
                relocated = (relocated_vm, kernel, blob)
            if loader_fdt is not None:
                r2, base, tree = relocate(loader_code, original, move=move, ramdisk_size=len(blob),
                                          prepare=prepare_tree, memory_mib=mib, stale=stale, parameter=parameter, storage=storage,
                                          excluded=(TRUST_BASE, TRUST_SIZE) if trust_gap else None,
                                          on_entry=jumps.append if loader_entry else None, relocated=relocated,
                                          sd_image=card if relocated_entry else None,
                                          selector_record=selector_record, single_bank=single_bank)
                require(len(jumps) == int(loader_entry), "missing or repeated bootrk entry")
                if relocated_entry:
                    require(jumps[0][3] == 0x6594eb34, "expected relocated bootrk return address")
                    layout_name = "single DRAM bank" if single_bank else "split DRAM"
                    print(f"PASS Unicorn bootrk preserved SD kernel, initrd and {layout_name} before Linux entry")
                board_sd = loader_args == "android" and not qemu_monitor
                if board_sd:
                    from check_sd_routing import check_console, check_routing, uses_cd_gpio
                    gpio_detect = uses_cd_gpio(path)
                path.write_bytes(tree)
                if board_sd:
                    # The monitor uses PCI instead and deliberately disables the board host.
                    check_routing(path, require_cd_gpio=gpio_detect)
                    check_console(path)
                actual = subprocess.check_output(["fdtget", "-ts", path, "/chosen", "bootargs"], text=True)
                if isolated_slot:
                    limits = [x for x in actual.split() if x.startswith(("maxcpus=", "nr_cpus="))]
                    expected = ["maxcpus=2", "nr_cpus=2"] if dw_dual else ["maxcpus=0", "nr_cpus=1"]
                    if dw_quad:
                        expected = ["maxcpus=4", "nr_cpus=4"]
                    require(limits == expected, "loader changed CPU limits")
                if parameter is None:
                    require(actual.rstrip("\n") == args + (" " + LEGACY if stale else ""), "wrong loader command line")
                else:
                    words = actual.split()
                    check_sd_medium(actual)
                    require(actual.startswith(args + " ") and
                            parameter.split()[-1].decode("ascii") in words and
                            not any(arg.startswith("initrd=") for arg in words), "missing SD arguments")
                    permissive = "androidboot.selinux=permissive" in words
                    require(permissive == (loader_args == "stock"), "unexpected SELinux argument")
                    print(f"ARM SD arguments from {loader_args} PARM, permissive requested={permissive}")
                if trust_gap or single_bank:
                    require(not any(x.startswith("mem=") for x in actual.split()), "loader overrides RAM banks")
                if single_bank:
                    node = "/reserved-memory/optee@68400000"
                    require(cells(path, node, "reg") == (TRUST_BASE, TRUST_SIZE)
                            and cells(path, node, "no-map") == (), "missing trust no-map")
                dram = (RAM, mib * MIB)
                if trust_gap:
                    resume = TRUST_BASE + TRUST_SIZE
                    dram = (RAM, TRUST_BASE - RAM, resume, RAM + mib * MIB - resume)
                require(cells(path, "/chosen", "linux,initrd-start") == (base,) and
                        cells(path, "/chosen", "linux,initrd-end") == (base + len(blob),) and
                        cells(path, "/memory@60000000", "reg") == dram,
                        "wrong ARM loader memory fixups")
                require((r2, base) == modeled_layout(move=move, tree_size=len(tree),
                                                    ramdisk_size=len(blob)), "unstable memory model")
                reservation = (r2, len(tree) - 128)
                print(f"ARM loader fixed FDT at {r2:#x}, ramdisk {base:#x}+{len(blob)}")
            else:
                before_initrd = len(prepare_tree(original if rockchip_fixups else None))
                layout = {"tree_size": len(original)} if rockchip_fixups else {}
                r2, base = modeled_layout(move=move, ramdisk_size=len(blob), **layout)
                for key, value in (("start", base), ("end", base + len(blob))):
                    subprocess.run(["fdtput", "-tu", path, "/chosen", "linux,initrd-" + key,
                                    str(value)], check=True)
                tree = path.read_bytes()
                require((r2, base) == modeled_layout(move=move, tree_size=len(tree),
                                                    ramdisk_size=len(blob)), "unstable memory model")
                if rockchip_fixups:
                    tree, span = rockchip_fdt(tree, before_initrd, r2, base, len(blob))
                    require(len(tree) <= len(original) + 0x3000, "exceeded U-Boot FDT padding")
                    reservation = (r2, span)
            if qemu_monitor:
                if dw_lvds:
                    from sd_panel import check_panel
                    check_panel(path)
                if qemu_sd_guard:
                    import sd_guard
                    sd_guard.check_rejection(Path(tmp), work, build, card, path, blob,
                                             dual=qemu_dual, quad=qemu_quad,
                                             loader_regs=jumps[0] if shared is not None else None, trust_nomap=single_bank,
                                             dw_qemu=dw_monitor_qemu, lvds=dw_lvds)
                normal = monitor_slot.boot(Path(tmp), build, work, card, path, r2, base, blob,
                                           loader_regs=jumps[0] if jumps else None, shared=shared, trust_nomap=single_bank,
                                           dw_card=bool(dw_monitor_qemu), lvds=dw_lvds,
                                           brightness=dw_brightness, stock_preload=dw_stock_preload, early_home=dw_early_home,
                                           web_video=dw_web_video, web_window=dw_web_window, camera2=bool(dw_camera2),
                                           camera_jpeg=dw_camera_jpeg, camera_repeat=dw_camera_repeat,
                                           camera_suite=dw_camera_suite, camera_query=dw_camera_query,
                                           camera_paired=dw_camera_paired, camera_window=dw_camera_window, camera_all=dw_camera_all,
                                           pmic_state=dw_pmic_state,
                                           radio=bool(qemu_radio), trace_rng=qemu_rng is not None and not dw_withhold_rng,
                                           h5_client=qemu_h5_client is not None,
                                           framework=qemu_monitor_framework, health=bool(qemu_monitor_health or dw_desktop),
                                           low_rate=qemu_low_rate, usb=qemu_monitor_usb,
                                           desktop=bool(qemu_monitor_desktop or dw_desktop), single_queue=qemu_single_queue,
                                           dual=qemu_dual, quad=qemu_quad, storage_trace=qemu_storage_trace,
                                           wakeup_stats=qemu_wakeup_stats)
                if dw_require_render:
                    require(b"MID4X10 QEMU Rockchip render node enabled" in normal,
                            "missing VM Rockchip render node at boot")
                if dw_lvds:
                    from sd_panel import check_android_panel
                    check_android_panel(normal, backlight=dw_backlight)
                    if dw_brightness:
                        from check_pwm import check_sweep
                        check_sweep(normal, require_boot=True)
                        print("PASS Android framework and PWM0 brightness sweep")
                    if dw_backlight:
                        print("PASS HWC associated the PWM backlight with display 0")
                    print("PASS SurfaceFlinger reports the Rockchip LVDS display at 1024x600")
                check_sd_medium(actual, normal)
                if check_generic_uprobes or check_all_uprobes:
                    import check_uprobe
                    check_uprobe.check(normal, all_objects=check_all_uprobes)
                    print(check_uprobe.ALL_SUCCESS if check_all_uprobes else check_uprobe.SUCCESS)
                if qemu_storage_trace:
                    from storage_trace import report
                    report(normal)
                if qemu_media_speed:
                    from check_preopt import audit
                    audit(normal.decode(errors="replace").splitlines(), True, brief=True, media_speed=True)
                    print("PASS ART accepted MediaProvider speed and 20 verify artifacts")
                    monitor_slot.check_media_continuity(normal)
                    print("PASS no MediaProvider restart or storage session failure observed")
                if qemu_compact_heap:
                    monitor_slot.check_compact_heap(normal)
                    print("PASS guest reports all three compact ART heap targets")
                if qemu_monitor_usb:
                    monitor_slot.check_usb(normal)
                    print("PASS single Android ADB bind and high-speed USB enumeration on dummy_hcd")
                if qemu_sd_guard:
                    sd_guard.verify(normal, accepted=True, live=True)
                    print("PASS SD guard handed off to Android init with matching boot UUID")
                if qemu_h5_client or qemu_monitor_framework:
                    check_vm_display(normal)
                if qemu_h5 is not None:
                    monitor_slot.verify_h5(normal, vq0=qemu_vq0, rom=qemu_rom)
                    if qemu_vq0:
                        print(f"PASS H5 VQ0 ROM {qemu_rom} download and HCI reset on simulated serdev")
                    print("PASS RTL8723BS H5 SYNC and CONFIG on simulated serdev")
                print("PASS kernel command line matches ARM SD selection and /chosen")
                if dw_crypto_v1 or dw_jitter:
                    from check_network_boot import check_network_boot
                    check_network_boot(normal)
                    print("PASS Tethering BPF objects, netd1shot and netd start")
                if dw_jitter:
                    check_monitor_jitter(normal, Path(tmp) / "rng.trace")
                    print("PASS jitter reseed and 257 successful Android socket connections before SurfaceFlinger")
                elif dw_crypto_v1:
                    check_crypto_rng(normal)
                    print("PASS prng_seeder read 192 bytes from virtual Crypto v1 before SurfaceFlinger")
                elif dw_withhold_rng:
                    check_withheld_rng(normal, Path(tmp) / "rng.trace")
                    print("CONTROL: prng_seeder conditioner timed out without the virtual RNG device")
                elif qemu_rng is not None:
                    from qemu_handoff import check_rng_transfer
                    check_vm_rng(normal, builtin_rng=builtin_rng)
                    check_rng_transfer((Path(tmp) / "rng.trace").read_bytes())
                    print("PASS virtual RNG transfer and prng_seeder startup through SurfaceFlinger")
                return
            # QEMU virt starts at 0x40000000, 512 MiB below the RK3126 RAM bank.
            matches = (True, False) if synthetic_sd else (True,) if tablet else (None,)
            trials = [(match, None, card, tree) for match in matches]
            if qemu_sd_guard:
                from sd_guard import changed_card, shortened_data
                from loader_cmdline import command
                swapped = changed_card(card, Path(tmp), uid)
                # Model an eMMC fallback with the original PARM and driver
                # state. Only the disposable SD disk is exposed to the VM.
                stock_line = command(read_local(stock_slot[2], 4096), original=True)
                er2, ebase, emmc = relocate(loader_code, original, move=move, ramdisk_size=len(blob),
                                            prepare=prepare_tree, memory_mib=mib, parameter=stock_line,
                                            excluded=(TRUST_BASE, TRUST_SIZE), storage=(0x00020002, 0))
                require((er2, ebase) == (r2, base), "eMMC control changed loader addresses")
                path.write_bytes(emmc)
                words = subprocess.check_output(["fdtget", "-ts", path, "/chosen", "bootargs"]).split()
                require([w for w in words if w.startswith(b"storagemedia=")] == [b"storagemedia=emmc"]
                        and b"androidboot.hardware=rk30board" in words, "missing factory eMMC arguments")
                trials = [(True, "stock-emmc", card, emmc), (False, "wrong-uuid", card, tree),
                          (True, "wrong-card", swapped, tree),
                          (True, "short-data", shortened_data(card, Path(tmp)), tree),
                          (True, "accept", card, tree)]
            for match, guard_case, disk, guest_tree in trials:
                xbc_uid = str(UUID(int=UUID(uid).int ^ 1)) if match is False else uid
                ramdisk = sd_bootconfig(payload, xbc_uid) if match is False else blob
                require(len(ramdisk) == len(blob), "changed XBC layout")
                run(ENTRY, kernel, r2, image, guest_tree, external_ramdisk=(base, ramdisk), synthetic_sd=disk,
                    virtio_rng=qemu_rng is not None, loader_regs=jumps[0] if jumps else None,
                    # Two interfaces expose a GIC target mask. Only dual mode starts CPU1.
                    memory_mib=mib + 512, cpus=2 if irq else 1, cntfrq=RATE if timer else None,
                    after_image=partial(observe, syms=syms, base=base, blob=ramdisk, stale=stale,
                                        mib=mib if measure and not stale else None, remap=remap,
                                        fdt_reservation=(r2, len(guest_tree) - 128) if guard_case else reservation,
                                        trust_gap=trust_gap, boot_cpu_only=boot_cpu_only,
                                        timer=timer, pid1=pid1, entry=entry, uid=xbc_uid, sd_match=match,
                                        guard_case=guard_case, check_seeder=check_seeder, builtin_rng=builtin_rng,
                                        tablet=tablet, dual=qemu_dual, vkms=qemu_vkms is not None,
                                        vkms_seconds=vkms_seconds, rng=qemu_rng is not None))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--memory", action="store_true", help="measure 512 MiB through init_IRQ entry")
    mode.add_argument("--full-stock", type=Path, help="stock DTB for the 1 GiB memory experiment")
    parser.add_argument("--boot-cpu-only", action="store_true",
                        help="skip platform secondary reset preparation and check the limit before PID 1")
    parser.add_argument("--rockchip-fixups", action="store_true",
                        help="model Rockchip FDT and initrd reservations and check them before CMA")
    parser.add_argument("--dw-crypto-v1", type=Path, metavar="DRIVER",
                        help="build the virtual Crypto v1 provider from pinned Rockchip source")
    parser.add_argument("--dw-require-render", action="store_true",
                        help="require the VM Rockchip render kernel, client and boot announcement")
    parser.add_argument("--dw-fence-composer", type=Path,
                        help="stage the pinned ARM fence experiment in a temporary LVDS desktop VM")
    parser.add_argument("--dw-web-window", action="store_true",
                        help="require PixelCopy of both VP9 frames during --dw-web-video")
    parser.add_argument("--dw-web-video", action="store_true",
                        help="launch the private VP9 WebView probe after the final --dw-early-home check")
    parser.add_argument("--dw-early-home", action="store_true",
                        help="sample the unlocked LVDS desktop before and after the user boot callback")
    parser.add_argument("--dw-stock-preload", action="store_true",
                        help="leave the app-zygote preload timeout untouched in the DW desktop guest")
    parser.add_argument("--dw-pmic-state", choices=("charge", "discharge"),
                        help="use --dw-desktop mid4x10_bus_test.ko with the sibling board monitor")
    parser.add_argument("--dw-camera-paired", action="store_true",
                        help="require YUV and JPEG from one Camera2 capture with a support query")
    parser.add_argument("--dw-camera-query", action="store_true",
                        help="require CameraDevice session support queries in all three suite modes")
    parser.add_argument("--dw-camera-all", action="store_true",
                        help="query and run burst, JPEG, repeat, paired and window checks in one boot")
    parser.add_argument("--dw-camera-suite", action="store_true",
                        help="run burst, JPEG and repeating Camera2 checks in one boot")
    parser.add_argument("--dw-camera-window", action="store_true",
                        help="check both rendered camera patterns with PixelCopy during repeating preview")
    parser.add_argument("--dw-camera-repeat", action="store_true",
                        help="run a repeating Camera2 request and wait for its final frame")
    parser.add_argument("--dw-camera-jpeg", action="store_true",
                        help="use a still JPEG instead of the --dw-camera2 preview burst")
    parser.add_argument("--dw-camera2", nargs=2, type=Path, metavar=("PROVIDER", "APK"),
                        help="run a Camera2 burst after --dw-early-home with simulated CIF")
    parser.add_argument("--dw-desktop", type=Path, metavar="POWER_TEST_KO",
                        help="check simulated Health and Launcher3 in the DW brightness guest")
    parser.add_argument("--dw-vm-runtime", action="store_true",
                        help="use the extended VM timeouts and storage profile for the LVDS brightness test")
    parser.add_argument("--dw-brightness", action="store_true", help="request display brightness changes in the DW VM")
    parser.add_argument("--dw-backlight", action="store_true", help="require HWC backlight detection with --dw-lvds")
    parser.add_argument("--dw-lvds-mapper", type=Path, help="pinned ARM Mapper5 with client metadata fix")
    parser.add_argument("--dw-lvds-gralloc", type=Path, help="private minigbm with Rockchip master release")
    parser.add_argument("--dw-lvds-mesa", type=Path, help="private VM Rockchip Softpipe package")
    parser.add_argument("--dw-lvds", action="store_true", help="probe Rockchip DRM in the shared DW guest")
    parser.add_argument("--dw-jitter", type=Path, metavar="LIBRARY",
                        help="exercise in-process jitter reseeding in the isolated DW monitor guest")
    parser.add_argument("--dw-withhold-rng", action="store_true",
                        help="negative control: keep the RNG module but omit the DW monitor guest RNG device")
    parser.add_argument("--dw-monitor-qemu", type=Path,
                        help="use a patched QEMU DesignWare host for the shared OP-TEE SD guest")
    parser.add_argument("--single-bank", action="store_true",
                        help="use one firmware bank and the DT no-map range in a guarded monitor boot")
    parser.add_argument("--sd-idblock", type=Path, nargs=2, metavar=("RKDEV_SRC", "MINI_LOADER"),
                        help="include the pinned normal SD boot block in the temporary card")
    parser.add_argument("--store-uboot", type=Path, metavar="RKBIN_INPUTS",
                        help="read verified U-Boot from the temporary guarded Android SD image")
    parser.add_argument("--selector-record", action="store_true",
                        help="read the SD selector from the guarded single-CPU image with --same-monitor")
    parser.add_argument("--same-monitor", action="store_true",
                        help="continue --relocated-entry in the paused reset VM via the private debugger")
    parser.add_argument("--relocated-entry", action="store_true",
                        help="include --loader-entry using the relocated OP-TEE reset guest")
    parser.add_argument("--loader-entry", action="store_true",
                        help="replay the stock bootrk Linux jump and pass its registers to QEMU")
    parser.add_argument("--loader-fdt", type=Path, help="execute private ARM relocation before --rockchip-fixups")
    parser.add_argument("--trust-gap", action="store_true",
                        help="simulate a prior 16 MiB DRAM exclusion at the RK3126 reference TrustOS address")
    parser.add_argument("--loader-args", choices=("stock", "android"),
                        help="run ARM argument builder with original or Android SD PARM in a temporary stock slot")
    parser.add_argument("--irq", action="store_true",
                        help="compare unmapped and virt GIC on in-place layout through time_init entry")
    parser.add_argument("--timer", action="store_true", help="follow first physical timer tick on virt GIC")
    parser.add_argument("--stock-slot", type=Path, nargs=3, metavar=("BOOT", "RECOVERY", "PARM"),
                        help="read back a private stock-layout SD boot slot before --tablet-system")
    disk = parser.add_mutually_exclusive_group()
    disk.add_argument("--qemu-monitor", type=Path, nargs=3, metavar=("WORK", "AOSP", "HAL"),
                      help="stage a private Android image with a virtual RK RAM monitor and stock slot")
    disk.add_argument("--tablet-system", type=Path,
                      help="copy raw tablet /system into a fresh GPT and observe early Android services")
    disk.add_argument("--synthetic-sd", action="store_true",
                        help="test matching and wrong UUIDs on a fresh GPT card with --product --full-stock")
    parser.add_argument("--check-seeder-args", action="store_true",
                        help="check the actual prng_seeder exec in a single-core --tablet-system boot")
    parser.add_argument("--vkms-seconds", type=int,
                        help="sample for 5 to 600 seconds in 5s steps and require two distinct nonuniform frames")
    parser.add_argument("--qemu-vq0", action="store_true",
                        help="verify the VQ0 download with --qemu-h5 (default ROM 0)")
    parser.add_argument("--qemu-rom", type=int, choices=(0, 1), default=0,
                        help="select the simulated controller revision for --qemu-vq0")
    parser.add_argument("--check-all-uprobes", action="store_true",
                        help="require the complete Android 17 UprobeStats pin set")
    parser.add_argument("--check-generic-uprobes", action="store_true",
                        help="require both maps and all seven generic UprobeStats programs with --qemu-monitor")
    parser.add_argument("--qemu-sd-guard", action="store_true",
                        help="verify SD and eMMC arguments with a guarded PID 1 on the disposable SD slot")
    parser.add_argument("--qemu-low-rate", action="store_true", help="stage the quiet boot animation in QEMU")
    parser.add_argument("--qemu-monitor-health", type=Path, metavar="POWER_TEST_KO",
                        help="read a simulated AXP192 through Android BatteryService with VM runtime and preopt")
    parser.add_argument("--qemu-wakeup-stats", action="store_true",
                        help="stage supply wakeup labels and check live BatteryStats in SD Health or DW desktop")
    parser.add_argument("--qemu-storage-trace", action="store_true",
                        help="trace storage session timing on the disposable SD desktop")
    parser.add_argument("--qemu-media-speed", action="store_true",
                        help="compile MediaProvider for Cortex-A7 in the temporary SD desktop image")
    parser.add_argument("--qemu-single-queue", action="store_true",
                        help="limit normal broadcast delivery to one process queue on the disposable SD desktop")
    parser.add_argument("--qemu-compact-heap", action="store_true",
                        help="use 1 GiB tablet ART free-space targets on the disposable SD desktop")
    parser.add_argument("--qemu-monitor-desktop", action="store_true",
                        help="continue the SD Health trial through user unlock and focused Launcher3")
    parser.add_argument("--qemu-monitor-usb", action="store_true",
                        help="verify one guest-only ADB enumeration with --qemu-monitor-health or --dw-desktop")
    parser.add_argument("--qemu-monitor-framework", action="store_true",
                        help="wait for system_server and changing VKMS frames in the SD slot")
    parser.add_argument("--qemu-monitor-graphics", nargs=2, type=Path, metavar=("VKMS_KO", "VM_RAW"),
                        help="stage virtual graphics for a longer --qemu-monitor run")
    parser.add_argument("--qemu-h5-client", type=Path, help="run the Android Binder probe with --qemu-vq0")
    parser.add_argument("--qemu-h5", type=Path, metavar="H5_TEST_KO",
                        help="exercise Realtek H5 on a simulated UART with --qemu-radio")
    parser.add_argument("--qemu-radio", type=Path, metavar="RADIO_PRIVATE",
                        help="include the RTL8723BS modules and verify private firmware in --qemu-monitor")
    parser.add_argument("--qemu-rng", type=Path, help="private virt-rng directory for --tablet-system or --qemu-monitor")
    parser.add_argument("--qemu-quad", action="store_true",
                        help="use four Cortex-A7 CPUs via PSCI. For DW LVDS replace --boot-cpu-only with this flag")
    parser.add_argument("--qemu-dual", action="store_true",
                        help="use two virt CPUs via PSCI. For DW LVDS replace --boot-cpu-only with this flag")
    parser.add_argument("--qemu-vkms", type=Path, help="instrumented vkms.ko for a private VM system only")
    init = parser.add_mutually_exclusive_group()
    init.add_argument("--product", type=Path, help="run product ramdisk/init through first-stage partition discovery")
    init.add_argument("--pid1", action="store_true", help="run a diskless ARM getpid probe after the tick")
    args = parser.parse_args()
    try:
        early(args.build, memory=args.memory, full_stock=args.full_stock, irq=args.irq, timer=args.timer,
              pid1=args.pid1, boot_cpu_only=args.boot_cpu_only, product=args.product,
              synthetic_sd=args.synthetic_sd, tablet_system=args.tablet_system, check_seeder=args.check_seeder_args,
              qemu_vkms=args.qemu_vkms, vkms_seconds=args.vkms_seconds, qemu_dual=args.qemu_dual,
              qemu_rng=args.qemu_rng, stock_slot=args.stock_slot, rockchip_fixups=args.rockchip_fixups,
              loader_entry=args.loader_entry, relocated_entry=args.relocated_entry, same_monitor=args.same_monitor,
              selector_record=args.selector_record, store_uboot=args.store_uboot,
              single_bank=args.single_bank, sd_idblock=args.sd_idblock, dw_monitor_qemu=args.dw_monitor_qemu,
              dw_withhold_rng=args.dw_withhold_rng, dw_crypto_v1=args.dw_crypto_v1, dw_jitter=args.dw_jitter,
              dw_vm_runtime=args.dw_vm_runtime, dw_desktop=args.dw_desktop, dw_lvds_mapper=args.dw_lvds_mapper,
              dw_fence_composer=args.dw_fence_composer, dw_pmic_state=args.dw_pmic_state,
              dw_stock_preload=args.dw_stock_preload, dw_early_home=args.dw_early_home, dw_web_video=args.dw_web_video,
              dw_camera2=args.dw_camera2, dw_camera_jpeg=args.dw_camera_jpeg,
              dw_camera_repeat=args.dw_camera_repeat, dw_camera_suite=args.dw_camera_suite,
              dw_camera_query=args.dw_camera_query, dw_camera_paired=args.dw_camera_paired,
              dw_camera_window=args.dw_camera_window, dw_camera_all=args.dw_camera_all,
              dw_web_window=args.dw_web_window, dw_require_render=args.dw_require_render,
              dw_brightness=args.dw_brightness, dw_backlight=args.dw_backlight, dw_lvds=args.dw_lvds,
              dw_lvds_mesa=args.dw_lvds_mesa, dw_lvds_gralloc=args.dw_lvds_gralloc,
              check_generic_uprobes=args.check_generic_uprobes, check_all_uprobes=args.check_all_uprobes,
              loader_fdt=args.loader_fdt, loader_args=args.loader_args, trust_gap=args.trust_gap,
              qemu_monitor=args.qemu_monitor, qemu_radio=args.qemu_radio, qemu_h5=args.qemu_h5,
              qemu_vq0=args.qemu_vq0, qemu_rom=args.qemu_rom, qemu_h5_client=args.qemu_h5_client,
              qemu_monitor_graphics=args.qemu_monitor_graphics,
              qemu_monitor_framework=args.qemu_monitor_framework, qemu_sd_guard=args.qemu_sd_guard,
              qemu_monitor_health=args.qemu_monitor_health, qemu_low_rate=args.qemu_low_rate,
              qemu_monitor_usb=args.qemu_monitor_usb, qemu_monitor_desktop=args.qemu_monitor_desktop,
              qemu_compact_heap=args.qemu_compact_heap, qemu_single_queue=args.qemu_single_queue,
              qemu_media_speed=args.qemu_media_speed, qemu_storage_trace=args.qemu_storage_trace,
              qemu_wakeup_stats=args.qemu_wakeup_stats, qemu_quad=args.qemu_quad)
    except TabletBlocked as error:
        raise SystemExit(str(error)) from None
    stage = "time_init" if args.irq else "IRQ initialization"
    end = "after tick_periodic" if args.timer else f"before {stage}"
    if args.qemu_monitor_desktop or args.dw_desktop:
        print("Observed the Android desktop on the virtual SD guest. No physical boot tested.")
    elif args.tablet_system or args.qemu_monitor:
        print("Stopped after observing early Android services. No boot completion or physical boot tested.")
    elif args.synthetic_sd:
        print("Stopped in first stage. No Android second stage or physical boot tested.")
    elif args.product:
        print("Stopped at first-stage mount failure. No Android second stage or physical boot tested.")
    elif args.pid1:
        print("Stopped in test PID 1. No physical firmware or Android userspace tested.")
    else:
        print(f"Stopped {end}. No physical firmware or userspace tested.")
