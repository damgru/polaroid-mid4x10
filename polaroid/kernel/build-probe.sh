#!/usr/bin/env bash
# Build outside the Linux source tree and the Polaroid checkout.
set -euo pipefail
stock=false
sd_wait=false
snapshot=false
if [[ ${1:-} == --stock-compat ]]; then
    stock=true
    shift
elif [[ ${1:-} == --sd-snapshot ]]; then
    sd_wait=true
    snapshot=true
    shift
elif [[ ${1:-} == --sd-wait ]]; then
    sd_wait=true
    shift
fi
if [[ $# != 2 ]]; then
    echo "Usage: $0 [--stock-compat|--sd-wait|--sd-snapshot] LINUX_SOURCE OUTPUT_DIR" >&2
    exit 2
fi
src=$(realpath "$1")
here=$(dirname "$(realpath "$0")")
mkdir -p "$2"
out=$(realpath "$2")
if [[ "$out/" == "$src/"* || "$out/" == "$(realpath "$here/../..")/"* ]]; then
    echo 'Choose a separate output directory' >&2
    exit 2
fi
build=(make -s -C "$src" O="$out" ARCH=arm LLVM=1)
cat "$here/probe.config" "$here/rk312x.config" > "$out/combined.config"
if $sd_wait; then
    sed -i 's/^CONFIG_PANIC_TIMEOUT=.*/CONFIG_PANIC_TIMEOUT=0/' "$out/combined.config"
fi
if $snapshot; then
    printf '%s\n' CONFIG_MODULES=y CONFIG_I2C=y CONFIG_I2C_RK3X=y >> "$out/combined.config"
fi
"${build[@]}" KCONFIG_ALLCONFIG="$out/combined.config" allnoconfig
"$here/check-rk312x.sh" config "$out"
if $sd_wait; then
    grep -Fxq CONFIG_PANIC_TIMEOUT=0 "$out/.config"
fi
if $stock; then
    "$src/scripts/config" --file "$out/.config" --enable KUSER_HELPERS
    "${build[@]}" olddefconfig
    grep -Fxq 'CONFIG_KUSER_HELPERS=y' "$out/.config"
fi
for option in ARCH_ROCKCHIP ARM_PATCH_PHYS_VIRT AUTO_ZRELADDR AEABI ARM_THUMB COMPAT_32BIT_TIME BINFMT_ELF \
    RD_GZIP PROC_FS DEVTMPFS TMPFS UNIX98_PTYS SYSFS SECURITY_SELINUX CGROUPS CGROUP_SCHED MEMCG \
    SERIAL_AMBA_PL011_CONSOLE SERIAL_8250_CONSOLE SERIAL_8250_DW \
    PHY_ROCKCHIP_INNO_USB2 USB_DWC2_PERIPHERAL USB_G_SERIAL U_SERIAL_CONSOLE \
    ANDROID_BINDER_IPC ANDROID_BINDERFS SECCOMP_FILTER ADVISE_SYSCALLS; do
    if ! grep -Fxq "CONFIG_$option=y" "$out/.config"; then
        echo "Missing CONFIG_$option" >&2
        exit 1
    fi
done
if grep -Eq '^CONFIG_(BLOCK|MMC|SMP)=[ym]' "$out/.config"; then
    echo 'Unexpected storage or SMP support in single-core probe' >&2
    exit 1
fi
name=rk3126-midb147pce51-probe
targets=(zImage)
if $snapshot; then
    name=rk3126-midb147pce51-snapshot
    targets+=(modules)
    for option in MODULES I2C I2C_RK3X MFD_SYSCON; do
        grep -Fxq "CONFIG_$option=y" "$out/.config"
    done
    if grep -Eq '^CONFIG_(MFD_AXP20X.*|I2C_CHARDEV|USB_DUMMY_HCD)=[ym]' "$out/.config"; then
        echo 'Unexpected PMIC driver, I2C userspace access or virtual USB host' >&2
        exit 1
    fi
fi
clang -E -nostdinc -I "$src/include" -I "$src/arch/arm/boot/dts/rockchip" \
    -undef -D__DTS__ -x assembler-with-cpp "$here/$name.dts" |
    dtc -I dts -O dtb -o "$out/$name.dtb" -
for controller in 10214000 10218000 1021c000; do
    [[ $(fdtget "$out/$name.dtb" "/mmc@$controller" status) == disabled ]]
done
"${build[@]}" -j"${JOBS:-4}" "${targets[@]}"
if $snapshot; then
    python3 -B "$here/../check_snapshot.py" "$out/$name.dtb"
    "${build[@]}" M="$here/axp192" MO="$out/axp192" MID4X10_SNAPSHOT_ONLY=1 modules
    test -s "$out/axp192/mid4x10_snapshot.ko"
    "${build[@]}" M="$here/iomux" MO="$out/iomux" modules
    test -s "$out/iomux/mid4x10_iomux.ko"
    # The mux-only profile uses the original probe tree with I2C0 off.
    clang -E -nostdinc -I "$src/include" -I "$src/arch/arm/boot/dts/rockchip" \
        -undef -D__DTS__ -x assembler-with-cpp "$here/rk3126-midb147pce51-probe.dts" |
        dtc -I dts -O dtb -o "$out/rk3126-midb147pce51-probe.dtb" -
fi
"$here/check-rk312x.sh" linked "$out"
python3 -B "$here/../ram/smoke.py" --require-binder "$out/arch/arm/boot/zImage"
python3 -B "$here/../ram/smoke.py" --require-binder --thumb "$out/arch/arm/boot/zImage"
