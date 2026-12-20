#!/usr/bin/env bash
# Build disposable ARM32 QEMU firmware. Never write it to the tablet.
set -euo pipefail
umask 077
[[ $# == 3 ]] || { echo "usage: $0 OPTEE_OS TF_A NEW_OUT" >&2; exit 2; }
here=$(dirname "$(realpath "$0")")
os=$(realpath "$1")
tf=$(realpath "$2")
out=$(realpath -m "$3")
case "$out/" in
    "$(realpath "$here/../..")/"*|"$os/"*|"$tf/"*) echo "Use a separate output directory" >&2; exit 2 ;;
esac
test "$(git -C "$os" rev-parse HEAD)" = c2b0684fcd89929976a8726e6e3af922b48dd2c7
test "$(git -C "$tf" rev-parse HEAD)" = 1d5aa939bc8d3d892e2ed9945fa50e36a1a924cc
mkdir "$out"
export CROSS_COMPILE=arm-linux-gnueabihf-
make -s -j"${JOBS:-3}" -C "$os" O="$out/tee" PLATFORM=vexpress-qemu_virt CFG_TEE_CORE_NB_CORE=1 all
"${CROSS_COMPILE}as" -mcpu=cortex-a7 "$here/virt_tee_entry.S" -o "$out/entry.o"
"${CROSS_COMPILE}objcopy" -O binary "$out/entry.o" "$out/entry.bin"
core="$out/tee/core"
make -s -j"${JOBS:-3}" -C "$tf" BUILD_BASE="$out/tf" QEMU_CPU_LIBS=lib/cpus/aarch32/cortex_a7.S \
    ARCH=aarch32 ARM_ARCH_MAJOR=7 PLAT=qemu ARM_TSP_RAM_LOCATION=tdram BL32_RAM_LOCATION=tdram \
    AARCH32_SP=optee BL32="$core/tee-header_v2.bin" BL32_EXTRA1="$core/tee-pager_v2.bin" \
    BL32_EXTRA2="$core/tee-pageable_v2.bin" BL33="$out/entry.bin" all fip
release="$out/tf/qemu/release"
test "$(stat -c%s "$release/bl1.bin")" -le 262144
cp "$release/bl1.bin" "$out/virt.bin"
dd if="$release/fip.bin" of="$out/virt.bin" bs=256K seek=1 conv=notrunc status=none
