#!/usr/bin/env bash
# QEMU only. Leave the board kernel and its normal in-tree vkms.ko untouched.
set -euo pipefail
[[ $# == 2 ]] || { echo "usage: $0 HW_BUILD NEW_PRIVATE_DIR" >&2; exit 2; }
build=$(realpath "$1")
here=$(dirname "$(realpath "$0")")
src="$build/source/drivers/gpu/drm/vkms"
out=$(realpath -m "$2")
root=$(realpath "$here/../..")
case "$out/" in
    "$root/"*|"$build/"*|"$(realpath "$build/source")/"*)
        echo "Choose a fresh output directory outside the kernel and checkouts" >&2; exit 2 ;;
esac
test -s "$build/Module.symvers"
grep -qx 'CONFIG_DRM_VKMS=m' "$build/.config"
mkdir -m 700 "$out"
cp "$src"/*.c "$src"/*.h "$src/Makefile" "$out/"
patch -d "$out" --batch --forward --fuzz=0 -p5 < "$here/mid4x10-vkms-test.patch"
grep -q DRIVER_RENDER "$out/vkms_drv.c"
make -s -j1 -C "$build" M="$out" ARCH=arm LLVM=1 modules
grep -aqF 'MID4X10 VKMS' "$out/vkms.ko"
