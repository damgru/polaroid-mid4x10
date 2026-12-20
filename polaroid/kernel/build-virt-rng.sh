#!/usr/bin/env bash
# Build the missing upstream hwrng modules against an existing QEMU kernel.
set -euo pipefail
[[ $# == 1 ]] || { echo "usage: $0 VM_BUILD" >&2; exit 2; }
out=$(realpath "$1")
src="$out/source/drivers/char/hw_random"
grep -qx 'CONFIG_VIRTIO_MMIO=y' "$out/.config"
builtin=0
if grep -qx 'CONFIG_HW_RANDOM=y' "$out/.config"; then
    grep -qx '# CONFIG_HW_RANDOM_VIRTIO is not set' "$out/.config"
    builtin=1
else
    grep -qx '# CONFIG_HW_RANDOM is not set' "$out/.config"
fi
test -s "$out/Module.symvers"
dir="$out/virt-rng"
mkdir "$dir"
cp "$src/virtio-rng.c" "$dir/"
if ((builtin)); then
    echo 'obj-m := virtio-rng.o' > "$dir/Makefile"
else
    cp "$src/core.c" "$dir/"
    printf '%s\n' 'obj-m := rng-core.o virtio-rng.o' 'rng-core-y := core.o' > "$dir/Makefile"
fi
make -s -C "$out/source" O="$out" M="$dir" ARCH=arm LLVM=1 modules
test -s "$dir/virtio-rng.ko"
((builtin)) || test -s "$dir/rng-core.ko"
