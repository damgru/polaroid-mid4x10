#!/usr/bin/env bash
# Apply only the existing RK312x display patches to an isolated kernel export.
set -euo pipefail
if [[ $# != 2 ]]; then
    echo "Usage: $0 LINUX_GIT NEW_DISPLAY_WORK_DIR" >&2
    exit 2
fi
here=$(dirname "$(realpath "$0")")
root=$(realpath "$here/../..")
out=$(realpath -m "$2")
src=$(realpath "$1")
if [[ "$out/" == "$root/"* || "$out/" == "$src/"* ]]; then
    echo "Choose a separate display build directory" >&2
    exit 1
fi
rev=d88db0afbbce4f1e9d73fcd16ec4ed872b6a5bc5 # v7.3.9
mkdir "$out"
mkdir "$out/linux"
git -C "$src" archive "$rev" | tar -xf - -C "$out/linux"
for n in 0001 0002 0003 0004 0005 0006 0011 0013 0014; do
    git -C "$out/linux" apply "$root/kernel/mainline/$n"-*.patch
done
git -C "$out/linux" apply --unidiff-zero "$here/mid4x10-lvds.patch"
git -C "$out/linux" apply --unidiff-zero "$here/mid4x10-lvds-grf.patch"
git -C "$out/linux" apply --unidiff-zero "$here/mid4x10-lvds-phy.patch"
git -C "$out/linux" apply --unidiff-zero "$here/mid4x10-phy-power.patch"
cat "$here/probe.config" "$here/rk312x.config" "$here/display.config" > "$out/combined.config"
build=(make -s -C "$out/linux" O="$out/build" ARCH=arm LLVM=1)
"${build[@]}" KCONFIG_ALLCONFIG="$out/combined.config" allnoconfig
"$here/check-rk312x.sh" config "$out/build"
while read -r line; do
    [[ "$line" == CONFIG_* ]] || continue
    grep -Fxq "$line" "$out/build/.config" || { echo "Missing $line" >&2; exit 1; }
done < "$here/display.config"
if grep -Eq '^CONFIG_(BLOCK|MMC)=[ym]' "$out/build/.config"; then
    echo "Unexpected storage support" >&2
    exit 1
fi
"${build[@]}" -j"${JOBS:-3}" zImage modules
"$here/check-rk312x.sh" linked "$out/build"
name=rk3126-midb147pce51-display
clang -E -nostdinc -I "$out/linux/include" -I "$out/linux/arch/arm/boot/dts/rockchip" \
    -undef -D__DTS__ -x assembler-with-cpp "$here/$name.dts" |
    dtc -I dts -O dtb -o "$out/$name.dtb" -
for node in display-subsystem vop@1010e000 lvds phy@20038000 panel regulator-panel \
    backlight pwm@20050000 mmc@10214000 mmc@10218000 mmc@1021c000; do
    [[ $(fdtget "$out/$name.dtb" "/$node" status) == disabled ]]
done
