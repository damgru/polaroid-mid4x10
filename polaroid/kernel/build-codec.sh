#!/usr/bin/env bash
# Build the board-specific external module from a private checkout of Rockchip Linux.
set -euo pipefail
[[ $# == 2 ]] || { echo "usage: $0 ROCKCHIP_CODECS_DIR AUDIO_BUILD" >&2; exit 2; }
src=$(realpath "$1")
out=$(realpath "$2")
here=$(dirname "$(realpath "$0")")
test -s "$out/Module.symvers"
dir=$out/mid4x10-codec
mkdir "$dir"
cp "$src"/rk312x_codec.{c,h} "$dir/"
(
    cd "$dir"
    sha256sum --check <<'HASHES'
64f419b26e7404401edf663ef94f9ce062984fcdbc2644d5a2bde21853b942f7  rk312x_codec.c
1329504e94df2f6f3fbf85b85735605b6d90687d8ebab047fc53e9e5caa2d0ec  rk312x_codec.h
HASHES
    patch --batch --fuzz=0 -p1 < "$here/mid4x10-codec.patch"
    echo 'obj-m := rk312x_codec.o' > Makefile
)
make -s -C "$out" M="$dir" ARCH=arm LLVM=1 modules
test -s "$dir/rk312x_codec.ko"
