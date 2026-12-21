#!/bin/bash
# Called only in the temporary DW guest directory. No flashable output.
set -euo pipefail
umask 077
here=$(dirname "$(realpath "$0")")
aosp=$(realpath "$1")
lib=$(realpath "$2")
system=$(realpath "$3")
test "$(git -C "$lib" rev-parse HEAD)" = e783cf1c450bce4d72f95c9f9c84546a6094976a
test -z "$(git -C "$lib" status --porcelain --ignored)"
mkdir jitter
cd jitter
work=$PWD
mkdir src
cp "$aosp"/system/security/prng_seeder/src/{conditioner,drbg,main}.rs src/
(cd src && sha256sum -c - <<'HASH'
a63855992e909253637aee3263a7512d7f9ca7de8a4a76811a07ed124efd3cf0  conditioner.rs
5d3f2d28aac33591ad93275bc80956e89dad54ed247e5ed31bc1a397899121fb  drbg.rs
950f7f34105218a0f43dc81669b5d163e1eeb3fc5dc640aa99e569903973a098  main.rs
HASH
)
patch --batch -F0 -d src -p1 < "$here/qemu-jitter.patch"
cc=$aosp/prebuilts/clang/host/linux-x86/clang-r584948b/bin
"$cc/clang" --target=armv7a-linux-androideabi37 -mcpu=cortex-a7 -mthumb -fPIE -O0 -fwrapv \
    -fstack-protector-strong --sysroot="$aosp/out-mid4x10/soong/ndk/sysroot" \
    -I"$lib" -I"$lib/src" -Wall -Werror -c "$here/jitter_init.c" "$lib"/src/*.c
"$cc/llvm-ar" rcs libjent.a ./*.o

# Replay only the final ARM Rust compilation, redirecting its outputs and response file.
cd "$aosp"
target=out-mid4x10/soong/.intermediates/system/security/prng_seeder/prng_seeder/android_arm_armv7-a-neon_cortex-a7/unstripped/prng_seeder
prebuilts/build-tools/linux-x86/bin/ninja -f out-mid4x10/combined-polaroid_mid4x10.ninja \
    -t commands "$target" | tail -1 > "$work/rust"
python3 - "$work" "$target" <<'PY'
import os
from pathlib import Path
import shlex
import subprocess
import sys

work, target = Path(sys.argv[1]), sys.argv[2]
args = shlex.split((work / "rust").read_text().split(" && ")[0])
source = "system/security/prng_seeder/src/main.rs"
rsp = target + ".clang.rsp"
if (args[0] != "PWD=/proc/self/cwd" or args[args.index("-o")+1] != target or
        source not in args or "--target=armv7-linux-androideabi" not in args or
        "link-args=@" + rsp not in args or any(c.isspace() for c in str(work))):
    raise ValueError("Unexpected ARM seeder build or unsupported work path")
(work / "args.rsp").write_text(Path(rsp).read_text() + " " + str(work / "libjent.a") + " ")
cmd = [arg.replace(rsp, str(work / "args.rsp")).replace(target, str(work / "unstripped"))
       .replace(source, str(work / "src/main.rs")) for arg in args[1:]]
subprocess.run(cmd, env=dict(os.environ, PWD="/proc/self/cwd"), check=True)
PY
cd "$work"
"$cc/llvm-strip" -o probe unstripped
rc=/system/system_ext/etc/init/mid4x10-prng.rc
bin=/system/bin/prng_seeder
debugfs -R "cat $rc" "$system" | cmp - "$here/../android/mid4x10/mid4x10-prng.rc"
sed 's@/system/bin/prng_seeder .*@/system/bin/prng_seeder --source qemu-jitter@' \
    "$here/../android/mid4x10/mid4x10-prng.rc" > probe.rc
cat "$here/jitter_client.rc" >> probe.rc
if [[ ${4:-} == reseed ]]; then
    sed -i "s/--qemu-client/--qemu-reseed/" probe.rc
fi
cp --reflink=auto "$system" system.raw
chmod 600 system.raw
debugfs -w -f - system.raw <<END
rm $rc
write probe.rc $rc
sif $rc uid 0
sif $rc gid 0
sif $rc mode 0100644
ea_set $rc security.selinux "u:object_r:system_file:s0\000"
rm $bin
write probe $bin
sif $bin uid 0
sif $bin gid 0
sif $bin mode 0100755
ea_set $bin security.selinux "u:object_r:prng_seeder_exec:s0\000"
END
debugfs -R "cat $rc" system.raw | cmp - probe.rc
debugfs -R "cat $bin" system.raw | cmp - probe
