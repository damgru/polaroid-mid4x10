#!/usr/bin/env bash
# QEMU virt only. Preserve the storage-free Rockchip probe and its build tree.
set -euo pipefail
if [[ $# != 2 ]]; then
    echo "Usage: $0 LINUX_SOURCE NEW_QEMU_OUTPUT_DIR" >&2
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
cat >> "$out/virt.config" <<'CONFIG'
CONFIG_BLOCK=y
CONFIG_SMP=y
CONFIG_NR_CPUS=4
CONFIG_CPUSETS=y
CONFIG_CPUSETS_V1=y
CONFIG_PROC_PID_CPUSET=y
CONFIG_BLK_CGROUP=y
CONFIG_BLK_DEV_THROTTLING=y
CONFIG_FAIR_GROUP_SCHED=y
CONFIG_CFS_BANDWIDTH=y
CONFIG_CGROUP_PIDS=y
CONFIG_PSI=y
CONFIG_BLK_DEV=y
CONFIG_PARTITION_ADVANCED=y
CONFIG_EFI_PARTITION=y
CONFIG_VIRTIO_MENU=y
CONFIG_VIRTIO_MMIO=y
CONFIG_VIRTIO_BLK=y
CONFIG_MD=y
CONFIG_BLK_DEV_DM=y
CONFIG_EXT4_FS=y
CONFIG_EXT4_FS_SECURITY=y
CONFIG_EXT4_FS_POSIX_ACL=y
CONFIG_NAMESPACES=y
CONFIG_KEYS=y
CONFIG_BLK_DEV_LOOP=y
CONFIG_BLK_DEV_LOOP_MIN_COUNT=8
CONFIG
cat "$here/zram.config" >> "$out/virt.config"
build=(make -s -C "$src" O="$out" ARCH=arm LLVM=1)
"${build[@]}" KCONFIG_ALLCONFIG="$out/virt.config" allnoconfig
for option in SWAP ZRAM ZRAM_DEF_COMP_LZ4 ARCH_VIRT SMP CPUSETS_V1 BLK_CGROUP FAIR_GROUP_SCHED PSI VIRTIO_MMIO VIRTIO_BLK BLK_DEV_DM EFI_PARTITION EXT4_FS_SECURITY \
    SECURITY_SELINUX ANDROID_BINDERFS ADVISE_SYSCALLS; do
    grep -Fxq "CONFIG_$option=y" "$out/.config" || { echo "Missing CONFIG_$option" >&2; exit 1; }
done
if grep -Eq '^CONFIG_(ARCH_ROCKCHIP|MMC|USB_GADGET|ZRAM_WRITEBACK)=[ym]' "$out/.config"; then
    echo "Unexpected board driver or swap writeback in QEMU kernel" >&2
    exit 1
fi
"${build[@]}" -j"${JOBS:-3}" zImage
