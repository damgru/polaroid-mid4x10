#!/usr/bin/env bash
# Build the ARMv7 software codec from the same AOSP tree as the tablet.
set -euo pipefail
if [[ $# != 3 ]]; then
    echo "Usage: $0 AOSP MESA_OUT AVC_OUT" >&2
    exit 2
fi
root=$(realpath "$(dirname "$0")/../..")
aosp=$(realpath "$1")
mesa=$(realpath "$2")
out=$(realpath -m "$3")
if [[ "$out/" == "$aosp/"* || "$out/" == "$root/"* ]]; then
    echo "Choose a separate AVC build directory" >&2
    exit 1
fi
mkdir "$out"
clang=$aosp/prebuilts/clang/host/linux-x86/clang-r584948/bin
libc=$aosp/bionic/libc
target=(--target=armv7a-linux-androideabi37 -mcpu=cortex-a7 -mfpu=neon)
flags=("${target[@]}" -fPIC -nostdlibinc -isystem "$aosp/system/logging/liblog/include"
       -isystem "$libc/include" -isystem "$libc/kernel/uapi" -isystem "$libc/kernel/uapi/asm-arm"
       -isystem "$libc/kernel/android/uapi")
avc=$aosp/external/libavc
cmake -S "$avc" -B "$out" -DCMAKE_SYSTEM_NAME=Linux -DSYSTEM_PROCESSOR=aarch32 \
    -DCMAKE_TRY_COMPILE_TARGET_TYPE=STATIC_LIBRARY -DCMAKE_C_COMPILER="$clang/clang" \
    -DCMAKE_CXX_COMPILER="$clang/clang++" -DCMAKE_ASM_COMPILER="$clang/clang" \
    -DCMAKE_AR="$clang/llvm-ar" -DCMAKE_C_FLAGS="${flags[*]}" -DCMAKE_CXX_FLAGS="${flags[*]}" \
    -DCMAKE_ASM_FLAGS="${target[*]}" -DCMAKE_BUILD_TYPE=Release
cmake --build "$out" --target libavcdec -j"${JOBS:-2}"
name=libmid4x10_avc_probe.so
"$clang/clang" "${flags[@]}" -mthumb -Oz -fuse-ld=lld --sysroot="$mesa/sysroot" \
    -I "$avc/common" -I "$avc/decoder" -isystem "$aosp/hardware/libhardware/include_all" \
    -isystem "$aosp/system/core/libcutils/include" -isystem "$aosp/system/core/libsystem/include" \
    -isystem "$aosp/frameworks/native/libs/nativewindow/include" \
    -shared -Wl,--no-undefined -Wl,-soname,"$name" "$root/polaroid/ram/avc_probe.c" \
    "$out/libavcdec.a" -lhardware -llog -lm -o "$out/$name"
