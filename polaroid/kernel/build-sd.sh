#!/usr/bin/env bash
# Standalone microSD build. No eMMC controller in the board tree.
set -euo pipefail
radio_profile=
case ${1:-} in
    --wifi|--radio|--radio-touch) radio_profile=${1#--}; shift ;;
esac
h5_readback=false
if [[ ${1:-} == --h5-readback ]]; then
    [[ $radio_profile == radio || $radio_profile == radio-touch ]] ||
        { echo "--h5-readback requires --radio or --radio-touch" >&2; exit 2; }
    h5_readback=true
    shift
fi
h5_ack=false
if [[ ${1:-} == --h5-ack ]]; then
    [[ $radio_profile == radio || $radio_profile == radio-touch ]] ||
        { echo "--h5-ack requires --radio or --radio-touch" >&2; exit 2; }
    h5_ack=true
    shift
fi
netd_ack=
if [[ ${1:-} == --netd ]]; then
    [[ -n $radio_profile && -n ${2:-} ]] || { echo "--netd requires a radio profile and ACK directory" >&2; exit 2; }
    [[ -s "$2/xt_quota2.c" && -s "$2/xt_quota2.h" ]] ||
        { echo "--netd needs the pinned ACK quota2 source and header" >&2; exit 2; }
    netd_ack=$(realpath -- "$2")
    shift 2
fi
android=false
vm=false
btf=false
vdpu=false
tee_client=false
tee_rng=false
usb=false
camera=false
inputs=false
network=false
audio=false
codec=false
iommu=false
graphics=false
case ${1:-} in
    --android-vm|--android|--android-btf|--android-vdpu-btf|--android-vdpu-tee-btf|--android-vdpu-tee-rng-btf|--android-vm-btf|--usb)
        if [[ $1 != --usb ]]; then android=true; fi
        if [[ $1 == --android-vm* ]]; then vm=true; fi
        if [[ $1 == --android-vdpu-* ]]; then vdpu=true; fi
        if [[ $1 == --android-vdpu-tee-* ]]; then tee_client=true; fi
        if [[ $1 == --android-vdpu-tee-rng-btf ]]; then tee_rng=true; fi
        if [[ $1 == *-btf ]]; then btf=true; fi
        usb=true; camera=true; inputs=true; network=true; audio=true; shift ;;
    --camera)         camera=true; inputs=true; network=true; audio=true; shift ;;
    --input)          inputs=true; network=true; audio=true; shift ;;
    --network)        network=true; audio=true; shift ;;
    --audio)          audio=true; shift ;;
    --video)          codec=true; shift ;;
    --graphics-iommu) iommu=true; shift ;;
    --graphics)       graphics=true; shift ;;
