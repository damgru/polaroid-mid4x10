#!/bin/bash
# Build the two standalone API 22 playback probes. No device access.
set -euo pipefail
if [[ $# != 3 ]]; then
    echo "Usage: $0 AOSP OUT NEW_PRIVATE_DIR" >&2
    exit 2
fi
root=$(realpath "$(dirname "$0")/../..")
aosp=$(realpath -e "$1")
out=$(realpath -e "$2")
dest=$(realpath -m "$3")
for tree in "$root" "$aosp" "$out"; do
    if [[ "$dest/" == "$tree/"* ]]; then
        echo 'Choose a destination outside the source and build trees' >&2
        exit 1
    fi
done
umask 077
mkdir "$dest"
clang="$aosp/prebuilts/clang/host/linux-x86/clang-r584948b"
ndk="$out/soong/ndk/sysroot"
flags=()
if [[ ${OBSERVE_LDO2:-0} == 1 ]]; then
    flags+=(-DOBSERVE_LDO2)
fi
for rate in 44100 48000; do
    "$clang/bin/clang" --target=armv7a-linux-androideabi22 -mcpu=cortex-a7 -mthumb \
        -Oz -Wall -Wextra -Werror -fPIE -pie -nostdlib -fuse-ld=lld --sysroot="$ndk" \
        -Wl,--threads=1,--gc-sections,-z,now,-z,relro,--hash-style=sysv,-s \
        "${flags[@]}" -DRATE="$rate" "$root/polaroid/ram/stock_audio.c" \
        "$clang/lib/clang/22/lib/linux/libclang_rt.builtins-arm-android.a" \
        -L"$ndk/usr/lib/arm-linux-androideabi/22" -lOpenSLES -lc -o "$dest/pcm$rate"
done
