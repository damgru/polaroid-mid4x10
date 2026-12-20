#!/usr/bin/env bash
# Build disposable ARM32 QEMU firmware. Never write it to the tablet.
set -euo pipefail
umask 077
ta_options=()
cores=1
if [[ ${1:-} == --dual ]]; then
    cores=2
    shift
fi
if [[ ${1:-} == --boot-state ]]; then
    shift
    [[ $# == 4 ]] || { echo "--boot-state requires AOSP_KEYMINT" >&2; exit 2; }
    ta_options+=(CPPFLAGS_ta_arm32=-DMID4X10_BOOT_STATE)
fi
[[ $# == 3 || $# == 4 ]] || { echo "usage: $0 [--dual] [--boot-state] OPTEE_OS TF_A NEW_OUT [AOSP_KEYMINT]" >&2; exit 2; }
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
optee=(make -s -j"${JOBS:-3}" -C "$os" O="$out/tee" PLATFORM=vexpress-qemu_virt CFG_TEE_CORE_NB_CORE="$cores")
if [[ $# == 4 ]]; then
    # Build only in scratch space, never put AOSP sources or generated files in this repo.
    mkdir -p "$out/wire/aosp"
    cp "$here"/tee_wire/{entry.c,mac.c,seal.c,seal.rs,sign.c,sign.rs,agreement.rs,wire.rs,sub.mk,Makefile,user_ta_header_defines.h,Cargo.toml,Cargo.lock} "$out/wire/"
    cp -R "$4"/{derive,wire,common,ta} "$out/wire/aosp/"
    (cd "$out/wire" && CARGO_TARGET_ARMV7A_NONE_EABIHF_RUSTFLAGS="-C relocation-model=pic" \
        cargo build --locked --release --target armv7a-none-eabihf -j"${JOBS:-3}")
    if (( ${#ta_options[@]} )); then optee+=(CFG_TEE_TA_LOG_LEVEL=2); fi
    "${optee[@]}" CFG_EARLY_TA=y ta_dev_kit
    make -s -C "$out/wire" "${ta_options[@]}" TA_DEV_KIT_DIR="$out/tee/export-ta_arm32" O="$out/ta"
    optee+=("EARLY_TA_PATHS=$out/ta/46eee590-cc4b-4827-b273-64ca305b3ae2.stripped.elf")
fi
"${optee[@]}" all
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
