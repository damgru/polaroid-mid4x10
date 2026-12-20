#!/bin/bash
# Cross-compile the Android 5.1.1 pbuffer test. No ADB or device access.
set -euo pipefail
aosp=$(realpath "${1:?AOSP root}")
out=$(realpath "${2:?Soong output root}")
dest=$(realpath -m "${3:?New private output directory}")
src=$(dirname "$(realpath "$0")")
case "$dest/" in
    "$aosp/"*|"$out/"*|"$(realpath "$src/../..")/"*) echo "Use an external destination" >&2; exit 1 ;;
esac
mkdir -m 700 "$dest"
clang=$aosp/prebuilts/clang/host/linux-x86/clang-r584948b
ndk=$out/soong/ndk/sysroot
"$clang/bin/clang" --target=armv7a-linux-androideabi22 --sysroot="$ndk" \
    -mcpu=cortex-a7 -mthumb -fPIE -ffreestanding -Oz -Wall -Wextra -Werror \
    -fuse-ld=lld -pie -nostdlib -Wl,--threads=1,--hash-style=sysv,-z,now,-z,relro,-z,noexecstack,-s \
    "$src/stock_gles.c" "$clang/lib/clang/22/lib/linux/libclang_rt.builtins-arm-android.a" \
    -L"$ndk/usr/lib/arm-linux-androideabi/22" -lEGL -lGLESv2 -lc -o "$dest/stock_gles"
