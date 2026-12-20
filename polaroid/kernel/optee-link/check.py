"""Check both device trees and the compile-only RK3126 OP-TEE ELF."""

import argparse
import re
import subprocess
import zlib
from pathlib import Path

from elftools.elf.elffile import ELFFile


def check(condition, label):
    if not condition:
        raise ValueError(label)


def prop(t, node, name, kind="x"):
    s = subprocess.check_output(["fdtget", "-t" + kind, t, node, name], text=True).strip()
    return [int(i, 16) for i in s.split()] if kind == "x" else s


def check_embedded(core, expected):
    name = "ts_bin_46eee590cc4b4827b27364ca305b3ae2"
    symbols = core.get_section_by_name(".symtab").get_symbol_by_name(name)
    check(symbols and len(symbols) == 1, "missing or ambiguous early TA")
    symbol = symbols[0]
    addr, size = symbol["st_value"], symbol["st_size"]
    loads = [seg for seg in core.iter_segments() if seg["p_type"] == "PT_LOAD"
             and seg["p_vaddr"] <= addr < addr + size <= seg["p_vaddr"] + seg["p_filesz"]]
    check(len(loads) == 1, "early TA outside file-backed LOAD")
    offset = addr - loads[0]["p_vaddr"]
    compressed = loads[0].data()[offset:offset + size]
    decoder = zlib.decompressobj()
    actual = decoder.decompress(compressed, len(expected) + 1)
    check(decoder.eof and not decoder.unused_data and actual == expected, "embedded TA mismatch")


