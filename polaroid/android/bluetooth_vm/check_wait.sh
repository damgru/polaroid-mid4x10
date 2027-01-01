#!/bin/sh
# Compile the AOSP code in an isolated tree. No changes to the checkout.
set -eu
here=$(CDPATH= cd -- "$(dirname "$0")" && pwd)
source_dir=${1:?pass AOSP root}/hardware/interfaces/bluetooth/aidl/default
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir "$work/log"
printf '%s\n' '#define ALOGI(...) ((void)0)' '#define ALOGE(...) ((void)0)' > "$work/log/log.h"
cp "$source_dir/net_bluetooth_mgmt.cpp" "$source_dir/net_bluetooth_mgmt.h" "$work/"
patch -s -d "$work" -p4 --fuzz=0 < "$here/../mid4x10-bluetooth-wait.patch"
c++ -std=c++20 -pthread -I"$work" "$work/net_bluetooth_mgmt.cpp" "$here/wait_test.cpp" \
    -Wl,--wrap=open,--wrap=socket,--wrap=bind,--wrap=write,--wrap=read -o "$work/test"
timeout 5 "$work/test"
