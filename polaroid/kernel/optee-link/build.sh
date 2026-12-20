#!/bin/bash
# Compile-only RK3126 platform. Do not package, boot or flash the ELF.
set -euo pipefail
umask 077
if [[ $# != 2 ]]; then
    echo "usage: $0 OPTEE_OS NEW_PRIVATE_DIR" >&2
    exit 2
fi
here=$(dirname "$(realpath "$0")")
src=$(realpath -e "$1")
work=$(realpath -m "$2")
[[ "$work/" != "$src/"* && "$work/" != "$here/"* ]] || exit 2
mkdir "$work"
# Use a private copy. Reuse the two upstream Rockchip sources unchanged.
mkdir "$work/src"
tar -C "$src" --exclude=.git --exclude=out --exclude=plat-mid4x10 -cf - . | tar -C "$work/src" -xf -
arm="$work/src/core/arch/arm"
mkdir "$arm/plat-mid4x10"
cp "$arm/plat-rockchip"/{main.c,core_pos_a32.S} "$here"/{conf.mk,platform_config.h,sub.mk} "$arm/plat-mid4x10/"
export CROSS_COMPILE="${CROSS_COMPILE:-arm-linux-gnueabihf-}"
make -j"${JOBS:-2}" -C "$work/src" O="$work/out" PLATFORM=mid4x10-offline "$work/out/core/tee.elf"
