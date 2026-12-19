#!/usr/bin/env bash
# Build the upstream ARM counter tests for the disposable QEMU kernel only.
set -euo pipefail
out=$(realpath "${1:?expected a built SD network kernel directory}")
src=$(realpath "$out/source")
test -s "$out/Module.symvers"
grep -qx CONFIG_BPF_JIT_ALWAYS_ON=y "$out/.config"
dir="$out/counter-test"
mkdir "$dir"
echo 'obj-m := counter_test.o' > "$dir/Makefile"
# The upstream test_range cannot express two disjoint ranges. Select the
# non-fetching 32-bit and 64-bit adds by name, leaving their bodies intact.
sed '/^static .*int test_bpf(void)$/,/^}/ {
    /if (exclude_test(i))/i\		if (!strstr(tests[i].descr, "BPF_ATOMIC | BPF_W, BPF_ADD:") \&\&\
		    !strstr(tests[i].descr, "BPF_ATOMIC | BPF_DW, BPF_ADD:"))\
			continue;
}' "$src/lib/test_bpf.c" > "$dir/counter_test.c"
grep -Fq 'strstr(tests[i].descr, "BPF_ATOMIC | BPF_DW, BPF_ADD:")' "$dir/counter_test.c"
make -s -C "$src" O="$out" ARCH=arm LLVM=1 M="$dir" modules
