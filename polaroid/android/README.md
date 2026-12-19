# MID4X10 Android 17 userspace

Product for the stock ARMv7 Cortex-A7 board with NEON, 1 GiB RAM and a
1024x600 panel. The running stock system reports 160 dpi. This target
inherits AOSP's low-memory settings and non-telephony handheld packages.
The static 2 GiB system budget includes vendor, product and system_ext.
The actual size will be known only after a successful image build.

The target is for compiling userspace. There is no integrated boot image,
board HAL set, device SELinux policy or validated fstab yet. The kernel
probe intentionally lacks storage support. Do not flash this product.

## Configure

Use a separate Linux checkout of the AOSP manifest tagged
`android-17.0.0_r1`. Run from the fork root, replacing the AOSP directory.
Copy the three files to a new device directory. If the directory exists,
compare it with the fork first and preserve local changes.

```sh
export AOSP=/path/to/aosp
mkdir -p "$AOSP/device/polaroid"
mkdir "$AOSP/device/polaroid/mid4x10" &&
    cp polaroid/android/mid4x10/*.mk "$AOSP/device/polaroid/mid4x10/"
export OUT_DIR=out-mid4x10
export SOONG_NINJA=ninja
python3 -B polaroid/android/check_product.py "$AOSP"
cd "$AOSP"
source build/envsetup.sh
lunch polaroid_mid4x10-aosp_current-userdebug
```

The check compares staged makefiles with the fork and asks Soong for the
expanded variables. It requires API 37, ARM32, Cortex-A7, ARMv7-A NEON,
32-bit Zygote, low RAM, mdpi and the static partition layout. It does
not verify the native toolchain, binaries or boot behavior.

## Build milestones

First build the early userspace binaries with `m -j4 init linker toybox`.
Check the ARM ELF headers before attempting `m -j4 systemimage`. A successful
system image still needs an Android-capable kernel and board integration.
Use the separate output directory so generic target artifacts cannot be
mistaken for this product.

## First-stage handoff in QEMU

Include `init_first_stage` and `toybox-static` in the build targets above.
From the fork root, point PROBE_KERNEL at the diskless [probe kernel](../kernel/README.md).
The first command tests the receiver independently with valid and invalid
arguments. The second requires the product's static ramdisk init.

```sh
export PROBE_KERNEL=/path/to/arch/arm/boot/zImage
PROD="$AOSP/out-mid4x10/target/product/mid4x10"
python3 -B -m unittest discover -s polaroid
python3 -B polaroid/ram/init_smoke.py "$PROBE_KERNEL" "$PROD/ramdisk/init"
```

The test puts AOSP init at /init. An empty /system/bin/recovery selects
the recovery path in IsRecoveryMode() so no system partition is needed.
A small ARM receiver replaces /system/bin/init in this temporary archive.
It requires PID 1 and the single argument selinux_setup, prints a marker
and restarts the guest. The verifier also requires both AOSP log messages
before the marker. Running the receiver alone cannot pass this check.
This stops before loading policy, running second stage or starting Android
services. No recovery executable or physical storage is involved.