esac
if $audio; then codec=true; fi
if $codec; then iommu=true; fi
if $iommu; then graphics=true; fi
if [[ $# != 2 ]]; then
    echo "Usage: $0 [--wifi|--radio|--radio-touch] [--h5-readback] [--h5-ack] [--netd ACK_DIR] [--graphics|--graphics-iommu|--video|--audio|--network|--input|--camera|--usb|--android|--android-vm|--android-btf|--android-vdpu-btf|--android-vdpu-tee-btf|--android-vdpu-tee-rng-btf|--android-vm-btf] LINUX_SOURCE NEW_SD_OUTPUT_DIR" >&2
    exit 2
fi
src=$(realpath "$1")
here=$(dirname "$(realpath "$0")")
out=$(realpath -m "$2")
if [[ "$out/" == "$src/"* || "$out/" == "$(realpath "$here/../..")/"* ]]; then
    echo "Use a separate SD build directory" >&2
    exit 1
fi
if grep -Fqs 'MID4X10 QEMU Rockchip render node enabled' "$src/drivers/gpu/drm/rockchip/rockchip_drm_drv.c"; then
    echo "The LVDS render test is for an isolated QEMU kernel only" >&2
    exit 1
fi
if $graphics && ! grep -Fq 'polaroid,midb147pce51' "$src/drivers/gpu/drm/rockchip/rockchip_lvds.c"; then
    echo "Use the Linux export from build-display.sh" >&2
    exit 1
fi
if $iommu && ! grep -Fq "VOP_REG_SET(vop, output, axi_mmu_en, !!priv->domain)" "$src/drivers/gpu/drm/rockchip/rockchip_drm_vop.c"; then
    echo "Apply mid4x10-vop-mmu.patch to a separate display export" >&2
    exit 1
fi
if $vdpu; then
    git -C "$src" apply --reverse --check --unidiff-zero "$here/mid4x10-vdpu.patch" ||
        { echo "Use a separate Linux export with mid4x10-vdpu.patch applied" >&2; exit 1; }
fi
if $vm; then
    git -C "$src" apply --reverse --check --unidiff-zero "$here/mid4x10-vkms-test.patch" ||
        { echo "Use a separate Linux export with mid4x10-vkms-test.patch applied" >&2; exit 1; }
elif grep -Fqs "MID4X10 VKMS" "$src/drivers/gpu/drm/vkms/vkms_composer.c" ||
     grep -Fqs DRIVER_RENDER "$src/drivers/gpu/drm/vkms/vkms_drv.c"; then
    echo "The instrumented VKMS source is for --android-vm only" >&2
    exit 1
fi
if [[ -n "$radio_profile" ]]; then
    if ! $android || $vm; then
        echo "--$radio_profile requires a non-VM Android SD profile" >&2
        exit 2
    fi
    # Zero-context patches depend on the exact Linux 7.3.9 driver layout.
    # Work in a fresh sibling export so other builds keep their original driver.
    [[ ! -e "$out" && ! -L "$out" ]] || { echo "SD output already exists" >&2; exit 1; }
    [[ ! -e "$src/.git" ]] || { echo "Use a clean Linux export without .git" >&2; exit 1; }
    (cd "$src" && sha256sum --check "$here/mid4x10-wifi-source.sha256")
    if [[ $radio_profile != wifi ]]; then
        (cd "$src" && sha256sum --check "$here/mid4x10-h5-source.sha256")
        if $h5_ack; then
            (cd "$src" && sha256sum --check "$here/mid4x10-btrtl-source.sha256")
        fi
        if $h5_readback; then
            (cd "$src" && sha256sum --check "$here/mid4x10-serdev-source.sha256")
        fi
    fi
    if [[ $radio_profile == radio-touch ]]; then
        (cd "$src" && sha256sum --check "$here/mid4x10-silead-source.sha256")
    fi
    copy="$out.$radio_profile-linux"
    mkdir "$copy"
    cp -a --reflink=auto "$src/." "$copy/"
    src="$copy"
    if [[ -n $netd_ack ]]; then
        # Apply both Android 17 netfilter changes only in the private export.
        (cd "$src" && echo '61b6b1d5bcafadbcaccb08dd054d808b221a26c1514aa22786ac55f4fb953fb9  net/netfilter/xt_IDLETIMER.c' | sha256sum --check)
        git -C "$src" apply --unidiff-zero "$here/mid4x10-idletimer.patch"
        python3 -B "$here/prepare-quota2.py" "$src" "$netd_ack"
    fi
    for patch in resume address probe scan join assoc disconnect rejoin mode opmode reserve drain worker; do
        git -C "$src" apply --unidiff-zero "$here/mid4x10-wifi-$patch.patch"
    done
    if [[ $radio_profile != wifi ]]; then
        h5_patches=(power uart)
        if $h5_readback; then h5_patches+=(readback); fi
        if $h5_ack; then h5_patches+=(ack); fi
        for patch in "${h5_patches[@]}"; do
            git -C "$src" apply --unidiff-zero "$here/mid4x10-h5-$patch.patch"
        done
    fi
    if [[ $radio_profile == radio-touch ]]; then
        for patch in resume frames power-word read-word; do
            git -C "$src" apply --unidiff-zero "$here/mid4x10-silead-$patch.patch"
        done
    fi
fi
mkdir "$out"
sed '/^# ARMv7 RAM-only/d; /^# CONFIG_\(MMC\|BLOCK\) is not set/d' "$here/probe.config" > "$out/sd.config"
cat "$here"/{android-block,zram,sd}.config >> "$out/sd.config"
# The removable card may be selected again after a panic.
if $android && ! $vm; then
    sed -i 's/^CONFIG_PANIC_TIMEOUT=.*/CONFIG_PANIC_TIMEOUT=0/' "$out/sd.config"
    grep -Fxq CONFIG_PANIC_TIMEOUT=0 "$out/sd.config"
fi
targets=(zImage)
cpp=()
if [[ $radio_profile == radio-touch ]]; then cpp+=(-DMID4X10_SILEAD); fi
if $graphics; then
    cat "$here"/{display,lima}.config >> "$out/sd.config"
    echo CONFIG_STRICT_MODULE_RWX=y >> "$out/sd.config"
    targets+=(modules)
    cpp+=(-DMID4X10_GRAPHICS)
fi
if $iommu; then
    printf '%s\n' CONFIG_IOMMU_SUPPORT=y CONFIG_ROCKCHIP_IOMMU=y >> "$out/sd.config"
    cpp+=(-DMID4X10_VOP_MMU)
fi
if $codec; then
    cat "$here/video.config" >> "$out/sd.config"
fi
if $audio; then
    cat "$here/audio.config" >> "$out/sd.config"
    cpp+=(-DMID4X10_AUDIO)
fi
if $network; then
    cpp+=(-DMID4X10_NETWORK)
    # Merge radio dependencies without setting existing Kconfig symbols twice.
    awk '!seen[$0]++' "$out/sd.config" "$here"/{radio,network}.config > "$out/combined.config"
    mv "$out/combined.config" "$out/sd.config"
fi
if $inputs; then
    # The VM input profile also needs reset controller support.
    if $vm; then echo CONFIG_RESET_CONTROLLER=y >> "$out/sd.config"; fi
    cat "$here/input.config" >> "$out/sd.config"
    cpp+=(-DMID4X10_INPUT)
fi
if $camera; then
    cat "$here/camera.config" >> "$out/sd.config"
    cpp+=(-DMID4X10_CAMERA)
fi
if $usb; then
    # The legacy serial gadget would claim the only UDC before Android init.
    sed -i "/^CONFIG_USB_G_SERIAL=/d" "$out/sd.config"
    cat "$here/usb.config" >> "$out/sd.config"
fi
# Android init and ueventd populate /dev. Standalone probes use devtmpfs.
if $android; then
    sed -i 's/^CONFIG_DEVTMPFS=y$/# CONFIG_DEVTMPFS is not set/' "$out/sd.config"
    echo CONFIG_USERFAULTFD=y >> "$out/sd.config"
    # Preserve the older source export for reproducing early-boot diagnostics.
    if grep -qx 'config ARM_V7_SLUB_CMPXCHG64' "$src/arch/arm/Kconfig"; then
        grep -Fqx '#define system_has_cmpxchg64() 1' "$src/arch/arm/include/asm/cmpxchg.h" ||
            { echo "Incomplete ARMv7 SLUB patch" >&2; exit 1; }
        echo CONFIG_ARM_V7_SLUB_CMPXCHG64=y >> "$out/sd.config"
    else
        echo "Legacy kernel without mid4x10-slub.patch: netd socket storage unavailable" >&2
    fi
fi
if $vm; then
    sed -i 's/^CONFIG_DRM_VKMS=m$/CONFIG_DRM_VKMS=y/' "$out/sd.config"
    # Optional synthetic radios. No hardware image loads these modules.
    printf '%s\n' CONFIG_MAC80211=m CONFIG_MAC80211_RC_MINSTREL=y CONFIG_MAC80211_HWSIM=m >> "$out/sd.config"
    printf '%s\n' CONFIG_DETECT_HUNG_TASK=y CONFIG_DEFAULT_HUNG_TASK_TIMEOUT=35 >> "$out/sd.config"
else
    cat "$here/rk312x.config" >> "$out/sd.config"
fi
if $tee_client; then
    # The virtual monitor supplies its own DT. No board firmware is assumed.
    printf '%s\n' CONFIG_TEE=y CONFIG_OPTEE=y >> "$out/sd.config"
fi
if $tee_rng; then
    # Request a provider only via the OP-TEE bus. Never map RK3128 RNG registers here.
    printf '%s\n' CONFIG_HW_RANDOM=y CONFIG_HW_RANDOM_OPTEE=y >> "$out/sd.config"
fi
if $btf; then
    # Keep the ARM decompression workspace below the legacy ramdisk.
    printf '%s\n' CONFIG_DEBUG_INFO_DWARF5=y CONFIG_DEBUG_INFO_BTF=y CONFIG_CC_OPTIMIZE_FOR_SIZE=y >> "$out/sd.config"
fi
build=(make -s -C "$src" O="$out" ARCH=arm LLVM=1)
"${build[@]}" KCONFIG_ALLCONFIG="$out/sd.config" allnoconfig
if ! $vm; then "$here/check-rk312x.sh" config "$out"; fi
if $android; then
    grep -qx '# CONFIG_DEVTMPFS is not set' "$out/.config"
    if grep -qx CONFIG_ARM_V7_SLUB_CMPXCHG64=y "$out/sd.config"; then
        grep -qx CONFIG_HAVE_ALIGNED_STRUCT_PAGE=y "$out/.config"
    fi
fi
while read -r line; do
    [[ "$line" == CONFIG_* ]] || continue
    grep -Fxq "$line" "$out/.config" || { echo "Missing $line" >&2; exit 1; }
done < "$out/sd.config"
if grep -Eq '^CONFIG_(ZRAM_WRITEBACK|VIRTIO_BLK)=[ym]' "$out/.config"; then
    echo "Unexpected disk backend" >&2
    exit 1
fi
"${build[@]}" -j"${JOBS:-3}" "${targets[@]}"
if $btf; then
    # Check only decompressor bounds. The actual DTB handoff remains unknown.
    python3 -B "$here/../check_boot_memory.py" "$out" --bounds-only
fi
if ! $vm; then "$here/check-rk312x.sh" linked "$out"; fi
if [[ -n $netd_ack ]]; then "$here/check-rk312x.sh" android-network "$out"; fi
name=rk3126-midb147pce51-sd
clang -E -nostdinc "${cpp[@]}" -I "$src/include" -I "$src/arch/arm/boot/dts/rockchip" \
    -undef -D__DTS__ -x assembler-with-cpp "$here/$name.dts" |
    dtc -I dts -O dtb -o "$out/$name.dtb" -
tree="$out/$name.dtb"
python3 -B "$here/../check_sd_routing.py" --require-cd-gpio "$tree"
[[ $(fdtget "$tree" /mmc@10214000 status) == okay ]]
[[ $(fdtget "$tree" /mmc@10218000 status) == disabled ]]
[[ $(fdtget "$tree" /serial@20068000 status) == disabled ]]
if fdtget -p "$tree" /mmc@1021c000 >/dev/null 2>&1; then
    echo "Internal eMMC controller must be absent" >&2
    exit 1
fi
if $graphics; then
    for node in gpu@10090000 display-subsystem panel backlight lvds; do
        [[ $(fdtget "$tree" "/$node" status) == disabled ]]
    done
    if $vm; then
        grep -qx CONFIG_DRM_VKMS=y "$out/.config"
        grep -aFq 'MID4X10 VKMS' "$out/vmlinux"
    else
        test -s "$out/drivers/gpu/drm/vkms/vkms.ko"
    fi
fi
if $iommu; then
    for node in vop@1010e000 iommu@1010e300 video-codec@10106000 iommu@10106800; do
        [[ $(fdtget "$tree" "/$node" status) == disabled ]]
    done
    [[ $(fdtget "$tree" /vop@1010e000 iommus) == "$(fdtget "$tree" /iommu@1010e300 phandle)" ]]
fi
if $codec; then
    test -s "$out/drivers/media/test-drivers/visl/visl.ko"
    test -s "$out/drivers/media/platform/verisilicon/hantro_drv.o"
fi
if $audio; then
    test -s "$out/sound/drivers/snd-aloop.ko"
    for node in sound codec@20030000 i2s@10200000 i2s@10220000; do
        [[ $(fdtget "$tree" "/$node" status) == disabled ]]
    done
fi
if $network; then
    "${build[@]}" M="$here/axp192" MO="$out/axp192" MID4X10_CAMERA_GPIO="$camera" modules
    test -s "$out/axp192/mid4x10_gpio.ko"
    grep -qx CONFIG_CFG80211_REQUIRE_SIGNED_REGDB=y "$out/.config"
    grep -qx CONFIG_CFG80211_USE_KERNEL_REGDB_KEYS=y "$out/.config"
    "${build[@]}" M="$here/radio-test" MO="$out/radio-test" modules
    test -s "$out/radio-test/mid4x10_radio_test.ko"
    for node in radio-gpio wlan-pwrseq i2c@20072000 i2c@20072000/pmic@34 \
                serial@20064000 serial@20064000/bluetooth; do
        [[ $(fdtget "$tree" "/$node" status) == disabled ]]
    done
    test -s "$out/drivers/staging/rtl8723bs/r8723bs.ko"
    test -s "$out/drivers/bluetooth/hci_uart.ko"
    test -s "$out/drivers/bluetooth/hci_vhci.ko"
fi
if $inputs; then
    test -s "$out/axp192/mid4x10_power.ko"
    [[ $(fdtget "$tree" /i2c@20072000/rtc@51 status) == disabled ]]
    if grep -q "^CONFIG_RTC_SYSTOHC=y" "$out/.config"; then exit 1; fi
    [[ $(fdtget "$tree" /power-monitor status) == disabled ]]
    for node in saradc@2006c000 i2c@2005a000; do
        [[ $(fdtget "$tree" "/$node" status) == okay ]]
    done
    "${build[@]}" M="$here/input-test" MO="$out/input-test" modules
    test -s "$out/input-test/mid4x10_input_test.ko"
    "${build[@]}" M="$here/touch-test" MO="$out/touch-test" modules
    test -s "$out/touch-test/mid4x10_touch_test.ko"
    test -s "$out/drivers/input/touchscreen/silead.ko"
fi
if $camera; then
    test -s "$out/drivers/media/platform/rockchip/rkcif/rockchip-cif.ko"
    test -s "$out/axp192/mid4x10_camera_gpio.ko"
    for node in camera-gpio video-capture@1010a000 i2c@20072000/camera@31 i2c@20072000/camera@3c; do
        [[ $(fdtget "$tree" "/$node" status) == disabled ]]
    done
fi
if $usb; then
    test -s "$out/drivers/usb/gadget/udc/dummy_hcd.ko"
    if grep -q '^CONFIG_USB_G_SERIAL=' "$out/.config"; then exit 1; fi
    [[ $(fdtget "$tree" /usb@10180000 dr_mode) == peripheral ]]
fi
if $vdpu; then
    # Keep the normal SD tree inert. The separate lab tree cannot be packaged by sd_boot.py.
    lab="$out/rk3126-midb147pce51-vdpu-lab.dtb"
    clang -E -nostdinc "${cpp[@]}" -DMID4X10_VDPU -I "$src/include" -I "$src/arch/arm/boot/dts/rockchip" \
        -undef -D__DTS__ -x assembler-with-cpp "$here/$name.dts" |
        dtc -I dts -O dtb -o "$lab" -
    python3 -B "$here/../check_sd_routing.py" --require-cd-gpio "$lab"
    [[ $(fdtget "$lab" /video-codec@10106000 compatible) == polaroid,midb147pce51-vdpu ]]
    [[ $(fdtget "$lab" /video-codec@10106000 status) == okay ]]
    [[ $(fdtget "$lab" /iommu@10106800 status) == okay ]]
    [[ $(fdtget "$lab" /video-codec@10106000 iommus) == "$(fdtget "$lab" /iommu@10106800 phandle)" ]]
    grep -qw mid4x10_vdpu_variant "$out/System.map"
fi

if $tee_client; then
    grep -qw optee_smc_abi_register "$out/System.map"
    for dt in "$tree" "$lab"; do
        if grep -aFq 'linaro,optee-tz' "$dt"; then
            echo "Unexpected OP-TEE firmware declaration on board" >&2
            exit 1
        fi
    done
fi
