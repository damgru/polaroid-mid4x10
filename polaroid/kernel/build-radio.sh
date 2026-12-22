#!/usr/bin/env bash
# Build the ARM SDIO/UART drivers separately from the storage-free RAM probe.
set -euo pipefail
if [[ $# != 2 ]]; then
    echo "Usage: $0 LINUX_SOURCE NEW_RADIO_OUTPUT_DIR" >&2
    exit 2
fi
src=$(realpath "$1")
here=$(dirname "$(realpath "$0")")
out=$(realpath -m "$2")
if [[ "$out/" == "$src/"* || "$out/" == "$(realpath "$here/../..")/"* ]]; then
    echo "Choose a separate kernel build directory" >&2
    exit 1
fi
mkdir "$out"
sed '/^# CONFIG_MMC is not set/d' "$here/probe.config" > "$out/combined.config"
cat "$here/rk312x.config" "$here/radio.config" >> "$out/combined.config"
build=(make -s -C "$src" O="$out" ARCH=arm LLVM=1)
"${build[@]}" KCONFIG_ALLCONFIG="$out/combined.config" allnoconfig
"$here/check-rk312x.sh" config "$out"
while read -r line; do
    [[ "$line" == CONFIG_* ]] || continue
    grep -Fxq "$line" "$out/.config" || { echo "Missing $line" >&2; exit 1; }
done < "$here/radio.config"
if grep -Eq '^CONFIG_(BLOCK|MMC_BLOCK)=[ym]' "$out/.config"; then
    echo "Unexpected block storage support" >&2
    exit 1
fi
"${build[@]}" -j"${JOBS:-3}" zImage modules
"$here/check-rk312x.sh" linked "$out"
"${build[@]}" M="$here/axp192" MO="$out/axp192" MID4X10_TEST=1 modules
"${build[@]}" M="$here/touch-test" MO="$out/touch-test" modules
modinfo -F alias "$out/axp192/mid4x10_gpio.ko" | grep -Fx 'of:N*T*Cpolaroid,mid4x10-radio-gpio'
for profile in radio snapshot; do
    name=rk3126-midb147pce51-$profile
    clang -E -nostdinc -I "$src/include" -I "$src/arch/arm/boot/dts/rockchip" \
        -undef -D__DTS__ -x assembler-with-cpp "$here/$name.dts" |
        dtc -I dts -O dtb -o "$out/$name.dtb" -
done
python3 -B "$here/../check_snapshot.py" "$out/rk3126-midb147pce51-snapshot.dtb"
name=rk3126-midb147pce51-radio
for node in mmc@10214000 mmc@10218000 mmc@1021c000 serial@20064000 serial@20064000/bluetooth \
    i2c@20072000 i2c@20072000/pmic@34 radio-gpio wlan-pwrseq; do
    [[ $(fdtget "$out/$name.dtb" "/$node" status) == disabled ]]
done
modinfo -F alias "$out/drivers/staging/rtl8723bs/r8723bs.ko" | grep -Fx 'sdio:c*v024CdB723*'
modinfo -F alias "$out/drivers/bluetooth/hci_uart.ko" | grep -Fx 'of:N*T*Crealtek,rtl8723bs-bt'
