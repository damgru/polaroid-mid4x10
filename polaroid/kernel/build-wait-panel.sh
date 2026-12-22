#!/usr/bin/env bash
# Separate, diskless diagnostic using the display export with VOP IOMMU.
set -euo pipefail
if [[ $# != 2 ]]; then
    echo "Usage: $0 PATCHED_DISPLAY_SOURCE NEW_OUTPUT" >&2
    exit 2
fi
src=$(realpath "$1")
out=$(realpath -m "$2")
here=$(dirname "$(realpath "$0")")
root=$(realpath "$here/../..")
[[ "$out/" != "$root/"* && "$out/" != "$src/"* ]]
drm="$src/drivers/gpu/drm/rockchip"
grep -Fq 'polaroid,midb147pce51' "$drm/rockchip_lvds.c"
grep -Fq 'VOP_REG_SET(vop, output, axi_mmu_en, !!priv->domain)' "$drm/rockchip_drm_vop.c"
if grep -Fq 'MID4X10 QEMU Rockchip render node enabled' "$drm/rockchip_drm_drv.c"; then
    echo "Use a source without the VM render patch" >&2
    exit 1
fi
mkdir "$out"
cat "$here"/{probe,rk312x}.config > "$out/wait.config"
sed -i 's/^CONFIG_PANIC_TIMEOUT=.*/CONFIG_PANIC_TIMEOUT=0/' "$out/wait.config"
grep -vE '^CONFIG_(MODULES|DRM_VKMS)=' "$here/display.config" >> "$out/wait.config"
printf '%s\n' CONFIG_IOMMU_SUPPORT=y CONFIG_ROCKCHIP_IOMMU=y CONFIG_DRM_FBDEV_EMULATION=y \
    CONFIG_FB_DEVICE=y CONFIG_DRM_CLIENT_DEFAULT_FBDEV=y >> "$out/wait.config"
build=(make -s -C "$src" O="$out" ARCH=arm LLVM=1)
"${build[@]}" KCONFIG_ALLCONFIG="$out/wait.config" allnoconfig
"$here/check-rk312x.sh" config "$out"
grep -Fxq CONFIG_PANIC_TIMEOUT=0 "$out/.config"
for key in BLOCK MMC MODULES SMP; do
    grep -Fxq "# CONFIG_$key is not set" "$out/.config" || { echo "Unexpected $key"; exit 1; }
done
for key in DRM_FBDEV_EMULATION FB_DEVICE DRM_CLIENT_DEFAULT_FBDEV ROCKCHIP_IOMMU DRM_ROCKCHIP; do
    grep -Fxq "CONFIG_$key=y" "$out/.config" || { echo "Missing $key"; exit 1; }
done
name=rk3126-midb147pce51-wait
clang -E -nostdinc -I "$src/include" -I "$src/arch/arm/boot/dts/rockchip" \
    -undef -D__DTS__ -x assembler-with-cpp "$here/$name.dts" |
    dtc -I dts -O dtb -o "$out/$name.dtb" -
"${build[@]}" -j"${JOBS:-4}" zImage
"$here/check-rk312x.sh" linked "$out"
