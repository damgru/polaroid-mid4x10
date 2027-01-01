#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
set -euo pipefail
graph=false
if [[ ${1:-} == --cif-graph ]]; then graph=true; shift; fi
[[ $# == 2 ]] || { echo "usage: $0 [--cif-graph] GC0329_SOURCE CAMERA_BUILD" >&2; exit 2; }
src=$(realpath "$1")
out=$(realpath "$2")
here=$(dirname "$(realpath "$0")")
test -f "$src"
test -s "$out/drivers/media/platform/rockchip/rkcif/rockchip-cif.ko"
[[ $(sha256sum < "$src" | cut -d' ' -f1) == 2775cce3ca6d103fa2cee3f06e154c7fb9452c8c24913a5d240b1d1f990654fd ]]
dir="$out/camera"
mkdir "$dir"
cp "$here"/camera/*.c "$here"/axp192/{camera-gpio,camera-pmic-test}.h "$dir/"
# Preserve order, repeats and the active branch of Rockchip's tuning table.
sed -n '/^static struct rk_sensor_reg sensor_init_data/,/SensorEnd/p' "$src" |
    cpp -P - | grep -E '^[[:space:]]*\{0x[[:xdigit:]]{2}, *0x[[:xdigit:]]{2}\},$' > "$dir/vga.inc"
[[ $(wc -l < "$dir/vga.inc") == 192 ]]
echo 'obj-m := mid4x10_gc0329.o mid4x10_camera_test.o' > "$dir/Makefile"
if $graph; then
    driver=drivers/media/platform/rockchip/rkcif
    mkdir -p "$dir/$driver"
    cp "$out/source/$driver/"*.[ch] "$dir/$driver/"
    for feature in capture vga queue stop sink; do
        patch="$here/mid4x10-cif-$feature.patch"
        if ! git -C "$dir" apply --reverse --check --unidiff-zero "$patch" 2>/dev/null; then
            git -C "$dir" apply --unidiff-zero --whitespace=error "$patch"
        fi
    done
    cp "$dir/$driver/"*.[ch] "$dir/"
    # Use Linux's actual match data and async media callbacks without
    # binding the platform driver or requesting a physical interrupt.
    sed -n '/^#include/p; /^static const char \*const px30_vip_clks/,/^};/p
        /^static const struct rkcif_match_data rk3126_cif_match_data/,/^};/p
        /^static int rkcif_notifier_bound(/,/^};/p' "$dir/rkcif-dev.c" > "$dir/graph.inc"
    cp "$here/camera/graph.h" "$dir/"
    mv "$dir/mid4x10_camera_test.c" "$dir/sensor_test.c"
    echo 'ccflags-y := -DMID4X10_CIF_LINK' >> "$dir/Makefile"
    echo 'mid4x10_camera_test-y := sensor_test.o rkcif-interface.o rkcif-stream.o rkcif-capture-dvp.o' >> "$dir/Makefile"
fi
make -s -C "$out" M="$dir" ARCH=arm LLVM=1 modules
