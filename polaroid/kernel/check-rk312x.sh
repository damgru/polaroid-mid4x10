#!/usr/bin/env bash
# The QEMU virt machine can boot even without the physical board's CRU.
set -euo pipefail
if [[ $# != 2 || ( $1 != config && $1 != linked && $1 != android && $1 != android-network ) ]]; then
    echo "Usage: $0 config|linked|android|android-network KERNEL_OUTPUT" >&2
    exit 2
fi
here=$(dirname "$(realpath "$0")")
while read -r line; do
    [[ $line == CONFIG_* ]] || continue
    grep -Fxq "$line" "$2/.config" || { echo "Missing $line in $2/.config" >&2; exit 1; }
done < "$here/rk312x.config"
symbols=(rk3126_clk_init rk3128_clk_init rockchip_register_softrst_lut rockchip_register_restart_notifier)
if grep -qx CONFIG_HW_RANDOM_OPTEE=y "$2/.config"; then
    for option in HW_RANDOM TEE OPTEE; do
        grep -qx "CONFIG_${option}=y" "$2/.config" || { echo "Missing built-in $option" >&2; exit 1; }
    done
    if grep -E '^CONFIG_HW_RANDOM_.*=[ym]$' "$2/.config" | grep -vx CONFIG_HW_RANDOM_OPTEE=y; then
        echo "Unexpected additional RNG backend" >&2
        exit 1
    fi
    symbols+=(optee_rng_probe optee_rng_read devm_hwrng_register)
fi
# Keep the original stages available for older boot diagnostics. Full
# Android on this ARM32 kernel also needs the JIT and SLUB backports.
if [[ $1 == android || $1 == android-network ]]; then
    for option in BPF_JIT_ALWAYS_ON ARM_V7_SLUB_CMPXCHG64 HAVE_ALIGNED_STRUCT_PAGE; do
        grep -qx "CONFIG_${option}=y" "$2/.config" || { echo "Missing CONFIG_$option" >&2; exit 1; }
    done
    symbols+=(jit_add32 jit_add64 jit_fetch_add64 jit_xchg64 jit_cmpxchg64)
fi
# Mainline quota and IDLETIMER can both be enabled without Android events.
if [[ $1 == android-network ]]; then
    for option in NETFILTER_XT_TARGET_IDLETIMER NETFILTER_XT_MATCH_QUOTA; do
        grep -qx "CONFIG_${option}=y" "$2/.config" || { echo "Missing CONFIG_$option" >&2; exit 1; }
    done
    symbols+=(idletimer_event quota_mt2)
    grep -Eq '^[[:xdigit:]]+ [Dd] qlog_nl_event$' "$2/System.map" ||
        { echo "Missing built-in qlog_nl_event in $2/System.map" >&2; exit 1; }
fi
if [[ $1 != config ]]; then
    for symbol in "${symbols[@]}"; do
        grep -Eq "^[[:xdigit:]]+ [Tt] $symbol$" "$2/System.map" ||
            { echo "Missing built-in $symbol in $2/System.map" >&2; exit 1; }
    done
fi
