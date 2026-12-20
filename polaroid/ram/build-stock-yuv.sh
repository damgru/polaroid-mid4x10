#!/bin/bash
# Build only. No device discovery or deployment.
set -euo pipefail
aosp=$(realpath "${1:?AOSP root}")
base=$(realpath "${2:?Soong output root}/soong/.intermediates")
dest=$(realpath -m "${3:?New private output directory}")
src=$(dirname "$(realpath "$0")")
case "$dest/" in
    "$aosp/"*|"$(realpath "$src/../..")/"*) echo "Use an external destination" >&2; exit 1 ;;
esac
mkdir -m 700 "$dest"
clang=$aosp/prebuilts/clang/host/linux-x86/clang-r584948b
target=android_arm_armv7-a-neon_cortex-a7
libc=$base/bionic/libc
inc=$aosp/bionic/libc
common=(--target=armv7a-linux-androideabi37 -mcpu=cortex-a7 -mfpu=neon-vfpv4 \
    -mthumb -Oz -Wall -Wextra -Werror -fno-vectorize -fno-slp-vectorize \
    -nostdlib -nostdlibinc -static -fuse-ld=lld -Wl,--threads=1,--gc-sections,-s \
    -isystem "$inc/include" -isystem "$inc/kernel/uapi/asm-arm" \
    -isystem "$inc/kernel/uapi" -isystem "$inc/kernel/android/uapi" \
    -isystem "$aosp/external/libyuv/include" \
    "$src/stock_yuv.c" "$base/external/libyuv/libyuv/${target}_static/libyuv.a")
"$clang/bin/clang" "${common[@]}" -DFREESTANDING -ffreestanding -fomit-frame-pointer \
    -o "$dest/standalone_yuv"
"$clang/bin/clang" "$libc/crtbegin_static/$target/crtbegin_static.o" "${common[@]}" \
    "$libc/libc/${target}_static/libc.a" \
    "$base/external/toybox/toybox-static/$target/generated_rust_staticlib/librustlibs.a" \
    "$clang/lib/clang/22/lib/linux/libclang_rt.builtins-arm-android.a" \
    "$libc/crtend_android/$target/crtend_android.o" -o "$dest/stock_yuv"
