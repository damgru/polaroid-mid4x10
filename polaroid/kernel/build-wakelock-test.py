#!/usr/bin/env python3
"""Build a test-only ARMv7 module from Linux v7.3.9 outside the product."""
import argparse
import hashlib
from pathlib import Path
import subprocess

SHA256 = "ff4960bcc734f00c44b23e5501e5a65c9e95e81f455182ffa7f839000e402767"


def names():
    selected = []

    def basic(width, op, expr):
        for suffix in ("", " side effects, r10", " side effects, r0", " fetch"):
            selected.append(f"BPF_ATOMIC | BPF_{width}, BPF_{op}: Test{suffix}: {expr}")

    for width in ("W", "DW"):
        basic(width, "ADD", "0x12 + 0xab = 0xbd")
    basic("DW", "ADD | BPF_FETCH", "0x12 + 0xab = 0xbd")
    basic("DW", "XCHG", "0x12 xchg 0xab = 0xab")
    for suffix in ("successful return", "successful store", "failure return",
                   "failure store", "side effects"):
        selected.append("BPF_ATOMIC | BPF_DW, BPF_CMPXCHG: Test " + suffix)
    for group in ("register combinations", "all operand magnitudes"):
        for op in ("ADD_FETCH", "XCHG", "CMPXCHG"):
            selected.append(f"ATOMIC_DW_{op}: {group}")
    return selected


def select(raw, selected):
    if hashlib.sha256(raw).hexdigest() != SHA256:
        raise ValueError("unexpected lib/test_bpf.c")
    source = raw.decode()
    begin = source.index("static __init int test_bpf(void)")
    end = source.index("\n}", begin)
    body = source[begin:end]
    rows = "".join(f'\t\t"{name}",\n' for name in selected)
    body = body.replace("\tint i, err_cnt", """\tstatic const char * const expected[] = {
""" + rows + """\t};
\tsize_t next = 0;
\tint i, err_cnt""")
    body = body.replace("\t\tif (exclude_test(i))", """\t\tif (next == ARRAY_SIZE(expected) ||
\t\t    strcmp(tests[i].descr, expected[next]))
\t\t\tcontinue;
\t\tnext++;
\t\tif (exclude_test(i))""")
    body = body.replace("\treturn err_cnt ? -EINVAL : 0;", """\tif (err_cnt || pass_cnt != ARRAY_SIZE(expected) ||
\t    run_cnt != pass_cnt || jit_cnt != run_cnt)
\t\treturn -EINVAL;
\tpr_info("MID4X10 atomic suite %d verified\\n", pass_cnt);
\treturn 0;""")
    return source[:begin] + body + source[end:]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("target", type=Path)
    args = parser.parse_args()
    out, target = args.out.resolve(), args.target.resolve()
    src = (out / "source").resolve()
    cfg = (out / ".config").read_text().splitlines()
    for flag in ("ARM", "CPU_V7", "AEABI", "MODULES", "BPF_JIT", "BPF_JIT_ALWAYS_ON"):
        if f"CONFIG_{flag}=y" not in cfg:
            parser.error("missing CONFIG_" + flag)
    if "CONFIG_CPU_BIG_ENDIAN=y" in cfg or (out / "include/config/kernel.release").read_text().strip() != "7.3.9":
        parser.error("expected little-endian Linux 7.3.9")
    selected = names()
    text = select((src / "lib/test_bpf.c").read_bytes(), selected)
    target.mkdir()
    (target / "Makefile").write_text("obj-m := counter_test.o\n")
    (target / "counter_test.c").write_text(text)
    subprocess.run(["make", "-j1", "-s", "-C", src, f"O={out}", "ARCH=arm",
                    "LLVM=1", f"M={target}", "modules"], check=True)
    data = (target / "counter_test.ko").read_bytes()
    if any((name.encode() + b"\0") not in data for name in selected):
        parser.error("missing test names")
    print(f"ARM module prepared, {len(selected)} cases require execution")


if __name__ == "__main__":
    main()
