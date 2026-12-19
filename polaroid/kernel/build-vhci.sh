#!/usr/bin/env bash
# Build a virtual UART controller under a separate module name for QEMU.
set -euo pipefail
[[ $# == 1 ]] || { echo "usage: $0 NETWORK_BUILD" >&2; exit 2; }
out=$(realpath "$1")
here=$(dirname "$(realpath "$0")")
src="$out/source/drivers/bluetooth"
test -s "$out/drivers/bluetooth/btrtl.ko"
test -s "$src/hci_vhci.c"
dir="$out/vhci-test"
mkdir "$dir"
cp "$src/btrtl.h" "$here/mid4x10-rtl-test.h" "$dir/"
sed -e '/^static int __vhci_create_device/i #include "mid4x10-rtl-test.h"' \
    -e 's/hci_alloc_dev();/hci_alloc_dev_priv(sizeof(struct btrealtek_data));/' \
    -e 's/hdev->bus = HCI_VIRTUAL;/hdev->bus = HCI_UART;/' \
    -e 's/hdev->setup = vhci_setup;/hdev->setup = mid4x10_vhci_setup;/' \
    "$src/hci_vhci.c" > "$dir/mid4x10_vhci.c"
for token in 'hci_alloc_dev_priv(sizeof(struct btrealtek_data))' 'HCI_UART;' 'mid4x10_vhci_setup;'; do
    grep -Fq "$token" "$dir/mid4x10_vhci.c"
done
echo 'obj-m := mid4x10_vhci.o' > "$dir/Makefile"
make -s -C "$out" M="$dir" ARCH=arm LLVM=1 modules
test -s "$dir/mid4x10_vhci.ko"
