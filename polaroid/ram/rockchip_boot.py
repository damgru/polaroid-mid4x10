"""Virtual Rockchip monitor loader shared by Android ARM guests."""
import os
from pathlib import Path
import re
import subprocess
import sys


SOURCE = Path(__file__).resolve().parents[1] / "kernel/optee-link"


def layout(work):
    config = dict(line.split("=", 1) for line in (work / "out/conf.mk").read_text().splitlines()
                  if "=" in line)
    base, size, shm, shared = (int(config["CFG_" + key], 0) for key in
                                ("TZDRAM_START", "TZDRAM_SIZE", "SHMEM_START", "SHMEM_SIZE"))
    ram_base = 0x60000000 if base == 0x68400000 else 0x40000000
    split = base == ram_base + 0x08400000
    if (base, size, shm, shared) not in (
            (ram_base + 0x08400000, 0xe00000, ram_base + 0x09200000, 0x200000),
            (0xb0000000, 0x1000000, 0xb1000000, 0x200000)):
        raise ValueError("unexpected monitor memory layout")
    return ram_base, split, base, size, shm, config.get("CFG_PL011") == "y"


def memory_base(work):
    return layout(work)[0]


def verify_handoff(log, *, split, ram_base=0x40000000, logo=False, trust_nomap=False):
    if trust_nomap and not logo:
        raise ValueError("trust no-map requires the RK3126 board layout")
    if not log.startswith(b"OPTEE UID CAPS SHM PASS\n") or b"OPTEE FAIL" in log:
        raise ValueError("nonsecure OP-TEE discovery failed")
    if logo and (not split or ram_base != 0x60000000):
        raise ValueError("unexpected logo layout")
    if split:
        banks = re.findall(rb"node +0: \[mem (0x[0-9a-f]+)-(0x[0-9a-f]+)\]", log)
        expected = [(ram_base, ram_base + 0x083fffff), (ram_base + 0x09400000, ram_base + 0x3fffffff)]
        if logo:
            if log.count(b"0x9dc00000..0x9fbfffff (32768 KiB) nomap non-reusable boot-logo@9dc00000") != 1:
                raise ValueError("missing board logo reservation")
            expected[1:] = [(0x69400000, 0x9dbfffff), (0x9dc00000, 0x9fbfffff), (0x9fc00000, 0x9fffffff)]
        if trust_nomap:
            if log.count(b"0x68400000..0x693fffff (16384 KiB) nomap non-reusable optee@68400000") != 1:
                raise ValueError("missing OP-TEE no-map reservation")
            expected.insert(1, (0x68400000, 0x693fffff))
        if [(int(lo, 16), int(hi, 16)) for lo, hi in banks] != expected:
            raise ValueError("unexpected Linux memory banks")
    total = b"K/1032192K available" if split and not trust_nomap else b"K/1048576K available"
    pos = 0
    markers = (total, b"optee: dynamic shared memory is enabled", b"optee: initialized driver")
    for marker in markers:
        if log.count(marker) != 1 or log.find(marker, pos) < 0:
            raise ValueError(f"missing, repeated or out of order {marker!r}")
        pos = log.index(marker, pos) + len(marker)
    return pos


def check_virtual_gic(work, *, dw_alias=False):
    header = work / "src/core/arch/arm/plat-mid4x10/platform_config.h"
    # Also accept the original contiguous virt build.
    defines = dict(re.findall(r"^#define (GIC\w+) (0x[0-9a-f]+)$", header.read_text(), re.M))
    if defines.get("GICD_BASE") == "0x08000000" and defines.get("GICC_BASE") == "0x08010000":
        return
    alias = {"GIC_BASE": "0x10139000", "GIC_SIZE": "0x2000",
             "GICD_BASE": "0x10139000", "GICC_BASE": "0x1013a000"}
    if not dw_alias or defines != alias:
        raise ValueError("requires a virtual GIC, never use a board ELF")
    config = set((work / "out/conf.mk").read_text().splitlines())
    if not {"PLATFORM=mid4x10", "PLATFORM_FLAVOR=virtrkgic", "CFG_PL011=y",
            "CFG_TEE_CORE_NB_CORE=1", "CFG_TZDRAM_START=0x68400000"} <= config:
        raise ValueError("expected single-core virtual RK GIC alias build")
    # Match the literal pool inside the actual boot routine, not unrelated
    # constants elsewhere in the image. GNU nm clears the Thumb entry bit.
    core = work / "out/core"
    prefix = os.environ.get("CROSS_COMPILE", "arm-linux-gnueabihf-")
    symbols = subprocess.check_output([prefix + "nm", "-S", "--defined-only", core / "tee.elf"], text=True)
    found = re.findall(r"^([0-9a-f]+) ([0-9a-f]+) T boot_primary_init_intc$", symbols, re.M)
    if len(found) != 1:
        raise ValueError("missing unique virtual monitor GIC initializer")
    address, size = (int(field, 16) for field in found[0])
    offset = address - 0x68400000
    pager = (core / "tee-pager_v2.bin").read_bytes()
    if not 0 <= offset < offset + size <= len(pager):
        raise ValueError("virtual GIC initializer outside pager")
    code = pager[offset:offset + size]
    if not all(int(alias[name], 16).to_bytes(4, "little") in code for name in ("GICD_BASE", "GICC_BASE")):
        raise ValueError("missing linked RK GIC addresses")


