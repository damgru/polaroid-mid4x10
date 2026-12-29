#!/bin/sh
# Compare trusted, generated Mesa C from two private build trees.
set -eu
: "${ARM_CC:=arm-linux-gnueabihf-gcc}" "${QEMU_ARM:=qemu-arm}"
dir=$(mktemp -d)
trap 'rm -rf "$dir"' EXIT
build() {
    table="$1/mesa/src/util/format/u_format_table.c"
    header="$1/mesa-source/src/util/u_math.h"
    {
        echo '#include <arm_neon.h>'
        echo '#include <string.h>'
        echo 'union fi { float f; unsigned i; };'
        echo 'static inline uint8_t'
        sed -n '/^float_to_ubyte(float f)/,/^}/p' "$header"
        echo 'void'
        sed -n '/^util_format_r8g8b8a8_unorm_pack_rgba_float(/,/^}/p' "$table" |
            sed "s/^util_format_r8g8b8a8_unorm_pack_rgba_float(/$2(/"
    } > "$dir/$2.c"
    if [ "$2" = neon ]; then
        grep -q vmlaq_n_f32 "$dir/$2.c"
    elif grep -q vmlaq_n_f32 "$dir/$2.c"; then
        echo 'Expected scalar control first' >&2
        exit 1
    fi
    "${PACK_CC:-$ARM_CC}" -mcpu=cortex-a7 -mthumb -mfpu=neon -Oz -Wall -Werror \
        -c "$dir/$2.c" -o "$dir/$2.o"
}
build "$1" scalar
build "$2" neon
"$ARM_CC" -O2 -mcpu=cortex-a7 -mfpu=neon -static "$dir/scalar.o" "$dir/neon.o" \
    "$(dirname "$0")/test_vm_pack.c" -o "$dir/compare"
"$QEMU_ARM" -cpu cortex-a7 "$dir/compare"