def audit(w, board, stock, ta=None, vm_core=None):
    g = "/interrupt-controller@10139000"
    regs = prop(stock, g, "reg")
    check(regs == prop(board, g, "reg")[:4] == [0x10139000, 4096, 0x1013A000, 4096], "GIC")
    check(prop(board, g, "compatible", "s") == "arm,cortex-a7-gic", "GIC compatible")
    check(
        prop(stock, "/clocks", "ranges")[1]
        == prop(board, "/clock-controller@20000000", "reg")[0]
        == 0x20000000,
        "CRU",
    )
    check(
        prop(stock, "/pinctrl@20008000", "reg")[0]
        == prop(board, "/syscon@20008000", "reg")[0]
        == 0x20008000,
        "GRF",
    )
    for i in range(4):
        cpu = f"/cpus/cpu@{0xF00 + i:x}"
        check(
            prop(stock, f"/cpus/cpu@{i}", "reg") == prop(board, cpu, "reg") == [0xF00 + i],
            "MPIDR",
        )
        check(prop(board, cpu, "compatible", "s") == "arm,cortex-a7", "CPU type")
    check(prop(board, "/cpus", "enable-method", "s") == "rockchip,rk3036-smp", "Linux SMP")
    check(
        prop(board, "/timer", "interrupts")[:6]
        == prop(stock, "/timer", "interrupts")
        == [1, 13, 0xF04, 1, 14, 0xF04],
        "PPI",
    )
    check(
        prop(stock, "/serial@20068000", "reg") == prop(board, "/serial@20068000", "reg")
        and prop(board, "/serial@20068000", "status", "s") == "disabled",
        "UART2",
    )
    check(prop(board, "/memory@60000000", "reg") == [0x60000000, 0x20000000], "Linux probe memory")
    plat = w / "src/core/arch/arm/plat-mid4x10"
    const = {
        k: int(v, 16)
        for k, v in re.findall(
            r"#define (\w+) (0x[0-9a-f]+)", (plat / "platform_config.h").read_text()
        )
    }
    for name, addr in [
        ("GIC_BASE", regs[0]),
        ("GICD_BASE", regs[0]),
        ("GICC_BASE", regs[2]),
        ("GIC_SIZE", regs[3] + regs[1]),
        ("CRU_BASE", 0x20000000),
        ("GRF_BASE", 0x20008000),
    ]:
        check(const[name] == addr, name)
    cfg = dict(
        line.split("=", 1) for line in (w / "out/conf.mk").read_text().splitlines() if "=" in line
    )
    for name, value in [
        ("GIC", "y"),
        ("ARM32_core", "y"),
        ("ARM64_core", "n"),
        ("EARLY_CONSOLE", "n"),
        ("8250_UART", "n"),
        ("DT", "n"),
        ("PSCI_ARM32", "n"),
        ("BOOT_SECONDARY_REQUEST", "n"),
        ("TEE_CORE_NB_CORE", "1"),
    ]:
        check(cfg["CFG_" + name] == value, name)
    a, n, b, m = [
        int(cfg["CFG_" + s], 0)
        for s in ("TZDRAM_START", "TZDRAM_SIZE", "SHMEM_START", "SHMEM_SIZE")
    ]
    check(
        0xA0000000 <= a < a + n <= b < b + m <= 2**32,
        "synthetic addresses must be outside tablet DRAM",
    )
    print(
        "DT PASS: 4 Cortex-A7 IDs, GICD/GICC, CRU/GRF bases, physical timer PPIs. UART2 disabled in board DT."
    )
    print(
        "Build PASS: single core, no PSCI, UART or DT console. Synthetic layout outside 1 GiB RAM."
    )
    with (w / "out/core/tee.elf").open("rb") as f:
        e = ELFFile(f)
        check(e.elfclass == 32 and e.header.e_machine == "EM_ARM" and e.little_endian, "CPU")
        segments = [x for x in e.iter_segments() if x.header.p_type == "PT_LOAD"]
        check(
            segments
            and all(
                a <= s.header.p_paddr < s.header.p_paddr + s.header.p_memsz <= a + n
                for s in segments
            ),
            "LOAD bounds",
        )
        check(
            any(
                s.header.p_flags & 1
                and s.header.p_vaddr <= e.header.e_entry < s.header.p_vaddr + s.header.p_filesz
                for s in segments
            ),
            "entry outside executable",
        )
        check(not vm_core or ta, "VM comparison requires --ta")
        if ta:
            check(cfg.get("CFG_EARLY_TA") == cfg.get("CFG_EARLY_TA_COMPRESS") == "y",
                  "compressed early TA disabled")
            check(0 < ta.stat().st_size <= 16 << 20, "TA size")
            with ta.open("rb") as stream:
                app = ELFFile(stream)
                check(app.elfclass == 32 and app.little_endian and app["e_machine"] == "EM_ARM"
                      and app["e_type"] == "ET_DYN", "TA architecture")
            expected = ta.read_bytes()
            check_embedded(e, expected)
            if vm_core:
                check(not vm_core.samefile(w / "out/core/tee.elf"), "same core")
                with vm_core.open("rb") as stream:
                    guest = ELFFile(stream)
                    check(guest["e_entry"] != e["e_entry"], "same platform entry")
                    check_embedded(guest, expected)
            print("Early TA PASS:", len(expected), "bytes in", "both cores" if vm_core else "board core")
        syms = {s.name: s for s in e.get_section_by_name(".symtab").iter_symbols()}
        check(
            not any(re.search("uart|serial8250|psci_rk322x", s, re.IGNORECASE) for s in syms),
            "unexpected console/PSCI",
        )
        check("boot_primary_init_intc" in syms, "no interrupt initialization")
        init = syms["boot_primary_init_intc"]
        section = e.get_section(init.entry.st_shndx)
        start = (init.entry.st_value & ~1) - section.header.sh_addr
        code = section.data()[start : start + init.entry.st_size]
        check(all(x.to_bytes(4, "little") in code for x in regs[::2]), "linked GIC addresses")
        if any(segment.header.p_flags & 3 == 3 for segment in segments):
            print("Warning: writable executable LOAD segment. Never boot this ELF.")
    print(
        "ELF PASS: ARM32, linked GIC constants, no UART symbols. LOAD count",
        len(segments),
        "bytes including BSS",
        sum(s.header.p_memsz for s in segments),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("board", type=Path)
    parser.add_argument("stock", type=Path)
    parser.add_argument("--ta", type=Path, help="expected stripped ARM32 early TA")
    parser.add_argument("--vm-core", type=Path, help="also compare --ta with the QEMU OP-TEE ELF")
    args = parser.parse_args()
    audit(args.work, args.board, args.stock, args.ta, args.vm_core)
