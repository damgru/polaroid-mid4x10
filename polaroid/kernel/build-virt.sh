#!/usr/bin/env bash
# QEMU virt only. Preserve the storage-free Rockchip probe and its build tree.
set -euo pipefail
stock=false
if [[ ${1:-} == --stock-compat ]]; then
    stock=true
    shift
fi
if [[ $# != 2 ]]; then
    echo "Usage: $0 [--stock-compat] LINUX_SOURCE NEW_QEMU_OUTPUT_DIR" >&2
    exit 2
fi
src=$(realpath "$1")
here=$(dirname "$(realpath "$0")")
out=$(realpath -m "$2")
if [[ "$out/" == "$src/"* || "$out/" == "$(realpath "$here/../..")/"* ]]; then
    echo "Use a separate QEMU build directory" >&2
    exit 1
fi
mkdir "$out"
sed -e '/^# ARMv7 RAM-only/d' -e '/^# CONFIG_BLOCK is not set/d' -e '/ROCKCHIP/d' \
    -e '/^CONFIG_USB/d' -e '/^CONFIG_U_SERIAL_CONSOLE=/d' "$here/probe.config" > "$out/virt.config"
cat "$here/android-block.config" >> "$out/virt.config"
cat >> "$out/virt.config" <<'CONFIG'
CONFIG_VIRTIO_MENU=y
CONFIG_VIRTIO_MMIO=y
CONFIG_VIRTIO_BLK=y
CONFIG
cat "$here/zram.config" >> "$out/virt.config"
if $stock; then
    printf '%s\n' CONFIG_KUSER_HELPERS=y CONFIG_CMDLINE_PARTITION=y >> "$out/virt.config"
fi
build=(make -s -C "$src" O="$out" ARCH=arm LLVM=1)
"${build[@]}" KCONFIG_ALLCONFIG="$out/virt.config" allnoconfig
if $stock; then
    grep -Fxq 'CONFIG_KUSER_HELPERS=y' "$out/.config"
    grep -Fxq 'CONFIG_CMDLINE_PARTITION=y' "$out/.config"
fi
for option in SWAP ZRAM ZRAM_DEF_COMP_LZ4 ARCH_VIRT SMP CPUSETS_V1 BLK_CGROUP FAIR_GROUP_SCHED PSI VIRTIO_MMIO VIRTIO_BLK BLK_DEV_DM EFI_PARTITION EXT4_FS_SECURITY \
    SECURITY_SELINUX ANDROID_BINDERFS ADVISE_SYSCALLS; do
    grep -Fxq "CONFIG_$option=y" "$out/.config" || { echo "Missing CONFIG_$option" >&2; exit 1; }
done
if grep -Eq '^CONFIG_(ARCH_ROCKCHIP|MMC|USB_GADGET|ZRAM_WRITEBACK)=[ym]' "$out/.config"; then
    echo "Unexpected board driver or swap writeback in QEMU kernel" >&2
    exit 1
fi
"${build[@]}" -j"${JOBS:-3}" zImage
