#!/bin/bash
# The RK3126 ELF is compile-only. Only the virtual GIC variant runs in QEMU.
set -euo pipefail
umask 077
target=tee.elf
platform=mid4x10-offline
if [[ ${1:-} == --virt-rkgic || ${1:-} == --virt-monitor || ${1:-} == --virt-split || ${1:-} == --virt-rkram || ${1:-} == --virt-rkram-dual || ${1:-} == --virt-rkram-quad ]]; then
    if [[ $1 == --virt-split ]]; then
        platform=mid4x10-virtsplit
    elif [[ $1 == --virt-rkram-quad ]]; then
        platform=mid4x10-virtrkquad
    elif [[ $1 == --virt-rkram-dual || ${1:-} == --virt-rkram-quad ]]; then
        platform=mid4x10-virtrkdual
    elif [[ $1 == --virt-rkgic ]]; then
        platform=mid4x10-virtrkgic
    elif [[ $1 == --virt-rkram ]]; then
        platform=mid4x10-virtrkram
    fi
    shift
    [[ $# == 3 ]] || { echo "virtual monitor needs the boot-state TA" >&2; exit 2; }
    target=tee-pager_v2.bin
fi
if [[ $# != 2 && $# != 3 ]]; then
    echo "usage: $0 [--virt-monitor|--virt-split|--virt-rkgic|--virt-rkram|--virt-rkram-dual|--virt-rkram-quad] OPTEE_OS NEW_PRIVATE_DIR [BOOT_STATE_TA.stripped.elf]" >&2
    exit 2
fi
here=$(dirname "$(realpath "$0")")
src=$(realpath -e "$1")
work=$(realpath -m "$2")
[[ "$work/" != "$src/"* && "$work/" != "$here/"* ]] || exit 2
options=()
if [[ $# == 3 ]]; then
    ta=$(realpath -e "$3")
    [[ -f "$ta" && ${ta##*/} == 46eee590-cc4b-4827-b273-64ca305b3ae2.stripped.elf ]] || exit 2
    options+=("EARLY_TA_PATHS=$ta" CFG_TEE_TA_LOG_LEVEL=2)
fi
mkdir "$work"
# Use a private copy. Reuse the two upstream Rockchip sources unchanged.
mkdir "$work/src"
tar -C "$src" --exclude=.git --exclude=out --exclude=plat-mid4x10 -cf - . | tar -C "$work/src" -xf -
arm="$work/src/core/arch/arm"
mkdir "$arm/plat-mid4x10"
cp "$arm/plat-rockchip"/{main.c,core_pos_a32.S} "$here"/{conf.mk,platform_config.h,sub.mk} "$arm/plat-mid4x10/"
if [[ $target == tee-pager_v2.bin ]]; then
    header="$arm/plat-mid4x10/platform_config.h"
    if [[ $platform == mid4x10-virtrkgic ]]; then
        # QEMU aliases at the board addresses, still using the virtual UART and RAM.
        awk 'NR == FNR { if (/^#define GIC/) gic = gic $0 "\n"; next }
             /^#define GIC/ { printf "%s", gic; gic = ""; next }
             { print }' "$here/platform_config.h" "$here/virt.h" > "$header"
    else
        cp "$here/virt.h" "$header"
    fi
fi
if [[ $platform == mid4x10-virt* ]]; then
    cp "$here/virt_console.c" "$arm/plat-mid4x10/"
fi
if [[ $platform == mid4x10-virtrkdual || $platform == mid4x10-virtrkquad ]]; then
    cp "$here/virt_psci.c" "$arm/plat-mid4x10/"
fi
export CROSS_COMPILE="${CROSS_COMPILE:-arm-linux-gnueabihf-}"
make -j"${JOBS:-2}" -C "$work/src" O="$work/out" PLATFORM="$platform" "${options[@]}" "$work/out/core/$target"
