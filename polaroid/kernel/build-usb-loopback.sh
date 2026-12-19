#!/bin/bash
# Test-only DWC2 pull-up behavior for Linux dummy_hcd. Never install on device.
set -eu
out=$(realpath "$1")
src="$out/source/drivers/usb/gadget/udc/dummy_hcd.c"
test -f "$src"
mkdir -p "$out/usb-loopback"
cd "$out/usb-loopback"
# Upstream dummy_hcd never publishes NOTATTACHED on a dropped pull-up.
# Model dwc2_hsotg_disconnect without touching the actual controller source.
sed '/dum->pullup = (value != 0);/a\	if (!value)\n\t\tusb_gadget_set_state(_gadget, USB_STATE_NOTATTACHED);' "$src" > dummy_hcd.c
grep -q 'usb_gadget_set_state(_gadget, USB_STATE_NOTATTACHED);' dummy_hcd.c
echo 'obj-m := dummy_hcd.o' > Makefile
make -s -C "$out" M="$PWD" ARCH=arm LLVM=1 modules
