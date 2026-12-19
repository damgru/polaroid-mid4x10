#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
set -euo pipefail
[[ $# == 2 ]] || { echo "usage: $0 GC0329_SOURCE CAMERA_BUILD" >&2; exit 2; }
src=$(realpath "$1")
out=$(realpath "$2")
here=$(dirname "$(realpath "$0")")
test -f "$src"
test -s "$out/drivers/media/platform/rockchip/rkcif/rockchip-cif.ko"
[[ $(sha256sum < "$src" | cut -d' ' -f1) == 2775cce3ca6d103fa2cee3f06e154c7fb9452c8c24913a5d240b1d1f990654fd ]]
dir="$out/camera"
mkdir "$dir"
cp "$here"/camera/*.c "$dir/"
# Preserve order, repeats and the active branch of Rockchip's tuning table.
sed -n '/^static struct rk_sensor_reg sensor_init_data/,/SensorEnd/p' "$src" |
    cpp -P - | grep -E '^[[:space:]]*\{0x[[:xdigit:]]{2}, *0x[[:xdigit:]]{2}\},$' > "$dir/vga.inc"
[[ $(wc -l < "$dir/vga.inc") == 192 ]]
echo 'obj-m := mid4x10_gc0329.o mid4x10_camera_test.o' > "$dir/Makefile"
make -s -C "$out" M="$dir" ARCH=arm LLVM=1 modules
