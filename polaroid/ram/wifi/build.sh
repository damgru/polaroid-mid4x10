#!/bin/bash
# Compile a standalone test supplicant in the caller's empty temporary directory.
set -euo pipefail
A=$1
O=$2
P=$3/system
W=$PWD
D=$(dirname "$(realpath "$0")")
CCROOT=$A/prebuilts/clang/host/linux-x86/clang-r584948
C=$A/bionic/libc
O=$O/soong/.intermediates/bionic/libc
V=android_arm_armv7-a-neon_cortex-a7
export CC="$CCROOT/bin/clang --target=armv7a-linux-androideabi37 -mcpu=cortex-a7"
export CFLAGS="-nostdlibinc -isystem $C/include -isystem $C/kernel/uapi -isystem $C/kernel/uapi/asm-arm -isystem $C/kernel/android/uapi -mthumb -fPIE -Os -D_GNU_SOURCE -Wno-error"
export LDFLAGS="-nostdlib -pie -fuse-ld=lld -L$W -L$P/lib/bootstrap $O/crtbegin_dynamic/$V/crtbegin_dynamic.o"
export LIBS="$CCROOT/lib/clang/22/lib/linux/libclang_rt.builtins-arm-android.a -lc -ldl -lm $O/crtend_android/$V/crtend_android.o"
export LIBNL_INC=$A/external/libnl/include
mkdir src
cp -r "$A/external/wpa_supplicant_8"/{src,wpa_supplicant} src/
for f in nl nl-genl;do ln -s "$P/lib/libnl.so" lib$f.so;done
ln -s "$P/lib/bootstrap/libc.so" librt.so
mv src/wpa_supplicant/wpa_supplicant src/wpa_supplicant/subdir
cp "$D/supplicant.config" src/wpa_supplicant/.config
# The no-NAN stubs are defined in a header included from multiple units.
sed -i '/^#else .*CONFIG_NAN_USD/,$s/^int wpas_nan_usd_.*_stop_listen(/static inline &/' src/wpa_supplicant/nan_supplicant.h
# No Android vendor command proxy is used in this standalone Linux nl80211 build.
sed -i '/^#include "driver_nl80211_proxy.h"$/d' src/src/drivers/driver_nl80211.c
sed -i '/^#ifdef ANDROID$/,+2c#include "android_drv.h"' src/src/drivers/driver_nl80211_brcm.c
# No roaming profile or WNM. Link standard implementations provided in the source.
sed -i '/^\s*\&bgscan_simple_ops,/d' src/wpa_supplicant/bgscan.c
sed -i '/^_OBJS_VAR := OBJS$/i OBJS += bgscan.o ../src/drivers/driver_nl80211_intel.o ../src/drivers/driver_nl80211_brcm.o ../src/crypto/sha1-internal.o ../src/crypto/sha1-pbkdf2.o ../src/crypto/md5-internal.o ../src/crypto/aes-internal.o ../src/crypto/aes-internal-enc.o ../src/crypto/aes-internal-dec.o' src/wpa_supplicant/Makefile
# Use the Android CRT and Bionic for both test programs.
$CC $CFLAGS $LDFLAGS -I"$LIBNL_INC" "$D/probe.c" -lnl $LIBS -o probe
export CFLAGS="$CFLAGS -DCONFIG_CRYPTO_INTERNAL -I$LIBNL_INC -I../src/common -I. -I../src/drivers"
cd src/wpa_supplicant
nice -n 15 make -j2 wpa_supplicant >../../build.log 2>&1 || { tail -24 ../../build.log; exit 1; }
