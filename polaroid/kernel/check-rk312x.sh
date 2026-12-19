#!/usr/bin/env bash
# The QEMU virt machine can boot even without the physical board's CRU.
set -euo pipefail
if [[ $# != 2 || ( $1 != config && $1 != linked ) ]]; then
    echo "Usage: $0 config|linked KERNEL_OUTPUT" >&2
    exit 2
fi
here=$(dirname "$(realpath "$0")")
while read -r line; do
    [[ $line == CONFIG_* ]] || continue
    grep -Fxq "$line" "$2/.config" || { echo "Missing $line in $2/.config" >&2; exit 1; }
done < "$here/rk312x.config"
if [[ $1 == linked ]]; then
    for symbol in rk3126_clk_init rk3128_clk_init rockchip_register_softrst_lut \
                  rockchip_register_restart_notifier; do
        grep -Eq "^[[:xdigit:]]+ [Tt] $symbol$" "$2/System.map" ||
            { echo "Missing built-in $symbol in $2/System.map" >&2; exit 1; }
    done
fi
