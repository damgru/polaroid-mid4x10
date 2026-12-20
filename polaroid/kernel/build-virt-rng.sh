#!/usr/bin/env bash
# Build the two upstream hwrng modules against an existing QEMU kernel.
set -euo pipefail
[[ $# == 1 ]] || { echo "usage: $0 VM_BUILD" >&2; exit 2; }
out=$(realpath "$1")
src="$out/source/drivers/char/hw_random"
grep -qx 'CONFIG_VIRTIO_MMIO=y' "$out/.config"
grep -qx '# CONFIG_HW_RANDOM is not set' "$out/.config"
test -s "$out/Module.symvers"
dir="$out/virt-rng"
mkdir "$dir"
cp "$src/core.c" "$src/virtio-rng.c" "$dir/"
printf '%s\n' 'obj-m := rng-core.o virtio-rng.o' 'rng-core-y := core.o' > "$dir/Makefile"
make -s -C "$out/source" O="$out" M="$dir" ARCH=arm LLVM=1 modules
test -s "$dir/rng-core.ko" && test -s "$dir/virtio-rng.ko"