def stop_snapshot(vm):
    """Give QEMU time to flush the disposable SD overlay before reaping it."""
    if vm.poll() is None:
        vm.terminate()
        try:
            vm.wait(timeout=10)
            return
        except subprocess.TimeoutExpired:
            vm.kill()
    vm.wait()


def monitor_env(dw_qemu, *, crypto=False, lvds=False):
    env = os.environ.copy()
    env.pop("MID4X10_MINI_SRAM", None)
    for key in ("MID4X10_GIC_ALIAS", "MID4X10_EMPTY_SLOT", "MID4X10_CARD", "MID4X10_LVDS", "MID4X10_STOCK_TIMING", "MID4X10_RNG",
                "MID4X10_POWER_KEY"):
        env.pop(key, None)
    if dw_qemu:
        env.update(MID4X10_GIC_ALIAS="1", MID4X10_CARD="1")
        if lvds:
            env["MID4X10_LVDS"] = "1"
        if crypto:
            env["MID4X10_RNG"] = "1"
    return env


def command(work, tmp, kernel, ram, args, card=None, *, product_boot=False, touch=False,
            relocated_tree=None, trace_rng=False, dual=False, quad=False, loader_regs=None, stock_reset=None,
            dw_qemu=None, withhold_rng=False):
    if withhold_rng and (not dw_qemu or not stock_reset or trace_rng):
        raise ValueError("RNG control requires a DW shared monitor without tracing")
    check_virtual_gic(work, dw_alias=bool(dw_qemu))
    ram_base, split, base, size, shm, console = layout(work)
    rkram = ram_base == 0x60000000
    if relocated_tree is not None and not (rkram and product_boot and card and not touch):
        raise ValueError("relocated tree requires the RK RAM product with a virtual SD card")
    cores = set((work / "out/conf.mk").read_text().splitlines())
    if dual and quad:
        raise ValueError("choose a single CPU profile")
    count = 4 if quad else 2 if dual else 1
    if dual or quad:
        profile = "four-core" if quad else "two-core"
        if relocated_tree is None or not {f"CFG_TEE_CORE_NB_CORE={count}", "CFG_PSCI_ARM32=y",
                                          "CFG_BOOT_SECONDARY_REQUEST=y"} <= cores:
            raise ValueError(f"SD boot needs the virtual {profile} PSCI monitor")
    elif cores.intersection({"CFG_TEE_CORE_NB_CORE=2", "CFG_TEE_CORE_NB_CORE=4"}):
        raise ValueError("two-core or four-core monitor requires matching SMP boot")
    if product_boot and (not split or not console):
        raise ValueError("full product requires a split virtual build with secure PL011")
    if split and any(arg.startswith("mem=") for arg in args.split()):
        raise ValueError("mem= would overwrite the split Linux banks")
    if not split:
        args += " mem=1024M"
    core = work / "out/core/tee-pager_v2.bin"
    prefix = os.environ.get("CROSS_COMPILE", "arm-linux-gnueabihf-")
    if rkram:
        # Match the stock header and force the ARM decompressor relocation.
        # check_boot_memory verifies the Image, BSS, stack and heap fit below
        # 0x62000000. Keep the nonsecure trampoline above that workspace.
        image = kernel.resolve(strict=True)
        if image.parts[-4:] != ("arch", "arm", "boot", "zImage"):
            raise ValueError("RK RAM layout requires a Linux build tree")
        subprocess.run([sys.executable, "-B", SOURCE.parents[1] / "check_boot_memory.py",
                        image.parents[3], "--bounds-only"], check=True)
    entry = 0x63000000 if rkram else 0x41000000
    kernel_addr = 0x60408000 if rkram else 0x44000000
    dtb_addr = 0x65600000 if rkram else 0x46000000
    symbols = []
    if loader_regs is not None:
        if relocated_tree is None or loader_regs not in (
                (0, 3066, dtb_addr, 0x60005b34, 0x62000000),
                (0, 3066, dtb_addr, 0x6594eb34, 0x62000000)):
            raise ValueError("unexpected bootrk Linux entry")
        # bootrk overrides the header load address. Its 12 MiB zImage
        # window ends below the nonsecure trampoline at 0x63000000.
        _, machine_id, _, link, kernel_addr = loader_regs
        symbols = ["--defsym", f"BOOTRK_LR={link}", "--defsym", f"MACHINE_ID={machine_id}"]
    if stock_reset is not None:
        if (((dual or quad) and not dw_qemu) or f"CFG_TEE_CORE_NB_CORE={count}" not in cores or
                loader_regs != (0, 3066, dtb_addr, 0x6594eb34, 0x62000000)):
            raise ValueError("stock reset requires matching relocated bootrk monitor")
        symbols.extend(["--defsym", "SHARED_BOOT=1"])
    obj = tmp / "monitor.o"
    subprocess.run([prefix + "as", *symbols, *(["--defsym", "DUAL=1"] if dual or quad else []),
                    "--defsym", f"TEE_BASE={base}", "--defsym", f"SHM_BASE={shm}",
                    "--defsym", f"NS_ENTRY={ram_base if stock_reset is not None else entry}", "--defsym", f"DTB_ADDR={dtb_addr}",
                    "--defsym", f"KERNEL_ADDR={kernel_addr}", SOURCE / "monitor.S", "-o", obj], check=True)
    for section in ("text", "nonsecure"):
        subprocess.run([prefix + "objcopy", "-j", "." + section, "-O", "binary",
                        obj, tmp / section], check=True)
    tree = tmp / "virt.dtb"
    machine = "virt,secure=on,gic-version=2,highmem=off"
    # QEMU virt always starts RAM at 0x40000000. Neither guest uses the
    # lower 512 MiB in the RK layout. Never expose it in the guest DT.
    mib = 1536 if rkram else (1024 if split else 2048)
    cpu = "cortex-a7" if relocated_tree is None else "cortex-a7,cntfrq=24000000"
    cmd = ["qemu-system-arm", "-cpu", cpu, "-m", str(mib), "-smp", str(count),
           "-nodefaults", "-nic", "none", "-display", "none", "-serial", "stdio",
           "-monitor", "none", "-no-reboot"]
    if product_boot:
        cmd.extend(["-serial", "file:" + str(tmp / "secure.log")])
        if trace_rng:
            # The relocated SD tree describes only the first virtio transport.
            cmd.extend(["-object", "rng-random,id=entropy,filename=/dev/urandom",
                        "-device", "virtio-rng-device,rng=entropy,bus=virtio-mmio-bus.0",
                        "-trace", "enable=virtio_rng_pushed,file=" + str(tmp / "rng.trace")])
        elif not withhold_rng:
            cmd.extend(["-device", "virtio-rng-device"])
    if touch:
        cmd.extend(["-global", "virtio-mmio.force-legacy=false",
                    "-device", "virtio-keyboard-device,id=touchgate"])
    if dw_qemu:
        if not (card and product_boot and relocated_tree is not None and loader_regs
                and card.is_file() and not card.is_symlink() and card.stat().st_size == 4 << 30):
            raise ValueError("DW monitor needs private board media and bootrk registers")
        cmd[0] = str(dw_qemu.resolve(strict=True))
    if card is not None:
        cmd.extend(["-drive", f"if=none,id=sys,format=raw,snapshot=on,file={card}"])
        if dw_qemu:
            cmd.extend(["-device", "sd-card,bus=mid-sd,drive=sys"])
        else:
            cmd.extend(["-device", "sdhci-pci", "-device", "sd-card,drive=sys"])
    initrd_base = 0x65bf0000 if rkram else (0x4a000000 if split else 0x48000000)
    ram_limit = base - initrd_base if rkram else 0x8000000
    if relocated_tree is not None:
        # Keep the loader's header, reservations and XBC addresses unchanged.
        if stock_reset is None:
            tree.write_bytes(relocated_tree)
    else:
        subprocess.run([*cmd, "-M", f"{machine},dumpdtb={tree}"], check=True, timeout=10)
        if split:
            node = f"/memory@{ram_base:x}"
            if rkram:
                subprocess.run(["fdtput", "-r", tree, "/memory@40000000"], check=True)
                subprocess.run(["fdtput", "-p", "-ts", tree, node, "device_type", "memory"], check=True)
            subprocess.run(["fdtput", "-tx", tree, node, "reg", "0", f"{ram_base:x}", "0", "08400000",
                            "0", f"{ram_base + 0x09400000:x}", "0", "36c00000"], check=True)
        subprocess.run(["fdtput", "-ts", tree, "/chosen", "bootargs", args], check=True)
        for key, offset in (("start", 0), ("end", ram.stat().st_size)):
            subprocess.run(["fdtput", "-tu", tree, "/chosen", "linux,initrd-" + key,
                            str(initrd_base + offset)], check=True)
        for key, value in (("compatible", "linaro,optee-tz"), ("method", "smc")):
            subprocess.run(["fdtput", "-p", "-ts", tree, "/firmware/optee", key, value], check=True)
    cmd.extend(["-M", machine, "-bios", tmp / "text"])
    loads = [(core, base, size), (tmp / "nonsecure", entry, 0x100000)]
    if stock_reset is not None:
        loads.append((stock_reset, ram_base, 0x100000))
    else:
        loads.extend([(kernel, kernel_addr, 0xc00000 if rkram else 0x2000000),
                      (tree, dtb_addr, 0x100000), (ram, initrd_base, ram_limit)])
    for path, addr, limit in loads:
        if not path.is_file() or not 0 < path.stat().st_size <= limit or "," in str(path):
            raise ValueError("invalid virtual loader input")
        cmd.extend(["-device", f"loader,file={path},addr={addr:#x},force-raw=on"])
    return cmd, split
