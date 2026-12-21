#!/bin/bash
# Build the isolated stock ARMv7 timing experiment. No device access.
set -euo pipefail
aosp=$(realpath "${1:?AOSP root}")
out=$(realpath "${2:?Soong output root}")
lib=$(realpath "${3:?Jitterentropy library v3.7.0 checkout}")
dest=$(realpath -m "${4:?New private output directory}")
src=$(dirname "$(realpath "$0")")
case "$dest/" in
    "$aosp/"*|"$out/"*|"$lib/"*|"$(realpath "$src/../..")/"*) echo "Use an external destination" >&2; exit 1 ;;
esac
test "$(git -C "$lib" rev-parse HEAD)" = e783cf1c450bce4d72f95c9f9c84546a6094976a
test -z "$(git -C "$lib" status --porcelain --ignored)"
grep -Fxq 'const RAW_ENTROPY_SAMPLE_LEN: usize = 192;' "$aosp/system/security/prng_seeder/src/conditioner.rs"
mkdir -m 700 "$dest"
clang=$aosp/prebuilts/clang/host/linux-x86/clang-r584948b
ndk=$out/soong/ndk/sysroot
build_probe() {
    "$clang/bin/clang" -DMEMORY_FLAGS="$1" --target=armv7a-linux-androideabi22 --sysroot="$ndk" \
    -mcpu=cortex-a7 -mthumb -fPIE -O0 -fwrapv -fstack-protector-strong \
    -I"$lib" -I"$lib/src" -Wall -Wextra -fuse-ld=lld -pie -nostdlib \
    -Wl,--wrap=mlock,--threads=1,--hash-style=sysv,-z,now,-z,relro,-z,noexecstack,-s \
    "$src/stock_jitter.c" "$lib"/src/*.c \
    "$clang/lib/clang/22/lib/linux/libclang_rt.builtins-arm-android.a" \
    -L"$ndk/usr/lib/arm-linux-androideabi/22" -lc -o "$dest/$2"
}
build_probe 0 stock_jitter
build_probe JENT_MAX_MEMSIZE_32kB stock_jitter_small
