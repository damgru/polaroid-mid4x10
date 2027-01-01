# MID4X10 Android 17 userspace

Product for the stock ARMv7 Cortex-A7 board with NEON, 1 GiB RAM and a
1024x600 panel. The running stock system reports 160 dpi. This target
inherits AOSP's low-memory settings and non-telephony handheld packages.
The static 2 GiB system budget includes vendor, product and system_ext.
The actual size will be known only after a successful image build.

The target is for compiling userspace. There is no integrated boot image,
board HAL set or physical storage validation yet. Device SELinux labels
cover swap and the experimental external data partition. The original
RAM probe intentionally lacks storage support. Do not flash this product.

## Configure

Use a separate Linux checkout of the AOSP manifest tagged
`android-17.0.0_r1`. Run from the fork root, replacing the AOSP directory.
Copy the product files to a new device directory. If the directory exists,
compare it with the fork first and preserve local changes.

```sh
export AOSP=/path/to/aosp
mkdir -p "$AOSP/device/polaroid"
mkdir "$AOSP/device/polaroid/mid4x10" &&
    cp -R polaroid/android/mid4x10/. "$AOSP/device/polaroid/mid4x10/"
# Apply once in the dedicated Android 17 checkout.
PORT=$PWD
D="$AOSP/external/drm_hwcomposer"
(
    set -e
    cd "$D"
    echo "8689b0021a7b9a8a43aa700bcd5f6aca5a1505f8ee5304e4490341986a4c028c  utils/SysfsBacklightController.cpp" | sha256sum -c -
    git apply "$PORT/polaroid/android/mid4x10-pwm-unblank.patch"
)
git -C "$AOSP/frameworks/native" apply --check "$PORT/polaroid/android/mid4x10-egl-init.patch" &&
    git -C "$AOSP/frameworks/native" apply "$PORT/polaroid/android/mid4x10-egl-init.patch"
git -C "$AOSP/system/core" apply --check "$PWD/polaroid/android/system-core-zygote32.patch" &&
    git -C "$AOSP/system/core" apply "$PWD/polaroid/android/system-core-zygote32.patch"
git -C "$AOSP/external/boringssl" apply --check "$PWD/polaroid/android/external-boringssl-zygote32.patch" &&
    git -C "$AOSP/external/boringssl" apply "$PWD/polaroid/android/external-boringssl-zygote32.patch"
git -C "$AOSP/system/apex" apply --check "$PWD/polaroid/android/mid4x10-apex.patch" &&
    git -C "$AOSP/system/apex" apply "$PWD/polaroid/android/mid4x10-apex.patch"
git -C "$AOSP/hardware/interfaces" apply --check "$PWD/polaroid/android/mid4x10-wired.patch" &&
    git -C "$AOSP/hardware/interfaces" apply "$PWD/polaroid/android/mid4x10-wired.patch"
NET="$AOSP/packages/modules/Connectivity"
git -C "$NET" apply --check "$PWD/polaroid/android/mid4x10-network.patch" &&
    test ! -e "$NET/bpf/loader/Mid4x10Network.h" &&
    git -C "$NET" apply "$PWD/polaroid/android/mid4x10-network.patch" &&
    cp polaroid/android/Mid4x10Network.h "$NET/bpf/loader/"
export OUT_DIR=out-mid4x10
export SOONG_NINJA=ninja
python3 -B polaroid/android/check_product.py "$AOSP"
cd "$AOSP"
source build/envsetup.sh
lunch polaroid_mid4x10-aosp_current-userdebug
```

The check compares staged makefiles, audio policy, storage, swap and device
contexts plus Wi-Fi and sensor configuration with the fork, checks all three patches and asks Soong for the expanded
variables including the audio APEX and effects configuration. It requires API 37, ARM32, Cortex-A7, ARMv7-A NEON,
32-bit Zygote, low RAM, mdpi and the static partition layout. It does
not verify the native toolchain, binaries or boot behavior.

### Require ADB host approval

Restage the board makefiles before checking either userdebug product.
The shared product now sets `ro.adb.secure=1` for debug builds.
Soong already supplies it on user builds. In this AOSP tree
packages/modules/adb/daemon/main.cpp consults this property on
debuggable normal boots. `ro.secure=1` alone is insufficient.
An untrusted host must remain unauthorized until the user approves
it on the device. Existing approved keys need no format change.
This change does not configure recovery or change the factory OS.

Rebuild the system image and check the final property files. Use
`--variant vm` instead for the isolated guest. The additional option
allows historical images to be inspected separately.

```sh
python3 -B polaroid/audit_image.py "$SYSTEM_IMAGE" --variant tablet --adb-auth
```

Both expanded userdebug products passed check_product.py --full.
The property generator produced one active setting per product.
The strict image check rejected the previous tablet and guest images,
which lacked the setting. Do not expose those images to USB hosts.
The property check does not exercise authorization, existing trust
stores, revocation or lock-screen behavior.

### Verify the integrated board configuration

After staging the private Mesa package, Silead table, Wi-Fi NIC firmware
and Bluetooth VQ0 pair as described below, run from the fork root before
building the integrated product.

```sh
python3 -B polaroid/android/check_product.py "$AOSP" --full
```

This mode requires the four ARM32 Mesa libraries and their product
modules. It checks all 20 board copy destinations in the actual Soong
dump, including the Linux firmware filenames under system/vendor,
and rejects competing sources for the same path. It also checks the
Bluetooth profiles, NL80211, supplicant service selection, device overlay
and vendor SELinux directory. The default check remains available for
bootstrap without private inputs.

Both configurations were expanded in an isolated Android 17 r1 source
overlay with a separate output directory. Hiding the private firmware
directory made the full check fail before the build. These checks cover
product selection and file mapping. Image contents, HAL loading and
real hardware behavior require separate tests.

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

## Local ARM32 build and runtime check

The first successful android-17.0.0_r1 userspace build covered 9,680
Ninja steps. On this shared Linux host we disabled incremental Soong
analysis and limited the CPU set to eight available cores. In the local
build/soong/ui/build/soong.go primaryBuilderInvocation, the isolated
invocationEnv for soong_build had GOMEMLIMIT=16GiB, GOGC=45 and
GOMAXPROCS=5. These host-only tuning values are optional. The memory
limit is soft and peak usage exceeded 21 GiB. Keep OUT_DIR relative.

After lunch in the AOSP tree run

```sh
export SOONG_INCREMENTAL_ANALYSIS=false
m -j4 init_first_stage toybox-static linker init toybox
file "$ANDROID_PRODUCT_OUT"/{ramdisk/init,system/bin/{init,bootstrap/linker,toybox}}
```

Check for ARM EABI5 and a static ramdisk init. From the fork root use
the actual bootstrap linker, libc and libdl from this product with

```sh
python3 -B polaroid/ram/bionic_smoke.py --first-stage --product "$PROD" "$AOSP" "$PROBE_KERNEL"
```

This path requires regular ARM32 ELF binaries. It never falls back to
the prebuilt runtime APEX. Both product Bionic and static init exited
early on the previous kernel because arc4random needs madvise with
MADV_WIPEONFORK. Enable CONFIG_ADVISE_SYSCALLS in the probe kernel.

With that option enabled, the product bootstrap runtime passed on QEMU
Cortex-A7 with 512 MiB. The same kernel at 1024 MiB ran the product's
static Android 17 init through the recovery-mode handoff to the receiver.
Both guests restarted cleanly. The tablet still runs stock Android.

## Dynamic init and device discovery in QEMU

For a deeper test, build the recovery policy and contexts in the same
AOSP lunch environment. These are individual modules even when the
product has TARGET_NO_RECOVERY. The test needs GNU readelf on PATH.

```bash
m -j4 init_first_stage init linker sepolicy.recovery \
    {plat,system_ext,product,vendor,odm}_{file,property}_contexts.recovery
```

From the fork root run

```sh
python3 -B polaroid/ram/second_stage.py "$PROBE_KERNEL" "$PROD" "$AOSP"
```

The optional `--recovery DIR` selects a directory containing sepolicy
and the ten context files in place of PRODUCT_OUT/recovery/root. For
the initial run while systemimage was building, we generated those
inputs separately with the product's recovery M4 definitions and the
android-17.0.0_r1 libsepol, checkpolicy and secilc sources (policy
version 30). The host distro's checkpolicy 3.9 rejected functionfs_seclabel.
The standalone module command above remains to be verified.

The temporary ramdisk uses both product init executables, bootstrap
linker, their recursive ELF dependencies, AOSP recovery cgroups and
ueventd configuration. The small test init.rc applies Android's nice
limit before starting ueventd. The init action requires the real
ro.cold_boot_done property before requesting a reboot via sys.powerctl.
An empty recovery marker keeps the first stage on the diskless path.

On QEMU Cortex-A7 with 1 GiB, the product loaded the recovery policy,
entered second stage, set up cgroup v2, ran ueventd, reported coldboot
completion and rebooted. This tests virtual device enumeration. The
guest lacks a recovery fstab, partition properties and vendor scripts.
The newer kernel reports classes and permissions unknown to the policy
and denies them by default. This check covers neither normal Android
boot nor the tablet's peripherals.

## Normal first-stage mount on QEMU virt

Use the [separate virt kernel](../kernel/README.md#qemu-system-disk-kernel),
e2fsprogs, matchpathcon (selinux-utils), GNU readelf, QEMU and Python 3.10+.
The guest sees a read-only 64 MiB ext4 disk as vda. Its fstab is specific
to this virtual machine. Never copy it to a tablet. The initial ramdisk
has no recovery marker, policy or second-stage binary. The guest has to
mount the disk and switch root before it can load SELinux or start ueventd.

For a product build, stage the policy outside the repo. Use the same
userdebug variant as the binaries. A user-only test policy caused a
relabel denial on /dev/kmsg_debug with userdebug init.

```bash
# From the AOSP lunch environment
m -j4 init_first_stage init linker precompiled_sepolicy \
    {plat,system_ext,product,vendor,odm}_{file,property}_contexts.recovery
export POLICY_DIR="$(mktemp -d)"
cp "$ANDROID_PRODUCT_OUT/system/vendor/etc/selinux/precompiled_sepolicy" "$POLICY_DIR/sepolicy"
cp "$ANDROID_PRODUCT_OUT"/recovery/root/{plat,system_ext,product,vendor,odm}_{file,property}_contexts "$POLICY_DIR/"

# From the fork root
python3 -B polaroid/ram/system_disk.py "$VIRT_KERNEL" "$PROD" "$AOSP" "$POLICY_DIR"
```

The product policy staging commands await verification after the full
system build. The initial run used a lab monolithic userdebug policy with
the same context inputs as the recovery test. We used the Soong M4 inputs
for recovery_sepolicy.conf with target_recovery=false, followed by
checkpolicy -C -M -L -c 30 and secilc -m -M true -G -c 30 from the same
Android 17 source tree. No permissive boot parameter was used.

Linux 7.3.9 brought up four virtual Cortex-A7 CPUs with 1 GiB. Android
mounted /dev/block/vda at /system, switched root and loaded the policy.
The stock AOSP cgroups.json and task_profiles.json ran with CPU, cpuset,
blkio and memory controllers. The SystemMemoryProcess profile still
reports an ignored legacy memory action on cgroup v2. The test required
the coldboot property from ueventd and a restart initiated by PID 1.

This is a minimal test disk with a short init.rc. It omits vbmeta,
partition-specific scripts, writable data, APEX activation and the
framework. It does not validate verified boot, graphical startup, physical
SMP, eMMC access or an installable system image.

## Compressed swap on the 1 GiB target

SystemServer also logged a nonfatal LowMemDetector registration error.
Linux 7.3.9 kernel/sched/psi.c rejects a one-second pressure stall
information (PSI) window without CAP_SYS_RESOURCE. For the next framework
build, apply the following change once in the dedicated AOSP checkout
before building systemimage. It doubles the window and thresholds only
on mid4x10, keeping the 1.5%, 3% and 5% stall fractions. Other devices
retain the original one-second window.

```sh
(
    set -e
    patch="$PWD/polaroid/android/mid4x10-psi.patch"
    cd "$AOSP/frameworks/base"
    echo "c365d1ddd57401f3059146b46e9ca87759e61c2f09d60e06e2b57540c3983b98  services/core/jni/com_android_server_am_LowMemDetector.cpp" | sha256sum -c -
    git apply --unidiff-zero --check "$patch"
    git apply --unidiff-zero "$patch"
)
```

The modified source compiled into an ARM32 object. A local host test
with a simulated device property and real /proc/pressure/memory
registered all three triggers through epoll. The control failed with
EINVAL. Verify the rebuilt system_server separately. This does not
change lmkd or grant privileges.

Stock Android reported a 64 MiB zram0 device. The initial port uses
512 MiB of logical swap, allocated on demand, with LZ4 and no backing
device. The kernel fragment disables zram writeback. Do not add a swap
file on the unreliable eMMC. This size is an initial test value. Measure
memory pressure, cold launches and video playback on hardware before
choosing the final setting.

The product copies a swap-only fstab and an init action into system.
Only /dev/block/zram0 receives the vendor swap_block_device label, as
required by the existing init and toolbox rules. The action uses
swapon_all at post-fs, with mmd.zram.enabled left at its default
false. This places zram after ueventd coldboot and before the late data
mount, odsign and dex2oat32. Android 17 recommends
mmd for later setup and logs a warning for the legacy command. Keep a
single owner of zram setup if switching to mmd.

The previous early-boot action ran too late for first-boot ART work.
On a 1 GiB ARM32 guest, two dex2oat32 crash reports showed a failed
region-space mapping with -Xmx512m. The copying collector reserves
twice the capacity in art/runtime/gc/heap.cc. Linux 7.3.9 logged denied
1074003968-byte reservations before swap was active. Its default heuristic
in mm/util.c compares a request against RAM plus configured swap.
The old diagnostic system also lacked the vendor zram0 label, so even
the earlier action alone failed with mkswap denied on ram_device.
The integrated image audit now checks the installed file contexts.

For a fresh disposable 4 GiB test data partition saved after shutdown,
check both the console and on-disk results. This diagnostic requires a
new compilation with an explicit STATUS_ALL_OK record and ARM artifacts.
A warm boot that reuses existing files may have no such record. The
check stops at BPF startup and cannot establish successful networking.

```sh
python3 -B polaroid/check_art_boot.py "$CONSOLE" "$GUEST_DATA"
```

For a first boot that should use the system's precompiled files, supply
the matching unmounted raw ext4 system image. If the build is sparse,
convert a private copy with simg2img. Use fresh VM data for each run.

```sh
python3 -B polaroid/check_art_boot.py "$CONSOLE" "$GUEST_DATA" --precompiled "$RAW_SYSTEM"
```

This mode requires the same odsign success and a complete odrefresh
record. All three dex2oat results must be unused with zero elapsed time.
It also checks the ART APEX version against cache-info, the GC property,
system boot files and services.odex, and rejects local ARM replacements.
On a blank data volume odrefresh can report trigger 1 solely because
cache-info is missing. This check covers the decision to reuse files.
It cannot prove that Zygote or SystemServer subsequently loaded them.

On the earlier disposable guest with board labels, zram activated at 39.29 s,
before the 44.63 s data mount. No dex2oat memory refusal or crash report
remained. The first-boot checker correctly rejected the result because
odsign recorded STATUS_PARTIAL_OK. Only boot_minimal.art, .oat and .vdex
appeared in the ARM cache. odrefresh recorded trigger 1 (APEX version
mismatch), primary compiler result 3 (timeout), and 140293 ms for the
primary boot class path. The image enables userfaultfd GC, whereas this
earlier kernel lacked CONFIG_USERFAULTFD. ART checks that pairing in
art/odrefresh/odrefresh.cc before reusing precompiled files. The separate
BPF failure still caused a restart. The strict console audit now also
rejects service failure restarts and kernel allocation refusals.

With the same diagnostic system on a new data volume and only
CONFIG_USERFAULTFD changed in the ARM kernel configuration, odrefresh
reached stage 60, status 1 and odsign recorded STATUS_ALL_OK. All three
dex2oat timers were zero. There were no ARM replacements in the data
cache. The wait for odsign.key.done dropped from 154584 to 16232 ms in
these two QEMU runs. The unchanged networking component still exited
with status 8 at 72.83 s and restarted the guest. The full console check
rejected that boot as expected. These timings do not predict tablet
performance.

Build the virt kernel again with zram.config and use the normal boot
test inputs above, including the product toybox, mkswap symlink and
apex/com.android.runtime/bin/linker. Run from the fork root.

```sh
python3 -B polaroid/ram/system_disk.py "$VIRT_KERNEL" "$PROD" "$AOSP" "$POLICY_DIR" --zram
```

The test stages the fork's rc, fstab and vendor context directly. It
runs the product's APEX linker with bootstrap Bionic libraries copied to
/system/lib because this minimal guest does not activate APEX packages
or generate linkerconfig. A missing linker configuration warning is
expected. The QEMU-only test program runs as a toolbox utility and is
excluded from the product. No SELinux allow rules were added.

Android 17 init and toybox activated exactly one swap device with
524284 KiB usable space and priority 100 under enforcing SELinux.
The test fills 8 MiB with a repeating non-constant pattern, requests
MADV_PAGEOUT, checks that free swap drops by at least 4 MiB, then
verifies every word and an increase in major page faults. It also
requires the normal guest reboot. The previous kernel without swap
failed the same test. The complete system image build started before
these product files were added. Packaging and hardware behavior still
require verification after restaging and rebuilding.

## Test Android 17 init from a virtual microSD card

Build the [separate SD kernel](../kernel/README.md) first. Use the same
product, policy and host tools as in the zram test, plus util-linux
sfdisk with JSON support, fdtget and fdtput. Set PRIVATE to a directory
outside this checkout containing the three original local files below.

```sh
python3 -B polaroid/ram/system_disk.py "$SD_BUILD/arch/arm/boot/zImage" \
    "$PROD" "$AOSP" "$POLICY_DIR" --sd --zram
python3 -B polaroid/sd_boot.py "$SD_BUILD" "$PROD" "$AOSP" "$POLICY_DIR" \
    "$PRIVATE/MIDB147PCE51.dtb" "$PRIVATE/boot.img" "$PRIVATE/recovery.fixed"
```

The first command creates a disposable 128 MiB GPT image with boot at
8 MiB and system at 24 MiB. Only a virtual SD card is attached. PCI
ECAM stays below 4 GiB for this ARM32 kernel. A deliberately incorrect
androidboot.boot_part_uuid must cause a timeout before mounting system.
With the boot partition's unique GUID, Android must identify the card,
mount /dev/block/by-name/system read-only without journal replay, switch
root and complete coldboot on four virtual cores with 1 GiB RAM. The
kernel's mmcblk0p2 log is specific to QEMU. Never use that device name
to choose a physical target.

The second command checks the stock containers, inserts the card GUID
into the experimental board DTB and packs the new kernel, ramdisk and
resources locally. It reads back the legacy boot payload from the GPT
file and runs its kernel and ramdisk with the board memory and CPU
limits (512 MiB and one active core). Both tests exercised zram and
checked 8 MiB of swapped data under enforcing SELinux.

### Stock layout test

Append `--stock-layout "$PRIVATE/param2.bin"` to the second command.
Use the active 4096-byte PARM record from the private capture. The
older table in backup fails validation. GNU cp preserves holes when
making the writable guest copy of the temporary 4 GiB SDHC image.

The test checks the Rockchip CRC and physical offsets, then compares
the GPT readback with the decoded extents. Boot occupies 12 MiB at
44 MiB and system reserves 2 GiB at 300 MiB for the small test
filesystem. At 2412 MiB only the start matches userdata. The 32 MiB
test volume stays isolated. All eight PARM copies must match and the
loader area from sector 64 to 8191 must remain blank. The host reads
the boot slot using the on-card record before launching QEMU.

The ARM guest passed first-stage discovery, root switch, coldboot,
zram and the data checks below. This tests early Android init with a
minimal system. It does not exercise BootROM, U-Boot or the RK3126 SD
controller. Never use this synthetic layout as a flash image.

### Writable test data

The board fstab is shared between the legacy test ramdisk and
/system/etc. At late-fs the product's mid4x10-storage.rc mounts the
third GPT partition by its board-specific name mid4x10-data. It has
no format or repair flag and no fallback to the stock userdata name.
By default the test uses a fresh 32 MiB ext4 filesystem and the Android
userdata_block_device label. The minimal init script writes a marker
in /data/system after mount. The guest must unmount /data cleanly
during reboot. Host checks compare all bytes outside the data partition
against the original card, run e2fsck -fn and read the marker with
debugfs from the disposable copy. No host mount or loop device is used.

Append `--data-mib 4096 --reboot` to the stock layout command above
to run two independent QEMU processes with one disposable 8 GiB SDHC
image. The first boot writes `sd-ok`. The second init copies the old
marker to a separate file before writing `sd-next`. The host checks both
values, the partition boundaries and ext4 after shutdown. The kernel,
ramdisk and system are identical across boots. Only the second QEMU
command line requests readback. Each boot runs all selected peripheral
checks. The large partition test passed with 512 MiB of guest RAM and
the diagnostic system. It does not establish full product space usage.

The data partition supports 32 to 4096 whole MiB. The test copies
nonzero chunks into sparse temporary files with bounded memory. For a
4 GiB partition pass `--data-bytes 4294967296` to `check_space.py`.
All temporary media are discarded when the test ends.

This filesystem is unencrypted and only suitable for synthetic tests.
It must not hold personal data. File-based encryption, KeyMint, vold,
app storage, capacity sizing and operation on real media remain untested.
The full system build in progress predates the storage and zram files.
Restage the board directory before rebuilding to include both.

QEMU supplies its own device tree, console and direct kernel loader.
This tests minimal Android userspace on SDHCI. It does not exercise
Rockchip BootROM, loader acceptance, DW MMC, a full Android framework
or the UI. No flashable card is produced. Before trying physical media,
verify recovery coverage and a supported temporary boot path, then check
the actual DTB handed off by the loader and confirm slot detection and
power without exposing internal eMMC.

## Mesa Lima for Android 17 ARMv7

The Android 17 r1 external/mesa3d tree includes Lima sources but its
generated Soong targets omit that driver. Build from the same AOSP tree
using Meson, the platform Clang toolchain, product Bionic and static
libdrm from external/libdrm. No host EGL or GPU libraries are used.
The Lima selection also builds kmsro. The build checks for both drivers
and the render-only Lima entry point in the unstripped Gallium library.

Use the product paths above and a fresh MESA_OUT outside both checkouts
and OUT_DIR. The product build must already have linked the ARM platform
variants of libhardware and libsync, the ARM vendor LL-NDK stubs of
libnativewindow and libm and their dependencies. Using the platform libnativewindow
instead imports 13 versioned EGL references including AHardwareBuffer_acquire.
Soong checks this vendor module against the unversioned LL-NDK stub and
rejects those imports. The platform libm also exposed five obsolete
__aeabi conversions under LIBC_DEPRECATED to Gallium. Linking with the
vendor stub lets Clang supply the conversions from compiler-rt.
Keep symbol checking enabled and rebuild Mesa
in a fresh directory when switching variants.
Use Linux with pkg-config, binutils, flex, bison, Python, Meson, Ninja,
Mako, packaging and PyYAML. Mesa searches for the newest versioned Python
on PATH. Install its Python modules in that environment. The tested host
used Python 3.14, Meson 1.12.1, Ninja 1.13.2, Mako 1.4.3, packaging 26.4
and PyYAML 6.0.5. Run from this fork with the
[combined graphics kernel](../kernel/README.md#combined-sd-display-and-mali-400-build).

```sh
python3 -B polaroid/android/build_mesa.py "$AOSP" "$PROD" "$MESA_OUT"
python3 -B polaroid/android/package_mesa.py "$AOSP" "$MESA_OUT"
export MESA_PACKAGE="$MESA_OUT/mesa-package"
python3 -B -m unittest discover -s polaroid -p test_mesa.py
python3 -B polaroid/ram/bionic_smoke.py "$AOSP" "$GPU_BUILD/arch/arm/boot/zImage" \
    --product "$PROD" --first-stage --mesa "$MESA_PACKAGE"
```

The packager rejects non-ARM32 libraries, unexpected SONAMEs, runtime
search paths and text relocations. It runs the AOSP ELF dependency and
symbol checker for each library, then generates private Soong modules.
The local package is about 13 MiB. Keep it outside the fork. After the
current AOSP job exits, restage the updated product makefiles and run
the following once in a checkout without a previous private package.

```sh
dest="$AOSP/device/polaroid/mid4x10/mesa"
mkdir "$dest" && cp -R "$MESA_PACKAGE/." "$dest/"
```

On the next product build, the optional mesa.mk selects
ro.hardware.egl=mid4x10 and requests the three driver libraries under
/vendor/lib/egl plus libgallium_dri.so under /vendor/lib. The existing
bootstrap build without mesa.mk stays available. Before deployment verify
the actual files in system/vendor and the effective vendor properties.

All four libraries passed the ELF check. The Android linker in a 512 MiB
ARM QEMU guest loaded the packaged EGL and GLES libraries with immediate
symbol resolution. The client queried EGL extensions without a display,
looked up eglGetPlatformDisplayEXT and resolved GLES1 and GLES2 symbols.
This uses a temporary linker namespace and the product's platform
dependencies. It does not validate Soong image assembly, the production
vendor namespace, Android's EGL wrapper, gralloc, composer, SurfaceFlinger,
GPU rendering or the physical panel. The running image build predates
these modules. The Mesa build emitted upstream deprecation warnings,
a multiview mask narrowing warning and used the compiler default TLS dialect.

## Graphics services and shared buffer test

With the private Mesa package present the product requests SurfaceFlinger,
the minigbm AIDL allocator (version 3), native mapper 5 and DRM composer3
(version 5). It also includes gralloc.minigbm for Mesa's CrOS metadata
queries through libhardware. The product selects GLES 2.0 and leaves
DRM card discovery to the composer. The default minigbm build uses
the standard DRM dumb-buffer interface for both rockchip and vkms.
Do not define DRV_ROCKCHIP here. The alternate backend expects private
GEM create and map-offset ioctls absent in the Linux 7.3.9 driver.

The board supplies file labels for the two service executables and
the in-process libraries, covering both /vendor and /system/vendor.
The platform already labels /vendor/lib/egl. No SELinux allow rules
were added. The original bootstrap without the Mesa package remains
available. Run check_product.py after restaging to check the expanded
module list and properties.

Use a new private MINI_OUT directory and the completed MESA_OUT above.
The minigbm test library is built directly from the minigbm_core_files
group in the same AOSP tree. It stays outside the product.

```sh
python3 -B polaroid/android/build_minigbm_probe.py "$AOSP" "$MESA_OUT" "$MINI_OUT"
python3 -B polaroid/ram/bionic_smoke.py "$AOSP" "$GPU_BUILD/arch/arm/boot/zImage" \
    --product "$PROD" --first-stage --display "$GPU_BUILD" --dma-heap \
    --mesa "$MESA_PACKAGE" --minigbm "$MINI_OUT"
GRAPHICS_PRODUCT="$PROD" GRAPHICS_POLICY="$POLICY_DIR" \
    python3 -B -m unittest discover -s polaroid -p test_graphics.py
```

On a virtual Cortex-A7 with 512 MiB, the minigbm C core allocated a
linear XRGB8888 buffer on VKMS. An independent DRM file descriptor
imported it via PRIME. After closing the allocator and destroying its
buffer object the test checked all 614400 pixels through the shared fd,
confirmed the active framebuffer and flipped to a second CMA buffer.
The guest also loaded the ARM Mesa client libraries. Host checks verified
module availability, init service paths, VINTF fragment declarations
and SELinux path matching. The virtual test uses a RAM harness with
a custom linker namespace. AIDL calls, production policy, Mapper 5
metadata exchange, composer operation and SurfaceFlinger startup still
need testing in the rebuilt system. Physical scanout remains unverified.

### Mesa and Android buffer imports

Use a fresh GRALLOC_OUT outside the checkout. This variant needs the AOSP
graphics common V7 NDK headers and ARM shared libraries from the product
build, plus Mesa's intermediate archives in MESA_OUT.

```sh
python3 -B polaroid/android/build_minigbm_probe.py "$AOSP" "$MESA_OUT" "$GRALLOC_OUT" \
    --gralloc-product "$PROD"
python3 -B polaroid/ram/bionic_smoke.py "$AOSP" "$GPU_BUILD/arch/arm/boot/zImage" \
    --product "$PROD" --first-stage --display "$GPU_BUILD" --dma-heap \
    --mesa "$MESA_PACKAGE" --minigbm "$GRALLOC_OUT" --gralloc
GRALLOC_OUT="$GRALLOC_OUT" GRAPHICS_PRODUCT="$PROD" GRAPHICS_POLICY="$POLICY_DIR" \
    python3 -B -m unittest discover -s polaroid -p test_graphics.py
```

The RAM guest has no property service. A guest-only gralloc.default.so
symlink lets libhardware find gralloc.minigbm.so. Mesa's automatic
selection must pick the CrOS backend. The test clones each native handle,
frees the original allocation, registers the clone and checks Mesa's
description against the actual pixels. Verified on virtual ARMv7:

* 1024×600 RGBA, including PRIME import into VKMS after both handles close.
* 854×480 flexible YUV with row padding and 640×480 implementation-defined
  camera output, both linear NV12 with separate luma and interleaved CbCr
  planes. Every visible byte is checked using the reported offsets and strides.

These are synthetic patterns in a single process. This tests the legacy
gralloc path used by Mesa. Binder transport, camera capture, video decoding
and the physical Mali GPU need independent tests.

### DRM access from Android services

Stage both vendor file_contexts and graphics.te before building the
system image. The ueventd rules supply the Unix device permissions.
SELinux separately labels card0 and card1 as graphics_device for display
control and renderD128 as gpu_device for rendering. The primary card
order can depend on display and GPU probe order. Keep DRM control nodes
and other minors outside these rules. The default allocator needs DRM
buffer operations when minigbm falls back to a primary card on VKMS.
This policy does not grant applications access to the primary card.

In a VM with VKMS built into the kernel, a diagnostic system with
the AOSP allocator and composer binaries, their VINTF fragments, Mesa
and minigbm initially gave card0 the generic device label. SELinux
denied read and write to hal_graphics_allocator_default, the allocator
exited 1 and init restarted SurfaceFlinger. The installed-image check
now rejects missing or conflicting literal DRM labels. Test the actual
card order and allocator access again on RK3126 hardware.

After rebuilding the policy and vendor contexts, both HAL processes
reached their respective IComposer/default and IAllocator/default
VINTF lookups. The card denial and allocator exit did not recur before
the 450 s observation limit. The first netd process timed out waiting
for iptables and Zygote restarted. No displayed frame was verified.

A longer observation with a 35 s kernel hung-task detector passed first
netd registration. SurfaceFlinger initialized the SkiaGL RenderEngine
and reported Mesa Softpipe OpenGL ES 3.1. The console later showed a
denied directory read on /dev/dri and a denied KOBJECT_UEVENT socket
creation by the DRM composer. Logcat recorded errno 13, a SIGSEGV in
UEventListener::StopThread during failed CreateInstance cleanup and
two attempts ending with "Can't create AidlComposerClient". The same
denials recurred with the VM timeout multiplier.

Label only the /dev/dri directory itself as gpu_device. Android 17
already supplies directory read permissions to SurfaceFlinger through
gpu_sphal_use. The allocator and composer get directory search permission
to reach the separately labeled device nodes. For DRM hotplug the
composer needs create, bind and read on its own uevent socket, matching
external/drm_hwcomposer/utils/UEvent.h. The eventfd used to stop the
listener is separate. No netlink write permission is added.

With these changes, SurfaceFlinger found IComposer/default and neither
previous denial recurred before the first composer exit. The composer
was denied the IAllocator/default lookup and then exited via SIGABRT.
This differs from the earlier crash during listener creation. HWC3 uses
GraphicBufferMapper to import buffers. Declare the composer as an
allocator client with hal_client_domain, as in the AOSP Cuttlefish
graphics policy. Check the generated vendor CIL for the composer in
hal_graphics_allocator_client and repeat the enforcing guest test.

After rebuilding with the allocator client attribute, the composer found
IAllocator/default. Lookup of mapper/minigbm still targeted
default_android_service and failed. Mapper 5 is a native passthrough HAL.
Stage the vendor service_contexts mapping to hal_graphics_mapper_service
alongside the library file label. The board image audit checks both the
presence and uniqueness of that service name.

With this mapping, both the composer and SurfaceFlinger found
`mapper/minigbm` in the device manifest. SurfaceFlinger started bootanim
and aborted before we observed changing VKMS frames. A later attempt
also logged a bootanim getattr denial on /dev/dri/card0. The first abort
preceded that denial. RenderEngine aborted when Skia failed to create an
EGL image for a writable 384×384 RGBA texture. The process had reported
Softpipe and OpenGL ES 3.1, but Mesa could not open any DRM device.
Granting only getattr on graphics_device to bootanim in a disposable
control image reproduced the same RenderEngine abort without the denial.

Run `python3 -B polaroid/check_graphics_boot.py CONSOLE_LOG` against
one complete observation from image_boot.py with VKMS built in. It
matches the first service PIDs to UID 1000 and the two SELinux domains
reported by servicemanager. A denial or a graphics service exit later in
that log fails the check. A pass cannot establish ongoing availability,
successful Binder registration, display composition or boot completion.

### ARM software rendering and scanout in QEMU

Keep the normal Lima build in MESA_OUT. For the VM only, choose a fresh
MESA_VM_BUILD directory outside the sources and product output. This
adds Mesa Softpipe alongside Lima and kmsro. The build checks the
unstripped driver symbols. Use the gralloc probe above and a GPU kernel
with VKMS as a module.

```sh
python3 -B polaroid/android/build_mesa.py --vm-softpipe "$AOSP" "$PROD" "$MESA_VM_BUILD"
python3 -B polaroid/android/package_mesa.py "$AOSP" "$MESA_VM_BUILD"
MESA_AOSP="$AOSP" MESA_VM_BUILD="$MESA_VM_BUILD" MESA_DEVICE_BUILD="$MESA_OUT" \
    MESA_PACKAGE="$MESA_VM_BUILD/mesa-package" python3 -B -m unittest discover -s polaroid -p test_mesa.py
python3 -B polaroid/ram/bionic_smoke.py "$AOSP" "$GPU_BUILD/arch/arm/boot/zImage" \
    --product "$PROD" --first-stage --display "$GPU_BUILD" --dma-heap \
    --mesa "$MESA_VM_BUILD/mesa-package" --minigbm "$GRALLOC_OUT" --gralloc --render
```

The ARM32 Bionic child requests pure software rendering in its own
environment and verifies the renderer string. It creates an EGL pbuffer
with a GLES 2 context, compiles shaders and draws a triangle strip over
half a blue background. The shader splits the left half into red and
green at row 300. glReadPixels copies the frame into the synchronized
linear RGBA minigbm DMA-BUF. A fresh mapping checks all 614400 pixels
before VKMS imports the framebuffer. This path includes a CPU copy.

The 512 MiB guest passed with the AIDL allocator, Mapper 5 and the
additional --atomic check described below. A Lima-only run on the
same virtual machine stopped at eglInitialize. Moving the shader
boundary by a single row in a disposable build failed the pixel check.
The probe uses the vendor EGL entry points directly. It does not
exercise Android window surfaces, physical Mali rendering or the LCD.

### EGL driver initialization failures on ARM32

The tablet Mesa build needs a Mali render node. In a DW LVDS guest
without it, driver initialization returned EGL_NOT_INITIALIZED.
The AOSP wrapper continued with unset extension pointers. SurfaceFlinger
received SIGSEGV in strchr via strstr in egl_display_t::initialize.
The display patch above returns EGL_FALSE, records the driver error
and drops the provisional reference before waking waiters. Another
caller can then try initialization again. Teardown must wait for an
initialization in progress, and a fresh initialization must wait for
teardown to finish.

Run the host regression with EGL_AOSP pointing to an **unpatched**
android-17.0.0_r1 checkout. It applies the patch to a temporary copy
and compiles both complete methods with an injected driver. Two callers
wait for a failed initialization, then share one successful retry.
The fixture also checks the error code, missing driver, version outputs,
reference counts, cache initialization and a failure after termination.

```sh
EGL_AOSP="$PRISTINE_AOSP" PYTHONPATH=polaroid python3 -B -m unittest test_egl_init
```

The wrapper cannot supply a missing driver. SkiaGLRenderEngine treats
EGL_FALSE as fatal, so the no-GPU control is still expected to stop.
With the rebuilt ARM libEGL.so the no-GPU run reported EGL error
0x3001 and SurfaceFlinger explicitly aborted with "failed to initialize
EGL" (SIGABRT). The boot check correctly failed. The same library,
software Mesa, the private allocator and the updated production HWC
without its probe passed the LVDS and backlight detection checks.
This pair does not exercise a real Mali device.

### Optional ARMv7 RGBA8 packer for software rendering

A SystemUI RenderThread sample during a focus ANR resolved to
`util_format_r8g8b8a8_unorm_pack_rgba_float`. To isolate conversion
cost, compare two private Mesa trees at the same AOSP revision.
The extra flag requires `--vm-softpipe`. It changes only the private
generator and leaves the default build and tablet path unchanged.

```sh
python3 -B polaroid/android/build_mesa.py --vm-softpipe --vm-lvds "$AOSP" "$PROD" "$lab/scalar"
python3 -B polaroid/android/build_mesa.py --vm-softpipe --vm-lvds --vm-neon-pack "$AOSP" "$PROD" "$lab/neon"
python3 -B polaroid/android/package_mesa.py "$AOSP" "$lab/neon"
sh polaroid/android/test_vm_pack.sh "$lab/scalar" "$lab/neon"
```

The test needs qemu-arm and a static ARM hard-float Linux toolchain
supporting `-Oz`. Set QEMU_ARM and ARM_CC to override their paths.
PACK_CC optionally selects a separate compiler wrapper targeting the
same ABI for the extracted packers. The harness compiles the generated
functions with the source tree's float_to_ubyte. It checks row guards,
unaligned byte destinations, widths 0 through 131, rounding boundaries,
infinities, NaNs and full 1024×600 frames. Both Clang and GCC 15 passed
byte comparisons on QEMU Cortex-A7. The vector loop handles four pixels
at a time with a shortcut for all-zero blocks and keeps the scalar tail.

Median process CPU milliseconds per eight frames across four alternating
runs under QEMU user mode with AOSP Clang and the Linux ARM sysroot

| Input | Scalar | NEON |
| --- | ---: | ---: |
| Mixed normalized samples and arbitrary float bits | 3220.09 | 1055.82 |
| All zero | 1060.16 | 190.07 |
| All one | 2106.90 | 967.75 |

These timings cover one conversion in isolation. They do not measure
Android frame rate, the cost of the full rendering path or physical
Mali performance. The packaged ARM library contained vector min and
narrow instructions in the selected function. Only libgallium_dri.so
changed on the disposable EGL image. The enforcing ARM guest passed
the baseline and padded YV12 tests, including the negative swapped
chroma control. These checks cover EGL output. They do not prove the
amount of time spent in the new conversion loop.

### Rockchip LVDS in the ARM guest

For the isolated DW SD test with the panel DT, use fresh directories
outside the port and AOSP trees. Start from the built ARM product with
the Soong Ninja graph, object files and retained linker response file
for libminigbm_gralloc.so.

```sh
python3 -B polaroid/android/build_mesa.py --vm-softpipe --vm-lvds "$AOSP" "$PROD" "$lab/lvds-mesa"
python3 -B polaroid/android/package_mesa.py "$AOSP" "$lab/lvds-mesa"
python3 -B polaroid/android/build_lvds_gralloc.py "$AOSP" "$lab/lvds-alloc"
```

This guest has Rockchip DRM but no Mali render node. The VM build
selects the Rockchip primary node for software EGL. Mesa for the
tablet still uses Lima. The private allocator build checks the
source hash, compiles a patched copy with the original Soong flags
and relinks with the other objects from the same product. When
minigbm opens the Rockchip primary node first it releases DRM master
so drm_hwcomposer can perform modesetting. Leave these libraries
outside the shipping product. They are inputs to the temporary copy
made by qemu_early.py.

#### Preserving guest SD diagnostics

The split ARM monitor now requests QEMU termination and waits up to
ten seconds before forcing exit. The shared reset monitor uses the
same cleanup on early failure. The SD drive remains in snapshot mode.
This gives QEMU time to write overlay metadata. It does not shut down
Android, guarantee filesystem consistency, or keep the temporary
overlay after exit. Preserve a private handle before exit when needed.

With a paused QEMU 10.2.1 ARM guest, three completed synthetic writes
were absent from the converted overlay after SIGKILL. All three were
present after SIGTERM and the base remained byte-identical. The earlier
four-core overlay failed guest journal recovery despite a successful
qemu-img check. Its incomplete traces cannot establish which operation
blocked SystemUI. Repeat the guest before relying on its ANR files.

On Linux with qemu-img installed, set DW_SNAPSHOT_QEMU to the path of
qemu-system-arm and run
`timeout 60 python3 -B -m unittest discover -s polaroid -p test_snapshot_exit.py`.
The optional test uses an empty temporary 8 MiB disk with QMP on stdio
and reads the process's own temporary overlay through procfs.

#### Quad-core virtual TLB experiment

In the four-core DW SD run with the trial finalizer priority, two RCU
stall samples 10.49 guest seconds apart showed CPU 0 in
`v7wbi_flush_kern_tlb_range` under `__purge_vmap_area_lazy` on a
deferred BPF cleanup worker. The current address advanced while the end
address stayed fixed. A third report at 3514.04 guest seconds showed
the same worker and stack with a different end address. The VM continued.
There is no physical RK3126 measurement for this path.

The LVDS desktop verdict rejects RCU stalls after collecting the trace.
A desktop process exit retains its specific error. Both the host loop
watch and idle polling replay also recognize expedited stalls, including
the shortened report when a full stack cannot be printed. For the
private baseline set DW_RCU_QUAD_LOG to the merged console and run
`python3 -B -m unittest discover -s polaroid -p test_loop_watch.py`.
The replay checks each of the three messages independently.

For the comparison only, apply the following to the separate LVDS
render source below before building into a fresh output directory.

```sh
git -C "$VM_LINUX" apply --unidiff-zero "$base/kernel/mid4x10-qemu-tlb.patch"
python3 -B -m unittest discover -s polaroid -p test_qemu_tlb.py
```

With both Polaroid and dummy-virt compatibility strings, the SMP kernel
announces `MID4X10 QEMU kernel TLB range limit enabled`. At 256 pages
(1 MiB) or more the kernel uses its existing full TLB flush, including
the architecture broadcast handling. Shorter kernel ranges and user
ranges keep their existing paths. This experimental threshold trades
extra TLB refills for fewer per-page operations under emulation.
The host test covers the selection logic only. Compare the same SD
image, four CPUs, boot events, RCU reports and launcher focus before
drawing conclusions. Keep the patch out of hardware builds.

**Correction to the initial SD comparison.** The original control used
a Clang VFS overlay for rockchip_drm_drv.c. Copying its source directory
without that overlay dropped the virtual render node in both TLB builds.
The first kernel-only guest and the later shadow Launcher3 guest had
card0 denials and scratch allocation failures. Settings aborted twice
and Launcher3 aborted once in the latter. The first combined-patch boot
was stopped after confirming the missing marker. Exclude these boots
from graphics and desktop stability comparisons. The earlier diskless
tests did not use DRM.

The replacement zImage was 8776552 bytes. The ARM bounds check reported
1512000 bytes of decompression margin before the assumed ramdisk.
The control and trial had identical .config, kernel release, ramdisk,
RSCE resource, final handoff DTB and SD bytes outside the boot slot.
The trial emitted the range limit marker, brought up four CPUs through
PSCI and OP-TEE and switched to /system in Android init.

For a separate diskless comparison, use matching builds from the same
source revision with only the TLB patch differing. Use the same QEMU
binary for both. The build host needs LLVM, the ARM GNU compiler,
fdtput and the kernel build dependencies. Keep the module out of all
tablet and Android images.

```sh
python3 -B polaroid/compare_tlb.py "$CONTROL_OUT" "$TRIAL_OUT" --qemu "$QEMU_ARM"
python3 -B -m unittest discover -s polaroid -p test_qemu_tlb.py
```

The runner builds a temporary module and initramfs once and reuses a
single virt DTB. It runs control, trial, trial, control, control, trial.
Each guest allocates 64 pages for warmup and then 1024 pages three
times. Before each release all four CPUs check a different pattern per
allocation, one word per page. The measured interval covers vfree and
vm_unmap_aliases together. The test does not require the allocator to
reuse virtual addresses.

With QEMU 10.2.1, four Cortex-A7 CPUs, 1 GiB and Linux 7.3.9, the nine
4 MiB measurements per variant had medians of 40949 and 1667 guest
microseconds respectively. Ranges were 37229–47485 and 1173–2585.
All six guests completed the data checks without RCU warnings. This
measures the cost of releasing kernel mappings in TCG. It does not
predict hardware speed or demonstrate a fix for SystemUI.

#### User TLB range comparison

During the Android trial with only the kernel range limit, CPU 2
reported CPU 0 stalled at 1731.85 guest seconds. The interrupted
HeapTaskDaemon was in v7wbi_flush_user_tlb_range under tlb_flush_mmu.
The kernel range limit does not cover this path. This trial fails the
RCU check independently of any later launcher focus.

To compare a separate VM-only variant, copy the kernel-range source
to a new tree, apply the additional patch and build into an empty output
directory. Use the same configuration. The user range limit reuses
flush_tlb_mm for spans of at least 256 pages so ARM retains the existing
address-space and cross-CPU handling. Both board identifiers are still
required. Do not apply either patch to the tablet build.

```sh
git -C "$USER_LINUX" apply --unidiff-zero "$base/kernel/mid4x10-qemu-user-tlb.patch"
mkdir "$USER_OUT"
cp "$TRIAL_OUT/.config" "$USER_OUT/.config"
make -C "$USER_LINUX" O="$USER_OUT" ARCH=arm LLVM=1 olddefconfig
make -C "$USER_LINUX" O="$USER_OUT" ARCH=arm LLVM=1 -j3 zImage modules
python3 -B polaroid/compare_tlb.py "$TRIAL_OUT" "$USER_OUT" --heap --qemu "$QEMU_ARM"
```

The heap test needs static ARM libc and pthread support. Add
`--sysroot "$ARM_SYSROOT"` for a relocated GNU toolchain. A diskless
PID 1 pins a thread to each of four virtual CPUs. All threads verify
one word per page before MADV_DONTNEED and zero on refault at the same
addresses. Only the syscall on CPU 0 is timed. The first 64-page
discard warms up each guest. The next three cover 1024 pages each.
The test exercises anonymous discard, without reproducing the exact
ART workload or measuring Android startup.

Six diskless four-core boots alternated kernel-only and combined
patches in control, trial, trial, control, control, trial order. All
four threads passed the pattern and zero checks. The nine 4 MiB
discards per kernel produced these guest times in microseconds.

| Linux 7.3.9 in QEMU | Minimum | Median | Maximum |
| --- | ---: | ---: | ---: |
| Kernel range limit | 32566 | 41706 | 59570 |
| Kernel and user range limits | 7258 | 10273 | 15339 |

The full virtual SD comparison used the shadow Launcher3 image and
changed only the kernel in the boot slot. The original ramdisk, RSCE
data and card bytes outside the slot matched. Both TLB markers appeared
before four CPUs came online. Android init started after OP-TEE.
The microbenchmark cannot establish whether the RCU stall is resolved.

For both corrected kernels, apply mid4x10-lvds-render-test.patch to
the VM sources as described below, even when copying an existing TLB
source tree. An alternative is the same patched file supplied via a
per-object Clang overlay. Verify the **output**, not just the sources.
For an LVDS desktop with the TLB marker in Image, monitor_slot checks
the render marker and compares the embedded gzip stream in zImage to
Image. It also requires both markers in the completed boot log. Older
guests without an uncompressed Image do not get this additional check.

The guard rejected both original TLB builds and accepted both repaired
ones. A second six-boot diskless heap test with the render driver built
into both kernels measured 55,597 vs 10,075 microseconds for the median
4 MiB discard. Both new Android boots used the combined TLB patch,
unchanged HWUI and shadow Launcher3. The second added only the two
MidWebProbe artifacts to the system. Each log included both TLB
messages and the Rockchip render marker before Android service startup.
This establishes driver registration only. No SELinux rules changed.

#### Isolated LVDS render node experiment

Use a separate copy of the prepared Linux source and a fresh output
directory. Start with the same configuration as the working DW panel
kernel, including built-in Rockchip DRM. The test patch must be applied
after the normal SD build. The SD builder rejects this modified source.

```sh
base="$PWD/polaroid"
git -C "$VM_LINUX" apply --unidiff-zero "$base/kernel/mid4x10-lvds-render-test.patch"
mkdir "$lab/render-out"
cp "$OUT/.config" "$lab/render-out/.config"
make -C "$VM_LINUX" O="$lab/render-out" ARCH=arm LLVM=1 olddefconfig
make -C "$VM_LINUX" O="$lab/render-out" ARCH=arm LLVM=1 -j4 zImage modules
python3 -B polaroid/android/build_lvds_gralloc.py --render "$AOSP" "$lab/render-alloc"
```

Keep the original output tree intact. Use the rebuilt zImage in a
private copy of the matching SD build with its DTBs and module inputs.
For the DW desktop test use the new allocator with --dw-lvds-gralloc.
The guest must have both the Polaroid and linux,dummy-virt compatibility
strings. The kernel announces `MID4X10 QEMU Rockchip render node enabled`.
This exposes PRIME imports for software rendering. It does not emulate
Mali. The allocator keeps using the primary node and releases DRM master.
Render clients share the VKMS experiment's buffer validation and CPU
synchronization. The primary device policy for apps stays unchanged.
The stock build of the helper omits this client code.

#### Verify the guest Mapper5 reserved region

The tablet build used for the LVDS experiment still had the old
Mapper5 entry point. With that binary, both heap and memfd passed
standard metadata but failed the reserved region check. Use the same
Soong inputs as the allocator. Rebuild only Mapper.cpp and relink in
a new private directory. Use the VKMS kernel and render client from
the isolated ARM test for the independent check.

```sh
python3 -B polaroid/android/build_lvds_gralloc.py --mapper "$AOSP" "$lab/lvds-mapper"
python3 -B polaroid/ram/mapper_render.py --aosp "$AOSP" --product "$PRODUCT_OUT" \
  --kernel "$VM_BUILD/arch/arm/boot/zImage" --driver "$VKMS_RENDER_DRIVER" \
  --mapper "$lab/lvds-mapper/mapper.minigbm.so" --require-reserved
```

The corrected build passed the 64-byte client region check with both
backings and the 1024×600 and 1×1 pixel checks. Two private rebuilds
were byte-identical. Add `--dw-lvds-mapper "$lab/lvds-mapper/mapper.minigbm.so"`
to the DW desktop command with the Rockchip allocator. The runner
checks the tested binary digest before replacing the library on the
temporary image. Repeat the ARM probes before updating that digest
for a new product. This check is independent of Launcher3 and EGL.

### Rockchip display and Lima render clients

The board has separate DRM drivers. Stock minigbm has no Lima backend.
Use the standard Rockchip dumb backend for the allocator and share its
linear layout rules with import-only clients. The allocator service must
open a Rockchip primary node with PRIME export. Other processes must open
a Lima render node with PRIME import. The existing node scan can skip a
wrong driver without assuming card order. Device permissions remain the
access boundary. The process name only selects the role.

```sh
python3 -B polaroid/android/build_lvds_gralloc.py --lima "$AOSP" "$lab/lima"
python3 -B polaroid/android/build_lvds_gralloc.py --vkms-pair "$AOSP" "$lab/vkms-pair"
python3 -B polaroid/ram/mapper_render.py --aosp "$AOSP" --product "$PRODUCT_OUT" \
  --kernel "$VM_BUILD/arch/arm/boot/zImage" --driver "$lab/vkms-pair/libminigbm_gralloc.so" \
  --mapper "$lab/lvds-mapper/mapper.minigbm.so" --require-reserved
```

Only the test build accepts VKMS for both roles. Repeat the command with
`--split` on a VM kernel with configfs and VKMS render support. The probe
creates a second VKMS device via configfs and checks that the sysfs
parents of card0 and renderD129 are distinct. It exposes no renderD128.
This exercises PRIME import between devices instead of reusing a GEM
object on the same device. The legacy negative control needs one device.

Both modes passed ARM Mapper5 CPU write and readback at 1024×600 and 1×1,
with and without metadata. Both DMA heap and memfd runs checked the
64-byte reserved region. The Lima library refused VKMS at gralloc_open
in the two-device guest. Keep both builds outside the product pending
a Rockchip-to-Lima test. Two VKMS instances cannot prove cross-driver
compatibility, GPU synchronization, Mesa rendering or physical scanout.
Never install the VKMS test library on hardware.

### Diskless Rockchip export to a VKMS render client

Use the Android SD kernel with the LVDS and PHY patches, modular VKMS
and no synthetic Rockchip render node. Supply the inactive DTB from
the wait-panel build and the private QEMU with GIC aliases and LVDS.
Keep the module and both libraries outside all product images.

```sh
bash polaroid/kernel/build-qemu-vkms.sh "$ANDROID_SD_BUILD" "$lab/vkms-peer"
python3 -B polaroid/android/build_lvds_gralloc.py --rockchip-vkms "$AOSP" "$lab/rockchip-vkms"
python3 -B polaroid/rockchip_mapper.py --aosp "$AOSP" --product "$PRODUCT_OUT" \
  --build "$ANDROID_SD_BUILD" --qemu "$IRQ_QEMU" \
  --panel-tree "$WAIT_PANEL_BUILD/rk3126-midb147pce51-wait.dtb" \
  --driver "$lab/rockchip-vkms/libminigbm_gralloc.so" \
  --mapper "$lab/lvds-mapper/mapper.minigbm.so" --vkms "$lab/vkms-peer/vkms.ko"
```

This one-core, 512 MiB Linux guest starts directly at a RAM trampoline.
The temporary tree uses the virtual CPU ID, ARM timer, PL011 and PSCI
reset via HVC. Without that reset interface the first guest halted
after reporting a failed reboot. QEMU exits on reset with `-no-reboot`.
No bootloader, storage, network or Android framework participates.

Rockchip bound VOP and LVDS on card0 before VKMS registered on minor 1.
The ARM client used renderD128 under UID 10064 and could not open card0.
The two processes verified 1024×600 and 1×1 pixels with legacy handles
and both metadata backings, including the reserved region. This checks
the kernel exporter and CPU mapping across different DRM drivers.
Lima import, GPU execution and physical scanout remain untested here.

Add `--camera` to the rockchip_mapper.py command for the NV12 check.
With the two device identities checked and the result printed after
opening the allocator, nine ARM boots passed across three repetitions
of legacy, DMA heap and memfd modes. The previous early serial marker
could interleave with kernel initialization messages. The test still
checks device ordering and all pixels. Each run transferred 640×480
flexible YUV and padded 638×480 implementation-defined frames.
This particular minigbm build uses the generic dumb allocator on
Rockchip and a VKMS render client. The native Rockchip allocator has
different NV12 padding and remains outside this test.

### PWM backlight policy

The class directory lets drm_hwcomposer enumerate devices. The actual
files are under `/sys/devices/platform/backlight/backlight/backlight`.
Here the first name comes from the DT node, the second is the class
and the third is the PWM device name. The vendor genfs labels permit
the composer to read scale and max_brightness, read and write bl_power,
and write brightness. ueventd sets the two controls to system ownership.
Rebuild the vendor policy and ueventd configuration together. A guest
with the old policy can attach LVDS but fails to read bl_power.

Check the binary policy with libsepol from the same AOSP build.
Set OUT to the AOSP output root and PROD to its target product.

```sh
cc -Wall -Wextra -Werror -I"$AOSP/external/selinux/libsepol/include" \
  polaroid/android/check_backlight_policy.c \
  "$OUT/soong/.intermediates/external/selinux/libsepol/libsepol/linux_glibc_x86_64_static/libsepol.a" \
  -o "$lab/check-backlight"
"$lab/check-backlight" "$PROD/system/vendor/etc/selinux/precompiled_sepolicy"
```

The check also rejects access by the allocator to the controls,
composer writes to the range and scale, and access to a second
backlight's brightness. It does not exercise kernel permissions or
measure light output.

### DRM platform identification from SurfaceFlinger

In two four-core guests the audit log showed eight denied reads each
for a sysfs file named uevent. We matched its inode to the running
kernel's sysfs tree in each guest using the matching ARMv7 kernel
symbols and structure offsets. Both paths resolved to
`/sys/devices/platform/display-subsystem/uevent`. The inode number is
boot-specific. Do not use it as an identifier in policy.

In AOSP external/libdrm/xf86drm.c, drmParseOFBusInfo reads OF_FULLNAME
or MODALIAS through the DRM node's device symlink. If both reads fail,
drmProcessPlatformDevice discards that device. The parent also supplies
OF_COMPATIBLE_* for device information. The audit identifies the process
and path but does not establish a particular call stack. Earlier guests
could still power on LVDS.

An isolated experiment added a vendor type for this single sysfs file
and granted SurfaceFlinger getattr, open and read. Both compiled board
and VM policies allowed the read and rejected writes. Only the vendor
policy changed in the test image. At runtime the eight denials disappeared
but drm_hwcomposer reported `DRM/KMS master access required` and created
a null display. SurfaceFlinger reported power mode 2 on that logical
display without attaching LVDS-1. We stopped that guest before the
desktop test. We kept the original target policy.

A repeat with the experimental read permission showed SurfaceFlinger
holding DRM master on card0. The composer had only a renderD128 client.
To reproduce the ownership check on a private VM, match each service
PID from init to the DRM clients on the same device. Walk
`drm_device.filelist` with symbols from the running kernel. Check both
`drm_file.is_master` and equality of its non-null master pointer with
`drm_device.master`. Check the minor on each file and repeat the sample.
Open primary and render descriptors can coexist in this list.

For `--vm-softpipe --vm-lvds`, forced software EGL now skips generic
DRM discovery in droid_open_device. The VM display process uses the
existing card0 path that verifies the rockchip driver and drops DRM
master before probing. Other software clients still use pure swrast.
Hardware probing and VKMS keep their previous behavior.

We reproduced the original ARM EGL library byte for byte, then replaced
only libEGL_mid4x10.so on each of two private images. With the extra
read permission and with stock VM policy, drm_hwcomposer held master
and attached LVDS-1. SurfaceFlinger kept a non-master primary descriptor
in both boots. Both produced changing WIN0 buffers at 1024×600 and
focused Launcher3. Both window samples came after the user 0
BOOT_COMPLETED callback, so neither boot proves early focus. Keep
the early-home interval check enabled. The VM render node cannot
verify hardware Lima on the tablet.

### Align the Android boot level with PWM0

The Polaroid framework overlay sets config_screenBrightnessSettingDefault
to 129. The Android 17 resources for minimum, maximum and default float
brightness are all -2, so PowerManagerService uses its integer fallback.
BrightnessSynchronizer maps 1–255 to 0–1. With linear hardware encoding,
the composer truncates 255 × (129 − 1) / 254 to 128, the default in
the panel device tree. This corresponds to 931 active PWM ticks.
The old Android default of 102 selected 101 and 735 ticks. The setting
is a boot and first-use default. It leaves persisted preferences alone.

After syncing the device overlay, rebuild framework-res and systemimage
in the Polaroid product environment. Verify the signed package with
the product's aapt2. Keep the APK in the private output tree.

```sh
AAPT2="$OUT/host/linux-x86/bin/aapt2" \
  PWM_FRAMEWORK_APK="$PROD/system/framework/framework-res.apk" \
  PYTHONPATH=polaroid python3 -B -m unittest \
    test_pwm.PwmTest.test_boot_level test_pwm.PwmTest.test_packaged_boot_level
```

The rebuilt APK retained the original resource IDs and signer. Comparing
aapt2 resource dumps found only the default integer change. The previous
APK failed the new check at 102. The host composer test below checks
both conversions. A physical measurement across power-up is still needed.

### Restore brightness before enabling the PWM output

Apply the controller patch in the Polaroid Android 17 checkout before
building the product. A failed power write must leave the cached state
unchanged so a retry still writes bl_power. The new level is staged
while blanked to avoid restoring an earlier, brighter value.

```sh
D="$AOSP/external/drm_hwcomposer"
OUT="$AOSP/out-mid4x10"
```

The checkout instructions above apply this patch. For the host test
use the Android 17 host tools from this product build.
The test injects write failures without touching host backlight devices.

```sh
h="$OUT/host/linux-x86/lib64"
"$AOSP/prebuilts/clang/host/linux-x86/clang-r584948b/bin/clang++" \
  -std=c++17 -stdlib=libc++ -O2 -Wall -Wextra -Werror \
  -I"$D" -I"$D/utils" -I"$AOSP/system/libbase/include" -include dirent.h -include sstream \
  "$D/utils/BacklightController.cpp" "$D/utils/SysfsBacklightController.cpp" \
  polaroid/android/test_pwm_unblank.cpp -L"$h" -Wl,-rpath,"$h" -lbase -llog -o "$lab/test-pwm"
"$lab/test-pwm"
```

#### Timing AssetManager destruction in a disposable VM

A single-core DW LVDS run passed the early desktop check, then reported
a fatal FinalizerWatchdogDaemon exception in system_server after
BOOT_COMPLETED dispatch and before the callback. The 10-second timeout
named AssetManager.finalize and sampled AssetManager.nativeDestroy.
The VP9 probe had not started. Live verification and saved-log replay
now check for the crash before requiring a final window sample.

For this case use a separate Android 17 frameworks/base tree and run

```sh
git -C "$AOSP/frameworks/base" apply "$PORT/polaroid/android/mid4x10-vm-assetmanager-time.patch"
# From the configured AOSP build shell
m libandroid_runtime systemimage
```

The ARMv7 control rebuild differed from the guest library only in the
16-byte build ID. The instrumented version kept all 2309 exported dynamic
symbols. Match `W/AssetManagerTime` against the system_server PID from
`boot_progress_system_run`. The first measured deletion per process and
completed deletions lasting at least 250 ms report wall and thread CPU
microseconds. The difference includes preemption and blocking. No sample
is emitted for a deletion that never returns. The probe leaves the ART
timeout unchanged. The tablet image audit rejects both timing probes
in libandroid_runtime. The AssetManager rejection was verified on the
temporary ARM image used as a VM-only fixture.

In the single-core DW guest, two completed deletions in system_server
took 6,365,004 and 3,590,557 us with just 409 and 166 us of thread CPU
time respectively. Neither crossed the 10 s finalizer deadline.
These clocks alone cannot distinguish runnable delay from lock waits.

The updated probe reads the second field of /proc/thread-self/schedstat
on either side of the timed interval. A missing counter or zero dispatch
count produces runqueue_us=-1. The parser subtracts the full time outside
the measured interval, rounded up to microseconds, from the queue delta
rounded down. The result is a conservative estimate of time spent ready
to run on the guest CPU. It cannot identify the competing thread or
measure host scheduling. Neither probe changes the watchdog deadline.
The instrumented ARMv7 library retained all 2309 dynamic exports.
The tablet image audit rejected the instrumented ext4 image.

Run the following on a complete serial capture. Each command selects
the slowest completed deletion of at least 250 ms in its own process.
The Launcher3 check requires one original launcher with no PID reuse.
An older log can still supply wall and thread CPU times. In that case
min_wait_us is unavailable.

```sh
python3 -B polaroid/check_assetmanager_time.py "$GUEST"
python3 -B polaroid/check_assetmanager_time.py --launcher "$GUEST"
```

In the original guest, the slowest observed Launcher3 deletion took
5,228,210 us with 768 us of CPU time. In a separate instrumented boot,
after ActivityManager readiness, system_server reported a 2,142,035 us
deletion with 299 us of CPU time and 2,141,708 us of runnable delay.
After subtracting the 784 us margin, 2,140,924 us remained. This
explains the delay in this sample. The earlier fatal deletion never
returned and has no corresponding measurement.

For a paired single-core experiment, use the same timed userdebug
system with OP-TEE and a fresh SD snapshot for each boot. The second
copy requests ordinary scheduling only for RenderEngine. It keeps
the system image labels and the original VM timeout settings. The
older --vm-render-other option still requires nonsecure software HALs.

```sh
python3 -B polaroid/prepare_vm_copy.py "$TIMED_SYSTEM" "$OTHER_SYSTEM" --vm-timed-render-other
DW_ASSETMANAGER_IMAGE="$TIMED_SYSTEM" DW_ASSETMANAGER_LOG="$GUEST" PYTHONPATH=polaroid \
  python3 -B -m unittest test_assetmanager_time test_prepare_vm_copy
```

Check the actual thread policy in a separate guest boot after the
SurfaceFlinger display query. Match the first column to the PID from
init. The property alone does not establish that the call succeeded.

```sh
echo MID4X10-policy-start
getprop debug.sf.disable_sched_fifo_re
ps -AT -o PID,TID,SCH,RTPRIO,CMD | grep -E ' (RenderEngine|surfaceflinger) *$'
echo MID4X10-policy-end
```

In two separate boots, RenderEngine had policy 1 and RT priority 2
with the property unset, and policy 0 without RT priority with it set
to true. The main thread of SurfaceFlinger retained policy 1 and RT
priority 2 in both cases. To check the captures, supply full console
logs containing the service PID and the delimited command output.

```sh
DW_RENDER_DEFAULT="$DEFAULT_LOG" DW_RENDER_OTHER="$OTHER_LOG" PYTHONPATH=polaroid \
  python3 -B -m unittest test_prepare_vm_copy.PrivateCopyTest.test_render_policy_on_guest
```

In the longer single-core boots, compare only system_server records
between boot_progress_ams_ready and boot_progress_enable_screen for
the same PID. Both runs reported two completed deletions over 250 ms
in this interval.

| RenderEngine setting | AMS ready (s) | Enable screen (s) | Deletion times (ms) | Minimum queue delay (ms) |
| --- | ---: | ---: | --- | --- |
| Default | 305.534 | 404.310 | 2142.035, 859.754 | 2140.924, 858.375 |
| Ordinary | 346.141 | 435.624 | 395.726, 313.474 | 394.756, 312.529 |

The second guest reached AMS readiness later. Its shorter interval
did not offset that delay. With one boot per setting these samples
cannot establish a speedup or explain all watchdog failures. Screen
enable alone does not establish a focused launcher or working audio.

Both logs passed `verify_early_home`. From boot through the first
`MID4X10-early-window-end`, count HWUI messages containing
`dequeueBuffer failed, error = -110; switching to fallback` and map
their PIDs using `am_proc_start` in the same log. The default guest
had zero occurrences. The ordinary guest had nine in SystemUI and
three in Settings. A focused launcher sample can coexist with buffer
timeouts. These counts do not measure lost frames or establish causality.

#### Failed EGL window recreation in HWUI

In the four-core guest missing the Rockchip render node, Settings
FallbackHome and Launcher3 reported a failed scratch allocation followed
by a fatal getFrame call without a surface. The missing driver makes this
a failure case, not a graphics performance control.

SkiaOpenGLPipeline::makeCurrent ignored the result of setSurface when
restoring a native window. A surfaceless EGL bind can still succeed or
report an already-current context. The optional patch returns Failed on
that branch, allowing CanvasContext to clear the lost surface. It leaves
hardware buffer rendering, intentional surfaceless contexts and the
getFrame assertion unchanged.

```sh
python3 -B polaroid/android/check_egl_recreate.py "$AOSP"
git -C "$PRIVATE_AOSP/frameworks/base" apply --check "$PWD/polaroid/android/mid4x10-egl-recreate.patch"
git -C "$PRIVATE_AOSP/frameworks/base" apply "$PWD/polaroid/android/mid4x10-egl-recreate.patch"
```

Build libhwui in a private VM tree with the same RenderProxy and JNI
changes as the control. The C++ host test extracts the recreation branch
and CanvasContext::makeCurrent. A substitute EGL path reproduced the
missing-surface success before the patch and checked failure, reattachment,
stopped and offscreen cases afterwards. The ARM build retained the 168
exported symbol entries of the control. Only /system/lib/libhwui.so
changed among regular files on the private staging copy. Readback and
e2fsck passed. The two corrected render-node boots use the original HWUI.
Recovery on a real lost EGL surface remains unverified.

#### Timing the RenderProxy fence in a disposable VM

In a single-core USB guest with the boot animation disabled, Launcher3
resumed twice before the reference queue watchdog reported a timeout in
HardwareRenderer$DestroyContextRunnable. The desktop process died before
the video probe started. The stack alone does not establish whether the
caller, the render queue or context destruction was slow.

Use a separate Android 17 frameworks/base checkout for the guest build.
Run the host test against the unmodified source first.

```sh
AOSP="$AOSP" PYTHONPATH=polaroid python3 -B -m unittest -v test_render_delete_time
git -C "$AOSP/frameworks/base" apply --unidiff-zero \
    "$PORT/polaroid/android/mid4x10-render-delete-time.patch"
# From the configured VM build shell
m libhwui systemimage
```

The desktop log filter includes MidRenderDelete at INFO. Match the PID
against the corresponding am_proc_start, allowing for restarts. Completed
calls report monotonic start and four elapsed intervals in microseconds.
Detach covers clearing the draw task context. Queue includes submission,
scheduling and waiting for earlier render work. Destroy includes deletion
on RenderThread. Return includes delivery of the result and caller
rescheduling. CPU measures thread time around deletion alone. The probe
retains runSync, including its fence for outstanding draw tasks. It does
not change watchdog settings. Failed clock reads and unfinished calls
produce no timing record. A missing record cannot prove a fast return.

The control rebuilt from the local ARMv7 ThinLTO commands had identical
.text bytes to the guest library. The instrumented version retained the
exported symbol names, types, bindings and visibility. The tablet audit
rejected the actual instrumented VM image. The host test runs the patched
method with a synthetic context and the AOSP WorkQueue on another thread.
It holds a prior draw open, checks one deletion after release, and repeats
with each of seven clock reads failing independently.

The single-core follow-up captured 18 completed Launcher3 calls. The
slowest took 37,875,801 µs including 37,826,993 µs in the queue interval
and 48,184 µs in the destructor. This run reached the video test. It
does not establish the cause of the earlier watchdog timeout.

#### Deferring Cleaner deletion in a disposable VM

Use a fresh guest checkout without the timing patch above.

```sh
AOSP="$AOSP" PYTHONPATH=polaroid python3 -B -m unittest -v test_render_retire
git -C "$AOSP/frameworks/base" apply --unidiff-zero \
    "$PORT/polaroid/android/mid4x10-render-retire.patch"
m libhwui systemimage
```

Only the Java Cleaner transfers ownership to a queued task. Earlier
immediate draws run first. The task deletes the context on RenderThread
and clears the pointer before deleting the proxy to avoid a nested
synchronous wait. Other callers retain the original synchronous path.
The host test holds a draw open and interleaves 64 queued draws and
deletions. It also checks the null handle and ordinary native deletion.

The ARMv7 build retained the control's exported symbol names, types,
bindings and visibility. The tablet audit rejected the modified guest
image. MidRenderRetire logs queue and destruction times in microseconds
only for completed tasks. A stalled thread can retain multiple contexts.
Compare Launcher3 restarts, memory pressure and progress to the video
test before considering wider use. Keep this experiment out of tablet builds.

In the first single-core guest, Launcher3 gained focus and logged four
completed retirements. The longest queue interval was 670,843 µs and the
longest destruction took 961,619 µs. Launcher3 subsequently died before
the boot broadcast finished. FinalizerWatchdogDaemon reported a ten-second
ApkAssets.finalize timeout with nativeDestroy at the top of the stack.
This run did not contain ApkAssets timing samples for that process. The
stack cannot separate scheduling delays from CPU work. The monitor now
matches the process name, PID, exception and native frame between process
start and death. Repeat with ApkAssets timing enabled and one guest at
a time before drawing performance conclusions.

#### Compare SurfaceFlinger main thread priorities

Start with a no-animation VM copy from the next section. Use its
unchanged system for the control. Keep the kernel, CPU count, audio
instrumentation and RenderEngine settings fixed. Use fresh snapshots.

```sh
python3 -B polaroid/prepare_vm_copy.py "$DW_SF_BASE" "$SF_SYSTEM" --vm-sf-other
```

The optional profile checks the VM properties, pulse clip, disabled
animation and scheduling key in the guest binary. It rejects existing
FIFO overrides and adds only `debug.sf.disable_sched_fifo_sf=true`.
In both guests run the policy capture above with the getprop argument
changed to `debug.sf.disable_sched_fifo_sf`. Use the full serial logs.

```sh
DW_SF_BASE="$DW_SF_BASE" DW_SF_DEFAULT="$CONTROL_LOG" DW_SF_OTHER="$SF_LOG" \
  PYTHONPATH=polaroid python3 -B -m unittest test_prepare_vm_copy
```

Check the main thread by matching both PID and TID to init's service
PID. Check RenderEngine separately. Compare timeouts and desktop focus
only after validating both scheduling policies.

In the paired single-CPU USB guests the control had an empty property
and the main thread reported policy 1, RT priority 2. With the property
set to true it reported policy 0 and no RT priority. RenderEngine
retained policy 1, RT priority 2 in both boots. Both passed the early
focused desktop check without HWUI buffer dequeue timeouts up to that
sample. The control reported screen enable at 497.363 seconds and a
Launcher draw interval of 156.062 seconds. The changed guest reported
screen enable at 524.450 seconds without an unambiguous draw interval.
Neither sustained stability nor a speedup follows from these samples.

#### Boot animation and USB guest startup

For an A/B run, start with the same private MID4X10 userdebug VM system
containing the low-rate pulse clip. Keep the kernel, ramdisk, SD layout,
virtual USB, audio libraries, watchdog settings and RenderEngine policy
identical. Use a fresh snapshot for each run.

```sh
python3 -B polaroid/prepare_vm_copy.py "$PULSE_SYSTEM" "$SKIP_SYSTEM" --vm-skip-pulse
DW_PULSE_IMAGE="$PULSE_SYSTEM" PYTHONPATH=polaroid python3 -B -m unittest test_prepare_vm_copy
```

The option checks the original clip and VM defaults, then appends
`debug.sf.nobootanimation=1` to the copy's system properties. Existing
animation settings conflict with this test. The clip stays installed.
Use the normal pulse playback check for the control. For the other run
omit the request to stage or verify pulse playback (`low_rate=False` in
`monitor_slot.boot`). In this AOSP build SurfaceFlinger checks the property
before starting the process. Verify one SurfaceFlinger launch and no
bootanim service start through screen enable. A message from the skipped
process itself cannot be required.

Two initial single-core ARMv7 OP-TEE runs gave these guest timestamps
in seconds. Both used the same AudioPortVector change.

| Event | Pulse | Animation skipped |
| --- | ---: | ---: |
| SurfaceFlinger started by init | 106.512 | 83.909 |
| Zygote preload start | 194.219 | 149.340 |
| System server run | 245.225 | 184.934 |
| Package manager ready | 320.953 | 233.916 |
| Activity manager ready | 385.665 | 281.423 |
| Enable screen | 471.733 | 363.238 |

The elapsed time from system server run to activity manager ready was
140.440 s and 96.489 s. The runs already differed before SurfaceFlinger
could start the animation.

A second pair ran concurrently from fresh snapshots. The card contents
outside the system partition, ramdisk, audio policy library, audioserver,
SurfaceFlinger and pulse clip matched byte for byte. The system property
files differed by the requested override in system/build.prop.

| Event (guest seconds) | Pulse | Animation skipped |
| --- | ---: | ---: |
| SurfaceFlinger started by init | 94.377 | 91.884 |
| Zygote preload start | 168.329 | 159.253 |
| System server run | 213.862 | 203.479 |
| Package manager ready | 280.095 | 261.701 |
| Activity manager ready | 345.762 | 324.018 |
| Enable screen | 443.100 | 413.930 |

The screen-enable difference dropped from 108.495 to 29.170 seconds.
Neither repeat logged an audio service timeout before that event.
Keep the tablet animation unchanged. Neither sample establishes a
stable speedup, launcher focus or audio continuity after wake.

For the skipped run only, replay the complete capture with the private
raw ext4 system used to populate that card.

```sh
python3 -B polaroid/tee_webvideo.py --usb --window --audio-continuity \
  --skip-pulse-system "$SKIP_SYSTEM" "$GUEST" "$SECURE"
```

This checks the supplied VM properties, original pulse clip, one
SurfaceFlinger launch and screen enable by the same system server after
activity manager readiness. It rejects bootanim launches or playback.
The log alone cannot identify the supplied image. Retain the card
readback comparison. Omitting the option still requires pulse playback.
The USB, desktop, audio, LVDS and video requirements are unchanged.

#### Timing native APK cleanup in a disposable VM

Apply this patch only to a separate frameworks/base checkout for the
single-core DW LVDS diagnostic. Leave the ART finalizer deadline intact.

```sh
git -C "$AOSP/frameworks/base" apply "$PORT/polaroid/android/mid4x10-vm-apkassets-time.patch"
# From the configured AOSP build shell
m libandroid_runtime systemimage
```

The desktop log filter includes ApkAssetsTime warnings. In the private
normal console, find the PID from boot_progress_ams_ready and match
`W/ApkAssetsTime` for that same PID. Each process logs its first completed
nativeDestroy and subsequent calls lasting at least 250000 microseconds.
The first call can occur before log collection. The probe brackets
DeleteGuardedApkAssets with CLOCK_MONOTONIC and CLOCK_THREAD_CPUTIME_ID.
The difference includes scheduling delays and blocking. The expanded
probe divides wall time into three intervals. `enter_us` ends at entry
to the callback under the mutex, including any lock acquisition delay.
`callback_us` covers the callback body. `release_us` covers the tail,
including guarded reset, unlocking and wrapper deletion. Scheduling can
interrupt any phase. The probe records only timestamps inside the lock
and emits the log after destruction. It cannot
identify a lock owner or measure a call that never returned. Small
rounding differences are possible. An absent report proves nothing
about an interrupted finalizer. No package paths or contents are logged.

In a single-core LVDS run the AMS process completed one cleanup in
3,361,348 microseconds of wall time with 9,026 microseconds of thread
CPU time. This sample spent most of the interval off CPU. It did not
hit the ten-second watchdog and cannot explain another process's crash.
The early Launcher3 window check passed in this run.

Replay a phase-enabled guest console from the fork root with
`python3 -B polaroid/check_apkassets_time.py /private/guest.log`. It
reports the longest completed call of at least 250 ms observed for
system_server after AMS readiness and for Launcher3 after its process
start. It rejects ambiguous startup, PID reuse and inconsistent phase
totals. The samples are filtered by duration and cannot estimate typical
latency.

In a single-CPU DW LVDS capture the first recorded Launcher3 cleanup
took 9,022,109 microseconds of wall time and 1,009 microseconds of thread
CPU. Of that wall time, 6,998,538 microseconds preceded callback entry.
Another call took 8,424,692 microseconds with 8,298,740 in the release
phase. The longest observed AMS cleanup took 3,045,584 microseconds
with 8,660 of thread CPU. Delays affect both sides of the callback.
These timings cannot distinguish runnable time from blocking or prove
that the mutex caused a watchdog timeout. The watchdog was unchanged.

The ARMv7 control rebuild differed from the guest library only in its
16-byte ELF build ID. The probe preserved all 1546 exported global names.
The tablet variant audit rejects the timing tag in libandroid_runtime.so.
Rebuild from clean sources before producing a hardware image.

The updated VM patch brackets native cleanup with two reads of
`/proc/thread-self/schedstat`. Apply it to clean sources. The log adds
`runqueue_us` and `margin_us` after the original three phases. The
scheduler delta includes time outside the cleanup interval. Subtracting
that entire margin gives a lower bound on guest runnable delay, clamped
to zero. A missing counter or zero dispatch count produces -1. Neither
the lock owner nor the host scheduler can be inferred from this value.

```sh
python3 -B polaroid/check_apkassets_time.py --scheduler "$GUEST"
```

The default report retains its existing fields. The new option prints
`min_wait_us=None` for older captures and unavailable counters. The
reader rejects inconsistent totals and still requires one surviving
launcher and a slow completed sample from each process.

In the single-vCPU control with deferred HWUI cleanup, Launcher3 gained
focus and survived the capture. The slowest completed APK releases after
AMS startup were as follows (microseconds).

| Process | Wall | Thread CPU | Run queue | Margin | Minimum runnable delay |
|---|---:|---:|---:|---:|---:|
| system_server | 7728417 | 14699 | 7713670 | 1183 | 7712487 |
| Launcher3 | 3023987 | 36228 | 2987654 | 1163 | 2986491 |

SystemUI died before the video check. Its ten-second watchdog report
named `PathParser$PathData.finalize()` with `PathParser.nFinalize` on top.
The monitor matches both names, process, PID and subsequent death. The
APK probe does not time that native frame. These measurements establish
guest scheduling delay for completed APK releases only.

#### VM experiment with finalizer scheduling

Apply the optional change in an isolated Android 17 checkout (libcore
`4ebfb39`). Keep the Launcher XML experiment separate for comparison.

```sh
git -C "$PRIVATE_AOSP/libcore" apply "$PORT/polaroid/android/mid4x10-vm-finalizer-priority.patch"
```

Rebuild the VM system image including its matching ART APEX and boot
images together. Never substitute a standalone core-libart jar on the
tablet. After zygote fork only FinalizerDaemon requests nice 0 when the
system daemon default is positive. Other priorities and watchdog limits
stay unchanged. The host test exercises the branch and the Android build
produced core-libart bytecode. Actual guest priority, desktop survival,
audio service continuity and video playback still need verification
against an otherwise identical control.

Check each raw or sparse system image from the pinned CP2A.260605.016
VM build before starting the private harness. Put the AOSP host tools
including simg2img on PATH and install e2fsprogs.

```sh
python3 -B polaroid/check_finalizer_image.py "$CONTROL_IMAGE" control
python3 -B polaroid/check_finalizer_image.py "$TRIAL_IMAGE" trial
```

This reads core-libart from the ART APEX and matches the expected DEX
against the ARM OAT location record, VDEX checksum and ART reference to
the OAT. The trial DEX was disassembled to confirm the type and sign
checks before the nice request. Both sets of build outputs passed, and
all 30 wrong combinations of variant and artifacts failed. Reproduce
that test with CONTROL_OUT and TRIAL_OUT set to the two build output
roots and run `python3 -B -m unittest discover -s polaroid -p test_finalizer_image.py`.
This checks a single boot component. Keep the rest of each complete build
together and compare the remaining VM settings before drawing conclusions.

The complete control and trial systems from the older graph both passed
the ART component test, including rejection of all 30 mixed assemblies.
Comparing 2,662 regular files per expanded image by path, SHA-256, mode,
UID and GID found 149 content changes. These were the ART APEX,
boot-image.prof, 131 ODEX, 12 ART, three OAT and one VDEX file. All
131 ODEX files on each side referenced that image's two ART roots.
Both contained the same SystemUI APK, with matching multidex records.
This comparison excludes symlinks, directory metadata and extended
attributes. Keep the 152-file desktop check separate.

The older VM build graph produced a complete trial system.img with the
new ART component but omitted the PRNG and BoringSSL init files and
lacked the framework USB controller changes. Do not boot that output as
the matched desktop trial. For the private SD pair retain the working
desktop hardware configuration, patched framework and test KeyMint
service in both copies. The generic VM HAL inventory rejects this
standalone service. Neither image is a tablet installation candidate.

The 52 DEX boot inputs differed only in core-libart. Rebuild both boot
image groups, the ART APEX and dependent preoptimization outputs together.
For the desktop trial, 28 services and applications used the baseline
DEX inputs and the trial boot images. Regenerate the 21 APEX application
pairs with build_apex_preopt.py. Include the standalone framework jars
under both system and system_ext. The first staging pass left 30 ODEX
files pointing at the old boot images. After matching their source jars
and replacing those ODEX files, both private images passed these checks.

```sh
python3 -B polaroid/check_finalizer_image.py "$CONTROL_DESKTOP" control --desktop
python3 -B polaroid/check_finalizer_image.py "$TRIAL_DESKTOP" trial --desktop
```

The optional desktop check derives the two component counts and image
checksums from the ART 119 headers and checks all 152 ODEX references.
The two images had the same 2,708 regular file paths. Changes were confined
to the ART APEX, boot profile and compiled artifacts. Both passed the USB
framework, BoringSSL init, split policy digest and power queue checks.
These results do not establish that the launcher survives.

For both private VM harnesses, prepend this optional read-only sample
before invoking the boot monitor. It runs before the first unlock request.
The default console protocol remains unchanged.

```python
from ram import secure_guest
from check_finalizer_priority import PROBE
secure_guest.EARLY_HOME = PROBE + secure_guest.EARLY_HOME
```

```sh
python3 -B polaroid/check_finalizer_priority.py "$CONTROL_LOG" "$TRIAL_LOG"
```

The check requires separate finalizer threads in system_server, SystemUI
and Launcher3. It rejects ambiguous startup, desktop exits and controls
without a positive nice value. A match confirms one priority snapshot.
Compare cleanup timing and check boot and audio separately. Older captures
without the optional sample still work with the original desktop monitor.

The single-core control measured nice 4 for all three finalizer threads.
After the snapshot, AMS reported an ANR while executing KeyguardService
after 1,048,357 guest milliseconds and recorded the death of that SystemUI
process. The monitor requires the same AMS, package and PID for the service
diagnosis and a matching death. The guest reported CPU pressure
`some avg10=99.72` and memory pressure `full avg10=20.10` in the ANR
report. These are guest metrics. The cause of the service delay remains
open.

The single-vCPU trial reached the lockscreen. The shell prompt shared
the line with the USER_UNLOCKED event, so the original harness missed
the trigger. The priority and early window commands were manually sent
to this disposable QEMU console. This was an assisted run. All three
finalizers measured nice 0. The system process subsequently crashed at
AssetManager.nativeDestroy with a ten-second AssetManager.finalize
timeout before video verification. The observed priority change alone
was insufficient. The different crash sites do not prove causation.

The live monitor, WebView warmup and boot completion checks now accept
the exact optional `console:/ $ ` prefix before the unlock event. A
different AMS, user, extra command text or incomplete live line cannot
trigger this observation. Replay matched both private consoles.

For a diagnostic comparison after a later crash, add `--sample-only`
to check_finalizer_priority.py. This option checks process continuity
through the complete sample and labels the subsequent events as excluded.
It never certifies desktop stability. The default comparison still rejects
a later desktop death. Keep the independent boot monitor result.

The two- and four-core trials both measured nice 0 for the three
finalizers using the automatic snapshot. The single-core control
measured nice 4. Use --sample-only for this comparison because the
control later lost SystemUI. Both trials sent BOOT_COMPLETED and
reported Launcher3 as mCurrentFocus and mFocusedApp in the early
window dump. On four cores ActivityManager subsequently reported a
NotificationShade input ANR after 250007 guest ms waiting for
FocusEvent(hasFocus=true) and killed SystemUI. This does not establish
a causal link to the earlier RCU stalls or the priority change.

A second dual-core VM with the WIN0 tile observer focused Launcher3
but lost SystemUI following a ContentProvider ANR before the video
started. The provider identity is unknown. This is separate from the
android.process.media failure below. Both SystemUI traces show stack
collection for the affected PID before the wake confirmation marker.
The ANR report arrived after launcher focus. This orders the logged
events without dating the fault or proving wakeup caused it.

To replay both exits set DW_SHADE_LOG and DW_UI_PROVIDER_LOG to the
respective private merged logs and run
`python3 -B -m unittest discover -s polaroid -p test_monitor_slot.py`.
The focus diagnosis requires the same window token, display 0, user 0,
SystemUI owner UID and session PID. A missing window still fails the
desktop check with a generic process exit. The order annotation requires
a single matching temporary stack collection and wake confirmation.

#### DownloadProvider during desktop boot

With the trial image on two and four Cortex-A7 vCPUs, the virtual DW SD
and LVDS boots reached sys.boot_completed=1 and USER_UNLOCKED. Both
passed monitor_slot.check_usb with dummy_hcd and reported brightness
near 25%, 75% and 50%. The property precedes completion of all user
broadcasts. It cannot certify desktop readiness.

On two cores ActivityManager reported a content provider ANR after
PRE_BOOT_COMPLETED and killed android.process.media. A complete ANR
record recovered from the running guest's private snapshot contained
a synchronous Binder insert at 13678 ms. Its runnable DownloadProvider
worker was scheduling a job and reading the recommended mobile download
limit through Settings. The thread had accumulated 852 ms CPU time and
18264 ms runnable wait over its lifetime. These counters span more than
the transaction. The trace cannot attribute the delay to Settings or
prove that this insert triggered the ANR. The complete 31728-byte report also matched
byte for byte in the stopped overlay. Journal recovery failed on both
copies, so this check covers only that record.

Run `python3 -B polaroid/check_download_anr.py /private/path/to/anr`
on one extracted report. The checker pairs the incoming transaction
with the receiver TID and ordered stack. It emits only timings and
fixed labels. Set DW_DOWNLOAD_ANR to the original dual-core report
for `python3 -B -m unittest discover -s polaroid -p test_check_download_anr.py`.
Compare the same provider on four cores before changing scheduling
or network policy.

#### LVDS present fence experiment

On the single-core DW guest the VP9 Canvas test completed even though
the composer logged a 500 ms fence timeout, two EBUSY returns and a
failed LVDS-1 composition. The log does not identify which waiter
timed out. In Android 17 drm_hwcomposer at
`87daba89b05fabc7f1e9316e3f283f19fd0c45cd`, the foreground and worker
paths both called CleanupPriorFrameResources after a failed sync_wait.
This drops the previous buffer references and clears the pending fence.

The optional VM patch keeps the pending fence and buffer references
on timeout. The worker goes idle after an error. The foreground can
wait again before submitting a new frame. Each wait still has a 500 ms
limit. If the fence is still pending, the foreground skips submission
and returns directly. A late signal from the worker cannot trigger
a cleanup commit that disables the active plane. A persistent timeout
can still prevent presentation. The log checker rejects a skipped
commit even if the SurfaceFlinger error line is missing.

Android libsync returns EINVAL for POLLERR or POLLNVAL. For a wait
error other than ETIME the next request uses a blocking KMS commit.
Only a successful replacement resets the queue and advances the
tracking counter. A blocking ioctl can itself stall on a broken display.
This is experimental and must stay out of the tablet product.

Run the host comparison against an unmodified checkout. It compiles
the actual wait, cleanup, worker, stop and ExecuteAtomicCommit methods
with simulated fences and no DRM ioctl. Both original timeout cases
retire the previous buffer too soon. The candidate tests concurrent
completion, shutdown, late signals, and failed then successful blocking
replacement.

```sh
FENCE_AOSP="$PRISTINE_AOSP" PYTHONPATH=polaroid python3 -B -m unittest test_drm_fence
# Apply only to the disposable VM build alongside the idle refresh experiment.
git -C "$AOSP/external/drm_hwcomposer" apply "$PORT/polaroid/android/mid4x10-vm-fence.patch"
# From the configured AOSP build shell
m android.hardware.composer.hwc3-service.drm
```

For a second, independent fault injection, apply
`mid4x10-vm-missing-fence.patch` after `mid4x10-vm-fence.patch` in the
disposable composer checkout. A nonblocking KMS commit can be modeled
as successful with no output fence. The prior manager then has a staged
frame but no waiter. Submitting another nonblocking frame would leave
the retirement counters out of step. The new check under the manager
mutex routes this case through the existing blocking replacement. The
ordinary no-fence case after successful retirement still proceeds normally.

The host test injected this state into the previous candidate. A failed
replacement incorrectly entered failed-commit cleanup. With the new
patch both frames survived the failure, a successful retry replaced
them and the next submission used the normal path. An invalid timestamp
reported by SurfaceFlinger alone cannot establish that KMS returned no
fence. The injection does not prove that the fault happened on a device.

Two private builds of the revised ARMv7 service matched byte for byte.
Relinking the earlier objects with the current output tree did not
reproduce the old stripped binary. The existing pinned substitution below
remains for the first candidate only. The new build was tested separately
by replacing just the composer in a disposable copy of the input-filter
guest and verifying content, ownership, permissions and SELinux label
before boot. No production service has been replaced.

A third optional patch, `mid4x10-vm-late-fence.patch`, follows both
patches above. When a static screen stops submitting frames, the
previous helper could go to sleep after one 500 ms timeout and keep
both buffers even after a later signal. The helper now retries ETIME
in 500 ms intervals, checking shutdown and fence identity between
waits. It logs the first error only. A persistent timeout keeps both
buffers and wakes the worker twice per second. A permanent wait error
still leaves replacement to the foreground.

On the host, a simulated signal during the second wait retired the
old buffer without another submission. The previous helper retained
it. Separate tests stop the worker and retire the frame concurrently
with its second wait. The ARMv7 service linked, but neither an actual
late signal nor a frame-rate improvement has been established on
the tablet. The pinned VM service remains unchanged.

For comparison with the previous VP9 render tests, use the isolated
LVDS render kernel and its matching gralloc built with `--render`.
Pass `--dw-require-render` to check the uncompressed kernel and client
markers before staging the disk and the boot message after execution.
This opt-in check leaves non-render controls available. It cannot
establish successful buffer imports or hardware acceleration.

For the existing private VP9 product, append
`--dw-fence-composer "$FENCE_BINARY"` to the DW desktop command with
`--dw-stock-preload --qemu-low-rate --dw-early-home --dw-web-video`.
This optional substitution requires the matching base and stripped
candidate hashes in tee_image.py. A different toolchain can produce a
different binary. Validate a new build independently before changing
either pin. Export FENCE_IMAGE pointing to the original raw system.img
and FENCE_BINARY pointing to the candidate to include the image checks
above. Staging preserves the original product and checks the temporary
copy's executable, contents and SELinux label. The default path does
not substitute a composer. The ARMv7 service linked against the Android
17 product objects. The earlier dual-core playback and extended
finalizer runs are controls only.

Three interrupted single-core runs with the render pair passed the first
focused Launcher3 and StatusBar sample, simulated Health, and the PWM
sweep. No rejected LVDS present or desktop process death appeared before
the logs ended at roughly 1683, 1679 and 1226 seconds of guest uptime.
None reached the user 0 broadcast callback or the final window sample.
The video verifier rejected all three logs. New snapshot boots reused
the same SD images and matched the original kernel, U-Boot payload and
final DTB byte for byte. These are fresh boots without saved CPU state.

#### LVDS idle refresh experiment

In a disposable VM checkout with the PWM unblank patch and without the
brightness probe, apply the following change before building the product.

```sh
git -C "$AOSP/external/drm_hwcomposer" apply "$PORT/polaroid/android/mid4x10-vm-flatten.patch"
# From the configured AOSP build shell
m android.hardware.composer.hwc3-service.drm drm_hwcomposer_unittests
```

The stock one-second idle timer starts during validation. A slow client
can still be drawing when the callback requests a refresh. HWC3 then
requires another validation before presentation. The experiment consumes
a pending flatten request once, pauses the timer during validation and
starts it after a successful presentation using multiple planes. It leaves
the HWC3 validation guard, HDCP retries and the timer duration unchanged.

The ARMv7 service linked against the Android 17 product objects. All nine
FlatteningController tests passed on the host using the actual worker
thread with stubbed Android logging, display handle, thread annotations
and stats reporter. The new SlowClientDoesNotInvalidatePendingFrame case
holds a frame for three idle periods before simulating presentation.
No tablet result is implied. Compare the DW LVDS run with USB and early
home sampling against the same profile without this patch. Count rejected
presents and unpresented validations and verify Launcher3 focus separately.

Two single-core runs with the same USB and early home profile gave
these cumulative counts. Each entry lists SurfaceFlinger display 0
`NOT_VALIDATED` failures and DRM HWC unpresented validations.

| Completed SystemUI transition | Control | Timer patch |
| --- | --- | --- |
| OFF to LOCKSCREEN | 7 / 7 | 0 / 0 |
| LOCKSCREEN to GONE | 20 / 20 | 0 / 0 |

Compare at the same transition because guest boot times varied. These
are log counts from one pair of runs, not measured frame rates. The
patched guest passed the PWM sweep and USB checks, but two early window
dumps timed out at ten seconds. After user 0 BOOT_COMPLETED dispatch
started, Launcher3 hit the ten-second ApkAssets.finalize timeout in
nativeDestroy. Neither reaching GONE nor zero errors
establishes Launcher3 focus. The LVDS desktop check also rejects either
error anywhere in the captured run, including after unlock.

Save the two private consoles as `control.log` and `patched.log` under
`DW_PRESENT_LOGS`. Replay from the repository root with

```sh
PYTHONPATH=polaroid python3 -B -m unittest test_monitor_slot.SlotTest.test_lvds_present_until_unlock
```

#### Isolated brightness probe

For an isolated ARM test only, apply
`mid4x10-vm-pwm-probe.patch` in a **second, disposable** drm_hwcomposer
checkout with the controller patch. Never ship this probe. It calls
SetBrightness at 25%, 75%, power down and 50% during discovery.
Build the instrumented android.hardware.composer.hwc3-service.drm in
that VM product. Use the DW LVDS run with `--dw-backlight`, redirect
both stdout and stderr of the unbuffered launcher to the same log and
retain the final guest normal.log before the temporary directory closes.
Verify the pair outside the checkout.

```sh
python3 -B polaroid/check_pwm.py "$lab/normal.log" --hwc-trace "$lab/launcher.log"
```

The check requires successful calls in the same HWC PID and the exact
sequence of enabled PWM0 duty values. It includes the initial zero and
rejects stale duty even if every SetBrightness call succeeded.
The unpatched trace was 0, 931, 458, 1390, 0, 1390, 924 at a period
of 1856. With the patch the trace was 0, 458, 1390, 0, 924.
The host test also rejected the old power-first order. Neither
test measures the duration of a visible flash or the panel's luminance.

### Direct EGLImage import on VKMS

The Android EGL device list skips DRM devices without a render node.
Stock VKMS only has a primary node. Pure Softpipe can draw a pbuffer but the
unmodified guest failed the EGL_EXT_image_dma_buf_import check. For
`--vm-softpipe`, build_mesa.py checks the Android EGL source digest and
applies mid4x10-vkms-egl.patch to a private copy under the output directory.
An enforcing guest logged 1,501 denied reads across 120 vendor.mesa
options. This VM has no such overrides. The VM-only options patch keeps
the debug.mesa and mesa lookups in order and skips the vendor namespace.
The board keeps the original search order. Rebuild and restage both
libEGL_mid4x10.so and libgallium_dri.so. The new pair passed the ARM
window test with ten frames over three buffers. Use the independent
diagnostic below on a complete guest console and its private
threadtime/usec/uid logcat segments in chronological order.

```sh
python3 -B polaroid/check_mesa_log.py "$CONSOLE" "$OLDER_LOGCAT" "$LATEST_LOGCAT"
```

This checks the SurfaceFlinger renderer, animation lifetime and the
window manager completion event. Exit 2 indicates insufficient evidence.
Exit 1 reports a matching property denial or a Mesa GL error from the
animation process. The original observation returned 1501 vendor.mesa
denials, seven minigbm denials and one GL error. With the new pair
and the early-init export the same counters were 0, 0 and 1 through
the first post-animation frames. Both runs reported GL_INVALID_ENUM
for glEnable(GL_TEXTURE_2D). These diagnostics do not replace the full
VKMS check, which also rejects unrelated AVCs. The second run still
had a wifi.interface property denial and a SystemUI restart.

To test the movie renderer separately, use a Linux host with Mesa
Softpipe, a C compiler and EGL and GLES2 development headers.
Test the unmodified source first. Apply only on the VM checkout.

```sh
(
    set -e
    python3 -B polaroid/android/bootanimation/check_bootanim.py "$AOSP"
    patch="$PWD/polaroid/android/bootanimation/bootanim-vm.patch"
    cd "$AOSP/frameworks/base"
    echo "82a0e023d6dcb24c045f64b1cea3ee81edb27a6877910111721a317ee20b4d42  cmds/bootanimation/BootAnimation.cpp" | sha256sum -c -
    git apply --unidiff-zero --check "$patch"
    git apply --unidiff-zero "$patch"
)
```

The test executes the texture setup from BootAnimation::movie on an ES2
context. Removing the fixed-function texture enable changed GL_INVALID_ENUM
to GL_NO_ERROR while retaining GL_LINEAR filtering. The rebuilt ARM
libbootanimation_preapex.so retained all 342 dynamic symbol entries and
16 dependency and SONAME entries. The original animation continued
after the error. In the rebuilt guest, the animation exited with status
zero and the log showed no invalid texture operation or denied Mesa and
minigbm property reads through the first post-animation sample.

The VM product installs mid4x10-vm-minigbm.rc in /system/etc/init.
Minigbm checks the environment before reading vendor.minigbm.debug.
Exporting 0 during early-init selects neither log_bos nor nocompression.
It avoids the optional property lookup without granting new permissions.
While boot animation was running, the control logged two denied lookups
and the guest with the export logged none. Both passed the changing
frame check. Confirm the later app processes after boot as well.
The image audit accepts older VMs without this file, checks its contents
when present and rejects it on the tablet.

Keep the VM libraries separate from the tablet package. After normal
device selection fails in software mode, this build checks the kernel
driver name on /dev/dri/card0 and uses kms_swrast for VKMS. It reports
a software EGL device. The explicit pure software setting still wins.

In forced software mode, only root probes and the VM display service
credentials (effective UID 1000 or 1003 with primary GID 1003) try KMS.
The service credentials come from surfaceflinger.rc and bootanim.rc.
This selects a backend. Kernel permissions and SELinux still control access.
An ARM inotify test saw card0 opens for both services and none for
1000:1000, 10064:10064 or 10064:1003. The old library opened card0 for
1000:1000 when the isolated test allowed access. All five identities drew
a GLES pbuffer with the updated library. At this stage pure swrast still lacked the
DMA-BUF import extension. In a separate VM, renderD128 accepted PRIME
imports but denied CREATE_DUMB, MAP_DUMB and DESTROY_DUMB. These results
do not establish that application windows reach the display.

The first open restriction still produced RenderThread getattr denials
in a full guest. Before selecting software rendering, eglInitialize calls
_eglDeviceRefreshList and libdrm calls stat on each primary node.
The VM patch now skips enumeration for the same non-display callers.
An ARM test with wrapped stat calls saw one card0 lookup per non-display
identity before the fix and zero after it. Both display identities kept
their lookup and open, and all five identities imported an EGL image.
A separate uninstrumented build passed ten 1024x600 native-window frames.
Check a fresh full boot for any other sources of card0 denials.

To test the application path, add `--native-window --import-frame --atomic`
to the Bionic command above. This selects pure swrast even for root.
The VM build also applies mid4x10-swrast-import.patch in its private Mesa
tree. It accepts linear or implicit-layout, zero-offset RGBA, RGBX, BGRA
and BGRX buffers on this linear-only fixture. It checks stride and size,
duplicates the descriptor, probes DMA-BUF synchronization and maps the
buffer for its lifetime. Each CPU access requires START and END sync.
Keep this out of the tablet driver. Tiled buffers are unsupported.

The additional VM-only `mid4x10-vm-yv12.patch` lowers linear YV12 into
three sampled R8 planes for softpipe. It checks the shared descriptor
identity, offsets, pitches, even dimensions up to 4096×4096 and size.
The mapped pointer for each plane includes its offset. Cleanup uses
the original mapping base. Run the Mesa host test with `MESA_AOSP`
set to the AOSP tree to exercise these functions with synthetic files
and mocked DMA-BUF synchronization.

For the real ARMv7 EGL path, build with the trusted `arm.ini` produced
by the VM Mesa build above. Use a fresh private output directory.

```sh
python3 -B polaroid/android/build_yv12_egl.py "$AOSP" "$PROD" "$MESA_VM_BUILD" "$YV12_OUT"
```

Install the generated yv12 executable only in a disposable VM copy
as /system/bin/yv12, root-owned mode 0755 with the system_file label.
Run as shell UID 2000 after the allocator starts. Require four FRAME
lines and `PASS YV12_EGL_RGB`. Repeat with argument `swap` and require
a failure specifically at the RGBA comparison. Both runs use 384×192
YV12 buffers with usage 0x933 and a 320×192 test pattern.

Before Zygote, the control failed at eglCreateImageKHR. Changing only
libgallium_dri.so passed both the positive and swapped-chroma checks
with SELinux enforcing. A 2×2 pbuffer samples four tile centers per
frame. This test does not run MediaCodec, SurfaceView or PixelCopy.

Run `/system/bin/yv12 padding` as shell to check the WebView fixture
dimensions independently of the browser. Require four FRAME lines,
`PASS YV12_EGL_PADDING` and exit status 0. Each 160×96 YV12 buffer
has row strides 192/96/96. For each of four patterns the test uses two
separate allocations with identical visible samples and fills the
remaining bytes of every row with 0x00 and then 0xff. It checks every
pixel of the 160×96 pbuffer against the expected pattern (RGB tolerance
6, exact alpha) and requires byte-identical RGBA within each pair.

On the four-core ARMv7 VM with SELinux enforcing, all 122880 pixels
passed and all four pairs matched exactly. The original control passed
and `swap` failed at the color comparison as expected. The host test
also exercised padded mappings at Y/V/U byte offsets 0/18432/23040.
The browser's actual texture format and sampling path remain unknown.

In a synthetic synchronous ANativeWindow queue, three real CrOS gralloc
buffers rotate through ten alternating red and green frames. After each
swap the probe waits for any release fence and compares every pixel through
the gralloc CPU mapping. The old backend returned success on swap with
614400 wrong pixels on the first frame. The patched backend passed all
6144000 comparisons, EGLImage import and a fenced DRM page flip. This
isolates buffer delivery from HWUI, Binder and SurfaceFlinger.

For the display service path omit `--native-window` and repeat the
Bionic command above with `--import-frame --atomic`. It
imports the minigbm RGBA buffer via EGL_LINUX_DMA_BUF_EXT, binds the
EGLImage to a GLES texture and draws into a framebuffer backed by that
texture. After glFinish the test checks all 614400 pixels via a new
synchronized mapping, without glReadPixels. The patched guest passed
both this test and the original pbuffer test. This isolates DMA-BUF
import from Skia's separate EGL_NATIVE_BUFFER_ANDROID path. Confirm
that path with the full guest and check_graphics_boot.py --frames.

A clean ARMv7 rebuild passed the four AOSP ELF checks, direct import
and atomic scanout. In the integrated guest with the incremental EGL
change, the first 500 seconds contained no SurfaceFlinger exit, but
also no VKMS frame samples. Both the control and the patched guest
logged `DRM/KMS master access required` and created a headless display.
The patched guest additionally denied bootanim read/write access to
card0. A logical display alone cannot show scanout. In a separate VM run
the bootanim domain could use the primary node with the VM-only rule
in sepolicy/vm/bootanim.te. The tablet policy stays unchanged.

### Releasing the primary node for the Android composer

In a diagnostic kernel, logging the opening task and DRM master status
in drm_master_open identified vendor.graphics.allocator as the first
owner. On VKMS the allocator and the Mesa software backend can each
open card0 before drm_hwcomposer. Both now release master on their own
file descriptor if they acquired it. The gralloc change is conditional
on the VKMS backend. The Mesa change is built only by --vm-softpipe.

In a dedicated VM checkout, before building the gralloc probe and the
Android VM image, run once from the fork root with pristine Android 17
minigbm sources. The checksum guards the exact patch location.

```sh
(
    set -e
    patch="$PWD/polaroid/android/mid4x10-vkms-gralloc.patch"
    cd "$AOSP/external/minigbm"
    echo "98e9054d5f98c3d107c25be6ac240c0b4bb858717860657641479595d3ec3103  cros_gralloc/cros_gralloc_driver.cc" | sha256sum -c -
    git apply --unidiff-zero --check "$patch"
    git apply --unidiff-zero "$patch"
)
```

Rebuild the probe with --allocator and the VM Mesa build. Repeat
`--gralloc --render --import-frame --atomic` with and without
`--gralloc-first`. The latter flag requests the minigbm buffer before
opening the display file descriptor. With unmodified gralloc this order
failed DRM_IOCTL_MODE_SETCRTC after the pixel check. With both fixes
the two orders passed modesetting and the fenced atomic page flip.
In the integrated guest, drm_hwcomposer attached Virtual-1 to primary
display 0 and SurfaceFlinger set power mode 2. After bootanim started,
VKMS recorded 14 distinct nonuniform 1024×600 frames (including CRC32
7bc5c15d and 8b2bef36). This shows changing scanout without identifying the
contents or confirming a launcher. The strict graphics check still
failed. SELinux denied the composer a directory read
when enumerating /sys/class/backlight. Label that directory separately
and permit enumeration without granting brightness writes. In a later
guest with this label and the VM audio lookup rule, the strict
`check_graphics_boot.py --frames` test passed. VKMS reported CRC32
4d83c0cf and f611db7a after the SurfaceFlinger lookup with no SELinux
denial through that observation. Both were from software rendering.

### Import shared buffers without opening card0

Use the VM-only DRIVER_RENDER kernel patch in the kernel guide. Keep
the primary node with the allocator for CREATE_DUMB and the composer
for modesetting. Applications import PRIME buffers on renderD128.
MAP_DUMB is unavailable there. Map the exported DMA-BUF and bracket
CPU access with DMA_BUF_IOCTL_SYNC. The VKMS mapper checks dimensions,
stride, file size, identity and lock bounds. The VM supports single-plane linear
RGB and R8 plus a narrow YV12 path for software video. YV12 requires
even dimensions and either CPU read often plus write often (0x33)
or the same CPU usage with GPU_TEXTURE and COMPOSER_OVERLAY (0x933).
The VM requires the corresponding resolved buffer flags. The latter
case retains texture access without scanout. The mapper
checks the three plane descriptors against a single DMA-BUF, exact
strides, Y/V/U offsets, sizes and the optional separate metadata region.
Use the regular hardware driver for the tablet. Protected content
remains outside this experiment.

#### Camera NV12 on the VKMS render node

The guarded VKMS path also accepts camera NV12 with exactly CPU read
often, CPU write often, texture and camera write usage. The resolved
flags must match. Flexible YUV and implementation-defined requests
share the same layout. Both plane descriptors must refer to the same
DMA-BUF, with UV immediately following Y. A third descriptor, when
present, must refer to separate metadata. The [Rockchip-to-VKMS test](#diskless-rockchip-export-to-a-vkms-render-client)
also uses this layout. Other Rockchip builds keep it disabled.

To run against pristine minigbm sources and existing Soong outputs,
build private libraries outside both source trees. The kernel needs the
VM DRIVER_RENDER patch, built-in VKMS, configfs and the system DMA heap.

~~~sh
python3 -B polaroid/android/build_lvds_gralloc.py "$AOSP" "$PRIVATE/vkms" --vkms
python3 -B polaroid/android/build_lvds_gralloc.py "$AOSP" "$PRIVATE/mapper" --mapper
check_camera_import() {
    python3 -B polaroid/ram/mapper_render.py --aosp "$AOSP" --product "$PRODUCT_OUT" \
        --kernel "$VM_BUILD/arch/arm/boot/zImage" --camera --require-reserved \
        --driver "$PRIVATE/vkms/libminigbm_gralloc.so" \
        --mapper "$PRIVATE/mapper/mapper.minigbm.so" "$@"
}
check_camera_import
check_camera_import --split
~~~

Before the change the RGBA tests passed but the first NV12 allocation
failed. In six diskless ARM runs the allocator filled two synthetic
frames through lock_ycbcr, transferred the descriptors over a socket
and released its handles before import. A separate UID without card0
access checked every active Y, Cb and Cr byte through Mapper5. The
640×480 flexible and 638×480 implementation-defined frames both had
640-byte rows. The narrower width only tests padding. Both renderD128
and a separate VKMS device on renderD129 passed with DMA heap, memfd
and no metadata descriptor. This tests CPU access without SurfaceFlinger,
a camera provider or physical hardware.

#### YV12 and integrated VM builds

In the isolated ARM test the render client had no access to card0.
YV12 transfers for both usages at 384×240 and 386×242 passed with three descriptors
and with a fourth descriptor for DMA heap or memfd metadata. The
producer independently read back the client writes. This test used
the modified VM library without the Android framework.

Save the previous library from the VM build as CONTROL outside the
source tree. In the dedicated VM checkout with the preceding gralloc
patch already applied, apply the following change before rebuilding
the integrated VM product. Keep the earlier standalone allocator
experiment separate because its executable has a different name.

```sh
set -e
base="$PWD/polaroid/android"
gbm="$AOSP/external/minigbm"
git -C "$gbm" apply --unidiff-zero --check "$base/mid4x10-vkms-render.patch"
cp "$base"/vkms/vm_{import,sync}.h "$gbm/cros_gralloc/"
git -C "$gbm" apply --unidiff-zero "$base/mid4x10-mapper-reserved.patch"
git -C "$gbm" apply --unidiff-zero "$base/mid4x10-vkms-render.patch"
```

Run the host checks with Linux DRM headers installed. The host mocks
DMA-BUF identification and synchronization. Run the diskless ARM test
with a rebuilt VM libminigbm_gralloc.so for actual kernel operations.

```sh
g++ -std=c++20 -Wall -Wextra -Werror -O1 -fsanitize=undefined,address \
    polaroid/android/vkms/test.cc -o "$PRIVATE/vkms-test"
"$PRIVATE/vkms-test"
python3 -B polaroid/ram/mapper_render.py --aosp "$AOSP" --product "$PRODUCT_OUT" \
    --kernel "$VM_BUILD/arch/arm/boot/zImage" \
    --driver "$PRODUCT_OUT/system/vendor/lib/libminigbm_gralloc.so" --negative-driver "$CONTROL"
```

An unprivileged client with card0 access denied received a gralloc0
buffer over a Unix socket, used Mapper5 and verified every pixel at
1024×600 and 1×1. The producer checked both results independently.
The control imported a buffer but failed the valid lock. This exercise
covers CPU mapping without Android SELinux, Binder, EGL or a separate
metadata descriptor. Verify those in the full VM before claiming UI
support. A boot animation alone is insufficient because its domain
has broader access to display devices.

The first render-node prototype let Settings complete six HWUI frames
for FallbackHome, with distinct SwapBuffersCompleted timestamps.
DisplayPresentTime stayed zero. Mesa still attempted to open card0 and
received a denial before its software fallback. The later guarded
import path tried fstatfs on the unlabeled DMA-BUF filesystem. SELinux
denied getattr to SurfaceFlinger and RenderEngine aborted. The current
VM patch checks the file size and requests a read fence snapshot with
DMA_BUF_IOCTL_EXPORT_SYNC_FILE instead. It closes the snapshot immediately.
The acquire-fence wait and CPU synchronization are still required.
This needs CONFIG_SYNC_FILE. No SELinux permission was added.
The full guest then passed check_graphics_boot.py --frames with alternating
1024×600 CRCs 4d83c0cf and f611db7a. These match the test animation.
The original 16 VKMS samples were exhausted before applications started.
The updated VM kernel continues sampling new states at lower frequency.
A fresh guest with the SystemUI, Wi-Fi and animation changes passed
check_graphics_boot.py --after-bootanim under enforcing SELinux.
The animation exited at 699.90 s. At 740.31 s VKMS captured a new
nonuniform 1024×600 frame (CRC32 a0aab303). This proves a display
transition only. Check the window owner and launcher lifecycle separately.

In a later ANR trace the SystemUI main thread was waiting in
SurfaceControl.getGPUContextPriority during SystemUIApplicationImpl.onCreate.
The matching SurfaceFlinger Binder thread was waiting for the threaded
RenderEngine. Its render worker was inside Mesa softpipe get_texel_2d_no_border
(sp_tex_sample.c) according to the matching unstripped library.
An independent boot showed the same synchronous transaction blocked
in the same call chain, with RenderEngine sampled in exec_vector_binary
(tgsi_exec.c). In the texture sampler case the outgoing Binder transaction
was already 643 seconds old. These samples do not establish which render
job caused the delay.

Use a single private SystemUI ANR trace. The checker pairs outgoing and
incoming Binder transactions and validates the three thread stacks.
The optional unstripped library must match the ARM Build ID. Only the two
observed symbol and source combinations are recognized. An inconclusive
result does not rule out a similar wait.

```sh
python3 -B polaroid/check_anr.py "$TRACE" --mesa "$MESA_VM_BUILD/mesa/src/gallium/targets/dri/libgallium_dri.so"
```

Use the SystemUI check independently of --start-apps. It matches a single
process start from system_server to the UID, PID and main thread of the
child, then checks the GPU priority response and the end of StartServices.
It rejects SystemUI crashes, ANRs and process death. It cannot replace the
separate binding check, window focus or display verification.

```sh
python3 -B polaroid/check_framework_boot.py "$CONSOLE" "$OLDER_LOGCAT" "$LATEST_LOGCAT" --systemui
```

The VM sets service.sf.prime_shader_cache=0 as in Cuttlefish
shared/graphics/device_vendor.mk. The tablet retains the platform default.
With this setting on the private ARM image SystemUI received GPU priority
12546 and completed StartServices in 258912 ms. The animation exited with
status 0 and init handled sys.boot_completed=1. The strict graphics check
still rejected card0 access denials. WindowManager reported no focused
window and Launcher3 crashed in OSEManager while querying widget providers.
Boot completion alone cannot establish that the launcher works.

The Go preset installs go_handheld_core_hardware.xml, which omits
android.software.app_widgets. With config_enableAppWidgetService false,
SystemServer skips StartAppWidgetService. The OSEManager exception in
Launcher3 came from calling getInstalledProvidersForPackage on a null
AppWidgetManager in WidgetManagerHelper.getAllProviders. Both products
now copy the platform app_widgets feature XML separately, retaining the
other Go defaults. Check for StartAppWidgetService in system_server, then
verify a focused, drawn QuickstepLauncher and absence of launcher crashes
after unlocking user 0. The XML alone cannot prove those results.

```sh
python3 -B polaroid/check_launch.py "$CONSOLE" "$OLDER_LOGCAT" "$LATEST_LOGCAT" --widgets-only
python3 -B polaroid/check_launch.py "$CONSOLE" "$OLDER_LOGCAT" "$LATEST_LOGCAT" --window "$WINDOW_DUMP"
```

Use one private guest with UID-bearing threadtime logs from the system
server fork onward. Include every rotated segment, oldest first. Supply a
single final `dumpsys window -a` from the same observation. The full check
requires an unlocked user 0, finished BOOT_COMPLETED broadcast, bound
processes, matching activity and task, a fully awake display and visible
drawn windows for both StatusBar and the focused QuickstepLauncher.
Missing evidence, a launcher crash or a sleeping display fails the check.

Both earlier runs without the XML failed on launcher crashes. With the
feature installed in a fresh VM, the same system_server main thread
started AppWidgetService and finished the step in 275 ms. This passes
the service-only check. The same run reached sys.boot_completed=1
and finished SystemUI StartServices in 431.483 s. After user unlock
the system requested QuickstepLauncher, then stopped the activity.
The window dump showed mSleeping=true and mCurrentFocus=null.
Run `check_launch.py "$CONSOLE" "$OLDER_LOGCAT" "$LOGCAT" --search-widget`
for this fresh user 0 regression. It checks system_server binding of the
QuickSearchBox provider and its subsequent attachment by the original
Launcher3 main thread. Both old crashes failed this check. The new guest
passed, then the window observation still showed no active home screen.
The top-resumed callbacks were only 27 ms apart. They do not measure
screen visibility. Full launcher verification remains pending.

A second guest passed the same widget test. A verified 3600000 ms
screen timeout and a single wake request kept the display fully on
during the first window samples. Both draw-complete flags were true.
The only sleep token was keyguard. The focused app was QuickstepLauncher,
but the focused window belonged to NotificationShade. Later, power
management logged an activity timeout of 10000 ms from WindowManager
and switched off the screen despite the longer system setting. Compare
mCurrentFocus and mFocusedApp in the same dump before starting another
activity. Neither the wake response nor the widget alone proves focus.

In two disposable guests with no lock credential, a single dismissal
request reached the SystemUI main thread after 112.085 s and 96.274 s.
PowerManager began sleeping after 108.458 s and 98.716 s respectively.
Measure the interval from the shell log immediately before the request
to the SystemUI invocation and the timeout, using the same ordered logs
as the launcher test. The diagnostic expects the exact VM marker and
the observed one-hour system and ten-second window limits.

```sh
python3 polaroid/check_launch.py "$console" "$logcat" --dismiss-timing
```

These are guest wall-clock intervals. Invocation does not prove that the
lock screen disappeared. Keep the full window test for acceptance.

With the disposable VM kept awake while powered, a separate race was
visible. The main SystemUI thread reported that the primary bouncer
delegate was missing 36.159 s after the shell request. Its initial
OFF → LOCKSCREEN transition finished at 61.590 s. The display was on
but NotificationShade retained focus. Check this sequence separately.

```sh
python3 polaroid/check_launch.py "$console" "$logcat" --dismiss-startup
```

For a fresh disposable VM, wait for the completed lock screen transition
before the single request. Recheck that the screen is on, both draw
callbacks completed, the only user is unlocked and has no credential,
and the only sleep token belongs to keyguard. Never apply the VM fixture
to the tablet. Keep the fixture in its own init file so replacing the
audio test cannot silently remove the post-boot check.

The patched Launcher3 reached a focused desktop after wakeup. Capture
the window dump and matching logcat together before opening another app.

```sh
python3 -B polaroid/check_launch.py "$console" "$older_logcat" "$logcat" --resumed-window "$window"
```

This diagnostic requires the stopped home task, a posted BOOT_COMPLETED
broadcast, a completed LOCKSCREEN to GONE transition in SystemUI, the
same activity resuming and gaining top state, and both drawn surfaces.
The next snapshot, after the web probe took over, correctly failed with
the old window dump. The stricter --window mode remains unchanged. The
desktop snapshot lacked the finished broadcast and the Launcher3 launch
time event. It does not certify the full cold-start sequence.

In another boot Android resumed Launcher3 **during** the lock screen
animation. The same task received wm_resume_activity, resumed and gained
top state 18.7 s before SystemUI reported LOCKSCREEN to GONE. It retained
top state until the user 0 broadcast finished. The subsequent window
capture showed a focused Launcher3 and a drawn status bar. All nine
snapshot checksums matched. That guest also passed DHCP and echo. Use
the following diagnostic only with a window capture taken after the
broadcast. It requires this event order and cannot supply the missing
cold launch time.

```sh
python3 -B polaroid/check_launch.py "$console" "$older_logcat" "$logcat" --retained-window "$window"
```

After that snapshot, the 1 GiB guest with 512 MiB zRAM started the
WebView probe before broadcast delivery finished. The low memory killer
reported a breached minimum watermark even after a kill and terminated
the Launcher3 process (oom_score_adj 100, RSS 197164 KiB, anonymous RSS
101084 KiB, swap 28448 KiB). Zygote reported signal 9. This differs from
the previous Java exception. WebView reached DOM_OK, system_server
finished processing BOOT_COMPLETED and then the pixel check failed.
The launch-time event for the web probe cannot substitute for home.

Compare a fresh run that waits for the user 0 broadcast before requesting
the page with an otherwise identical run using 768 MiB zRAM. Verify the
actual event order and swap size in the logs. Keep LMKD active and never
use eMMC for the test. The larger swap limit changes the maximum logical
capacity of compressed RAM. It does not add physical memory.

To compare those runs, collect the console and chronological UID logcat
through the return to home.

```sh
python3 -B polaroid/check_webview_memory.py "$console" "$older_logcat" "$logcat"
```

This separate diagnostic rejects a premature probe, additional swap
devices, a replaced launcher, missing pixel evidence and a missing
return to top state. On the original failure it matched the LMKD victim
and ActivityManager death to the original Launcher3 PID. A return to top
state alone does not establish a visible window.

Two post-broadcast boots passed this check with 1 GiB RAM. With 768 MiB
zRAM, PixelCopy matched the page after 30 mismatches. A later 512 MiB
run with the diagnostic APK skipped 29 unfocused checks, read eight
uniform samples and then matched all four tiles. It never needed the
fallback Canvas diagnostic. The same Launcher3 process resumed in both
runs. The window snapshot in the latter run was taken **before** the
probe. Earlier 512 MiB runs exhausted the retry budget. These trials do
not establish a benefit from enlarging zRAM or prove browser stability.

### Launcher3 icon shadow on ARM

Four single-core Android 17 runs with two experimental DRM
composer builds stopped before the WebView test. In each Launcher3 process
HWUI logged image reader status -30001 (no buffer available), then
QuickstepLauncher failed in GraphicsUtils.generateIconShape at line 206.
The JNI hardware bitmap path returns null after a failed image acquisition.
This sequence does not establish why the buffer was missing.
All four used the non-render kernel and allocator. Keep them separate
from the earlier VP9 comparison that used the virtual render node.
For a matched fence test use the [render kernel and allocator](#isolated-lvds-render-node-experiment)
together and verify the kernel announcement. The app-only control
keeps the original non-render pair to reproduce the failure.

Run the Kotlin check on the unmodified Android 17 r1 sources. It applies
the change in a temporary directory, extracts the shadow drawing code and
simulates success, a null image and success again. Apply the patch in a
private build tree alongside the taskbar change below.

```sh
python3 -B polaroid/android/launcher/check_shadow.py "$AOSP"
git -C "$PRIVATE_AOSP/frameworks/libs/systemui" apply --check "$PWD/polaroid/android/launcher/icon-shadow.patch"
git -C "$PRIVATE_AOSP/frameworks/libs/systemui" apply "$PWD/polaroid/android/launcher/icon-shadow.patch"
```

Rebuild Launcher3QuickStep with the same signing configuration and
regenerate the corresponding ARM odex and vdex against the target boot
classpath. Keep this package separate from the pinned `--vm-launcher`
fixture. The fallback redraws just the path shadow on an ARGB_8888 bitmap
if hardware rendering returns null. A general software replay could try
to draw a hardware bitmap on a software canvas. The test does not check
visual quality, other uses of HWUI or a full Android boot.

In the single-core non-render control, the rebuilt QuickstepLauncher
logged two more -30001 errors and reached the top-resumed callback
in the same process without the generateIconShape exception. After
further image reader failures HWUI aborted that process with
`drawRenderNode called on a context with no surface!`. This run
did not pass desktop stability or video playback checks.

### Launcher3 crash after taskbar teardown

In a standalone WebView trial, Launcher3 removed the taskbar when the
navigation bar was disabled. A queued bubble update then notified the
recents button listener. TaskbarNavButtonController dereferenced its
cleared controllers at line 289. The crash occurred in the launcher
process, separately from the page test.

For Android 17 r1, test the fix on a temporary source copy, then apply
it in the private Launcher3 build tree before rebuilding Launcher3QuickStep.
Run from the fork root with absolute paths and an unmodified AOSP checkout.

```sh
python3 -B polaroid/android/launcher/check_lifecycle.py "$AOSP"
git -C "$PRIVATE_AOSP/packages/apps/Launcher3" apply --check "$PWD/polaroid/android/launcher/bubble-lifecycle.patch"
git -C "$PRIVATE_AOSP/packages/apps/Launcher3" apply "$PWD/polaroid/android/launcher/bubble-lifecycle.patch"
```

The patch checks the originating listener on the taskbar UI thread for
both immediate and background updates. A replacement registration on
the same controller invalidates already queued work from the old listener.
Four host cases reproduced stale deliveries before the patch and rejected
them afterward while preserving active deliveries. The full class compiled
with javac. Rebuild the APK and matching ART artifacts together. A fresh
guest must still pass the launcher window check.

### Intermittent SystemUI startup failure under emulation

In one fresh VM, CustomizationProvider failed while Dagger was obtaining
the WMShell main Choreographer. SystemUI crashed and restarted. The
replacement process completed StartServices in 238.975 s. Count this as
a failed clean boot even when later Wi-Fi tests pass.

The AOSP 17 provider uses ShellExecutor.executeBlocking. The default
implementation ignores a false result from CountDownLatch.await after
two seconds and can return before the worker sets the Choreographer.
A host test reproduced a null return on a stalled queue. The original
guest failure is consistent with that race. Its exact queue delay is unknown.

Test before applying, from this repo, using a dedicated VM source tree.
Keep the tablet checkout unchanged. The test compiles AOSP ShellExecutor
and both versions of the provider method with a simulated executor
and Choreographer. It takes about 35 seconds.

```sh
(
    set -e
    patch="$PWD/polaroid/android/wmshell/wmshell-vm.patch"
    python3 -B polaroid/android/wmshell/check_wmshell.py "$AOSP"
    cd "$AOSP/frameworks/base"
    echo "6cd0aaa2f997c8642efbdce5aaf1bdc214e8ff3e225e0dfd7655ec165090a979  libs/WindowManager/Shell/src/com/android/wm/shell/dagger/WMShellConcurrencyModule.java" | sha256sum -c -
    git apply --unidiff-zero --check "$patch"
    git apply --unidiff-zero "$patch"
)
```

Only this provider waits up to 30 s on a single FutureTask. It propagates
worker failures, restores interruption and cancels pending work on timeout.
Same-thread execution and a 2.5 s delay both passed. The timeout test
failed explicitly at 30 s as intended. Two fresh ARM guests with the
rebuilt SystemUI APK, ODEX and VDEX passed the uninterrupted SystemUI
check. StartServices completed in 261.759 s and 162.278 s respectively.
This is a small sample under different host loads. It does not rule
out another delayed start.

### Optional shared WM Shell thread in the VM

In a fresh viewport guest, SystemUI died before launching WebView.
The installed APK matched the original SystemUI build byte for byte.
Using its matching R8 map, SystemUIInitializer.init at position 122
resolved to setupWmComponent line 167. This is the RuntimeException
after the five-second runWithScissors wait for WMComponent construction.
It is distinct from the Choreographer case above.

Test the existing main-thread path on a separate VM checkout with the
same SettingsLib change as the control. From this repository run

```sh
git -C "$PRIVATE_AOSP/frameworks/base" apply --check "$PWD/polaroid/android/systemui/shared-shell.patch"
git -C "$PRIVATE_AOSP/frameworks/base" apply "$PWD/polaroid/android/systemui/shared-shell.patch"
```

Rebuild SystemUI and use `--vm-systemui` as described below. Compare
`aapt2 dump resources` on both APKs. Only config_enableShellMainThread
changed from true to false in the trial. R8 also regenerated the three
DEX files, so retain the matching mapping and regenerate ARM ODEX/VDEX.
Only these two ART files and SystemUI.apk changed in the private image.
The ARM checks and all 152 desktop boot classpath checks passed.
After startup sample `ps -AT -o PID,TID,CMD` for the original SystemUI
PID. Look for wmshell.anim and FinalizerDaemon with no wmshell.main.
Recheck process survival and Launcher3 focus. Sharing the main looper
can increase UI contention. Keep this experiment outside the product.

In the first shared-thread run the original SystemUI process had
FinalizerDaemon and wmshell.anim without a separate wmshell.main.
The early and final Launcher3 samples, boot broadcast, brightness,
USB and audio continuity through the first Canvas frame passed.
One run does not establish a stability improvement.

A separate four-core video callback run completed both launcher checks
and then reported a NotificationShade focus ANR (250003 ms). The
SystemUI trace had begun before the wake confirmation. Its main thread
was in HardwareRenderer.nSyncAndDrawFrame. The RenderThread PC resolved
with the matching Gallium build ID to the RGBA8 float packer. This is
one sample, not a time profile. The WebView trial timed out without a
frame callback.

For Android 17 minigbm the original Mapper5 getReservedRegion collected
the address and size but returned success without assigning the outputs.
The two-line mapper patch above fixes both assignments. Retest after
building the patched mapper library. Use a matching VM gralloc library.

```sh
python3 -B polaroid/ram/mapper_render.py --aosp "$AOSP" --product "$PRODUCT_OUT" \
    --kernel "$VM_BUILD/arch/arm/boot/zImage" --metadata --require-reserved \
    --driver "$PRODUCT_OUT/system/vendor/lib/libminigbm_gralloc.so" \
    --mapper "$PRODUCT_OUT/system/vendor/lib/hw/mapper.minigbm.so"
```

The original mapper failed the strict reserved-region check. With the
patch, both DMA heap and memfd metadata passed. The producer checked
the client's sRGB update and all 64 bytes written for the 1×1 case.
The 1024×600 buffer requested zero client bytes. The one-descriptor
control still passed. These checks use the allocator descriptor directly
and do not exercise Android Binder or display presentation.

### Power service startup

In the integrated EGL guest, ZygoteInit completed and system_server
finished StartPackageManagerService. BatteryService received a Health
update. HintManagerService then dereferenced missing Power HAL support
information and system_server crashed. The launcher remains unverified.

The shared Android product now includes android.hardware.power-service.example.
This AOSP implementation supplies AIDL IPower V7 with its own VINTF
fragment and init service. In the new guest its process started and
found IPower/default in the device manifest. The old power.default library cannot supply
that Binder interface. The reference service does not tune RK3126 clocks,
thermals or power consumption.

The first ActivityManagerStartApps run reached the example power HAL
but ftruncate on memfd:MessageQueue failed with a tmpfs write denial.
The vendor power.te file labels this HAL's own shared memory and lets
system_server receive the read/write descriptor. It grants no generic
tmpfs access. Add `--power-queue` to audit_image.py to check the installed
vendor CIL. Both policy variants passed neverallow checks. The new VM
image passed this check and the previous one failed it. Check the
runtime separately with `check_framework_boot.py --power-queue` and
the console and rotated logcat inputs below. Use the same image for
the CIL and boot checks. The option requires a slow Binder call logged
by the current system_server. A fast call can leave no sample.

Two enforcing ARM boots with the checked policy logged IHintManager
transaction 4 (getSessionChannel) with an 8-byte reply and no observed
queue errors. The previous failing boot had an 844-byte reply, failed
ftruncate and mmap, and a client initialization error. Reply size is
consistent with the nullable fallback, not proof of a usable queue.
HintManagerService rejects the example queue's integrated event flag
independently of SELinux. The reference HAL cannot tune RK3126 power.

To check a new VM boot, supply logcat
files with UID, PID and TID, oldest first, covering the entire startup.

```sh
python3 -B polaroid/check_framework_boot.py "$CONSOLE" "$OLDER_LOGCAT" "$LOGCAT"
```

The check requires a single Zygote and Power HAL launch, the forked
system_server's IPower and IHealth lookups and ordered completion of
package manager, battery, hint and role services. A failed constructor
can still log a timing entry. Reaching RoleManager tests progress past
the previous crash. Verify boot completion and the launcher separately.

In the first diagnostic image with the reference service, the same
system_server completed StartHintManager (65 ms), StartRoleManagerService
(61 ms), input and window setup, and MakeDisplayReady. ART started its
first-boot batch for 97 packages. Add `--first-boot` to the command above
to require these additional milestones and a worker reporting at least
one performed ARMv7 primary ABI verification. This requires fresh data.
Skipped packages alone do not satisfy the check. The package count is
specific to this image. The test does not require the entire batch to finish.

To require the whole batch, use `--complete-batch` with the same
chronological logs. The check matches distinct package names to the
announced count, rejects duplicate containers and unexpected results,
then requires subsequent metrics and trim scheduling timings. In the
reference guest UpdatePackagesIfNeeded took 327,894 ms. ART verified
21 packages and skipped 76, including a package without dex code.
This does not prove that the apps launch or that storage maintenance
finished. LockSettingsService subsequently completed in 256,132 ms
and the trace reached StartDevicePolicyManager during SD maintenance.

The full image audit checks the Power executable label, V7 NDK library,
init service and AIDL manifest fragment. The standalone power audit
accepted the diagnostic image and rejected its predecessor without IPower.

### Stable Mapper 5 on ARMv7

For an independent import after legacy gralloc unregisters the buffer,
add `--mapper5` to the build_minigbm_probe.py command above and use a
fresh GRALLOC_OUT for all three commands. The product build must have
generated the allocator V2 NDK and mapper 4.0 HIDL headers. The guest
detects mapper.minigbm.so in that directory and requires three additional
success markers. Omitting the flag retains the legacy-only test.

On QEMU, minigbm's Mapper.cpp loaded through AIMapper_loadIMapper and
imported each handle. AOSP's standard metadata decoders returned the same
dimensions, pixel stride, DRM format, modifier, plane offsets and byte
strides as the test inputs and Mesa. Mapper rejected a region one pixel
too wide, then locked the valid region. The CPU read back all RGBA pixels
and both NV12 luma images before unlock and free. The earlier DMA-BUF
checks cover chroma.

This test links the client into the mapper library and shares the driver
from the test gralloc HAL. Product Soong linkage, service discovery and
exchange with the AIDL allocator across processes still require a system
boot.

### ARM allocator V3 over Binder

Choose a new output path outside the source trees. This needs the
product's host aidl tool, hardware.common V2 NDK headers, graphics.common
V7 and the HIDL headers above. It generates allocator V3 bindings from
the frozen AOSP definitions in the private output directory.

```sh
python3 -B polaroid/android/build_minigbm_probe.py "$AOSP" "$MESA_OUT" "$ALLOC_OUT" \
    --gralloc-product "$PROD" --allocator
python3 -B polaroid/ram/bionic_smoke.py "$AOSP" "$GPU_BUILD/arch/arm/boot/zImage" \
    --product "$PROD" --first-stage --display "$GPU_BUILD" --dma-heap \
    --mesa "$MESA_PACKAGE" --minigbm "$ALLOC_OUT" --gralloc --allocator
```

For a separate AVC buffer check, append `--yv12` to **both** commands
and build in a fresh ALLOC_OUT. Both commands require `--allocator`.
The original invocation still works without the new option. Running
the extended check with an older probe fails because it lacks the
YV12 result marker. This standalone Binder test uses the standard
allocator, independently of the patched VKMS render client above.

The two allocations exercise the decoder's initial geometry and the
geometry after reading the sequence parameter set. Both passed with
three planes in Y/V/U order after the allocator process exited. The
test checks every byte after unlocking and locking again. It rejects
swapped chroma, overlapping planes and incorrect stride.

| Buffer | Strides Y/V/U | Offsets Y/V/U | End of U in bytes |
| --- | --- | --- | --- |
| 384×240 | 384/192/192 | 0/92160/115200 | 138240 |
| 384×192 | 384/192/192 | 0/73728/92160 | 110592 |

The allocator variant includes Mapper 5. In the 512 MiB QEMU guest a
separate process runs minigbm's Allocator.cpp as the context object on
the guest's private Binder device. The client requires a remote proxy,
checks the interface version, hash and mapper suffix, queries support,
then requests a 1024×600 RGBA buffer via allocate2. The producer exits
before legacy gralloc writes the pattern. Mesa and Mapper 5 read the
imported image and VKMS displays the shared buffer. The two NV12 tests
still allocate locally.

The guest uses a test entry point in place of production service
registration. This exercises the kernel Binder transaction and descriptor
transfer. Android init startup, servicemanager discovery, production
linker namespaces, SELinux, composer and SurfaceFlinger remain unverified
as a group. Never run this context manager on a live Android system.

### Atomic display updates and fences

Rebuild the gralloc probe in a new directory. Add `--atomic` to the
bionic_smoke.py command above to exercise the ARM libdrm built with Mesa.
The flag also works with the legacy-only gralloc test.

The Android 17 DRM composer requires atomic KMS and the CRTC OUT_FENCE_PTR
property (external/drm_hwcomposer/drm/DrmDevice.cpp and DrmCrtc.cpp).
The Linux 7.3.9 Rockchip DRM driver advertises DRIVER_ATOMIC. In
rockchip_vop_reg.c the RK3126 primary plane uses rk3036_win0_data with
ABGR8888 and NV12 support. The second plane is a cursor. Do not assume a
second independent video overlay.

On VKMS the test selects an ABGR8888 primary plane, rejects a source
rectangle one pixel too wide and checks that a successful test-only
commit leaves the current framebuffer in place. It then applies the
compiled panel timings and displays the RGBA buffer from Binder. The
test passes its completed output fence to the next nonblocking flip as
IN_FENCE_FD. Both sync files must report success and each framebuffer
ID must become active. These checks cover DRM operations from a custom
client. Android's composer process, physical VOP and panel remain untested.

### H.264 on ARMv7

Use the [video kernel build](../kernel/README.md#video-codec-build), the
Mesa sysroot and the allocator probe built above. AVC_OUT is a new, separate
private directory. The decoder uses CMake, AOSP Clang and Bionic. Install
FFmpeg on the host for the independent pixel comparison.

```sh
polaroid/android/build_avc_probe.sh "$AOSP" "$MESA_OUT" "$AVC_OUT"
python3 -B polaroid/ram/bionic_smoke.py "$AOSP" "$VIDEO_BUILD/arch/arm/boot/zImage" \
    --product "$PROD" --first-stage --display "$VIDEO_BUILD" --dma-heap \
    --mesa "$MESA_PACKAGE" --minigbm "$ALLOC_OUT" --gralloc --allocator --atomic \
    --video "$VIDEO_BUILD" --avc "$AVC_OUT"
```

Two independent paths passed on the 512 MiB ARMv7 guest.

* **Software decode.** AOSP external/libavc (used by libcodec2_soft_avcdec)
  decoded a generated 640×480 Baseline IDR directly into a minigbm NV12
  mapping. After unlock and relock the client checked every Y, Cb and Cr
  sample. The host FFmpeg test decoded the same stream independently.
  A single I_PCM slice exceeded the intermediate buffer in
  external/libavc/decoder/ih264d_api.c and lost pixels near the last row
  despite a successful return. Three slices keep each NAL within the
  460,800-byte frame buffer minus eight bytes of lookahead.
* **Stateless request transport.** The Bionic client sent the IDR slices
  with separate SPS, PPS, scaling matrices and decode parameters using
  the frame-based Annex B mode required by Hantro. VISL completed the
  request and returned a timestamped NV12 test pattern in a system-heap
  DMA-BUF. Both planes were readable after closing the device. VISL
  generates its own pattern and does not decode the stream.

Android 17 r1 external/v4l2_codec2/README.md specifies stateful decoding.
Its V4L2Decoder.cpp expects source-change events. Recognizing H264_SLICE
in V4L2Device.cpp alone does not provide the request submission and
reference-picture management required by Hantro. Keep software playback
available while implementing a stateless Codec2 path. These tests do
not establish MediaCodec service operation, real-time performance,
multi-frame playback, hardware acceleration or YouTube compatibility.

### ARMv7 software decode into NV12 across 32 pictures

Rebuild the AVC probe as above. Append `--avc-chain --video-chain` to
the H.264 command to run the software and VISL paths in the same boot.
Use the matching atomic gralloc and allocator build. The older allocator
without atomic presentation lacks the `atomic_present` symbol. The
original single-picture command works with either AVC probe. Only the
new probe exports `avc_chain_ready` required for `--avc-chain`.

One libavc instance decoded an IDR and 31 dependent pictures into one
reused 640×480 gralloc allocation in the 512 MiB ARMv7 VM. Each decode
consumed the complete input, produced a frame and returned the expected
timestamp. After releasing the write lock the client reacquired a read
lock and checked all 460,800 NV12 bytes, allowing separate Y and UV
addresses. The 40 ms timestamp spacing is synthetic. No playback rate
or physical display output was measured.

The following test boots twice. The second stream changes one luma sample
in the last I_PCM block. The pixel comparison caught it after decoding.

```sh
AVC_AOSP="$AOSP" AVC_PRODUCT="$PROD" AVC_BUILD="$VIDEO_BUILD" \
AVC_MESA="$MESA_PACKAGE" AVC_ALLOC="$ALLOC_OUT" AVC_PROBE="$AVC_OUT" \
PYTHONPATH=polaroid python3 -B -m unittest test_avc_chain
```

### Early DropBox reports in the disposable VM

Before publication of the Android DropBox diagnostic service, a missing
CPU frequency policy caused CpuMonitorService to report a WTF. During
the attempt to record it, SystemServiceRegistry reported another WTF
because the DropBox binder did not yet exist. There were 366 such reports
on the ARM VM and 422 with the tablet kernel in QEMU. Both runs advanced
past DropBox startup and display initialization. This is a startup cost.
The data does not show a permanent block or explain physical CPU scaling.

An optional experiment for a private VM source copy checks for the binder
before asking for the service wrapper, only for early WTF reports. It
keeps the original event and statistics logging. Run the host control
from the repository root. It applies the patch to a temporary copy,
compiles both lookup paths with Java test doubles and tests unavailable,
published, exception and system-ready cases.

```sh
python3 -B polaroid/android/dropbox/check_dropbox.py "$AOSP"
git -C "$VM_SOURCE/frameworks/base" apply --check "$PWD/polaroid/android/dropbox/early-dropbox.patch"
```

For a separate experiment, apply the same patch without `--check` to
the disposable source copy and rebuild services and the VM image
together. Compare startup logs from the same kernel profile with and
without the change. Verify that the initial CPU warning is still visible
and no repeated missing DropBox reports occur before service publication.
The patch is not applied by default. In the tablet product built with
both the DropBox and Launcher3 patches, a dual-core ARM guest using the
virtual display, OP-TEE, diagnostic KeyMint and preoptimized APEX APKs
reported the original CPU error and one corresponding am_wtf event.
SystemServiceManager then started DropBoxManagerService. No missing
DropBox report appeared through ActivityManager readiness at 332796 ms.
This checks startup logging. The guest still lacked CPU frequency stats
and reported other missing services. It does not measure a speedup.

A negative control with the earlier product, the same ARM kernel, two
virtual CPUs, OP-TEE and preverified APEX APKs reached ActivityManager
readiness at 565602 ms. The same check rejected 303 missing DropBox
`am_wtf` events from that system_server. The patched guest had zero.
The two builds differ in other changes too, and both guests reported
delayed RCU timer wakeups. Serial input preceded resumed progress in
each run. Neither run establishes unattended boot timing.

To repeat, add `--verify-dropbox` to a `tee_image.py` run with
`--vm-graphics`. This selects the additional serial log tags and implies
`--ams-ready`. The check requires the CPU warning in the same system_server
process. Do not select this fixture on a guest with working CPU statistics.

### Display mode lookup before UserManager startup

The same guest reported two user service errors while configuring the first
logical display. DisplayManagerService started before UserManagerService.
For the system user, Android 17 UserManager.getUserSerialNumber already
returns USER_SERIAL_SYSTEM without contacting Binder. The optional patch
uses that value directly in the preferred display mode lookup. It keeps
the existing query and fallback for other users.

```sh
python3 -B polaroid/android/display/check_user.py "$AOSP"
git -C "$VM_SOURCE/frameworks/base" apply --check "$PWD/polaroid/android/display/early-user.patch"
```

The host check extracts both lookup paths, compiles them and compares
serial numbers and lookup counts for the system user, a secondary user,
an invalid user and a switch back, with and without a published service.
For a guest comparison, apply the patch without `--check` to a private
source copy and rebuild the framework and system image. Check the
`--verify-dropbox` console separately for the two missing user service
messages and confirm VKMS frames at 1024×600. That guest check is pending.

### Physical ARMv7 software decode under Android 5.1.1

Build libavcdec.a with build_avc_probe.sh above. The separate executable
links this AOSP 17 archive against API 22 libc, liblog and zlib stubs from
the product Soong NDK sysroot. The stock OS supplies the shared libraries.
This keeps the stock kernel independent of the newer static Bionic runtime.
The executable accepts no media files. The host generates its input with
FFmpeg and libx264. Use a fresh private destination for each build.

```sh
python3 -B polaroid/android/build_stock_avc.py "$AOSP" "$AOSP/out-mid4x10" "$AVC_OUT" "$NEW_DIRECTORY" --motion 720p --cores 3
AVC_AOSP="$AOSP" AVC_OUT="$AOSP/out-mid4x10" AVC_LIB="$AVC_OUT" AVC_PRODUCT="$PRODUCT" AVC_KERNEL="$VIRT_ZIMAGE" \
  python3 -B -m unittest discover -s polaroid -p test_stock_avc.py -v
```

The commands build and run diskless QEMU tests only. For the physical
measurements the shell ran each readback-verified binary from private
tmpfs at UID 2000, then removed it. The Android 5.1.1 linker warned about
unsupported ELF flags and unused version entries. All runs exited 0.
The default build checked all 368,640 I420 bytes of four 320x192 frames
against the same quadrants as the framework test below.

With `--motion 360p` or `--motion 720p`, the decoder processes 60 frames
of testsrc2 at 30 fps, Baseline, one IDR followed by 59 P pictures. Each
output must match the corresponding FFmpeg I420 CRC32. Timings use the
monotonic clock. The decode column sums individual decoder calls and
excludes CRC checks. Total includes checks but excludes process and
decoder setup. The first 360p measurements recorded total time only.

| Physical RK3126 input | Requested cores | Decode (ms) | Total (ms) |
| --- | --- | --- | --- |
| 640x360 | 1 | unmeasured | 654.463, 654.720, 654.375 |
| 1280x720 | 1 | 2014.912, 2017.631 | 2424.356, 2425.904 |
| 1280x720 | 3 | 1329.986, 1308.520 | 1738.990, 1717.584 |

The CPU policy ceiling was 816 MHz before and after the 720p comparison.
The core setting requests decoder parallelism without pinning threads.
These short CPU tests exclude MediaCodec, the VPU, presentation, audio,
streaming, sustained thermal load and application overhead. They do not
establish real-time playback in Chrome or YouTube.

#### Scaling for the physical panel

Add `--panel` or `--nv12` to the motion build above. Both use the same
60 picture clip as the corresponding I420 test. Use a new directory for
each variant. The stock RK3126 ran these probes at UID 2000, from tmpfs,
with three cores requested. The decoder and renderer run sequentially.
The timing columns exclude frame verification and initialization.

| Input | Output in RAM | Decode ms | Scale and convert ms | Total ms | Frames above 33.33 ms |
| --- | --- | --- | --- | --- | --- |
| 640x360 | XRGB8888 | 378.903 | 1060.749 | 1439.652 | 1 of 60 |
| 1280x720 | XRGB8888 | 1287.777 | 1558.433 | 2846.210 | 60 of 60 |
| 1280x720 | NV12 | 1261.355 | omitted | 1261.355 | unmeasured |

The panel mode uses the product libyuv archive to bilinearly scale I420
to 1024x576 and convert BT.601 to a centered XRGB8888 image. Each frame
passed an I420 CRC against FFmpeg, 187 scalar RGB samples including the
corners (tolerance six per channel) and a check of both 12-row black bars.
Direct NV12 output matched the FFmpeg NV12 CRC on all 60 frames.

The CPU path misses a 30 fps target at 720p even before presentation.
For fullscreen video, test the primary VOP plane with linear NV12
and hardware scaling next. The RK3126 driver uses rk3036_win0_data
with rk3036_win0_scl. Hardware plane acceptance, letterboxing, buffer
import and scanout remain unverified. No display registers were accessed.

### Stock Rockchip hardware decode on the physical tablet

This diagnostic targets only the checked 5.1.1 build. The host command
builds a standalone ARMv7 client with four embedded synthetic pictures.
It does not connect to a device. Use a fresh private output directory.

```sh
python3 -B polaroid/android/build_stock_omx.py "$AOSP" "$AOSP/out-mid4x10" "$NEW_DIRECTORY" --binder-pool
AVC_AOSP="$AOSP" AVC_OUT="$AOSP/out-mid4x10" python3 -B -m unittest discover -s polaroid -p test_stock_omx.py -v
```

The client explicitly requests OMX.rk.video_decoder.avc over MediaCodec
API 22. It has no software fallback. The NDK-only control without
`--binder-pool` hit the 20 second alarm without decoder interrupts.
The standalone process needs Binder callback threads. The option adds
a small platform C++ bridge built with AOSP 17 headers. Its three C++
imports were checked against stock libbinder and libutils. This private
platform ABI is specific to this experiment. Keep it out of the port.

On stock, the readback-verified client ran from temporary /dev tmpfs at
UID 2000. It verified all 245,760 luma bytes of four 320x192 H.264 frames,
their presentation timestamps and end of stream. Across the successful
run, vpu_service IRQ 39 (decoder SPI 7) rose from 0 to 4. Encoder IRQ 38
and VPU MMU IRQ 99 stayed at zero. The decoder count remained at 4 after
cleanup. Media service remained running. The check did not validate
chroma, frame presentation or the Android 17 Hantro driver. System services
can load stock libraries from storage, so avoid running during recovery
or while the device reports I/O errors.

### One reference frame for stock OMX and the Hantro lab kernel

Use two new private output directories. The API 22 executable targets
the stock OS. The API 37 executable requires the separate RK3126 lab
kernel and Android runtime. Neither build installs anything.

```sh
PRODUCT="$AOSP/out-mid4x10/target/product/mid4x10"
python3 -B polaroid/android/build_stock_omx.py "$AOSP" "$AOSP/out-mid4x10" "$NEW_STOCK" --binder-pool --hantro-idr
python3 -B polaroid/android/build_hantro_probe.py "$AOSP" "$PRODUCT" "$NEW_LAB"
AVC_AOSP="$AOSP" AVC_PRODUCT="$PRODUCT" AVC_KERNEL="$VIRT_ZIMAGE" python3 -B -m unittest discover -s polaroid -p test_hantro_probe.py -v
```

Both ARM binaries contained the same 463,228-byte Annex B IDR with
three slices. OMX uses separate SPS and PPS buffers. Hantro receives
the corresponding stateless controls. FFmpeg independently decoded the
reference. On the physical tablet the stock OMX probe ran once from
tmpfs, verified all 460,800 YUV bytes at 640x480, the timestamp and EOS,
then exited successfully. Decoder IRQ 39 advanced from 8 to 9, with
encoder and MMU counts unchanged at zero. The temporary file was removed.
This test did not present a frame on the panel.

For the combined stock decoder and Mali-400 test, build in a fresh directory:

```sh
python3 -B polaroid/android/build_stock_omx.py "$AOSP" "$OUT" "$NEW_GLES_LAB" --binder-pool --hantro-idr --gles
```

Here `OUT` is the AOSP output root. The optional GLES path copies the verified
visible frame before releasing MediaCodec and uploads Y, U and V as separate
textures. A GLES 2 shader converts limited-range YUV to RGB and scales to
800×600 with nearest-neighbour sampling. On the physical tablet running
Android 5.1.1, all 614,400 pixels in the 1024×600 offscreen buffer passed
(±2 levels per RGB channel, exact alpha and black 112-pixel side bars).
Decoder IRQ 39 advanced from 9 to 10 and Mali GP and PP each advanced once.
Both MMU counters stayed at zero. The temporary executable was removed.
This measures correctness for a single copied frame. Streaming, zero-copy
presentation, the panel and Android 17 drivers remain untested by this probe.

The lab client matches the platform bus and controller, follows the sole
media interface by device number and checks the V4L2 driver and card.
Linux 7.3.9 Hantro reserves 76,832 additional bytes for motion vectors
even for this Baseline frame. Check the full 537,632-byte capture length
but compare only the visible NV12 data. QEMU VISL accepted that allocation
and returned its own 460,800-byte pattern, which failed the pixel comparison
as expected. In a separate diskless VM the API 37 client rejected the
missing controller. Physical Hantro DMA and decoding remain untested.
Keep the lab tree out of boot images pending independent recovery and
validation of the board IOMMU.

### Two consecutive H.264 requests

Both commands default to the original single IDR when the last flag is
omitted. Use a fresh private destination and a matching kernel and module
build for the simulated run.

```sh
python3 -B polaroid/android/build_hantro_probe.py "$AOSP" "$PRODUCT" "$NEW_PAIR_LAB" --pair
python3 -B polaroid/ram/bionic_smoke.py "$AOSP" "$BUILD/arch/arm/boot/zImage" --first-stage --product "$PRODUCT" --video "$BUILD" --video-pair
```

The pair uses one media request, MMAP input and DMA-BUF capture. Only
the first request starts streaming. After reinitialization the second
submission replaces the slice data and controls, changes idr_pic_id from
0 to 1 and advances the timestamp by 40 ms. The final buffer is read
after closing the decoder. QEMU VISL completed both submissions with
distinct timestamps and synthetic output. Both board binaries rejected
a VM without the board decoder.

FFmpeg decoded the two IDRs together. All 460,800 visible bytes differ
between frames. The board comparison rejects a stale Y, U or V sample
and ignores motion vector padding. A host ioctl test also rejects stale
timestamps, capture and output errors, short payloads and timeouts on
the second submission. Physical Hantro decoding and inter-frame
prediction remain unverified.

### H.264 reference picture

For a dependent picture use the following alternatives to the two-IDR
options. Both retain the default one-frame mode when no flag is given.

```sh
python3 -B polaroid/android/build_hantro_probe.py "$AOSP" "$PRODUCT" "$NEW_P_LAB" --predict
python3 -B polaroid/ram/bionic_smoke.py "$AOSP" "$BUILD/arch/arm/boot/zImage" --first-stage --product "$PRODUCT" --video "$BUILD" --video-predict
```

The client holds the first DMA-BUF in capture slot 0. The next request
references its timestamp in nanoseconds and writes slot 1 using a second
DMA-BUF. A returned slot mismatch fails the run. The 396-byte P picture
copies 1,199 macroblocks via P_Skip and replaces the last with I_PCM.
The board probe compares all visible NV12 samples after closing the
decoder. It must report `RK3126 Hantro H264 referenced P picture verified`.

The ARMv7 VISL run accepted both requests and returned the expected slots
and timestamps. VISL produces synthetic pixels. FFmpeg independently
decoded the same P slice against two different IDRs. In each case exactly
384 visible bytes changed from the reference. Host regressions cover
reference substitution, stale pixels and an incorrect capture slot.
The board binary rejected the VM without a physical controller.
Hardware reference lookup and Android Codec2 integration remain untested.

#### ARM driver reference lookup

With the matching unstripped Linux 7.3.9 lab build, run from the port root.

```sh
HANTRO_ARM_BUILD="$BUILD" PYTHONPATH=polaroid uv run --no-project --with unicorn python -B -m unittest test_hantro_queue
```

The test takes the first timestamp and second decoded picture buffer
table from the C request harness. It executes the linked ARM metadata
copy, Hantro lookup, videobuf2 search and DMA cookie access in Unicorn.
Queue objects and DMA addresses are synthetic. Structure offsets depend
on the lab configuration. Only the ready-list IRQ locks are stubbed.

The exact timestamp selected the reference address. A one-nanosecond
mismatch, different high word, missing timestamp flag, removed buffer
or inactive entry selected the current destination instead. This fallback
explains why successful submission alone cannot validate prediction.
The test does not execute the hardware or set up an IOMMU mapping.

### H.264 capture rotation

The optional chain starts with one IDR and follows it with 31 dependent
P pictures. Each replaces one more macroblock, moving left along the last
row. The client alternates two capture slots, retaining only the previous
picture. A single request is reused. The four-bit frame number wraps at
picture index 16 and the timestamp crosses one second at index 22.
The original single, pair and prediction modes remain available.

```sh
python3 -B polaroid/android/build_hantro_probe.py "$AOSP" "$PRODUCT" "$NEW_CHAIN_LAB" --chain
python3 -B polaroid/ram/bionic_smoke.py "$AOSP" "$BUILD/arch/arm/boot/zImage" --first-stage --product "$PRODUCT" --video "$BUILD" --video-chain
```

All four modes completed in VISL. For the chain, the linked ARM kernel
lookup above selected the preceding slot 31 times without using the
destination fallback. The host queue test rejects a wrong slot at wrap
and an incorrect seconds field. FFmpeg and the C comparator verified
all 32 NV12 pictures and rejected stale samples. The board client rejects
a VM without Hantro. These checks do not demonstrate hardware throughput.

### Framework AVC decoder on Android 17

In two ARM VM starts, mediaswcodec found the AIDL
`android.hardware.media.c2.IComponentStore/software` instance. The
framework tried to enumerate HIDL without hwservicemanager and reported
only `__ApexCodecs__`. The generator added just `audio/mp4a-latm` and
serialized 372 bytes. The software decoder XML alone is insufficient.
In AOSP 17, `frameworks/av/media/codec2/hal/common/HalSelection.cpp`
defaults to HIDL. Both Polaroid products now set
`media.c2.hal.selection=aidl` in vendor properties. Restage the device
directory before building. The change is independent of Denver.

Use FFmpeg with libx264 and a new private directory outside the source
and output trees. The explicit image check rejects an absent, duplicated
or conflicting selector. Older images remain inspectable without
`--codec2-aidl`.

```sh
python3 -B polaroid/audit_image.py "$VM_RAW" --variant vm --codec2-aidl
python3 -B polaroid/android/build_codec_probe.py "$AOSP" "$PROD" "$CODEC_OUT"
```

Include the generated MidCodecProbe.apk only in a fresh disposable VM
copy under /system/app/MidCodecProbe, with system_file labels, directory
mode 0755 and APK mode 0644. Use unshared ext4 blocks and recheck the
image after staging. From the VM shell after boot and user unlock, run
`cmd activity start --user 0 -n org.mid4x10.codecprobe/.Probe`.
Supply the host checker with private uid/threadtime logcat files in
chronological order, including events and main buffers.

```sh
python3 -B polaroid/check_codec_probe.py "$OLDER_LOG" "$NEWER_LOG"
```

FFmpeg reproduced all 368,640 YUV bytes of the synthetic 320×192
Baseline stream on the host. The app requires the software decoder
`c2.android.avc.decoder`, four frames with exact sample values on all
three planes, presentation timestamps from 1.0 to 1.3 seconds in
100 ms steps and end of stream. The checker associates the launch
and background decoder thread with a single app process. This tests
buffer output, independent of display, real-time playback and the VPU.
The private VM copy passed the selector check. At runtime the first
generator process looked up IComponentStore/software in the framework
VINTF manifest. Its worker announced software and __ApexCodecs__,
added AVC, HEVC, VP8, VP9 and AV1, then serialized 13,548 bytes and
exited successfully. Both previous logs failed the following check.
The size is an observation, not a threshold. The separate MediaCodec test
selected c2.android.avc.decoder but failed before the first frame.
Two attempts to queue codec-specific data reported error 14.
SELinux denied mediaswcodec read and write access to the app's
memfd:MessageQueue labelled appdomain_tmpfs. BufferPool reported
error 4. Keep enforcing mode when testing the basic linear pool.

In a separate disposable guest, setting debug.stagefright.c2-poolmask
to 262144 left the BufferQueue bit set and cleared the ION bit. Component
creation took 1.818 s. CCodec reported an allocation timeout and released
the decoder before configure. This run never reached pool selection.
For a slow QEMU control only, debug.stagefright.ccodec_timeout_mult=10
raises the 1500 ms allocation deadline to 15 s and extends other CCodec
deadlines as well. Leave both overrides out of the tablet product.
To verify the input path, require the probe process to log a single
successful BASIC_LINEAR selection between START and DECODER in addition
to the four matched frames and end of stream.

```sh
python3 -B polaroid/check_codec_probe.py --basic-input "$OLDER_LOG" "$NEWER_LOG"
```

```sh
python3 -B polaroid/check_codec_list.py "$CONSOLE" "$OLDER_LOG" "$NEWER_LOG"
```

With memfd_class enabled and the original pool settings, the app
obtained input pool 17 from allocator 16. The decoder reached its
first graphic block request without the earlier MessageQueue denials.
The VKMS minigbm allocator rejected YV12 (internal format 9997) with
CPU read/write usage 0x33 at 384×240. C2SoftAvcDec reported status
14 for fetchGraphicBlock. MediaCodec released the component and the
probe failed in the output phase. No frame passed. This differs from
error 14 on the input side. The separate retry with the 15 s deadline
stopped at the lock screen before launching the app and therefore
does not measure pool selection.

With the VKMS YV12 allocator fix, the Android 17 ARMv7 guest passed
both `check_codec_list.py` and `check_codec_probe.py`. The app ran after
the user 0 BOOT_COMPLETED broadcast finished and Launcher3 had focus.
CCodec used allocator 16, input pool 17 and output pool 1. The software
AVC decoder delivered all 368,640 visible YUV bytes and four expected
timestamps, followed by EOS. No basic-input override was needed.
This covers Image output. Surface presentation, sustained frame rate,
network playback and the physical VPU still need separate tests.

The host tests in `build_codec_probe.py` also exercise four frames in
direct buffers. They cover padded YV12 (384-byte luma stride, Cr before
Cb in memory) and packed I420 (320-byte luma stride, Cb before Cr).
The Android Image API exposes logical Y, Cb, Cr planes in both cases.
Tests reject swapped chroma, a wrong luma stride and corruption of the
last visible Cb sample. These checks validate the reader only.

#### MediaCodec Image output for 32 pictures

Build the optional APK with the same IDR and 31 dependent pictures as
the ARMv7 libavc test. The additional 34 assets include separate SPS and
PPS buffers. The default action and SURFACE continue to use the original
four-picture stream. An older APK lacks the CHAIN action and cannot pass
the new checker.

```sh
python3 -B polaroid/android/build_codec_probe.py "$AOSP" "$PROD" "$NEW_CODEC_OUT" --chain
# Inside the disposable Android guest after installing the APK
cmd activity start --user 0 -n org.mid4x10.codecprobe/.Probe -a org.mid4x10.codecprobe.CHAIN
# Host, with uid and threadtime logs including events and main
python3 -B polaroid/check_codec_probe.py --chain "$OLDER_LOG" "$NEWER_LOG"
```

For the automated installation workflow add `--vm-codec-chain` to
`prepare_vm_copy.py --vm-wake --vm-install-codec AOSP PRODUCT` and
`--dw-vm-codec-chain` to the corresponding `board_sd.py` run with
`--dw-vm-wake --dw-vm-install-codec`. Do not combine with Surface mode.
The installed APK, launch action, process identity, ordered 40 ms
timestamps and EOS must agree. Each output Image must expose a 640×480
crop and three YUV planes. The reader checks every visible sample using
the plane position, row stride and pixel stride.

Both APKs passed v3 verification and asset readback. Host tests exercised
six plane layouts and FFmpeg output. In a separate four-core ARMv7
guest with 1 GiB RAM and the emulated DW SD controller, user 0 completed
boot. The shell installed the APK and launched CHAIN. The log passed
`check_codec_probe.py --chain` for c2.android.avc.decoder, all 32 Images
(14,745,600 visible samples), timestamps from 1,000,000 to 2,240,000 us
and EOS. Codec2 created input pool 17 with allocator 16, so this run
does not satisfy the optional `--basic-input` check for pool 0.
The test did not display these Images or use the RK3126 VPU.

#### AVC output to a Surface

In a separate fresh guest with the updated APK, wait for the user 0
BOOT_COMPLETED broadcast to finish and for Launcher3 to have focus.
Run the following inside the disposable VM harness.

```sh
log -t VMcheck 'starting surface probe on AIDL'
cmd activity start --user 0 -n org.mid4x10.codecprobe/.Probe \
    -a org.mid4x10.codecprobe.SURFACE
```

Check the system, events and main buffers on the host.

```sh
python3 -B polaroid/check_codec_probe.py --surface "$OLDER_LOG" "$NEWER_LOG"
```

The opt-in action sends each decoded frame to a 320×192 SurfaceView.
PixelCopy reads the Surface before the next release. For BT.601 limited
range, the test requires opaque pixels and checks each RGB channel within
six levels, excluding the four-pixel bands at the two internal color
boundaries. It retries only missing data or the previous matching frame.
This is a decoder buffer check. It cannot establish physical scanout or
real-time playback. The original Image test remains the default.

The first Surface trial reached the decoder after user 0 broadcast
completion and Launcher3 focus. The allocator rejected a 384×240 YV12
buffer with usage 0x933 (CPU read/write plus GPU_TEXTURE and
COMPOSER_OVERLAY). C2SoftAvcDec reported fetchGraphicBlock status 14.
The Activity failed in the output phase before PixelCopy could run.
The successful Image trial used the CPU-only path (0x33).

With 0x933 accepted by the VM allocator, Skia reported an EGL image
creation error. PixelCopy returned SUCCESS but the first frame failed
the RGB check. With the VM softpipe YV12 import patch, the same ARMv7
test passed after the boot broadcast. The AIDL software decoder
`c2.android.avc.decoder` delivered all four frames. PixelCopy matched
the expected colors at 1,000,000, 1,100,000, 1,200,000 and 1,300,000 µs
and the decoder signalled EOS. START to PASS took 73.86 seconds in
emulation including setup and serialized readbacks. This measures
neither normal playback speed nor YouTube compatibility. It does not
exercise the physical VPU or confirm final display composition.

## Stereo PCM

The [audio build](../kernel/README.md#internal-rk3126-audio) runs the
Android 17 libtinyalsav2 PCM sources with the product linker and Bionic on
ARMv7. The probe requires the ALSA Loopback card, plays signed 16-bit
stereo on PCM 0 and records on PCM 1. At 44100 and 48000 Hz it verified
1024 consecutive stereo frames byte for byte after initial silence.
The combined graphics, video and audio probe also passed. The separate
SD test used 6,914,048 of 12,582,912 boot bytes and completed coldboot
and zram setup with one virtual CPU and 512 MiB.

This test bypasses AudioFlinger and the AIDL HAL. It rejects short transfers,
different loopback subdevices and automatic recovery from buffer underruns.
The longer playback buffer keeps data available during capture.

## Android audio routing

### Optional RK3126 primary output selection

The stock MID codec expects a Playback Path enum in addition to the PCM
stream. The AOSP primary mixer handles volume and switches. The optional
board patch selects SPK for the speaker and HP_NO_MIC for analog output
through a wired headset or headphones. For the built-in microphone,
the same patch selects Main Mic on Capture MIC Path after PCM open.
The MID codec powers the capture circuit on a transition from MIC OFF.
The input stream owns a separate mixer handle and restores MIC OFF
when it releases the route. No external microphone is selected.
Use a clean Android 17 hardware/interfaces checkout for the tablet
profile. Keep this experiment separate from the VM transfer patches.

```sh
interfaces="$AOSP/hardware/interfaces"
route="$PWD/polaroid/android/mid4x10-audio-route.patch"
git -C "$interfaces" apply --unidiff-zero --check "$route"
cp polaroid/android/Mid4x10Playback.h "$interfaces/audio/aidl/default/primary/"
git -C "$interfaces" apply --unidiff-zero "$route"
AUDIO_AOSP="$AOSP" python3 -B -m unittest discover -s polaroid -p test_audio.py
```

Rebuild com.android.hardware.audio and the full product together. The
private StreamPrimary layout changes. Recompile ModulePrimary and all
other consumers with the same header. The public AIDL interface and
audio policy XML are unchanged. Existing images without this optional
patch keep the previous routing behavior.

Only mid4x10 primary streams on card 0 device 0 can select the analog
paths. The primary input policy permits one active stream. Only the MID4X10 mixer is written. Other cards such as Loopback
receive no writes. The worker applies the route after PCM open. The
stream lock serializes changes with the Binder thread. The code checks
the direction-specific idle state, changes paths through that state and verifies readback.
Standby, disconnect and shutdown read the mixer before releasing a route.
If the active label changed, the HAL drops its handle without writing OFF.
It remembers the acquired label across a failed live switch. An unreadable
control during release still gets an OFF attempt because the MID driver
can require this to recover from a power-down fault. Readback cannot
distinguish two users of the same label or prevent a concurrent mixer
write between the check and release. A failed live switch
must be selected again. An ordinary pause and resume keeps the route.

After a codec reset, a repeated start or selection of the same active
path reads the mixer again. Only an idle path can be reactivated. A
foreign route or unreadable value fails without an OFF write. A failed
reactivation triggers cleanup. This requires a stream request after wake.
Deploy the codec fix first. With the older HAL a stop and fresh start
may be needed. With an older driver the HAL cannot detect a stale
active label after reset. Neither change alters the mixer labels or AIDL.

The host test substitutes mixer calls, including a failed OFF, stale
readback, missing and malformed controls, and an already active route.
The host test also covers independent capture and playback, a busy microphone,
stale capture readback, failure to release the microphone and retry.
StreamPrimary and ModulePrimary compiled for ARMv7 and the AIDL service
linked with all ten mixer imports resolved by the product tinyalsav2
library. The signed capture build passed the package checks described below.
It has not exercised the physical codec. The card and amplifier remain disabled. Confirm speaker muting
and jack detection before testing live analog transitions.

The disposable Android image without the audio APEX lacked IModule/default
and IFactory/default. The audio server crashed during startup. After adding
the signed ARM32 vendor audio APEX and its four XML files, apexd mounted
the package and servicemanager reported both interfaces for the core and
effect services and their audioserver client. SELinux then denied writes
to memfd:MessageQueue by hal_audio_default. The 202604 platform policy
contains memfd_file rules but does not enable the memfd_class capability.
On Linux 7.3.9 these allocations appeared as tmpfs:file. Stage audio.te
with the vendor policy to give HAL-created queues their own tmpfs type
and let audioserver map them. Check for queue denials and service restarts
before attempting streaming. Service discovery alone cannot verify audio.

In the first 700 seconds of each boot, the enforcing console logged
63 MessageQueue denials before the change and zero in each of two runs
after it. All three logs contained IModule/default lookups. The graphics
crash still triggered restarts of audioserver and the audio HAL.
AudioFlinger opened the speaker output at 44100 Hz and reported 4096
frames for both the HAL and the normal sink buffer. To provide a PCM endpoint for the next test, add
`--audio-loopback` to the QEMU `image_boot.py` command with a matching
kernel build containing snd-timer.ko and snd-aloop.ko. Android first-stage
init loaded the timer and then snd-aloop with index=0 and pcm_substreams=1
before switching root. This option only changes the temporary ramdisk.
Card 0 device 0 playback feeds device 1 capture and vice versa. A module
load alone establishes neither an AudioFlinger stream nor audible output.

For the audio startup check, capture logcat with UID, PID and TID from
the same boot as the complete kernel console. The enforcing loopback
guest initialized the primary speaker and microphone threads with the
master volume at 1 and mute off. The microphone stream then closed.
A control run that restarted audioserver failed the check.

```sh
python3 -B polaroid/check_audio_boot.py check "$CONSOLE" "$LOGCAT" --loopback
python3 -B polaroid/check_audio_boot.py clip "$PRIVATE/bootanimation.zip"
```

The optional VM fixture alternates two 1024×600 frames and includes
half a second of stereo PCM at 44.1 kHz (440 and 660 Hz). Stage it as
/system/media/bootanimation.zip on a disposable image only, with the
system_file label and no competing boot animation in APEX, product
or OEM. Add `--clip-request` to the check command to require a matching
BootAnimation playback request. AOSP audioplay skips engine creation
if SystemServer has not registered the audio service yet. A request
cannot prove that PCM reached the virtual card or a physical speaker.
In the first trial BootAnimation loaded the archive, found audio.wav and
logged the play request, but the service manager denied the audio
lookup and audioplay reported no player. The VM-only policy now permits
looking up audio_service. That permission alone cannot make the service
available earlier in the boot sequence. On the next trial the lookup
denial disappeared. The primary ALSA loopback setup check passed, but
audioplay explicitly skipped engine creation because the service was
not ready. The clip request check correctly failed. A separate AudioTrack
probe timed out after 113.7 s while audioserver waited for the activity
service. AudioPolicyService registers a UID observer with ActivityManager
before the audio services are published.

### Verify stereo through Android and the virtual ALSA card

Run these commands from the fork root. Choose a new private output
directory outside the source and build trees.

```sh
python3 -B polaroid/android/build_audio_loopback.py --host-only
python3 -B polaroid/android/build_audio_loopback.py "$AOSP" "$PRODUCT_OUT" "$PRIVATE/stereo"
```

On an expendable VM image only, install the two generated executables
in /system/bin with mode 0755, root ownership and the following SELinux
types. Install the generated rc in /system/etc/init as root, mode 0644,
type system_file. Never include these diagnostics in the tablet product.

| Executable | Type | Role |
| --- | --- | --- |
| mid4x10-audio-play | shell_exec | Wait for AudioFlinger, AudioPolicyService and framework audio, then play as shell through AAudio with MMAP disabled |
| mid4x10-audio-test | bootanim_exec | Verify the Loopback card identity and capture from ALSA card 0 device 1 as graphics with the audio group |

Boot with `--audio-loopback`. Keep the console and nonempty logcat
segments from the same observation private. Pass segments oldest first.

```sh
python3 -B polaroid/check_audio_boot.py stereo "$CONSOLE" "$OLDER_LOGCAT" "$LATEST_LOGCAT"
```

The early receiver stopped before the first successful AudioTrack write.
With the service gate, a larger capture buffer and bounded read retries,
the independent receiver detected 1100 Hz left and 1700 Hz right for
five consecutive 10 ms blocks without a read gap. The client wrote
44,100 stereo frames. The check requires successful exits of all three
processes and rejects a client-only result. The host tests also reject
swapped channels, mono, silence and the separate boot animation tones.
This verifies a sample of the virtual output, not microphone recording
or the board codec.

A second run wrote the same 44,100 frames but detected no tone pair in
18,000 complete blocks, with zero read gaps. Both runs logged skipped
4096-frame transfers. The AOSP example HAL's primary/StreamPrimary.cpp
sets mSkipNextTransfer when the worker falls behind its frame clock.
This reports the frame count to the client without transferring PCM on
the next cycle. The optional VM experiment removes that skip in both
directions while preserving the class layout and the pacing sleeps.
Apply only to an isolated hardware/interfaces checkout for the VM, rebuild
com.android.hardware.audio and use the rebuilt vendor APEX in a fresh guest.

```sh
git -C "$AOSP/hardware/interfaces" apply --unidiff-zero --check "$PWD/polaroid/android/mid4x10-audio-transfer.patch"
git -C "$AOSP/hardware/interfaces" apply --unidiff-zero "$PWD/polaroid/android/mid4x10-audio-transfer.patch"
python3 -B polaroid/check_audio_boot.py stereo --reject-drops "$CONSOLE" "$OLDER_LOGCAT" "$LATEST_LOGCAT"
```

The stricter check rejects the original positive sample. It looks for
logged skips and short sink writes from the same HAL PID between the
AAudio open and the later of capture success and player close. Logs
without the close marker use the final AudioTrack write as the client
endpoint.
A clean log cannot prove uninterrupted playback for the entire second.
With the no-skip HAL, the receiver detected both tones without read gaps.
221 ms after that marker, before AudioTrack finished writing, the sink
reported dropping 4096 frames. Two further reports of 4096 frames each
followed the final write before AAudio closed. The stricter check failed. Keep the receiver
active through the final write to distinguish early closure from sink loss.

For the longer A/B run, rebuild the receiver with the current
build_audio_loopback.py. Add `--sustained --reject-drops` to the stereo
check. The extended capture must outlive the sender and observe ten
seconds after the last matching block. The test requires 80 to 100
matching 10 ms blocks within two seconds, including 20 consecutive
matches and zero reported read gaps. These thresholds do not guarantee
bit-perfect playback. Old five-block logs still work in the default mode.

With the no-skip HAL, the extended receiver counted 133 matches over
180 blocks, including 27 consecutive matches, with zero reported gaps.
The HAL logged no losses, but the sender supplied only 100 blocks. The
duration check rejected this run. Identical tones cannot distinguish
repeated samples from false matches. Use sequence markers before drawing
conclusions about individual lost or duplicated blocks.

A second run with the partial-write retry patch reported 141 matches
over 152 blocks, including 38 consecutive hits. The HAL reported an ALSA
write error (-5) and dropped 4096 frames. Both probe processes exited
successfully, but the strict stereo test failed.

For a new disposable guest, build *both* endpoints with the optional
sequence markers. Use the same rc and labels. Keep the existing default
build for comparisons with the original tone pattern.

```sh
python3 -B polaroid/android/build_audio_loopback.py --indexed "$AOSP" "$PRODUCT" "$OUT"
python3 -B polaroid/check_audio_boot.py stereo --indexed "$CONSOLE" "$OLDER_LOGCAT" "$LATEST_LOGCAT"
```

Each 441-frame block carries a seven-bit ID and its inverse over the
two tone channels. The receiver checks the whole block and searches
across ALSA read boundaries. The checker requires IDs 0 through 99
exactly once in order, 441 frames apart, a consistent summary, sustained
tones and no logged transfer loss. It counts repeats separated by 4096
frames to help identify possible ring-buffer reuse. The host test covers
all 441 alignments, a missing block, a simulated 4096-frame repeat and
unmarked tones. No captured PCM is written to the log.

The first indexed ARM run failed. It recovered 90 of 100 distinct IDs,
with 73 repeat occurrences, 47 of them 4096 frames apart. The HAL
logged two drops of 4096 frames, one with pcmWriteFailed=1. The tone
detector alone reported a pass. These are measurements of the virtual
loopback path and do not establish where each duplicate originated.

A second disposable guest requested 16 periods of 1024 frames. It
returned 98 distinct IDs and 18 repeats, with 16 separated by 16,384
frames and two by 26,834. Both runs fail the same continuity check.
Host scheduling varied and the larger buffer is not a product setting.

For the second arm of that experiment, apply mid4x10-audio-sink.patch
with the same --unidiff-zero procedure after mid4x10-audio-transfer.patch.
Rebuild the entire VM audio implementation and APEX together because a
private atomic field changes the layout used by derived classes.
Only synchronous, single-sink writes retry missing frames. The deadline
is two buffer durations capped at 200 ms. The command thread still
reports a drop on expiry. Host tests exercise partial writes, deadline,
shutdown, async bypass and errors. A live VM comparison remains necessary.

For a separate VM comparison with the playback-only route from 28150fa,
apply the transfer and sink patches above and then
`git -C "$AOSP/hardware/interfaces" apply --unidiff-zero "$PWD/polaroid/android/mid4x10-audio-output.patch"`
from the repository root. Start from clean audio sources. Omit the
indexed PCM experiment below. This variant restores the original
StreamAlsaMonoPipe header and drop message. It retries only the unwritten
suffix for one buffer duration capped at 100 ms. Shutdown still stops
retries. Unlike the two-buffer variant, a PCM error does not terminate
the retry loop early. Check ALSA errors separately.

Run `PYTHONPATH=polaroid python3 -B -m unittest test_audio_output test_audio_boot`.
The host harness exercises the patched call site, a partial write and
a delayed drain. With 4096 frames at 44.1 kHz, the retry budget expires
just before a 93 ms drain. The private ARMv7 build linked with the
original class layout and passed host APEX and vendor policy checks.
Measure actual losses in the guest before drawing playback conclusions.

For the VM-only indexed output experiment, apply
`mid4x10-audio-pcm.patch` after the transfer and sink patches above,
then rebuild the audio APEX. Do not mix the modified implementation
with a different proxy ABI. This test assumes tinyalsav2 with pcm_writei
and matching interleaved frame sizes. It leaves the tablet HAL untouched.

In the 99/100 run, packet IDs 75 through 80 repeated at a distance of
3394 frames. Replaying a 3080-frame short write, a full-block retry and
two silence intervals of 314 and 187 frames reproduced all 105 observed
packet IDs and relative positions. A host test using the original
pcm_write and proxy retry code accepted 7176 frames for a 4096-frame
request while counting only 4096. pcm_write converted the short result
to -EIO and the retry restarted from the beginning of the buffer.

The VM patch consumes the positive frame count from pcm_writei, advances
the pointer and transferred count, and retries only the remainder within
the original attempt budget. The host test checks all 4095 short prefixes,
errors and exhaustion. The ARM APEX built and verified. Rerun the indexed
check with the updated loopback module. Any missing IDs, repeats or
spacing errors still fail even if the proxy correctly handled short writes.

One Android VM with the retry change and patched loopback returned
100 distinct IDs in order at 441-frame intervals. It had zero repeats
and no reported HAL loss. No positive short write was logged during
that run, so it does not demonstrate a live retry. The kernel reported
seven XRUNs during the full observation, including one after the player
exited but before the receiver finished.

For this instrumented loopback module, replace `--indexed` with
`--reject-xruns` to include both the indexed checks and any reported
underruns from the first probe start through the receiver exit. That
run passed `--indexed` and failed `--reject-xruns`. The unmodified module
does not emit the marker. Keep the console complete and verify the
loaded module separately. Kernel messages are rate limited, so counts
are lower bounds. Do not equate this one-second result with sustained
hardware playback.

A later private VM used the guarded frame-size check in the HAL,
the instrumented loopback module and two overrides in vendor build.prop.

```properties
ro.hardware.audio.tinyalsa.period_size_multiplier=8
ro.hardware.audio.tinyalsa.period_count=32
```

With a 4096-frame stream buffer, profile_fill_builtin_device_info
requests 32 periods of 1024 frames. The full ring represents about
743 ms of audio at 44100 Hz. This is capacity, not a latency measurement.
The retry of this VM reached the test and passed both --indexed and
--reject-xruns with 100 distinct markers, 99 consecutive tone windows
and no logged XRUNs. A first boot stalled before the test. Scheduling
and builds differed. Repeat with smaller rings and longer playback
before selecting a latency target. Neither product enables these overrides.

In two more runs all 100 blocks arrived, but the first underrun followed
the last tone by 1.601 s and 21.68 ms respectively. Both preceded the
client's stop request. The output fixture now requests stop immediately
after the last write, waits up to five seconds for STOPPED and keeps the
three-second grace period before closing the handle. Treat a failed
stop, wait or close as a failed probe. STOPPED alone cannot establish
that the mixer drained the signal. Keep the independent ALSA sequence
and XRUN checks.

With immediate stop the VM player completed stop, wait and close with
status zero. All 100 indexed blocks arrived in order without repetition.
One XRUN began 46,012 frames after the signal ended (1.043 s at 44.1 kHz),
after requestStop returned. The stricter --reject-xruns check still failed.

### ARMv7 audio port enumeration

The single-core WebView guest hit the 5 s audio watchdog twice while
listing audio ports. One stack sampled device conversion. The other
was empty. A large temporary object and repeated vector growth are
avoidable work under the policy lock. Neither stack establishes why
the deadline expired.

Run the differential test against the unmodified Android 17 checkout
before applying the patch in a separate build tree. From the port root

```sh
PORT=$PWD
AOSP="$AOSP" python3 -B -m unittest discover -s polaroid -p test_audio_port_vector.py
git -C "$AOSP/frameworks/av" apply "$PORT/polaroid/android/mid4x10-audio-port-vector.patch"
# In the configured Android build shell
m libaudiopolicymanagerdefault systemimage
```

The test compiles both implementations with host endpoint doubles.
It checks role and type filters, skipped stubs and duplicated outputs,
order, generation, null generation pointers, empty lists and reuse.
For five returned ports the first query made four vector allocations
before the patch and one after it. The next identical query reused
storage. The reservation includes filtered stubs and duplicates, so
capacity may exceed the final number of ports.

On the Cortex-A7 target one audio_port_v7 occupies 11,044 bytes.
The linked Thumb function saved nine registers in both builds. Local
stack adjustment fell from 11,076 to 28 bytes. This excludes callees.
The function grew from 1,680 to 2,944 bytes. All 260 exported dynamic
symbol names, types and bindings matched. The unmodified control
rebuild differed from the guest library only in the 16-byte build ID.
No Binder interface, permission check, HAL or TimeCheck limit changed.

For the combined test use the same DW desktop, dummy_hcd and VP9
window fixture. Replay the complete log with
`python3 -B polaroid/tee_webvideo.py --window --usb --audio-continuity GUEST SECURE`.
The host allocation check cannot establish audio continuity, latency
or playback on the tablet.

With the patched library the single-core guest still lost audioserver.
Before the video test, setStreamVolumeIndex timed out at 5006.79 ms.
The sampled Binder thread was already in joinThreadPool via ioctl.
This stack does not locate the delay or measure listAudioPorts speed.

In a separate WebView window control run with the original library,
TimeCheck reported 6450.9727 ms elapsed for listAudioPorts and audioserver
aborted. The library build ID matched the baseline. The top frame at
0x65238 was the first Thumb instruction (register save) in the manager,
before stack allocation. AudioPolicyService.cpp starts TimeCheck before
Binder dispatch to the implementation. AudioPolicyInterfaceImpl.cpp
converts arguments, obtains attribution and acquires mMutex before calling
the manager. The sample cannot distinguish descheduling, a page fault or
lock contention. Measure Binder thread scheduling and lock acquisition
before attributing this timeout to vector growth.

#### Audio strategy snapshot in the VM

During the first unmuted WebView boot, listAudioProductStrategies
exceeded the 5 s Binder deadline before WebView started. TimeCheck
measured 5004.958 ms. The thread was back in the Binder pool when
sampled. Init recorded SIGABRT and restarted audioserver and its HALs.
This fails audio continuity even if a subsequent media request succeeds.
The stack alone cannot split the elapsed time between the manager,
lock contention, conversion and scheduling.

For a separate disposable build, apply the port timing and wait patches
described below, then apply the strategy patch. Keep the 5 s limit.

```sh
AOSP="$AOSP" PYTHONPATH=polaroid python3 -B -m unittest test_audio_strategy
git -C "$AOSP/frameworks/av" apply --check "$PORT/polaroid/android/mid4x10-audio-strategy.patch"
git -C "$AOSP/frameworks/av" apply "$PORT/polaroid/android/mid4x10-audio-strategy.patch"
# In the configured VM build shell
m audioserver systemimage
```

EngineBase fills a local vector of strategies owning the name, volume
group attributes, ID and zone ID. The patch keeps this snapshot under
the policy mutex and converts the owned values to AIDL after unlock.
The host test checks the method against a mock manager and a checked
mutex, including missing manager, both error paths and clock failures.
The Binder interface stays unchanged.

Match MidStrategies to the audioserver PID. Wall and thread CPU times
are microseconds for lock acquisition, manager snapshot through unlock,
then conversion. Major faults span all three intervals. Logging follows
successful conversion and valid measurements. These counters omit
Binder dispatch, reply serialization and logging itself. A missing row
cannot establish that a failed call was quick.

#### Android 17 playback session routing and slow track creation

In one quad-core ARM WebView run Binder reported a 10,609 ms createTrack
transaction with a 144-byte reply. The AudioFlinger watchdog had already
started collecting traces. The worker logged track initialization about
one second after entry and the playback hardening decision about four
seconds after entry. Its later idle stack does not locate the stall.

Two independent patches apply at the root of frameworks/av. Rebuild
audioserver for ARM after each change and use a separate guest per variant.

* `mid4x10-audio-session.patch` skips routing queries for external tracks
  from other sessions. It queries the requested strategy once, on the
  first eligible track, and still checks every matching external track
  up to the first conflict. The caller UID, effect chain lookup and
  mismatch error are unchanged. No strategy survives the current call.
* `mid4x10-audio-create-track.patch` adds a diagnostic for successful
  calls lasting at least 100 ms through response conversion. Filter
  logcat for `AudioFlinger: MidCreateTrack` from the audioserver PID.
  Start is monotonic microseconds. Each pair is elapsed microseconds
  and Binder worker CPU microseconds. Policy covers output selection,
  afWait the main mutex, create the full playback thread createTrack_l
  call, latency the subsequent latency query, threadWait the secondary
  output lock and tail the work after releasing the main mutex.
  These intervals omit some setup and locked work. Total excludes
  Binder reply serialization. A missing row cannot exclude a hung,
  failed or interrupted call. The watchdog and app permissions stay intact.

For one audioserver lifetime, supply its PID and UID-format logcat
rotations in time order. For example, with two rotations use

```sh
python3 -B polaroid/check_audio_create_track.py --pid "$AUDIO_PID" \
  "$LOG/logcat.002" "$LOG/logcat.001" "$LOG/logcat"
```

The report separates completed slow calls from watchdog events.
A Binder worker can serve several calls, so matching the thread ID
alone does not identify which call timed out. The original failing
recording yielded one timeout and no instrumented calls. The paired
WPA2 guests use the timing patch in both builds, the session patch
only in the second, and extended hwsim timers in both to isolate audio.

Run `AOSP=/path/to/aosp python3 -B -m unittest discover -s polaroid -p test_audio_session.py`
against unmodified Android 17 sources. The host test compiles both
session checks and compares 334,084 cases with fixed policy responses,
including null, internal, unrelated and conflicting tracks. It also checks
the number of queries. Both ARM variants linked separately. The local
control rebuild differed from the archived product binary, so any timing
comparison needs a fresh matching control. Neither patch has yet been
shown to prevent the watchdog restart.

#### Timing audio port queries in the VM

Two more single-core USB runs with the vector patch and pulse disabled
timed out in listAudioPorts at 5026.62 and 5176.89 ms. Both sampled
threads were already in joinThreadPool via ioctl. This does not isolate
a slow manager operation.

Apply the timing patch only in a disposable Android 17 VM build tree.
It is independent of the optional port vector patch. Keep the same
manager library in both arms of a comparison.

```sh
PYTHONPATH=polaroid python3 -B -m unittest test_audio_port_time test_audio_port_vector
git -C "$AOSP/frameworks/av" apply --check "$PORT/polaroid/android/mid4x10-audio-port-time.patch"
git -C "$AOSP/frameworks/av" apply "$PORT/polaroid/android/mid4x10-audio-port-time.patch"
# In the configured VM build shell
m audioserver systemimage
```

The LVDS desktop console collects AudioPolicyInterfaceImpl at info level.
Match each MidPorts line to the audioserver PID and Binder thread ID.
The start value is monotonic microseconds. Both wall and thread CPU
intervals are in microseconds, in this order.

1. Entry to the service method through argument and caller preparation.
2. Entering the policy mutex, including any scheduling delay.
3. Manager lookup and copying ports under the lock.
4. Unlocking, permission handling, anonymization and AIDL conversion.

Major faults and voluntary and involuntary context switches cover the
whole measured interval. Logging happens after unlocking. An interrupted
call, error return or failed counter read produces no measurement.
Dispatch before entry, reply serialization and the log write itself
are outside these intervals. The measurements add work, including two
counter samples under the lock. Keep the original TimeCheck deadline
and compare to an uninstrumented run.

In a single-core USB guest with the pulse disabled, one service thread
recorded wall times of 85,240, 387, 2,333,659 and 55,681,686 µs.
The last interval accounted for only 157,335 µs of thread CPU. The
whole call included 15 major faults and 1 voluntary and 27 involuntary
context switches. TimeCheck reported 5,149 ms against the original
5,000 ms deadline for the same PID and TID. The timer expired before
the full interval had elapsed. The process received SIGABRT and init
started a new audioserver. The measurement does not distinguish sleep,
page-in time and runnable time waiting for the CPU.

Updated builds retain the four aggregate fields and add a separate
`MidPortsTail` line. Pair it by PID, TID and monotonic start. Its four
wall, CPU and major fault deltas cover lock release, the Bluetooth
address permission decision, any redaction loop and conversion to
AIDL including generation. The four wall and CPU deltas must sum to
their respective fourth aggregate intervals. The major faults cover
only this tail. No addresses, caller identity or permission result
are logged. A failed extra sample suppresses only the tail. Earlier
guests lack it. To upgrade, use the unpatched Android 17 file or
reverse the previous timing patch first.

The first paired single-core boot sample had 9,039 µs elapsed and
3,231 µs thread CPU after copying. In the order above the four elapsed
intervals were 4,147 / 202 / 93 / 4,597 µs and the CPU intervals were
398 / 193 / 91 / 2,549 µs. Both sums matched the aggregate and none
of the four reported a major fault. This fast startup call does not
explain the earlier 55-second delay under load.

In the separate single-core SurfaceFlinger scheduling trial, TimeCheck
reported registerClient at 5,119 ms and listAudioPorts at 15,487 ms on
the same Binder thread. The requests were scheduled 6.438 s apart.
The two captured listAudioPorts PCs matched the older instrumented
audioserver build ID. Clearing the Thumb bit and using
`llvm-addr2line -i` mapped them to the CPU clock reads before taking
the mutex and after copying the list under the mutex. A registerClient
abort message can thus accompany a stack from a later request. Neither
snapshot measures time spent in clock_gettime. The service restarted
and the video test timed out after two mismatched reads. The matched
control without the scheduling change also failed the window test,
with 60 mismatches and no observed audio policy timeout.

The ARMv7 control rebuild differed from the guest executable only by
the 16-byte build ID. The instrumented binary had the same dynamic
dependencies. A private VM copy retained the original mode, owner,
group and SELinux label. The filesystem passed read-only e2fsck and
the full 2 GiB system partition matched the staged copy.

#### Audio port timeout after WebView provider startup

Two four-core virtual SD boots with the restored Rockchip render node
passed the early and final Launcher3 window checks, user 0 completion,
brightness sweep and dummy USB checks. One added the MidWebProbe preopt
pair. Each subsequently logged the WebView provider, a listAudioPorts
timeout and SIGABRT in audioserver. Run the following on each private
console to isolate the matching PID and Binder thread after the provider.

```sh
python3 -B polaroid/check_audio_port_timeout.py "$GUEST"
PYTHONPATH=polaroid python3 -B -m unittest test_audio_port_time test_audio_port_vector
```

| Measurement in microseconds except faults | Control | Preverified |
| --- | ---: | ---: |
| Service elapsed | 7898195 | 5152266 |
| Thread CPU | 269927 | 221403 |
| Manager and copy elapsed | 4699849 | 2793679 |
| Manager and copy CPU | 94322 | 73985 |
| AIDL conversion and generation elapsed | 2648757 | 1178460 |
| AIDL conversion and generation CPU | 149399 | 118787 |
| Major faults during the call | 12 | 11 |
| Major faults during conversion | 4 | 3 |

The parser requires one matching aggregate and breakdown, equal monotonic
start values and consistent counters. The preverified run had a second,
earlier measurement on the same thread before the provider started.
TimeCheck reported 5042.95 and 5326.40 ms elapsed against a 5000 ms
deadline. The watchdog and service measure different intervals. Both
later stacks were in Binder ioctl. These logs do not identify the caller
or apportion off-CPU time between scheduling and page faults. Keep the
deadline unchanged and measure runnable delay across the same phases.

For a second, more intrusive VM experiment apply the following **after**
the port timing patch in the private tree. Build the same target.

```sh
git -C "$AOSP/frameworks/av" apply --check "$PORT/polaroid/android/mid4x10-audio-port-wait.patch"
git -C "$AOSP/frameworks/av" apply "$PORT/polaroid/android/mid4x10-audio-port-wait.patch"
m audioserver systemimage
```

This opens /proc/thread-self/schedstat once per call and samples runnable
delay at the eight measurement points. The additional MidPortsWait row
gives seven deltas in nanoseconds for preparation, lock acquisition,
manager and copy, unlock, permission check, redaction and conversion.
The timeout parser reports total, manager and conversion delays only
with a matching row. Missing counters do not mean zero wait. Disabled
statistics, failed reads, a truncated line or a counter decrease suppress
the row while retaining the original timing output. Reads under lock
add overhead. The watchdog and SELinux rules are unchanged.

The ARMv7 executable linked with unchanged dynamic dependencies. Only
/system/bin/audioserver changed among regular files on the disposable
control copy. Ownership, mode and SELinux context matched and all 152
boot references passed. The host test also exercises all five missing
or unusable scheduler counter cases.

The unpinned four-core guest measured 22881 us for an early query
with no major faults. After the WebView provider started, the service
interval was 4410340 us, thread CPU 212130 us and runnable delay
42317501 ns. The manager and copy phase alone took 3435959 us with
39118500 ns runnable delay. The entire call recorded 13 major faults.
The 5000 ms deadline covers more than these intervals. TimeCheck
reported 5009.98 ms and audioserver aborted. Runnable delay accounts
for less than one percent of the measured service time in this run.

The video log had the same system_server PID in the early and buffered
BOOT_COMPLETED records. The buffered line began immediately after the
QEMU shell prompt. The VM reader now removes that exact prompt from
a complete callback before validating its PID and the full sequence.
It still rejects duplicates and all four failed video trials, including
the timeout after FRAME_FIRST in this guest.

#### Small audio pinning trial on the 1 GiB ARM desktop

The three four-core boots each reported 11 or 12 major faults during
the post-provider listAudioPorts sample. To test whether keeping policy
and conversion code resident helps, use a separate userdebug build
with the same audioserver timing probes. In a disposable source tree
apply the resource patch from the overlay res directory. Keep the
original pin quotas, WebView and SELinux configuration.

```sh
res="$AOSP/device/polaroid/mid4x10/overlay/frameworks/base/core/res/res"
(cd "$res" && patch --dry-run -p1 < "$PORT/polaroid/android/mid4x10-vm-pin-audio.patch")
(cd "$res" && patch -p1 < "$PORT/polaroid/android/mid4x10-vm-pin-audio.patch")
m framework-res systemimage
```

Use raw ext4 copies. The control must have the same brightness overlay,
including default 129. The check compares the complete aapt2 resource
dump and library contents. It assumes 4096-byte pages and a 1.5 MiB
limit for this experiment. A pinned page cannot be reclaimed while held.

```sh
python3 -B polaroid/check_audio_pins.py "$CONTROL" "$TRIAL" "$OUT/host/linux-x86/bin/aapt2"
PYTHONPATH=polaroid python3 -B -m unittest test_audio_pins test_audio_port_time
```

In the private VM driver prepend check_audio_pins.PROBE to
secure_guest.EARLY_HOME before boot. Run the same check with
--guest "$GUEST" to require the three pinned byte counts and group
total from dumpsys pinner. The snapshot covers the period before
WebView launch. Compare major faults, runnable delay, CPU time and
audioserver survival with an otherwise identical unpinned guest.

The control rebuild reproduced the original framework-res.apk byte
for byte. The signed trial changed only resources.arsc in that APK.
No other regular file changed. All 152 desktop ODEX references matched.
The three library mappings request 557056, 483328 and 278528 bytes
after page rounding, a total of 1318912 bytes. A resource change alone
does not demonstrate that mlock succeeded or reduced latency.

In the first trial dumpsys pinner confirmed all three sizes and the
1318912-byte system group total before the early window check. Both
guests completed user 0 boot and passed both Launcher3 focus checks.
Use the normal timeout report on the control. For the other run require
one instrumented call between provider startup and FRAME_FIRST, one
video main thread, unchanged audio services and no audio timeout.

```sh
python3 -B polaroid/check_audio_port_timeout.py "$CONTROL_LOG"
python3 -B polaroid/check_audio_port_timeout.py "$TRIAL_LOG" --through-first-frame
```

| Four virtual cores, 1 GiB | Control | Audio pins | Audio pins repeat |
| --- | ---: | ---: | ---: |
| Service wall time (µs) | 4410340 | 785141 | 2780518 |
| Thread CPU (µs) | 212130 | 114266 | 235676 |
| Manager and copy (µs) | 3435959 | 556773 | 969421 |
| Runnable delay (ns) | 42317501 | 10218125 | 678506498 |
| Major faults | 13 | 4 | 5 |
| Original audio services through first frame | Restarted | Uninterrupted | Restarted |

In the pinned guest, the first Canvas check passed. PixelCopy returned
60 color mismatches with no copy errors or loss of focus. Playback
stopped at the first window check. For the separate APK built with
`--video-window-frame`, replay the guest with
`python3 -B polaroid/tee_webvideo.py --window-frame GUEST SECURE`.
This requires a main-thread frame callback and both window commits
in addition to the two pixel checks. The regular `--window` profile
still accepts older probes without callback logging.

The first-frame mode rejected five previous logs with audio restarts.
It accepts a failed pixel check independently of audio survival.
The repeat confirmed the same 1318912 pinned bytes and passed the
desktop checks. TimeCheck still reported 5041.5464 ms elapsed. The
instrumented interval covers only part of the call. The original
audioserver aborted and both audio HALs also restarted before the first
Canvas sample. The continuity check rejected the repeat. Pinning these
libraries alone does not reliably prevent the timeout. Host load varies
and the clip is muted. The default product overlay remains unchanged.

### Private QEMU AudioRecord input probe

Build a separate fixture for a disposable ARM virt VM with only
`snd-aloop` on card zero. Never stage it on hardware or in the product.
The default build still tests output. Do not mix the files from the
two builds. Stage both binaries and their generated service file
using the same paths, labels and UIDs as the output test. Keep the
VM disconnected from real audio devices. No new grants are needed
to run the experiment. A policy denial or privacy mute is a failure.

```sh
python3 -B polaroid/android/build_audio_loopback.py --record "$AOSP" "$PRODUCT" "$PRIVATE/record"
python3 -B polaroid/check_audio_boot.py record --synchronized "$CONSOLE" "$LOGCAT"
```

Supply nonempty logcat files from one run, oldest first. The graphics
service verifies that the driver is Loopback and submits 88,200 frames
to playback device 1 in one write. The central second contains 100
indexed stereo blocks. The shell service checks the generic ARM machine
and loopback module, then opens AAudio input with MMAP disabled and
com.android.shell attribution. In this AOSP build it uses AudioRecord
through the primary HAL on capture device 0. Only counters and status
are logged. No samples are saved.

The check requires successful, overlapping services, the matching HAL
input open, the full stimulus and all 100 blocks in order at 441-frame
intervals without a reported client overrun. It does not certify the
physical microphone or uninterrupted HAL operation outside the signal.
The finite source can underrun after the trailing silence.

In the first VM experiment (before adding the generic machine guard),
AudioSystem returned EX_SECURITY for com.android.shell with source 6.
AAudio reported AAUDIO_ERROR_INTERNAL and the reader exited with status 1.
The source completed, but that does not prove recording. The audio
service was available before PackageManager assigned the initial default
permissions. The record fixture now waits for sys.boot_completed=1.
This changes only its start trigger. The playback probe still starts
during the boot animation. No permissions or SELinux rules change.

In a delayed trial AudioRecord opened, started and read its first block.
It detected 21 distinct markers out of 100, nine consecutive at best,
with two gaps and zero client overruns. The verifier rejected this run.
In another trial createRecord exceeded the 3 + 2 second TimeCheck limit
while opening the HAL input. The writer completed before the reader
could confirm opening the stream. The reader eventually received SIGALRM.
Neither run proves usable recording.

Two concurrent ARM guests with the default 3 + 2 second limit also
restarted audioserver after SIGABRT. The video guest timed out in
listAudioPorts and the rotation guest in setVolumeIndexForGroup.
The latter call completed after 7111 ms. Other services also stalled
for several seconds. Retest each guest alone before attributing these
timeouts to the HAL. No physical audio path was active.

The updated writer waits up to 80 seconds for the first complete
AudioRecord block. The shell gate first resets the nonpersistent
debug.mid4x10.record_ready property. The reader signals readiness after
its first read and clears the property at the end of capture. The writer
requires a successful ALSA drain. Use --synchronized to require both
markers in order. The original command remains available for earlier
logs. Always deploy both test binaries from the same build. The fixture
belongs only in a fresh disconnected guest.

For a separate QEMU timing experiment the guest uses
audio.timecheck.timeout_duration_ms=6000 and
audio.timecheck.second_chance_duration_ms=4000. These match the AOSP
emulator values in media/utils/TimeCheck.cpp. The probe guest did not
advertise ro.boot.qemu and otherwise used 3000 and 2000 ms. Keep the
watchdog enabled and leave the tablet configuration unchanged.

#### Optional VM109 capture experiment

In the 21/100 run the kernel copied all 88,200 stimulus frames before
the source underrun. The primary HAL separately reported 106 empty
4096-frame reads and inserted silence. A zero client overrun count
alone cannot establish that AudioRecord received the indexed signal.

Use a disposable VM checkout of `$AOSP/hardware/interfaces`. Apply
the transfer, sink and PCM patches in that order as described above.
For VM109, add the following patch last, then rebuild and stage the
entire `com.android.hardware.audio` APEX in the isolated guest.
The input patch also applies after transfer and sink without the PCM
experiment. Leave the product and physical device unchanged.

```sh
patch="$PWD/polaroid/android/mid4x10-audio-input.patch"
git -C "$AOSP/hardware/interfaces" apply --check "$patch"
git -C "$AOSP/hardware/interfaces" apply "$patch"
python3 -B -m unittest discover -s polaroid -p test_audio_boot.py
```

In `audio/aidl/default/alsa/StreamAlsaMonoPipe.cpp`, the synchronous
single-device input now uses a nonblocking pipe writer. ALSA clocks
capture. The worker retries a full pipe after 1 ms and advances by the
number of frames accepted on a partial write. The reader waits up to
five buffer durations, capped at 500 ms (about 464 ms for 4096 frames
at 44100 Hz). A short read still logs a warning and inserts silence.
The output path is unchanged.

Compare the synchronized input fixture with and without this patch.
Keep the same TimeCheck values above and the same VM vendor properties
`ro.hardware.audio.tinyalsa.period_size_multiplier=8` and
`ro.hardware.audio.tinyalsa.period_count=32`. Check the number of HAL
silence insertions and the kernel XRUN positions separately. Use the
same `record --synchronized` command for both runs. All 100 markers
must still arrive in sequence with no spacing errors or client overruns.

The synchronized control with the original input path opened AAudio
but timed out in createRecord before completing the measurement. With
the input experiment, AudioRecord started, consumed one block, and
signaled the producer. ALSA drained 88,200 frames. The client reported
3,300 blocks including 3,200 silent blocks and 100 unique markers in one
run, with no short blocks, repeats, jumps, spacing errors or client
XRUNs. All three fixture processes exited successfully. This confirms
the virtual input path in one run, not the physical microphone or a
repeatable fix for service timeouts.

For a separate post-boot measurement, install the two files from
[after_boot](../ram/audio_loopback/after_boot) in the disposable VM copy.
Replace the test service file under `/system/etc/init/` and place
`mid4x10-record-boot.sh` under `/system/etc/`. Use the same synchronized
binaries, input patch and loopback device. Leave the WebView probe disabled.
The shell waits for the system broadcast to user 0 to appear as finished
in the activity history, then requires at least 15% idle CPU time in
two consecutive 10-second samples, excluding I/O wait. A timeout,
missing history or failed dump cannot release the audio services.

```sh
python3 polaroid/check_audio_boot.py record --after-boot "$CONSOLE" "$OLDER_LOGCAT" "$LATEST_LOGCAT"
```

Include all log segments from this boot in chronological order.
This mode also checks the UserController completion callback and
synchronized capture. One ARM VM boot passed with 100 ordered markers,
no gaps or repeats and no client overruns. The earlier synchronized
run passes the original check but lacks the required post-boot evidence.

The product selects the vendor APEX com.android.hardware.audio and the
AOSP effects configuration. The core AIDL v4 manifest advertises default,
r_submix and bluetooth. Android 17 converts the XML primary module to
default and creates the remote submix ports in Configuration.cpp. The
Bluetooth module exposes A2DP headphones, speakers and generic output.
Radio transport and actual headset pairing still need hardware tests.

The primary mix uses one stream per direction, signed 16-bit stereo at
44100 Hz. Both directions share the stock 11.2896 MHz clock. The codec
HiFi DAI requires two channels even for the built-in microphone. The
framework must convert other sample rates. PrimaryMixer defaults to
card 0, device 0, also used for the built-in microphone whose address the
AIDL converter sets to bottom. Check card ordering before enabling any
other audio cards. Leave ro.boot.audio.tinyalsa.simulate_input and
ro.boot.audio.tinyalsa.ignore_output false.

The stock Module::populateConnectedDevicePort rejects external connections.
The patch accepts analog headphone and headset output with predefined
profiles only on ro.product.vendor.device=mid4x10. The adjusted
ModulePrimary.cpp compiled separately to ARM EABI5 using Soong's vendor
flags. This verifies compilation only. Test the service after building the
APEX and confirm audio patches in dumpsys media.audio_policy. Check for
dropped transfers under load in the emulator timing logic in StreamPrimary.
Physical switching requires jack detection and the codec's Playback Path
and Capture MIC Path controls. Verify mute sequencing before speaker tests.
Keep snd-aloop out of the product.

From the fork root, after building xsdc, run the policy test with xmllint,
pkg-config, libxml2 headers and a C++17 compiler installed on the host.

```sh
AUDIO_PRODUCT="$AOSP/out-mid4x10/target/product/mid4x10" \
    python3 -B -m unittest discover -s polaroid -p test_audio_policy.py
```

This expands the audio makefiles, checks AIDL registrations, validates
the assembled XML against the Android 17 schema and builds the C++ reader
with the AOSP xsdc tool. It verifies routes, PCM settings and volume-table
inclusion without starting a second platform build.

## Connectivity and Wi-Fi station

The Android 17 [Connectivity loader](https://android.googlesource.com/platform/packages/modules/Connectivity/+/refs/tags/android-17.0.0_r1/bpf/loader/NetBpfLoad.cpp)
rejects a 32-bit kernel and 32-bit processes on recent Linux versions.
This is an experimental, unsupported configuration. The patch changes
those architecture decisions for Polaroid mid4x10 userdebug on ARM32
Linux 7.3.x with device API 37. It leaves the non-LTS diagnostic, kernel
feature checks and program loading in place. It also checks two distinct
64-bit map entries before loading objects. Re-evaluate the patch on every
kernel, platform or Tethering APEX update. A stock replacement APEX can
restore the startup failure. This does not establish Android compatibility
or Google app support.

The loader also selects the bundled dscpPolicy.o and netd.o on this product.
They inline the functions that the @funcs objects call via BPF pseudo-calls.
ARM32 JIT in Linux 7.3.9 does not implement these calls. Other targets keep
the AOSP selection. The [kernel probe](../kernel/README.md#android-networking)
exercises the shared map check with Bionic and documents the required ARM
counter patch and [SLUB configuration](../kernel/README.md#socket-storage-for-android-17). The complete loader, SELinux
permissions, pinned maps, netd, DNS, NetworkStack and data usage enforcement
have not yet run together. Check the loader exit status, kernel BPF sysctls,
actual cgroup attachments and netd logs on the assembled system. Mainline
xt_quota is distinct from Android's xt_quota2. The optional
[quota2 integration](../kernel/README.md#android-global-transfer-alert)
allows BandwidthController to install and refresh the 2 MiB alert in
the ARM VM. Check framework delivery before relying on usage limits. Do not treat the QEMU test as an Internet test.

The product uses the AOSP vendor wpa_supplicant binary and its AIDL v5
manifest. A single on-demand init service creates no saved networks.
post-fs-data prepares the wifi-owned sockets directory. The vendor template
disables P2P. WifiNative can fall back to wlan0 without a vendor IWifi HAL.
Only station mode is declared. Verify the source contract with

```sh
NETWORK_PRODUCT="$PROD" python3 -B -m unittest discover -s polaroid -p test_network.py
```

For an Android 17 VM with the Wi-Fi feature installed, add
`--wifi-services` to check_framework_boot.py. It correlates the
supplicant VINTF lookup with the same system_server that registered
WifiService and started scanning and connectivity services. It checks
native nl80211 selection and initialization on the worker thread.
The enforcing guest reached phase 500 with Wi-Fi disabled by default.
This confirms framework initialization only. The diskless QEMU test
with a separate test client covers association and DHCP independently.

A later disposable guest enabled Wi-Fi after sys.boot_completed. With
two hwsim radios, Android brought wlan0 up in STA_SCAN mode and switched
the same interface to STA_CONNECTIVITY. Three scans found no BSS. There
was no AP or saved network. The first command passed and the second
correctly returned 2. Supply private logcat segments in chronological
order, including the Zygote fork. Neither check proves IP connectivity.

```sh
python3 -B polaroid/check_wifi.py "$CONSOLE" "$OLDER_LOGCAT" "$LATEST_LOGCAT"
python3 -B polaroid/check_wifi.py "$CONSOLE" "$OLDER_LOGCAT" "$LATEST_LOGCAT" --associated
```

With the isolated hwsim AP, the association check subsequently passed
during a live connection. The guest reported a connected network but
a null IP address. Android logged NETWORK_SELECTION_DISABLED_DHCP_FAILURE
and the supplicant disconnected locally 59.7 s after connecting. A new
association also ended without a lease. The fixture server had exited
before link-up. Run the association check again at the end of each
observation and require a separate DHCP acknowledgement and assigned
address before reporting an Android IP connection.

After retrying ENETDOWN during AP startup, two disposable VMs entered
ConnectedState on their second association. In the first attempt the
DHCP client had already requested shutdown before ClientModeImpl
started its pre-DHCP work. In the successful exchange Android requested
192.0.2.2 from 192.0.2.1, confirmed a 3600 s lease and installed
192.0.2.2/24 on wlan0. Both later Wi-Fi status samples showed that IP.
In one run the shell observer had timed out before the lease arrived.
Only the other passed the combined check. It used a 2412 MHz station
frequency list and had an earlier SystemUI restart. Do not infer a
clean boot or a causal role for the channel restriction.

Build the [guarded hwsim fixture](../ram/wifi_guest/README.md) outside
the checkout for new runs. Three independent builds produced identical
staging files. An isolated ARM test confirmed refusal without the
marker or both radios and a successful DHCP exchange with them. The
full Android runs above used the earlier private test harness. The
guarded build also passed the full exchange in a fresh enforcing guest.
One snapshot contained an empty address marker. A later snapshot of the
same guest contained the complete marker and passed all checks.

The following checker consumes private evidence from the isolated
two-radio test. The standard image alone does not include this AP.
Use a fresh guest with the synthetic open midlab AP on wlan1,
a single-address test responder and the Android AIDL station on wlan0.
The fixture has no external network, DNS or default gateway service.
Use a console and logcat segments from the same observation. JOIN is a
private copy of /data/local/tmp/mid4x10-vm-join from that guest.
Do not publish the logs or copy this setup to the tablet.

```sh
python3 -B polaroid/check_wifi_guest.py "$CONSOLE" "$JOIN" "$OLDER_LOGCAT" "$LATEST_LOGCAT"
```

Add `--no-iwifi` for the station fallback check. The same system_server
must report skipping vendor HAL start and createStaIface in order,
once each. A positive service manager VINTF lookup for IWifi/default
in either stream fails this check. AIDL supplicant is still required.
A matched enforcing boot passed the combined check below. Android enabled
the station after user 0 broadcast delivery. The peer confirmed an HTTP
reply and 99 subsequent station polls covered more than five minutes
without a disconnect. Two other archived runs contained a disconnect
and failed the link checks. These are isolated virtual radios on an open
network. There is no physical RTL8723BS or Internet result.

~~~sh
python3 -B polaroid/check_wifi_guest.py --no-iwifi --after-boot "$CHECK_DIR" \
    --http-peer "$PEER_PROOF" --link-window "$CONSOLE" "$JOIN" "$@"
~~~

Pass the rotated logcat paths oldest first as positional shell arguments.
For the optional test in test_wifi_guest.py set WIFI_HWSIM_CONSOLE,
WIFI_HWSIM_FOLDER (parent of mid4x10-vm-check and mid4x10-vm-join),
WIFI_HWSIM_PEER and WIFI_HWSIM_LOGS (paths separated by the host path
separator). The test adds a conflicting IWifi lookup to a private copy
of the console and requires only the no_iwifi_branch check to fail.

The check requires service lifetimes, BSS discovery and a current
association, a DHCP exchange on one NetworkStack thread, IpClient
address assignment and WifiClientModeImpl connection state. The guest
observer must also have exited successfully with request=0,
state=associated and ipv4=assigned from cmd wifi status. A stale
association or timed-out observer fails. The check prints only the
names of conditions. The default test uses an open network. The optional
[WPA2 check](../ram/wifi_guest/README.md#wpa2-on-the-android-station)
requires a separate protected run. Neither profile tests Internet access.

A separate run with the earlier responder reconnected using an
unexpired lease. In this case Android requested the cached address
with no server identifier instead of sending DISCOVER. Verify that
exchange separately with the same inputs and `--reconfirm`. This mode
requires a valid cache lifetime, the INIT-REBOOT request, the expected
ACK packet, lease confirmation and the same final connection checks.
The ordinary four-message exchange and the cached exchange each failed
the opposite check. A new guest must still pass the ordinary test before
claiming initial address acquisition.

### Optional fixed interface in the hwsim VM

Without a vendor HAL, WifiNative requests wifi.interface from system_server
and falls back to wlan0. This triggered an SELinux denial even in guests
where DHCP worked. In the two-radio fixture Android owns wlan0 and the
test AP owns wlan1. The VM-only experiment preserves interface teardown
and returns wlan0 without reading that property only for the exact
environment flag supplied by mid4x10-vm-wifi-iface.rc. With the vendor
HAL or without the flag the original selection logic still applies.

Use a separate VM checkout. From this repository, first test the
unmodified source and the patched methods on the host.

```sh
(
    set -e
    python3 -B polaroid/android/wifi_vm/check_wifi_native.py "$AOSP"
    patch="$PWD/polaroid/android/wifi_vm/wifi-native-vm.patch"
    cd "$AOSP/packages/modules/Wifi"
    echo "796fd5f8997ae3228cc05e7002c8d9f8c7d77dca339aa52d76af9296e46d22c6  service/java/com/android/server/wifi/WifiNative.java" | sha256sum -c -
    git apply --unidiff-zero --check "$patch"
    git apply --unidiff-zero "$patch"
)
```

Rebuild com.android.wifi and its service-wifi precompiled artifacts
together. Stage [the VM flag](wifi_vm/mid4x10-vm-wifi-iface.rc) as
/system/etc/init/mid4x10-vm-wifi-iface.rc in the disposable guest only.
The rc alone does not change AOSP behavior. The Java test exercised
80 simulated STA/AP sequences, including vendor HAL handling and
custom property values. With the new APEX and flag in one enforcing guest,
the first association timed out waiting for DHCP. After reassociation,
the complete DHCP and framework check passed without a wifi.interface
denial. No Internet or physical station test was involved.

The SD tree keeps the physical radio off. Verify power sequencing, SDIO
enumeration, legal firmware and regulatory data first. Then confirm wlan0,
AIDL startup and scanning with SELinux enforcing. Test WPA2 association,
DHCP, DNS, HTTPS, sleep and reconnect with Bluetooth audio active. Keep
credentials, BSSIDs, packet captures and radio firmware out of the fork.

## Bluetooth transport

For a disposable QEMU boot, pass `--bluetooth-vhci` to image_boot.py
to load hci_vhci.ko before switching root. This option can accompany
`--wifi-hwsim` and `--audio-loopback`. It cannot accompany board
radio firmware. The default module list remains unchanged. Loading
the transport alone does not attach a controller. A userspace peer
must open /dev/vhci and handle HCI packets. Check service registration
and Binder callbacks separately before attempting framework pairing.
The partial framework image advertised Bluetooth via handheld permissions
without declaring IBluetoothHci/default. That combination caused repeated
Bluetooth process aborts. Check both the permissions and the VINTF manifest.

The product selects com.android.bt through base_system and adds
android.hardware.bluetooth-service.default for IBluetoothHci/default.
The stack uses A2DP source, AVRCP target, GATT, HID host and object push.
The existing audio APEX provides the Bluetooth audio provider. Hardware
audio offload is unverified. ueventd assigns /dev/rfkill to bluetooth
with mode 0600. The board policy labels this node separately and permits
the default Bluetooth HAL to open, read and write it. The node multiplexes
radio switches. Check that toggling Bluetooth leaves Wi-Fi connected.

Linux owns the physical H5 UART through serdev. Android's NetBluetoothMgmt
uses the management channel to locate hci0, then binds HCI_CHANNEL_USER.
H4 framing here describes packets on that socket. Do not attach another
userspace driver to ttyS1. The default HAL waits indefinitely for an HCI
index. Confirm that firmware loading and registration finish before testing
the Settings toggle. A missing controller can leave initialization pending.

The [VHCI test](../kernel/README.md#virtual-bluetooth-controller) exercises
the unmodified transport and packet parser from hardware/interfaces/bluetooth.
The Android 17 H4Protocol::Send full-write path increments bytes_written
but returns total_bytes minus unchanged remaining_bytes. The test verifies
the actual callback payloads. The separate monolithic SELinux policy build
includes bluetooth.te. The socket test runs in the early Bionic test guest
without the Android service manager or enforcing HAL domain. The product
still needs a full boot with SELinux enforcing, service registration, BR/EDR
pairing, BLE discovery, file transfer, HID input and A2DP playback tests.

### Waiting for a missing controller on ARMv7

On the single-core DW guest without a controller, the main thread of
`vendor.bluetooth-default` spent 516.07 CPU seconds in 612.62 guest seconds
between samples 360 and 480 (84.2% of one core). We matched the init PID to
the UID-bearing logcat and read the thread's user and system counters from
the guest kernel. The last HAL message was waiting for HCI index 0.

The default AOSP loop requests the management index list again immediately
after each empty reply. A 500 ms poll timeout alone never throttles replies
already in the queue. The following optional change keeps listening for
Index Added and refreshes the list on timeout. It retains exact-index
preference and larger-index fallback. A disconnected socket ends the wait.
Initialization still requires a real controller or a QEMU fixture.

From the fork root, first test against unmodified Android 17 sources.
Apply only in a separate build checkout and rebuild the vendor service.

```sh
sh polaroid/android/bluetooth_vm/check_wait.sh "$AOSP"
git -C "$AOSP/hardware/interfaces" apply --check "$PWD/polaroid/android/mid4x10-bluetooth-wait.patch"
git -C "$AOSP/hardware/interfaces" apply "$PWD/polaroid/android/mid4x10-bluetooth-wait.patch"
```

With the Polaroid lunch environment selected in that checkout, run
`m android.hardware.bluetooth-service.default`. Preserve the existing
vendor executable mode, owner and SELinux context in any disposable copy.
The host test links the management implementation to local packet sockets.
It checks quiet waiting after an empty response, delayed attachment, timeout
recovery, controller selection and EOF. The original source failed the quiet
wait check. This test does not exercise UART, radio power or pairing.

The updated wait patch also handles an interrupted read or write and
returns failure when a timeout refresh cannot be sent. The prior version
could return the last poll result (zero) as a controller index. The test
reproduced this with a request for index 1. It also checks that unrelated
command completions cannot select an adapter, that a rejected or incomplete
index list fails and that an Index Added event has no payload. All ten
local scenarios passed. Replace the earlier patch in a clean tree and
rebuild the vendor service. No AIDL or kernel changes are required.

The Android 37 ARMv7 vendor executable linked successfully. Separate
Bionic guests compiled the same management source and tested delayed
virtual VQ0 controllers. ROM 0 took 2,074 ms with 30 ms of thread CPU
and ROM 1 took 2,048 ms with 31 ms of thread CPU. The expected 88 and
96 fragments matched. Both guests passed two HCI resets and ACL echoes.
These probes do not exercise the full Binder service or establish the
cause of the intermittent framework timeout during boot phase 1000.

The full Android 17 single-core DW guest used a fresh data overlay each
time. All three passed both desktop checks. Only the vendor service changed
for the third run. The controller was absent in all three. No adapter
connection or power savings on hardware can be inferred.

| Samples 360 to 480 | Elapsed guest s | HAL main thread CPU s | Core idle s |
| --- | ---: | ---: | ---: |
| Original | 612.62 | 516.07 | 0.00 |
| Original repeat | 612.49 | 513.17 | 0.00 |
| Patched | 610.35 | 0.54 | 507.22 |

Use the same kernel's debug symbols to locate the task by PID in the
`init_task.tasks` list. Take the difference of `utime + stime` for its
leader and separately of `kernel_cpustat.cpustat[CPUTIME_IDLE]` on CPU 0.
These are nanoseconds. Divide by the elapsed `jiffies_64` difference
converted with CONFIG_HZ=100. The patched leader used 0.09% of the core
and idle time was 83.1%. These guest counters exclude host emulation cost.

### Bluetooth HCI over Binder in QEMU

For a serial controller use the [H5 client procedure](../README.md#android-hci-client-over-h5).
Its `--h5` build omits the local VHCI thread and device permissions.
The VHCI procedure below continues to use the original client.

Run from the fork root. Set `AOSP` to an Android 17 checkout and `PRODUCT` to its built ARMv7 mid4x10 product directory. Choose a new private `OUT` outside both trees.

```sh
python3 -B polaroid/android/build_hci_vm.py --host-only
python3 -B -m unittest discover -s polaroid -p test_hci_vm.py
python3 -B polaroid/android/build_hci_vm.py "$AOSP" "$PRODUCT" "$OUT"
python3 -B polaroid/check_hci_vm.py "$CONSOLE" "$LOGCAT"
```

The host test sends HCI Reset and an ACL packet over a local packet socket. It also checks malformed lengths. The ARM build consumes the generated Bluetooth V1 NDK headers, vendor library and bionic objects from the existing product.

Use only a disposable VM copy. Pass `--bluetooth-vhci` to image_boot.py for first-stage module loading. Keep the product's unmodified `android.hardware.bluetooth-service.default`, its VINTF fragment, init service and vendor libraries. Install the test client as `/vendor/bin/hw/mid4x10-vm-hci` with mode 0755, and its rc in `/vendor/etc/init`. Merge the fixture policy and file contexts when compiling the VM policy. Merge the two device rules into `/vendor/etc/ueventd.rc` without duplicating existing rules. The VM permission XML in `/vendor/etc/permissions` disables the framework Bluetooth feature so that the probe has exclusive use of the simulated controller. Keep these changes out of tablet images.

Use a single console boot and its UID-bearing threadtime logcat, including the HAL start and client completion. The checker correlates both process IDs with UID 1002, SELinux domains, VINTF queries and a successful client exit. PIDs may repeat across boots, so retain the two files as a pair. It reports no raw log content.

The prototype passed the remote AIDL service, HCI Reset and ACL echo checks through Linux VHCI. The standalone client exited successfully after 15 seconds. A separate boot with the rebuilt client repeated the reset and echo in about 31 seconds. The checker rejected an early snapshot that lacked the final callback evidence. Pairing, BLE, physical RF, RTL8723BS firmware and the framework Bluetooth stack remain outside this test.

For a separate VM with framework Bluetooth enabled, build the persistent controller in a new directory.

```sh
python3 -B polaroid/android/build_hci_vm.py --controller --host-only
python3 -B polaroid/android/build_hci_vm.py --controller "$AOSP" "$PRODUCT" "$OUT"
python3 -B polaroid/check_hci_vm.py --controller "$CONSOLE" "$LOGCAT"
```

Use the same VM module, HAL, policy and destinations as above. Install the controller executable and matching rc together. Keep the product Bluetooth feature and install the product BLE XML from this output. Omit the probe's `mid4x10-vm-no-bluetooth.xml`. The two modes share a service name and cannot run together. This check covers the first 26 Linux HCI commands and their reply lengths for this kernel. Framework startup, scanning, pairing and physical RF need independent verification.

The controller build passed all 26 initialization exchanges in an ARM VM. The default probe and the persistent controller both matched the binaries used in their respective guests byte for byte.

For a full Android boot use the same console and concatenate the private
UID-bearing logcat segments in chronological order, starting before
the system_server fork. Each option below includes the controller check.

```sh
python3 -B polaroid/check_hci_vm.py --android ble "$CONSOLE" "$LOGCAT"
python3 -B polaroid/check_hci_vm.py --android on "$CONSOLE" "$LOGCAT"
```

In a guest with the persistent virtual controller the Bluetooth app
bound AdapterService, initialized the default AIDL HCI service and
received the second reset callback. An intermediate capture passed
BLE_ON and failed ON. Both later captures from the same boot passed ON,
including the framework state broadcast. Of 58 commands, Linux issued
the first 26. The controller returned unknown command for vendor opcode
0xfd53. This did not prevent startup. A later SystemUI
background task was denied a read of bluetooth_lea_prop. The HCI audit
rejects Bluetooth-related denials, so the passing captures cover the
startup interval only. No peer was paired and this test
cannot establish radio, audio profile or physical firmware support.

### Verify a Bluetooth LE scan in a disposable ARM guest

The opt-in controller schedules one synthetic nonconnectable advertisement
one second after enabling LE scanning. Reset and scan disable cancel
a pending report. The regular controller sends no advertisements.

```sh
python3 -B polaroid/android/build_hci_vm.py --controller --ble-advertisement "$AOSP" "$PRODUCT" "$HCI_OUT"
python3 -B polaroid/android/build_ble_probe.py "$AOSP" "$PRODUCT" "$BLE_OUT"
```

Use the persistent controller setup above with its generated service file.
Stage MidBleProbe.apk under /system/app/MidBleProbe with the normal system
app labels. Use fresh VM data with SELinux enforcing and the framework
Bluetooth feature enabled. Only in this marked, isolated VM after user 0
boot completion, launcher focus, adapter ON and confirmation of the test
package path, run as the guest shell.

```sh
pm grant --user 0 org.mid4x10.bleprobe android.permission.BLUETOOTH_SCAN
log -t VMcheck 'starting BLE probe after BOOT_COMPLETED'
cmd activity start --user 0 -n org.mid4x10.bleprobe/.Probe
```

Check one console and its ordered UID log from startup through scan disable.

```sh
python3 -B polaroid/check_hci_vm.py --android scan "$CONSOLE" "$LOGCAT"
```

The Activity requires a caller with DUMP permission and requests only
BLUETOOTH_SCAN with neverForLocation. It checks the fixed synthetic
address and type, manufacturer payload, name, RSSI and legacy report
flags. The host checks both the callback and the HCI disable command
because stopScan returns no status. This covers neither pairing nor RF.

The full Android 17 ARM run passed. The controller received scan enable,
disable and enable again before the first report. The initial pending
report was cancelled. The application matched the one 39-byte HCI event
after the restart. The controller then confirmed scan disable 69 ms
after the application reported its stop. Only the test scan permission
was granted. No location or Bluetooth connect permission was needed.

### Lockscreen icon transitions on low RAM builds

A two-core virtual SD guest reported a ContentProvider ANR for SystemUI.
The captured main thread was constructing DeviceEntryIconView while
adding the default entry section. The stack included AnimatedVectorDrawable,
VectorDrawable and PathParser.nCreatePathDataFromString. A snapshot does
not establish which operation consumed the timeout. A separate Launcher3
watchdog crash in the same boot involved WindowContext.finalize.

In a private Polaroid source tree, keep the SettingsLib patch below and
apply this optional change before building SystemUI. It skips registration
of animated transitions only when ActivityManager reports low RAM.
The VM sets ro.config.low_ram=true. State registration, accessibility,
touch handling and authentication remain on their existing paths.

```sh
python3 -B polaroid/android/systemui/check_entry.py "$AOSP"
git -C "$PRIVATE_AOSP/frameworks/base" apply --check "$PWD/polaroid/android/systemui/entry.patch"
git -C "$PRIVATE_AOSP/frameworks/base" apply "$PWD/polaroid/android/systemui/entry.patch"
```

The host test compiles the patched Kotlin initializer and transition method
with counting substitutes. It checks the unmodified order of setup calls
and reads the ten source XML resources containing 36 vector paths.
Ordinary, low RAM and ordinary configurations requested 10, 0 and 10
transition drawables. This measures calls only. Check lock and unlock
states, accessibility, input, wake and SystemUI survival in Android before
drawing conclusions about responsiveness.

In a later 1 GiB four-core trial with shared WM Shell, Android killed
SystemUI after a ContentProvider ANR before WebView started. The main
thread was opening an XML drawable inside AnimatedVectorDrawable.inflate
during DeviceEntryIconView construction. The trace alone cannot identify
the slow provider or prove that icon inflation caused the timeout.
The installed shared Shell control matched its own signed build, but
its constructor lacked the low RAM branch. The separate low RAM build
contained it. Apply entry.patch and shared-shell.patch together in the
private source tree to test both changes.

Verify the optimized constructor in the actual Android 17 APK before
staging. This check is specific to the current R8 instruction layout.
Omit --shared-shell for the standalone low RAM control.

```sh
python3 -B polaroid/check_entry_apk.py "$LOCAL_SYSTEMUI_APK" \
  "$AOSP/prebuilts/sdk/tools/linux/bin/dexdump" --shared-shell "$OUT/host/linux-x86/bin/aapt2"
PYTHONPATH=polaroid python3 -B -m unittest test_entry_apk test_stage_systemui
```

The combined APK passed both checks. Staging changed only SystemUI.apk
and its ARM ODEX and VDEX. All 152 desktop references matched again
after installing the one-buffer audio APEX. In a four-core 1 GiB guest,
the brightness sweep reached 25%, 75% and 50%. The single dismissal
request passed the credential check but all 16 focus polls expired.
The early dump still showed NotificationShade with a keyguard sleep
token and Launcher3 as the focused app. SystemUI then logged the
LOCKSCREEN to GONE transition before BOOT_COMPLETED finished. The
original desktop processes and final window sample passed independently.
The wake failure remains fatal. The live check now identifies a valid
final desktop in this case. Replay still fails the early focus check.
WebView never ran during this first attempt.

Before boot, compare the installed APK with the expected signed output.
This check targets the three-DEX Android 17 ARM VM build. Pass a matching
private product directory to regenerate the pair in a temporary directory.
The product must have the boot images, window libraries, boot classpath
inputs and dex2oatd64 host tool from the same build.

```sh
python3 -B polaroid/check_systemui_art.py "$VM_SYSTEM" "$EXPECTED_SYSTEMUI_APK" \
  --rebuild "$VM_PRODUCT"
UI_CONTROL="$CONTROL_SYSTEM" UI_PRIORITY="$PRIORITY_SYSTEM" PYTHONPATH=polaroid \
  python3 -B -m unittest test_systemui_art
```

The two private control images had identical SystemUI APKs. Each passed
the ordered OAT 275 location, DEX signature, VDEX 027 checksum and boot
image checks. Substituting the old ODEX on the priority image failed the
boot checksum check. With the original SystemUI and priority boot images,
dex2oat produced byte-identical ODEX and VDEX using package.odex and
--generate-build-id. Without these options the ODEX differed in size by
60 bytes. File checks alone cannot confirm which process Android started.

To stage a trusted local SystemUI build on a fresh copy of the priority
desktop, provide the private product, APK and SDK apksigner jar. Keep the
original card and system untouched. Use the same Launcher3 in both trials.

```sh
python3 -B polaroid/prepare_vm_copy.py "$PRIORITY_DESKTOP" "$UI_DESKTOP" \
  --vm-systemui "$PRIORITY_PRODUCT" "$LOCAL_SYSTEMUI_APK" \
  "$AOSP/prebuilts/sdk/tools/linux/lib/apksigner.jar"
python3 -B polaroid/check_systemui_art.py "$UI_DESKTOP" "$LOCAL_SYSTEMUI_APK"
python3 -B polaroid/check_finalizer_image.py "$UI_DESKTOP" trial --desktop
```

This option accepts the original VM APK or the shared Shell control,
each only with its own matching priority ODEX. It verifies
both signatures and requires identical signer certificates and manifests.
It rebuilds the ARM pair, checks all three files, ownership, 0644 modes and
SELinux labels and publishes the private copy only after e2fsck. Supply
only trusted build outputs. A matching test certificate does not identify
the source changes in a build.

A rehearsal used the signed older-graph SystemUI control on a disposable
copy of the shadow Launcher3 desktop. Only SystemUI.apk, SystemUI.odex
and SystemUI.vdex changed among regular files. All 152 boot references
matched. An unchanged APK was rejected without creating the output.
The rehearsal does not include the low RAM icon patch.

The subsequent signed ARM build included the entry patch and lazy LE
Audio check. In the optimized DeviceEntryIconView constructor, seven
addState calls preceded isLowRamDeviceStatic. Its nonzero result jumped
over ten getDrawable and ten addTransition calls to the accessibility
delegate. The control constructor had no low RAM branch. Inspect the
constructor again after changing the build graph or optimizer.

```sh
"$AOSP/prebuilts/sdk/tools/linux/bin/dexdump" -d "$LOCAL_SYSTEMUI_APK" |
  awk '/\] com.android.systemui.keyguard.ui.view.DeviceEntryIconView\.<init>:/{show=1}
       show && /^    #/{show=0} show'
python3 -B polaroid/check_systemui_art.py "$UI_DESKTOP" "$LOCAL_SYSTEMUI_APK" \
  --rebuild "$PRIORITY_PRODUCT"
```

Only the APK and ARM ODEX/VDEX contents changed among regular files
on the new desktop copy. The pair reproduced byte for byte and all 152
boot references matched. The virtual SD image matched the control outside
the 2 GiB system partition at 300 MiB. The four-core guest registered the
Rockchip render node. The control, preverified WebProbe and low RAM
SystemUI guests all passed the early wake and final desktop checks,
user 0 completion, LVDS presentation, PWM sweep and dummy USB checks.
No RCU stall was reported through the final window observation in
these three runs. This does not isolate a speedup from the icon change.

In the low RAM guest a kernel audit denial interrupted logcat immediately
after the complete screenTurningOn record. The PWM reader keeps both
records when both terminators are present. The denied system_suspend
read of total_time_ms remains visible. This desktop vendor CIL contains
only the parent sysfs_batteryinfo rule for power-monitor. The separate
AXP192 wakeup label trial used newer rules. The packaged brightness
test must use framework-res.apk from the staged image (129), as the
build tree used for ART tools still contained the original value (102).
Both earlier video runs failed after the desktop. The control had 60
first-frame mismatches and the preverified probe timed out without a
confirmed window sample. The low RAM guest also lost audioserver after
the provider loaded. Its listAudioPorts sample measured 6378921 us
elapsed, 162514 us of thread CPU and 11 major faults.

### SystemUI and Bluetooth LE Audio in QEMU

The AOSP 17 SettingsLib audio sharing check reads the dynamic switcher
mode even when neither broadcast role can use it. In a separate VM
source checkout, apply the optional patch before building SystemUI.

```sh
python3 -B polaroid/android/bluetooth_vm/check_leaudio.py "$AOSP"
git -C "$AOSP/frameworks/base" apply --check "$PWD/polaroid/android/bluetooth_vm/settingslib-lazy-leaudio.patch"
git -C "$AOSP/frameworks/base" apply "$PWD/polaroid/android/bluetooth_vm/settingslib-lazy-leaudio.patch"
```

The JVM test extracts both real methods and simulates adapter results,
exceptions, profile flags and mode values. All 1,125 decisions matched.
Only 35 combinations required a mode read. This covers stable inputs.
The order of reads changes, so a concurrent Bluetooth state change needs
a separate test. No policy rules change. A configuration that enables
the fallback profiles can still require the protected property.
In two fresh guests the Android adapter ON check passed after SystemUI
completed startup. Neither trace contained the earlier Bluetooth LE
property denial. Keep the APK and its ART files together.

## Local Realtek inputs

Optional for the initial build. For a private build, set VQ0_DIR to the
backup directory containing rtl8723bs_VQ0_fw and rtl8723bs_VQ0_config.
Use a dedicated local AOSP tree with no build in progress. Run from the
fork root before checking the product. The staging tool refuses to write
inside the fork or replace an existing directory.

```sh
mkdir -p "$AOSP/vendor/polaroid/mid4x10"
python3 -B polaroid/ram/rtl_vq0.py "$VQ0_DIR" "$AOSP/vendor/polaroid/mid4x10/rtl_bt"
python3 -B polaroid/android/check_product.py "$AOSP"
```

With this directory present the product installs the verified VQ0 pair
under /vendor/firmware/rtl_bt as rtl8723bs_fw.bin and rtl8723bs_config.bin.
The original firmware container includes both ROM revisions. The Linux
driver selects one at runtime. Do not copy the VHCI test module or the
test stream into the device image. Do not publish the private vendor
directory or the system image containing those inputs. Physical radio
nodes remain disabled. See the [driver test](../kernel/README.md#rtl8723bs-vq0-firmware-check).

## Accelerometer and display rotation

Use the [input kernel profile](../kernel/README.md#physical-keys-and-motion-sensor).
The board product adds a vendor Sensors AIDL v3 service with one continuous,
non-wakeup accelerometer. It requires the real STK8312 IIO buffer and the
named configfs hrtimer. The service searches for the chip by name, checks
the active scale and trigger, requests signed XYZ with boottime timestamps
and disables the buffer on deactivation. It samples at 100 Hz and selects
samples for the requested period. There is no hardware FIFO, wake sensor,
direct channel or data injection. Power consumption has not been measured.

In the integrated 1 GiB guest, SensorService quantized the old
nominal 6 g maximum from 58.8399 to 58.6232 m/s². A negated signed
8-bit sample can reach +128 steps. The HAL now advertises the full
magnitude of 128 × 0.4616 m/s² without changing sample conversion,
handles, timing or the AIDL version. Rebuild the service before using
the stricter probe. The isolated ARM test confirmed both metadata
values, 20 and 40 ms queues, four rotations and two flat poses.
The framework's minimum power clamp is not a measurement.

The integrated VM also logged an enforcing denial for the Sensors HAL
reading and writing the system server's memfd:MessageQueue labelled
system_server_tmpfs. The board-kernel guest reproduced the denial
and reported errors activating handle 1. Neither guest has a physical
accelerometer. Repeat the queue check separately from range validation
and confirm actual events before claiming framework rotation.

#### VM experiment with the SELinux memfd class

Linux 7.3.9 recognizes `memfd_class`. The unmodified Android 17 policy
has rules for `memfd_file` but the ARM VM boot logs report the capability
as zero. To test it, apply the following change to a separate disposable
AOSP checkout before building the VM product. Rebuild the platform and
precompiled policies together. Keep the system, system_ext, product
and vendor files from the same build.

```sh
git -C "$AOSP/system/sepolicy" apply --check "$PWD/polaroid/android/mid4x10-vm-memfd.patch"
git -C "$AOSP/system/sepolicy" apply "$PWD/polaroid/android/mid4x10-vm-memfd.patch"
```

With the same generated platform configuration, checkpolicy emitted
one extra CIL statement. A separate secilc trial with neverallow checks
enabled reproduced the original policy byte for byte, then changed only
the capability bit. The list of permissive domains was unchanged
(userdebug su only). A private image with the new policy and matching
digests reported `memfd_class=1` during boot. The change affects all
memfd users. Keep it out of the tablet build pending regression tests.

```sh
python3 -B polaroid/check_sensor_boot.py "$CONSOLE"
```

The check requires matching service PIDs and ordered manifest lookups
through the boot property. It rejects observed sensor and queue denials.
The old integrated image failed this check. The guest with the capability
enabled passed through sys.boot_completed=1. Absence of a denial cannot
prove that any sensor samples were delivered.

For the full Android QEMU test, add `--sensor-source` to image_boot.py
with the input test module and rk3126-midb147pce51-sd.dtb in the kernel
build directory. This uses the same simulated ADC ladder and fixed
accelerometer pose 5 as the isolated stream test. No module is added by
default. The runner checks for a single load with the requested parameters
before init switches root. This check passed on the 1 GiB guest and
rejected the console from the earlier guest without the source.

To select a different fixed orientation, pass `--sensor-source --sensor-pose 2`.
The simulated STK8312 then reports raw (0, -21, 0), mapped to positive X by
the HAL. Poses 1 through 4 correspond to positive Y, positive X, negative Y
and negative X. Poses 5 and 6 give positive and negative Z. The optional
selector requires the QEMU source. It never writes a running device's
sensor settings.

The physical IIO sysfs path does not match the simulated one. In the
private VM build only, map the IIO path prefix from
/devices/platform/2005a000.i2c/i2c-2/2-003d to /devices/i2c-0/0-003d in
both genfs contexts and ueventd rules. Rebuild the policy and matching
digests. Verify that only the expected path changes in the decoded policy
and that no permissions were added. The module check alone does not
verify the HAL, SensorManager callbacks or screen rotation.
Build and run the [SensorManager probe](../ram/sensor_manager_probe/README.md)
to check delivery through the framework and completion of flush().

In an enforcing ARMv7 guest with 1 GiB RAM, the shell started the probe
after the user 0 broadcast finished. SensorManager delivered 81 events
with increasing timestamps spanning 1,606,449,312 ns. The application
checked the vector against (0, 0, +9.6936 m/s²) and received one flush
completion. This is a fixed synthetic pose through the full Android
framework. It does not measure real-time jitter or test display rotation.

In a separate boot with `--sensor-source --sensor-pose 2` and the
ROTATE action, the focused application collected 25 events over
471,482,816 ns at 1024×600. After it requested FULL_SENSOR,
WindowManager changed display 0 to ROTATION_90. The application received
a portrait configuration and collected 23 events over 486,188,512 ns
at 600×1024 with focus. The host verifier accepted both windows.
The fixed input tests switching orientation policy inside the app.
The test did not rotate the launcher or move a physical accelerometer.

The HAL transform is (-Y, -X, -Z) from the vendor DTB's layout 6
and the [Rockchip 3.10 layout table](https://github.com/rockchip-linux/kernel/blob/release-3.10/drivers/input/sensors/sensor-dev.c).
Replay the matched stock kernel blocks with the private files outside Git.

~~~sh
STOCK_DTB="$STOCK_DTB" STOCK_BOOT="$STOCK_BOOT" STOCK_RECOVERY="$STOCK_RECOVERY" \
  PYTHONPATH=polaroid uv run --no-project --with unicorn python -B -m unittest test_stock_sensor
~~~

The layout switch in sensor_probe generated the same signed matrix.
The STK8312 report block applied it correctly to 768 synthetic post-filter
inputs (each signed byte on each axis with the others zero). Stock counts
use a factor of 46875. The test checks the HAL source for axis order and
sign only. It does not equate that factor to SI units, execute Android
code, sample the chip or verify the mechanical orientation.
Keep the low accuracy flag until calibration. Verify four edges plus both
horizontal positions against the raw chip readings, then the framework's
reported XYZ values. Verify that turning the tablet actually rotates an
unlocked activity and leaves it steady when flat.

For the product build, after staging the board directory, run
`m android.hardware.sensors-service.mid4x10` in the lunch environment.
For the isolated ARM test use the Mesa build directory containing the
ARM sysroot and a separate output directory. The platform build must
have produced the v3 sensors NDK library, Binder, FMQ and Bionic.

~~~sh
python3 -B polaroid/android/build_sensor_probe.py "$AOSP" "$MESA_BUILD" "$PROD" "$SENSOR_OUT"
python3 -B polaroid/ram/bionic_smoke.py "$AOSP" "$INPUT_BUILD/arch/arm/boot/zImage" \
    --product "$PROD" --first-stage --input "$INPUT_BUILD" --sensors "$SENSOR_OUT"
~~~

The standalone service and test were cross-linked with API 37 ARM
libraries. The test runs the service implementation under UID/GID 1000
in a separate guest process. A small guest registry supplies a normal
Binder handle for passing file descriptors. The client supplies sealed
memfd regions because the RAM guest lacks Android property services.
The test applies the attribute permissions from ueventd.rc to virtual
IIO device 0, requests 20 and 40 ms periods, checks samples and flush
metadata, rejects invalid handles and reinitializes the queues.

The host then feeds 120 timestamped FMQ samples from six synthetic poses
into the AccelSensorJudge class extracted at runtime from the local AOSP
WindowOrientationListener.java. The harness supplies Java stubs for the
surrounding services and loads the default tilt limits from config.xml.
It checks proposals 0, 1, 2 and 3 and two flat poses without a proposal.

### Sensor queue and lifecycle regression

Two failures were isolated in the ARM guest.

* A stalled framework reader filled the FMQ. A blocking write could wait
  100 ms per sample while the service held the I/O mutex. Disabling the
  sensor took 859 ms with a four-event queue and a 250 ms reader pause.
  The service now publishes without blocking and retries on IIO polls.
  It retains up to 64 pending entries, discards excess samples during a
  longer stall and reserves one extra slot for flush metadata. Repeated
  flushes at capacity share a count but produce separate completions.
  Deactivation discards unpublished data before the next activation.
* A separate intermittent hang occurred while the Binder thread was
  reporting statistics. Guest stack samples resolved through the local
  unstripped libbinder to BinderStatsPusher, defaultServiceManager and
  WaitForProperty. The minimal guest has no servicemanager.ready property.
  The test links the AOSP FakeServiceManager for incidental lookups such
  as binder_stats_consumer. The HAL still runs across a process boundary
  using a remote kernel Binder and two shared queues. The installed
  service has no dependency on the test registry.

The same --sensors command now runs 12 stalled-reader cycles per boot.
It alternates disable and reactivation, three ordered flush completions
and a replacement queue while active. Nine pauses last 250 ms and three
last 850 ms. The longest flush test expects exactly four FMQ samples
plus 64 pending samples before three completion records. It also checks
that streaming resumes, disabled queues stay silent and reactivation
starts with a fresh timestamp. The 500 ms command deadline is a guest
regression threshold, not a physical latency measurement.

The combined SELinux policy compiled and passed a separate virtual SD boot.
The standalone FMQ test does not run Android's service manager, ueventd, enforcing
sensor domain or a foreground activity. Verify actual IIO sysfs paths,
permissions, FMQ allocation, service registration and wake on hardware.
The standalone test does not establish a successful Soong system image.

### AOSP Health AIDL V5 on ARM32

The product selects android.hardware.health-service.example. Its default
implementation reads Linux power_supply through BatteryMonitor. Use the
[SD input build and AXP192 test modules](../kernel/README.md#axp192-battery-and-input-monitor)
and a separate output directory. The Android 17 product build must have
generated the Health V5 NDK sources, host hidl-gen, Binder, libhidlbase
and platform runtime libraries. MESA_BUILD provides the ARM sysroot.

~~~sh
python3 -B polaroid/android/build_health_probe.py "$AOSP" "$MESA_BUILD" "$PROD" "$HEALTH_OUT"
python3 -B polaroid/ram/bionic_smoke.py "$AOSP" "$INPUT_BUILD/arch/arm/boot/zImage" \
    --product "$PROD" --first-stage --input "$INPUT_BUILD" --power --health "$HEALTH_OUT"
~~~

The guest uses the AOSP Health class, InitHealthdConfig, BatteryMonitor,
generated parcels and Binder interface. Health and Sensors share the
isolated Binder harness and run on separate boots. The harness applies
the Binder modes from Android 17 init.rc and drops supplementary groups
and switches to UID/GID 1000 before constructing the service. Only the
test client changes simulated registers. The service discovers supplies
via sysfs. The client checks the remote interface version, reads whole
HealthInfo parcels and queries current and capacity individually.

| Simulated input | Result from Health |
| --- | --- |
| Charging with AC and USB online | 4127 mV, +434000 µA, estimated 97% |
| Discharge with both offline | 3696 mV, −511500 µA, estimated 16% |
| Transient voltage read error | 0 mV, previous level retained |
| AC present but unusable, USB online | Not charging, 97% |
| Battery removed | Absent, 0%, previous level cleared |
| Reinserted with ADC disabled | Present, 0%, current unavailable |

Two cycles exercise error recovery. A separate observer receives four
oneway IHealthInfoCallback notifications across registration, explicit
update calls, unregistration and registration again. The test checks
that a duplicate unregistration returns EX_ILLEGAL_ARGUMENT.

The test does not start the production HealthLoop, system service manager
or Java BatteryService. Verify automatic uevent delivery, suspend alarms,
SELinux access and real gauge calibration on the tablet. Missing ADC data
after removal can appear as 0% even with the battery present. Verify ADC
availability before relying on Android low-battery shutdown.

### Automatic power notifications and suspend in QEMU

Use a fresh SD input build with RTC support, the simulation modules and
the Health probe above. The host build needs the ARM static property
serializer and parser from the Android init build. Run this as a separate
guest from the explicit Binder update test.

~~~sh
python3 -B polaroid/ram/bionic_smoke.py "$AOSP" "$INPUT_BUILD/arch/arm/boot/zImage" \
    --product "$PROD" --first-stage --input "$INPUT_BUILD" --power \
    --health "$HEALTH_OUT" --health-loop
~~~

This test starts AOSP HalHealthLoop with the regular HealthLoop source
and the stock filterPowerSupplyEvents socket filter. In the isolated
guest, a helper mounts bpffs, loads and pins just this filter, initializes
a minimal Bionic property area and signals bpf.progs_loaded. The helper
passes the kmsg descriptor specified by the service rc. The guest keeps
early kmsg lines to verify filter attachment. Registration uses the AOSP
test service manager. Binder requests use the loop's polling descriptor.
The service runs as UID 1000 with WAKE_ALARM and BLOCK_SUSPEND.

After registration the client only changes the simulated power source.
The monitor polls at five-second intervals. Each expected callback must
arrive within eight seconds, before the shortest periodic refresh. The
test checks the actual timerfd intervals in order (60, 600, 60 seconds)
as power changes from AC plus USB to battery and back via USB.

While discharging, the guest arms a separate five-second BOOTTIME_ALARM
and requests Linux suspend-to-idle. It checks the kernel suspend success
counter, a single additional rtc-pl031 interrupt and one timer expiration.
The client then checks two more automatic transitions after resume. The
older kernel without RTC support could set timer intervals while awake
but failed the PL031 prerequisite. The test only runs with the QEMU
simulation modules. It does not test the physical HYM8563, deep suspend,
Android SystemSuspend, Java BatteryService or full-system BPF loading.

### USB device mode

Use the [USB kernel profile](../kernel/README.md#usb-peripheral-and-functionfs).
The platform mounts configfs during init and discovers the UDC through
/sys/class/udc. The board rc uses a separate integer value 2 for
sys.usb.configfs to keep the legacy Android and generic mode 1 triggers
inactive. The latter expect mtp.gs0 and ptp.gs1. Here all functions
use FunctionFS. Mainline unbinds on an empty name written as a single
newline. ADB combinations wait for sys.usb.ffs.ready before binding.
This does not change ADB authorization or persist a debugging setting.

The per-mode IDs come from init.rk30board.usb.rc in the private boot
archive. The stock tablet also reported 2207:0011 in mtp,adb mode.
These IDs apply only to this board. No hardware serial is embedded.

| Functions | USB VID:PID |
| --- | --- |
| adb | 2207:0006 |
| mtp | 2207:0001 |
| mtp,adb | 2207:0011 |
| ptp | 2207:0002 |
| ptp,adb | 2207:0012 |

Verify these against a local capture with STOCK_CPIO pointing to boot.cpio,
USB_DTB pointing to the generated board DTB and STOCK_DTB pointing to the
original DTB when running test_usb.py. No private files are needed for
the static trigger checks.

The property-based path targets Android's legacy USB manager. A state
property alone cannot prove a successful bind. Validate enumeration,
authorized adbd sessions, lock-screen restrictions, real MTP/PTP file
transfers, hotplug and suspend on the physical connector. No USB host,
accessory mode or tethering support is claimed.

Tested on Linux 7.3.9 in ARM QEMU with 512 MiB. All five compositions
enumerated with the expected device and interface descriptors. All
14 bulk transfers passed. Linux accepted the AOSP OS descriptor version
0x0001 with a compatibility warning (it expects 0x0100). The SD boot
probe separately verified init mounted all three FunctionFS instances
under enforcing SELinux by reading /proc/self/mounts from a test process.
It did not run adbd or system_server. The test image occupied 9568256
bytes of the 12582912-byte legacy boot slot.

For a full Android guest, add `--usb-dummy` to the existing
`polaroid/image_boot.py` command. Use the VM kernel with its matching
`drivers/usb/gadget/udc/dummy_hcd.ko`. The virtual host and device
live inside one guest. No physical USB device, network bridge, forwarded
port or host ADB client is needed. The default omits the module.
The console check verifies first-stage module loading only. Inspect
enumeration, adbd binding, sys.usb.state and dumpsys usb separately.
Keep diagnostic dumps private. Even successful enumeration does not
test authentication or transfers from a computer.

### Platform Binder service discovery

This test extends the virtual SD boot with Android 17 servicemanager,
the standard service rc and platform service contexts. Use the normal
platform binary, not the recovery or vendor variant. After lunch, build
`m servicemanager plat_service_contexts libbinder_ndk android.hardware.sensors-V3-ndk libfmq`
and the bootstrap prerequisites above. From the fork root run

```sh
python3 -B polaroid/android/build_sensor_probe.py "$AOSP" "$MESA_BUILD" "$PROD" "$SENSOR_OUT"
python3 -B polaroid/sd_boot.py "$USB_BUILD" "$PROD" "$AOSP" "$POLICY_DIR" \
    "$PRIVATE/MIDB147PCE51.dtb" "$PRIVATE/boot.img" "$PRIVATE/recovery.fixed" \
    --stock-layout "$PRIVATE/param2.bin" --usb --servicemanager "$PROD" --sensor-hal "$SENSOR_OUT"
```

Omit `--sensor-hal` for the registry alone. The program accepts a
separate service staging tree in place of the second PROD argument.
It must contain system/bin/servicemanager, system/etc/init/servicemanager.rc
and system/etc/selinux/plat_service_contexts. Place any additional ARM
shared objects in system/lib. The loader falls back to the product tree
and checks for conflicts with the init libraries. During the ongoing
systemimage build the test used a private staging tree with the AOSP
platform sources compiled separately using product Soong flags, including
libvintf. No simultaneous second build wrote to the active output tree.

Tested under enforcing SELinux on a single virtual Cortex-A7 with 512 MiB.
The guest initializes the foreground cpuset for ProcessCapacityHigh and
mounts binderfs before starting servicemanager. A UID 2000 diagnostic
client in the dumpstate domain looks up the remote manager three times
and pings it. The board's standalone Sensors process starts through
sensors.rc as UID 1000 in hal_sensors_default. A second diagnostic client
checks the VINTF declaration, obtains a remote AIDL V3 interface and calls
getSensorsList. It verified the STK8312 name, vendor, handle and type.
Removing the board XML from a disposable copy caused registration to
fail and the client to exit with status 40. The old FMQ probe still
tests simulated samples independently.

The test uses a minimal framework root, the product device manifest,
the board's actual sensor fragment and a shared test library directory.
The registry probe alone does not activate APEXes or generate production
linker namespaces.
The registry probe does not exercise IIO sampling, framework SensorService,
physical orientation or app access. Keep the diagnostic clients and
test-only executable labels out of the installed system.

### Device manifest and service discovery

Restage both polaroid_mid4x10.mk and manifest.xml together. Android
17 libvintf loads vendor fragments only after finding a vendor manifest
(system/libvintf/VintfObject.cpp, fetchDeviceHalManifest). The product
sets DEVICE_MANIFEST_FILE so build/make/core/main.mk requests
vendor_manifest.xml under system/vendor/etc/vintf. Service declarations
stay in their modules. The root sets target level 202604 for this port.

Run the full product check above, then after building the host tool run

```sh
VINTF_PRODUCT="$PROD" python3 -B -m unittest discover -s polaroid -p test_vintf.py
```

This uses an in-tree OUT_DIR. It invokes AOSP assemble_vintf on the
source fragments for Sensors, Health, audio, Bluetooth, supplicant,
mapper, allocator and composer. It checks declarations only. Installation
in the final image, APEX activation and framework compatibility still
require separate verification.

The SD sensor test uses the host assembler when present, with the
product policy version 202604. Earlier bootstrap builds without the
tool use the source manifest. Two ARM32 boots with the assembled root
passed registry lookup and FMQ streaming. Omitting only the vendor root
in a disposable image left sensors.xml in place but made both client and
server lookups fail. The client exited with status 40.

### Sampling through the registered Android HAL in QEMU

Rebuild the sensor binaries as above. Build the virtual SMBus and ADC
module against the same kernel as the SD guest.

```sh
make -C "$USB_BUILD" M="$PWD/polaroid/kernel/input-test" MO="$USB_BUILD/input-test" ARCH=arm LLVM=1 modules
```

For this guest only, add `polaroid/ram/sensor_client.te` to the normal
monolithic test policy's m4 domain inputs. Include the following additional
genfs entry alongside the board's genfs_contexts before compiling that
policy. Keep both additions outside the product policy.

```text
genfscon sysfs /devices/i2c-0/0-003d/iio:device u:object_r:vendor_mid4x10_accel:s0
```

Use that policy directory and append `--sensor-stream` to the SD command
above. First-stage init loads the QEMU-only module from the ramdisk, with
button thresholds from the build DTB and simulated position 5. The test
adapts only the I2C path in the board's ueventd rules. The virtual machine
uses the real Linux STK8312 driver, IIO hrtimer and Android ueventd.
The diagnostic dumpstate domain cannot share its memfd with the HAL.
A dedicated test client domain shares just its own queue memory and
supports the Binder callback. No product domains gain access to dumpstate.

With SELinux enforcing, the UID 2000 client looked up the UID 1000 HAL,
requested a 20 ms period, checked ten increasing timestamps and XYZ
(0, 0, +9.6936 m/s²), received FLUSH_COMPLETE, deactivated the sensor
and verified that another flush was rejected. In a disposable ramdisk,
changing only the module option to pose=6 reversed Z and caused client
exit 53 as expected. This covers the driver-to-AIDL path. It leaves
framework SensorService, physical wiring, axis calibration and on-screen
rotation to be verified on the tablet.

One 4 GiB virtual SD run hit the 45 second timeout after the system
superblock read, before the ext4 mount and HAL startup. Three immediate
repeats with the same configuration passed. The cause of the isolated
first-stage stall remains unknown. The harness keeps the timeout and
reports individual failures without retrying.

In the full Android guest, first-stage init loaded dummy_hcd and the
virtual host detected a high-speed device. Seven repeated UDC writes
returned EBUSY. The first snapshot after sys.boot_completed=1 showed
dummy_udc.0, configfs mode 2, config and state adb and a running adbd.
Despite exit code 0, dumpsys usb produced zero bytes on stdout and
reported a missing service on stderr. Require a nonempty report and
check stderr. SystemServer gates UsbService on USB host, accessory
or emulator detection. UsbService separately checks the legacy
/sys/class/android_usb before creating UsbDeviceManager. The UDC
overlay alone cannot enable either startup path.

### Start UsbService on a device-only UDC

For the Android 17 r1 framework, run the host test before applying
the patch. It uses three unmodified AOSP source files, a temporary
directory and JDK 21. The test compiles both startup conditions
with simulated feature flags, controller names and sysfs visibility.

```sh
python3 -B polaroid/android/usb/check_gate.py "$AOSP"
patch="$PWD/polaroid/android/usb/udc-service.patch"
git -C "$AOSP/frameworks/base" apply --check "$patch" &&
    git -C "$AOSP/frameworks/base" apply "$patch"
```

Restage the board overlay and SELinux files, then rebuild the system
image including services.jar and its preoptimized dependents. Existing
USB host, accessory, emulator and android_usb paths keep their old
conditions. The new path requires the UDC monitor settings below,
a controller name from init and a readable state file at service
startup. It does not wait for a late controller. The guest-only label
covers dummy_udc.0 and is excluded from the tablet product.

All 4096 host combinations passed. Verify the service in an enforcing
boot using a private dumpsys usb capture. Require a zero return code,
empty stderr, a populated device handler and agreement with the UDC.
Check cable changes separately. A startup decision does not prove a
state notification, successful authorization or data transfer.

For the passive VM test only, stage [snapshot.rc](usb/snapshot.rc) as
/system/etc/init/mid4x10-vm-check.rc and [snapshot.sh](usb/snapshot.sh)
as /system/etc/mid4x10-vm-check.sh on a private copy of the guest.
The /system/etc/mid4x10-disposable-vm marker must contain exactly
`mid4x10-vm183` followed by a newline. Keep normal system file labels
and mode 0644. Never include these files in the tablet product.
Boot a fresh, isolated guest with `--usb-dummy` and no forwarded ports.
The shell service takes one snapshot after sys.boot_completed and
another after the user 0 broadcast. Wait for the service to exit with
status 0 and extract /data/local/tmp/mid4x10-vm-check privately.

```sh
python3 -B polaroid/check_usb_manager.py "$PRIVATE_SNAPSHOT_DIRECTORY"
```

The checker requires both reports, their digests, the expected
ADB-only guest properties, a running daemon and a connected, configured
device handler with applied functions. It does not open a connection.
The original unpatched guest failed both snapshots, including the
second one after Android finished delivering BOOT_COMPLETED.

With ADB authentication enabled, the unpatched control still produced
two empty reports and missing-service errors. After the framework
change and the VM state label, UsbDeviceManager reported CONFIGURED
295 ms after its initial legacy state read failed with ENOENT.
The guest script exited with status 0. Both reports passed the host
check with current_functions_applied, connected and configured true.
The first reported screen_locked=true and the second false. The
controller was dummy_udc.0 and both the requested and active USB
configuration were adb. Six repeated UDC writes returned EBUSY at
startup. This remaining issue needs a separate reconnect test.
There was no external client, host approval prompt or file transfer.

#### Check a single cold USB start

In VM183 the same daemon opened ep0 seven times. Six one-second
FUNCTIONFS_BIND waits expired while init processed other startup
actions. After the first successful UDC write, six more actions each
hit EEXIST on f1 and EBUSY on the UDC. The board now queues an event
for each ADB mode and rechecks the requested mode and configfs version
when handling it. This preserves retries on genuine failures and does
not infer a successful bind from sys.usb.state.

Only the board RC changed among 3583 paths in the VM186 comparison.
After the synchronous flags health check, usbd requested adbd through
ctl.start at 138.87 s. The deferred board action ran at 140.27 s with
the service already running. A single bind action at 153.13 s wrote
the UDC successfully at 153.38 s. The dummy host detected High Speed
at 153.70 s. Both locked and unlocked manager snapshots from that
same boot passed the combined check below. This tests initial setup
only. Host authorization and reconnection remain unverified.

The Polaroid RC now sets `sys.usb.adb.disabled=1` during init and
after stopping adbd in mode `none`. Android 17 adbd opens FunctionFS
and signals readiness before checking this property. Its USB thread
then waits without starting the one-second bind timeout. All three
ADB compositions clear the flag after the UDC write attempt. An
unsuccessful write can still cause retries. Leave ADB authorization
enabled. No TCP listener or persistent setting is added.

Install the RC and `sepolicy/system_ext/property_contexts` together
in the device tree before building the system image. The exact boolean
property uses the existing `ffs_config_prop` read permission in adbd.
The previous RC ignores this new label. An older daemon without the
property wait can still retry. This board has no separate vendor USB
role switch controlling the same flag.

For a fresh guest without mode switches or reconnects, use

```sh
python3 -B polaroid/check_usb_manager.py "$PRIVATE_SNAPSHOT_DIRECTORY" \
    --cold-boot-log "$PRIVATE_SERIAL_LOG"
```

The optional serial check requires one daemon start, one deferred
board action, one bind action and one dummy host enumeration. It
rejects failed board commands even after enumeration. Init may omit
fast successful command lines. The two manager reports remain required.

To replay the first minute after the initial ADB descriptor write,
capture the early DW serial console twice with the same system image,
first without a UDC and then with `--qemu-monitor-usb`. Retain at least
60 seconds of kernel timestamps after the first descriptor line,
before the framework opens the MTP and PTP control endpoints.

```sh
USB_NO_UDC_LOG=/private/no-controller.log USB_DUMMY_LOG=/private/host.log \
    PYTHONPATH=polaroid python3 -B -m unittest test_usb_manager.UsbManagerTest.test_wait_for_controller
```

A private ext4 copy of the DW guest with the new RC and property
context passed both cases. In the first minute the same guest without
a controller previously logged 50 descriptor sets. It now logged one.
With dummy_hcd the guest logged one set and enumerated at High Speed
at 116.59 s. Both compatibility warnings about bcdVersion remain in
each ADB setup. The test stops before user unlock and file transfers.

### Remaining ARM32 BPF compatibility issues

The [kernel wakelock test](../kernel/README.md#wakelock-accounting-on-armv7)
covers only the wakeup-source objects. A successful bpfloader exit can
coexist with the following separate failures in the 7.3.9 guest.

* The timeInState and dmabufIter objects require kernel BTF for field
  offsets. The original kernels lacked it. Before enabling accounting,
  check the tracepoint layout and field widths. The timeInState declaration
  uses an eight-byte prev_state where ARM32 has a four-byte long. Its
  next_pid lands at offset 56 instead of 52. The DMA-BUF iterator also
  assumes eight-byte pointers and size_t. Offset relocations alone cannot
  fix read widths.
* The fuseMedia loader requests /sys/fs/fuse/bpf_prog_type_fuse. This
  mainline kernel lacks that Android extension. In the previous guest,
  vold and FuseDaemon both observed the missing feature and vold set
  ro.fuse.bpf.is_running to false. Standard FUSE remains available.
* Four UprobeStats objects read beyond the ARM32 pt_regs size of 72
  bytes. Enabling UPROBE_EVENTS in a separate build compiled the kernel
  attachment path but cannot repair the BPF register layout. Three
  event records also differ between producer and ARM32 consumer.
  BitmapEvent uses 168 versus 160 bytes, BinderTransaction 152 versus
  140 and AccessibilityEvent 288 versus 276. Validate both ends before
  using the telemetry.

#### ARM32 generic UprobeStats samples

The Android 17 r1 UprobeStats checkout at `7cffa93ccbe6` builds BPF
with eight-byte longs. The ARM32 daemon uses four-byte longs. This
also affects CallResult (88 versus 44 bytes) and CallTimestamp (16
versus 8). GenericInstrumentation reads an eight-byte value at offset
72, outside the ARM register frame. Its loop also attempts eleven
writes into ten register slots.

Run from the repository root with an unmodified AOSP module, Android
Clang and llvm-objcopy on PATH and a QEMU virt compatible ARM kernel
with BPF_SYSCALL and BPF_EVENTS. The runner patches a temporary copy.

```sh
python3 -B polaroid/ram/uprobe_smoke.py "$AOSP" "$TEE_SD_OUT/arch/arm/boot/zImage"
```

The test checks the two record sizes and field offsets for BPF, ARM32
and AArch64. On Linux 7.3.9 in a diskless Cortex-A7 guest the verifier
rejected the original detail program at offset 72. It accepted the
patched detail program and six timestamp programs with a temporary
ring buffer. No probes were attached. Separate ARMv7 builds of the
regenerated bindings and libuprobestats_core succeeded.

To try the patch in a dedicated RK3126 Android source tree, save the
absolute path first and rebuild the whole UprobeStats APEX. Package
the daemon and BPF objects together. Do not mix the old ARM consumer
with the new producer. The compiler flag assumes an ARM32 kernel.

```sh
patch="$PWD/polaroid/android/mid4x10-uprobe32.patch"
git -C "$AOSP/packages/modules/UprobeStats" apply --check "$patch"
git -C "$AOSP/packages/modules/UprobeStats" apply "$patch"
```

The raw sample contains r0 through r9 and PC from r15. ARM Quick
can pass arguments in register pairs, on the stack or in floating
point registers. On ARM32 the handler rejects requests to turn
positions alone into Java argument values. This guard has compiled
but still needs a daemon runtime test.

For the userdebug integration run, the product build commands rebuilt
the ARMv7 Rust bindings, dependent libraries, daemon and generic BPF
object in private staging. Only `bin/uprobestats` and
`etc/bpf/uprobestats/GenericInstrumentation.o` changed in the staged
payload. The package passed host_apex_verifier, outer signer comparison
and AVB verification. The system copy retained the APEX's ownership,
mode 0644 and system_file label. All 2660 other regular files matched
the comparison image before the usual QEMU-only staging.

For a fresh build use `m com.android.uprobestats systemimage` after
selecting the tablet product and applying the patch. Ensure the product
uses the rebuilt uncompressed APEX. Add `--check-generic-uprobes` to the
[virtual monitor test](../README.md#android-slot-with-a-virtual-op-tee-monitor)
to check the guest console before temporary files are removed. A saved
serial log from a single boot can be checked separately.

```sh
python3 -B polaroid/check_uprobe.py "$CONSOLE"
UPROBE_LOG="$CONSOLE" python3 -B -m unittest discover -s polaroid -p test_uprobe.py
```

In two runs with a stored SD selector, one CPU and virtual OP-TEE,
Android pinned two maps and seven generic programs. The loader exited successfully
before Zygote and SurfaceFlinger started. The previous console had
both maps but failed on the first generic program and was rejected.
Pinning does not demonstrate attachment, delivery to the daemon or
correct Java argument decoding. ArtTest, ProcessManagement and
DisruptiveApp still failed to load, as did the separate fuseMedia
extension.

A separate `board_sd.py --selector-record` run used the same updated
2 GiB system before VM staging. Its private 4 GiB image passed full
system readback and reached the pre-IRQ checkpoint with the board
device tree. This stops before Android loads any APEX. The physical
tablet has not run this image.

#### ARM32 Quick entry probes

The following patch extends the generic patch above on the board-specific
Android 17 r1 tree. Apply it **after** mid4x10-uprobe32.patch. Build the
entire APEX including its Rust bindings and daemon, then the system image.
Both patches target a 32-bit kernel. Keep the unmodified source tree for
the standalone test. Use Android Clang on PATH and a Linux host C compiler
for the synthetic frames.

```sh
python3 -B polaroid/ram/quick_smoke.py "$CLEAN_AOSP"
patch="$PWD/polaroid/android/mid4x10-quick32.patch"
git -C "$AOSP/packages/modules/UprobeStats" apply --check "$patch"
git -C "$AOSP/packages/modules/UprobeStats" apply "$patch"
# In the configured Android build shell at the AOSP root:
m com.android.uprobestats systemimage
```

The previous programs assumed ARM64 SP and PC offsets. The ARM32 frame
places SP at byte 52 and PC at byte 60. For direct instance method entry,
ART passes ArtMethod in R0, the receiver in R1 and the first two
single-word parameters in R2 and R3. See GetStackOffsetOf in
`art/compiler/optimizing/code_generator.h` and GetNextLocation in
`code_generator_arm_vixl.cc`. Each preceding dex word reserves four
bytes even if passed in registers, in addition to the method slot.
These offsets are specific to the Android 17 signatures.

| Method | Stack offsets in bytes at entry |
| --- | --- |
| updateDeviceIdleTempAllowlist | adding 16, duration 20–27, type 28, reason code 32, reason 36, calling UID 40 |
| bindServiceLocked | intent 16, flags 28–35, calling package 56 |
| setComponentEnabledSetting | calling package 24 |
| startActivityAsUser | request code 36, flags 40, user ID 52, incoming user check 56 |

A host fixture executes the patched C decoders with synthetic registers,
stack words, strings and ring buffers. It exercises both halves of each
64-bit value and the bind flag filter. Six event layouts were checked for
ARM32, AArch64 and BPF with Android Clang r584948b and r596125. The
allowlist, bind and activity records now use fixed-width fields and
occupy 296, 656 and 160 bytes respectively. A producer-only update can
make the old ARM daemon misinterpret samples. Updating the daemon alone
leaves the old BPF context accesses incompatible. Install or revert
the complete APEX as a unit. The original generic-only check remains
available for older images.

The private package passed host_apex_verifier, AVB verification and
comparison of the outer signer with the product. The system image
retained the APEX ownership, mode and label and 2660 other regular
files were unchanged. In the virtual DesignWare SD guest with the
Crypto v1 model, the Android loader pinned all seven objects' maps
and programs before Zygote and SurfaceFlinger. A separate diagnostic
card with the updated system reached second-stage init in QEMU.

```sh
python3 -B polaroid/check_uprobe.py --all-objects "$NEW_CONSOLE"
UPROBE_LOG="$GENERIC_ONLY_CONSOLE" UPROBE_ALL_LOG="$NEW_CONSOLE" \
  python3 -B -m unittest discover -s polaroid -p test_uprobe.py
```

The loader result does not establish attachment or telemetry delivery.
The tested kernel has CONFIG_UPROBE_EVENTS unset. Linux 7.3.9
`arch/arm/probes/uprobes/core.c` decodes ARM instructions and lacks
Thumb support. The ARM ART compiler emits Thumb2. Also,
GetNopUprobeMethodEntryHookAddress in
`art/runtime/arch/arm/entrypoints_init_arm.cc` returns null. The
startActivityAsUser test retains its existing map name but the
ARM32 decoder expects direct AOT entry, never the ARM64 JIT stub.
Managed object field offsets and runtime string decoding remain
unverified. The BitmapAllocation, Binder and Accessibility record
mismatches described above and the separate fuseMedia error remain open.

#### ARM32 accounting experiment

Use a dedicated Android 17 r1 source checkout for this board. This
patch sets the kernel-width flag on two BPF objects in that checkout.
Do not apply it to a product using a 64-bit kernel, even if its Android
applications use 32-bit ARM. In a separate kernel build enable DWARF5
and DEBUG_INFO_BTF with pahole 1.31, then check boot memory again.
The first BTF build exceeded the modeled decompressor limit.
Use the [size-optimized profiles](../kernel/README.md#experimental-android-btf-builds)
for repeat tests.
The default board build does not enable these options.

```sh
patch="$PWD/polaroid/android/mid4x10-bpf32.patch"
git -C "$AOSP/system/bpfprogs" apply --check "$patch" &&
    git -C "$AOSP/system/bpfprogs" apply "$patch"
```

Rebuild timeInState.bpf and dmabufIter.bpf and include them in the
system image. The test rebuilt just these objects using the product
Clang r584948b flags with MID4X10_RK3126_KERNEL32, then updated a
private copy of the guest. The later packaged image was checked separately below.
Compare a boot on the original kernel, one with BTF only and one
with both changes. For each, save a private logcat spanning BpfLoader-rs
startup through suspend service initialization and run

```sh
python3 -B polaroid/check_wakelock.py "$PRIVATE_LOGCAT" --accounting
```

Without BTF both objects failed with errno 3. With BTF alone the
timeInState loader error disappeared, but the code still used the
wrong next_pid offset. The DMA-BUF iterator failed with errno 13
because the relocated context access used four bytes in an eight-byte
slot. With both changes the loader attached and pinned iter_dmabuf
and reported no error for timeInState. The test uses aligned 8-byte
iterator arguments and 4-byte nested ARM pointers. The 64-bit inode
field remains intact. The Android consumer still has a 32-bit inode
field. Validate real allocation sizes, names, large inode handling
and per-UID CPU counters before relying on these statistics. The
fuseMedia and UprobeStats failures remain separate.

#### Accounting in the dual SD desktop guest

The later ARM product image and the staged desktop copy contained
byte-identical timeInState and dmabufIter objects. Disassembly showed
next_pid reads at 52 and six DMA-BUF helper lengths of 4, 4, 8, 4, 4,
4 bytes. The unmodified comparison objects used 56 and six lengths of
8. In the two-core SD guest, the accounting check above passed on
threadtime logcat from BpfLoader-rs and android.system.suspend-service.
This checks loader events and does not establish counter accuracy.
The missing fuseMedia program type and four incompatible UprobeStats
objects were still reported. Loading ordinary FUSE remains independent
of these optional extensions.

### Verify the UDC path in a built tablet image

From the repository root run these read-only checks with the SD kernel
build, its device tree, the private factory DTB and an unmounted system
image. Use the Android 17 SDK dexdump supplied with the source tree.

```sh
python3 -B polaroid/check_udc.py "$ANDROID_BUILD" "$ANDROID_BUILD/rk3126-midb147pce51-sd.dtb" \
    "$STOCK_DTB" polaroid/android/mid4x10/sepolicy/vendor/genfs_contexts
python3 -B polaroid/audit_image.py "$TABLET_RAW" --variant tablet --adb-auth \
    --usb-framework "$AOSP/prebuilts/sdk/tools/linux/bin/dexdump" --policy-inputs \
    --aosp "$AOSP" --uncompressed --power-queue --codec2-aidl
```

The first command compares the 7.3.9 board kernel, linked image, PHY,
clock and IRQ wiring with the expected board configuration. The second
checks calls in services.jar at both startup sites, the controller
property and readable state path in the device manager, and the vendor
CIL label. It rejects the dummy controller label and the USB test
service on the tablet variant. For a dummy_hcd guest use `--variant vm`.
The original tablet image lacked the SystemServer call. These are
checks of compiled instructions and configuration. They do not prove
that a particular branch executed or that the PHY has power.

Both private 2 GiB ARM32 tablet images passed the extended audit.
HW184 changed 38 of 3520 files relative to HW76, including the rebuilt
services.jar and its class loader context updates. All 25 dependent
contexts passed verification. The installed STK8312 service matched
the ARM binary tested across all signed 8-bit inputs. HW184M changed
four policy-related files relative to HW184. The compiled policies
differ by one bit for memfd_class. The [paired boot results](../README.md)
confirm that the kernel consumed the two different values. Neither
image is cleared for installation.

In a read-only ADB observation on the factory 3.10 kernel, controller
10180000.usb reported high-speed and its UDC state read `not attached`
while android_usb reported CONFIGURED and Android selected mtp,adb.
The stock sysfs target lacks the platform directory. The 7.3.9 OF code
assigns the platform bus parent to the root USB node. Its DWC2 disconnect
path reports NOTATTACHED and the composite driver reports CONFIGURED
during configuration. Check these transitions on the new kernel before
assuming the old state discrepancy is resolved.

### USB cable state on mainline DWC2

Android 17 UsbDeviceManager defaults to observing the legacy android_usb
device. The board overlay enables config_enableUdcSysfsUsbStateUpdate
so the native monitor uses EPOLLPRI on /sys/class/udc/<controller>/state.
Copy the entire overlay directory when staging the device. The other
two gates in this product are the enabled read-only flag
android.hardware.usb.flags.enable_udc_sysfs_usb_state_update and genfs
labels version 202604 (must exceed 202404). The platform labels the
class, and the board labels the DWC2 state file behind the symlink
as sysfs_udc for system_server. Verify that path on the first real boot.

A separate AAPT2 link using the product's compiled resources, manifest
and feature flags changed the boolean from false to true with the same
resource ID. Check the actual rebuilt framework package after staging.

```sh
aapt2 dump resources "$PROD/system/framework/framework-res.apk" | grep -A1 bool/config_enableUdcSysfsUsbStateUpdate
```

The ARM FunctionFS test uses the state mapping extracted from the AOSP
UsbDeviceManager JNI source. It checks the initial disconnected event
and a configured notification for each of the five USB compositions.
Linux 7.3.9 dummy_hcd omits the NOTATTACHED notification on pull-up
removal. For the additional disconnect test, build a separate copy that
emits the same state as dwc2_hsotg_disconnect. Never ship this module.

```sh
polaroid/kernel/build-usb-loopback.sh "$USB_BUILD"
python3 -B polaroid/ram/bionic_smoke.py "$AOSP" "$USB_BUILD/arch/arm/boot/zImage" \
    --first-stage --product "$PROD" --usb "$USB_BUILD" --usb-disconnect
```

Both modes passed. Substituting unmodified dummy_hcd for the second
test failed at the first missing disconnect. The test exercises sysfs,
epoll, state conversion and transfers inside QEMU. Android system_server,
the physical cable, ADB authorization and desktop file transfers remain
untested. The framework's legacy handler also attempts a one-time read
of android_usb at startup and catches the missing-file exception. Check
the initial UDC callback and reconnect broadcasts on the tablet.

### Silead firmware and two-finger gestures

The SD input builds include a separate virtual touchscreen module for
QEMU. Use the private firmware extracted from matching stock images as
described in [Silead touch input](../kernel/README.md#silead-touch-input).
For an optional local vendor copy, create a private directory outside the
fork and run the extractor once before the product check.

```sh
touch_dir="$AOSP/vendor/polaroid/mid4x10/silead"
mkdir -p -m 700 "$touch_dir"
python3 -B polaroid/extract_touch.py "$PRIVATE/MIDB147PCE51.dtb" \
    "$PRIVATE/boot.img" "$PRIVATE/recovery.fixed" "$touch_dir"
python3 -B polaroid/sd_boot.py "$USB_BUILD" "$PROD" "$AOSP" "$POLICY_DIR" \
    "$PRIVATE/MIDB147PCE51.dtb" "$PRIVATE/boot.img" "$PRIVATE/recovery.fixed" \
    --stock-layout "$PRIVATE/param2.bin" --usb --touch "$touch_dir/midb147pce51.fw"
```

The product check validates all pages and the digest when the private
directory exists. The optional product rule installs the table under
/vendor/firmware/silead for later requests. Keep the table, ramdisk and
images private. A clean checkout still supports a build without firmware.

The SD guest needs the table before mounting system. It loads silead.ko
and the virtual I2C controller in first-stage init using /lib/firmware.
The fixture simulates readiness after 4,884 ordered register writes.
It replays a bounded series of gestures. Android ueventd creates the
0660 root:input evdev node. Under enforcing SELinux a UID 2000 shell
client with group input checks direct touch and ten Linux slots. It
initializes X/Y from EVIOCGMTSLOTS because a reused slot can omit
unchanged coordinates. It checks the center, two contacts, reversed
report order, opposite corners, one-finger release and final release.
Two combined runs with the accelerometer stream and USB mounts passed.

On stock Android the I2C2 device at 0x40 reports X 0..800, Y 0..480,
INPUT_PROP_DIRECT and a GPIO interrupt. The vendor slot maximum is 10,
while Linux Silead uses 0..9. These counts do not establish how many
fingers the panel can distinguish. Bank 0 pin 2 is reported as output-low by
stock debugfs despite its IRQ label. Confirm the electrical behavior,
IRQ trigger, actual chip variant and rails before adding an active board
node. QEMU does not run controller firmware or test physical input,
InputReader display mapping, gestures in apps or wake from sleep.

### RTL8723BS first-stage modules and firmware

Use a fresh private staging directory outside the fork. For a local
product build, RADIO_PRIVATE can be "$AOSP/vendor/polaroid/mid4x10".
If rtl_bt already exists from the Bluetooth step, reuse the verified
pair and skip the staging command for it. Never distribute this directory,
the generated boot image or the system image containing these inputs.

```sh
mkdir -p -m 700 "$RADIO_PRIVATE/rtlwifi"
python3 -B polaroid/extract_wifi.py "$PRIVATE/MIDB147PCE51.dtb" \
    "$PRIVATE/boot.img" "$PRIVATE/recovery.fixed" "$RADIO_PRIVATE/rtlwifi"
python3 -B polaroid/ram/rtl_vq0.py "$VQ0_DIR" "$RADIO_PRIVATE/rtl_bt"
cp --no-clobber /lib/firmware/regulatory.db /lib/firmware/regulatory.db.p7s "$RADIO_PRIVATE/"
python3 -B polaroid/sd_boot.py "$USB_BUILD" "$PROD" "$AOSP" "$POLICY_DIR" \
    "$PRIVATE/MIDB147PCE51.dtb" "$PRIVATE/boot.img" "$PRIVATE/recovery.fixed" \
    --stock-layout "$PRIVATE/param2.bin" --usb --radio-firmware "$RADIO_PRIVATE"
```

The extractor requires lzop. It checks the board, matching boot and recovery
kernels and resources, the compressed stream digest, RTL8723B header,
RAM size, adjacent array length and image digest. The 32,108 bytes at
decompressed offset 0xcc9c24 match the local linux-firmware
rtlwifi/rtl8723bs_nic.bin after zstd decompression. The kernel also
contains other images. The match does not establish which one the old
driver selected at runtime. The optional product copy supplies the NIC
file under /vendor/firmware/rtlwifi for requests after switch_root.

### Comparing ARM Wi-Fi downloads

Run the private comparison with Unicorn, LLVM tools, ld.lld and lzop.
Use the Clang 21 ARM Linux 7.3.9 SD build, stock images and product
with the optional NIC file installed. Run from the repository root.

```sh
STOCK_DTB="$PRIVATE/MIDB147PCE51.dtb" STOCK_BOOT="$PRIVATE/boot.img" \
STOCK_RECOVERY="$PRIVATE/recovery.fixed" WIFI_PRODUCT="$PROD" \
RADIO_PRIVATE="$RADIO_PRIVATE" \
WIFI_ARM_OBJECT="$USB_BUILD/drivers/staging/rtl8723bs/hal/rtl8723b_hal_init.o" \
    PYTHONPATH=polaroid python3 -B -m unittest -v test_wifi_transfer
```

With a simulated RTL8723B adapter in ordinary station mode, the stock
ARM download routine selected the NIC array. The new ARM driver requested
`rtlwifi/rtl8723bs_nic.bin`. The staged file and installed vendor copy
matched the stock image. Both routines skipped the 32-byte header and
issued the same 8,019 word writes across eight pages. On a simulated
failure at the start of page three, Linux restarted from page one and
completed the transfer. Missing firmware or a missing MCU ready bit
returned failure. Register access, timing, allocation and device replies
are simulated. No firmware ran on the radio. This cannot establish the
physical boot mode, SDIO reliability, antenna setup or association.

### Early radio firmware loading

The ramdisk supplies the three Realtek inputs and signed regulatory
database under /lib/firmware before /vendor exists. Android first-stage
init loads the AXP192 GPIO provider, hci_uart and r8723bs. Its libmodprobe
reads modules.dep to load crc-ccitt, btrtl and libarc4 first. The SD
test adds a QEMU-only module that requests all three paths from the
kernel and verifies lengths and CRCs. The same module queries a known
PL WMM entry at 5180 MHz to check that cfg80211 accepted the signed
database. This lookup neither changes the region nor tests a radio band.

The combined 512 MiB guest passed with USB, touch and accelerometer
streaming. Export RADIO_PRIVATE and RADIO_KERNEL (the USB build) for
local packaging tests. The QEMU checker is omitted by default from
input_modules when preparing radio-only entries. Keep it off hardware.
The SDIO, UART1 and PMIC nodes remain disabled pending power verification.
No physical firmware execution, Wi-Fi association or Bluetooth pairing
has been demonstrated by this boot.

### Firmware after the system mount

Linux 7.3.9 checks the SELinux firmware_load permission on each file
during direct firmware requests. Before the board policy change, the
early requests succeeded but the first later request failed with EACCES
for the Wi-Fi NIC file. The platform rule for the sysfs fallback does
not cover this path. The board keeps that fallback disabled.

Build the SD kernel's radio-test module and regenerate the test policy
with firmware.te and the matching file_contexts from the same checkout.
Append `--vendor-reload` to the preceding SD command. Add
`--touch "$touch_dir/midb147pce51.fw"` to include the touchscreen.
The temporary system image places the private files in system/vendor
and links /vendor to that directory. A test-only vendor init action
requests the images again from the kernel after ueventd coldboot.
Do not install that action or the test module on hardware.

Both three-file and four-file cases passed on the enforcing ARM guest.
Removing only the late copy of the NIC image caused ENOENT on the
second request while the first-stage read still succeeded. The new
vendor_mid4x10_firmware label matches the four specific names under
both vendor paths. Other vendor files retain their existing labels.
The test uses the local monolithic policy. Verify product image labels,
split policy and actual radio and touchscreen resume on hardware.

### Space check before a full external boot

After a successful systemimage build use the matching, clean product staging
tree and a private copy of the active 4096-byte parameter record.

```sh
python3 -B polaroid/check_space.py "$PROD" "$PRIVATE/param2.bin"
```

This compares the raw length or Android sparse header's expanded length
with the stock system extent (2 GiB). It also totals the uncompressed
`original_apex` members of staged CAPEX files, rounded separately to 4 KiB.
The Polaroid products set PRODUCT_COMPRESSED_APEX to false. Check for zero
staged CAPEX files with a fresh build. The default data budget
is the 32 MiB diagnostic SD partition. Use `--data-bytes N` to evaluate a
different proposed external layout. This does not resize or write any image.

This is a capacity screen only. It cannot validate sparse chunks, signatures,
filesystem integrity, stale staging files or final free space. Plan additional
space for filesystem metadata, ART compilation, updates, apps and user data.
The small init test disk does not establish that the full product fits.

### Project IDs on the primary emulated volume

On this product, vold prepares the user 0 root, Android and Android/media
with UID 1023. The MediaProvider UID cannot set attributes on those
directories. Apply the following pair to a separate Android 17 checkout
before building the product. For an instrumented QEMU comparison only,
apply the [VM diagnostic patch](#mediaprovider-directory-ownership-in-a-disposable-vm)
**first** in both builds. Leave out the pair in the control.

~~~sh
patches="$PWD/polaroid/android"
git -C "$AOSP/system/vold" apply --check "$patches/mid4x10-vold-media-projects.patch" &&
git -C "$AOSP/frameworks/base" apply --check "$patches/mid4x10-storage-project-id.patch" &&
git -C "$AOSP/system/vold" apply "$patches/mid4x10-vold-media-projects.patch" &&
git -C "$AOSP/frameworks/base" apply "$patches/mid4x10-storage-project-id.patch"
# In the configured Android 17 build shell
m vold libandroid_runtime systemimage
~~~

Before mounting FUSE, vold walks those three directories relative to
open directory descriptors. It checks the device and owner, rejects
symlinks and assigns project 1000 only to unassigned directories without
project inheritance. It preserves other projects, Android/data and
Android/obb. No owner, SELinux rule or capability changes. A failure
logs a warning and leaves the normal mount path available. Earlier
successful assignments survive a later failure. The next mount can
retry. Removing the patches leaves existing project IDs on disk.

The runtime skips FS_IOC_FSSETXATTR when the descriptor already has the
requested project. An older runtime with new vold still attempts that
write and may log EPERM. A newer runtime with old vold still needs to
change unassigned directories and cannot do so as MediaProvider. Ship
both in the same system image. The JNI signature and on-disk format
are unchanged.

From the fork root run the host test against **unpatched** source files.
It applies the patches to temporary copies and exercises real directory
traversal with simulated ownership and quota ioctls.

~~~sh
DW_WIDGET_AOSP="$AOSP" PYTHONPATH=polaroid python3 -B -m unittest test_storage_projects
~~~

### Optional picker startup experiment for Android 17

In an ARMv7 WPA2 guest two attempts to mount emulated storage timed out
before ExternalStorageService connected. On the MediaProvider main thread
19.7 seconds elapsed between WorkManager initialization and the scheduler
log. PickerDataLayer.create constructs WorkManager on this path even
though the first periodic sync is delayed. Later, opening the three
LevelDB stores took 23.2 seconds across a separate volume notification
timeout. The patch addresses only startup of the picker.

Use the unpatched Android 17 checkout for the host test. The optional
--out argument needs a matching Soong build with MediaProvider. It adds
a compile check for the three changed classes. All writes go to a
temporary copy.

~~~sh
python3 -B polaroid/android/picker/check_picker.py "$AOSP" --out "$AOSP/out-mid4x10"
# In a separate disposable Android source tree
git -C "$PRIVATE_AOSP/packages/providers/MediaProvider" apply \
    "$PWD/polaroid/android/picker/defer-work.patch"
# In that tree's configured product build shell
m com.android.mediaprovider systemimage
~~~

The bounded background pool schedules picker initialization. On rejection
the caller retains the original synchronous behavior. An early request can
initialize the manager without waiting for the queued task. The initializer
serializes WorkManager creation across callers. The picker lock protects
publication of the sync manager and is never held while initializing
WorkManager or scheduling work. All changes ship inside MediaProvider.
The storage service contract, timeouts, backup policy and database format
stay unchanged. Revert by rebuilding the image without this patch.

A host JVM exercised the patched methods with test doubles, including
100 eight-thread races, an early caller, an injected manager and queue
rejection. The full classes compiled against the product jars. A private
ARMv7 build with the directory ownership patch also produced a signed
APK and APEX. Both passed v3 signature verification. The system copy
passed e2fsck after replacing the APEX and its matching ODEX and VDEX.
The [paired guest trial](../README.md#mediaprovider-on-the-four-core-lvds-guest)
confirmed worker initialization. Both guests missed the first mount
deadline before provider attachment. Keep this opt-in pending checks
of picker queries, periodic work and volume scans after a cold start.

For the subsequent volume notification, see the [parallel recovery store experiment](leveldb/README.md).
See also [delayed scanner DRM discovery](scanner/README.md) for a separate experiment before service binding.

### MediaProvider directory ownership in a disposable VM

For the Android 17 ARMv7 userdebug guest only, use a separate checkout
and apply the diagnostic patch before building the system. Keep the
library, raw system and serial log outside this repository.

~~~sh
git -C "$AOSP/frameworks/base" apply --check "$PWD/polaroid/android/mid4x10-vm-media-projects.patch" &&
    git -C "$AOSP/frameworks/base" apply "$PWD/polaroid/android/mid4x10-vm-media-projects.patch"
# In the configured VM build shell
m libandroid_runtime systemimage
~~~

Include `StorageManager:W` and `am_proc_start:I` in the boot logcat
filter. Select the PID and UID from the user 0 process start event for
`com.android.providers.media.module`. Match both against the
`MID4X10-quota-dir` lines. Treat a restart as a separate sample.

| Directory number | Path in the provider process |
| --- | --- |
| 0 | /storage/emulated/0 |
| 1 | /storage/emulated/0/Android |
| 2 | /storage/emulated/0/Android/media |
| 3 | /storage/emulated/0/Download |

The probe reads ownership with fstat on the same descriptor as
FS_IOC_FSGETXATTR. It reports the effective UID, inode owner, current
and requested project IDs and the project inheritance flag. Only the
four fixed directories produce probe messages. These are measurements
before FS_IOC_FSSETXATTR. Check the subsequent ioctl errors separately.
Use the [StorageStats test](../README.md#android-storage-accounting-and-scoped-downloads)
for the space charged to files. Rebuild without this patch for the
tablet. The tablet variant audit rejects the diagnostic marker.

### Shared storage and quota probe

Rebuild the SD kernel with the shared Android block configuration. Add
`--fuse --quota --data-mib 4096 --reboot` to the stock layout command.
For a smaller single boot with the original fstab and no quota features,
use just `--fuse`. These options are for disposable QEMU volumes only.

The probe compiles Android 17's external/libfuse with the platform's
default zero initialization for automatic variables. This matters for
the optional BPF fields in fuse_reply_entry on this checkout. Without
the Soong default the standalone ARM probe failed at the lookup reply.
The old kernel lacked /dev/fuse altogether.

A test server in the vold domain creates /data/media/0 with the media
label and ownership, mounts FUSE with the MountUserFuse options and
binds the upper view at /storage/emulated. A separate shell process
(UID 2000) writes 131101 bytes to /storage/emulated/0/mid4x10.bin,
calls fsync and checks the entire result. Direct I/O forces requests
through the low-level callbacks. The second boot checks the previous
contents before changing the first byte. After each shutdown the host
checks the backing file independently through debugfs and checks ext4.

The device fstab requests quota accounting only on the external
mid4x10-data partition. Android 17 system/fs/fs_mgr/fs_mgr.cpp
tune_quota compares the flag with the ext4 feature before mount.
The earlier diagnostic test added the flag to its own fstab, leaving
the product able to disable quotas if tune2fs was available.

New virtual SD volumes enable user, group and project quotas by
default. Set the ext4 verity feature at creation time as well. Android
17 fs_mgr otherwise invokes tune2fs against the data partition during
boot. On the first guest that failed under enforcing SELinux. Preparing
a fresh test file with this feature does not enable per-file verification
automatically or modify any existing volume. The --quota option runs the additional check with --fuse.
It no longer changes the fstab or disk format. Keep the kernel with
quota support, product fstab and fresh test volume together. An older
system image can request removal of quotas. A newer system may try to
enable them on an older volume. Use a fresh disposable card image for
this experiment. No existing tablet data is migrated.

A probe in the installd domain reads /proc/mounts and checks Q_GETQUOTA
for UID 0, GID media_rw and project 0. Each must account for at least
the fixture size. Both boots passed on four virtual Cortex-A7 cores at
1 GiB with 4 GiB external data, enforcing SELinux, ART, SQLite, USB,
radio firmware, touch and Sensors probes. Full vold, MediaProvider,
installd, app-specific access checks, encryption and physical media
remain untested.

### ARM32 Java execution

Use a fresh SD kernel and a private staging tree with extracted APEX
contents. This probe takes regular ARM32 files, not APEX or CAPEX archives.
Keep the staging area outside the repository. The test only reads it.

```sh
python3 -B polaroid/ram/art_smoke.py "$AOSP" "$ART_STAGE" \
    "$AOSP/out-mid4x10/host/linux-x86/framework/d8.jar" \
    "$USB_BUILD/arch/arm/boot/zImage"
```

Populate the following locations from a matching Android 17 build.

* `system/bin/bootstrap/linker` and the platform shared libraries under
  `system/lib/bootstrap` and `system/lib`.
* `apex/com.android.art/bin/dalvikvm32`, the five ART boot jars under
  `apex/com.android.art/javalib` and the ART shared libraries.
* `apex/com.android.i18n` with core-icu4j.jar, ICU data and native libraries,
  plus the `etc` tree of `apex/com.android.tzdata`.
* Native dependencies can be staged as regular files under system/lib.
  The probe follows ELF NEEDED entries and validates ARM32 library headers.
  Use implementations, not SDK stubs.

The first run used the android-17.0.0_r1 product's ARMv7 libart and
hidden-API encoded boot jars. It used the checkout's ARM i18n and tzdata
prebuilts and a private link of dalvikvm32, JNI and platform dependencies
from Soong objects and flags while systemimage was still building. The
full product's APEX layout has not yet been tested. D8 uses min-api 36,
the highest supported by that compiler, for the standalone test program.

The VM runs on four Cortex-A7 cores with 512 MiB RAM. It has a small
test linker configuration, no precompiled boot image and no Android
framework. The expected image lookup failure exercises ART's imageless
startup. JIT thresholds are lowered for the probe only. A Java worker
allocates 32 MiB over time, retains a sliding window, joins and requests
GC. The verifier requires an on-stack replacement jump in the worker,
concurrent copying GC, a synced 16 KiB file with independently checked
CRC32 and a clean VM exit. The old kernel logged ENOSYS for private
expedited membarrier. Both registration and the barrier now run before
the VM starts. The diagnostic guest also logs missing tracefs and a
sentinel fault page reservation warning. Zygote, system_server, app
sandboxing and performance on the physical tablet remain separate tests.

### ARM32 ART zygote lifecycle

Use the same private ART staging tree, plus the product's compiled Bionic
seccomp policy and Java class jars in the Soong intermediates directory.

```sh
python3 -B polaroid/ram/art_smoke.py "$AOSP" "$ART_STAGE" \
    "$AOSP/out-mid4x10/host/linux-x86/framework/d8.jar" \
    "$USB_BUILD/arch/arm/boot/zImage" \
    --zygote "$AOSP/out-mid4x10/soong/.intermediates"
```

This optional QEMU test runs dalvikvm32 with -Xzygote and the nice limit
from Android init.rc. It exercises libcore's ZygoteHooks preload, daemon
stop, pre-fork and post-fork operations. A small JNI helper forks one
child for the ART system-server hook (UID 1000) and two application-like
children (UIDs 10001 and 10002). They use separate mount namespaces,
private tmpfs work directories, empty supplementary groups and the
corresponding Android 17 Bionic system or application seccomp filter.

Each child must independently execute JIT-compiled code through on-stack
replacement, run a Java worker and GC, then read back the expected file
CRC. The parent checks its heap and mount view after each successful
waitpid. The host checks PID, UID, policy and completion order. These
three forks passed on the 512 MiB Cortex-A7 VM. Missing odrefresh metrics
are expected on this synthetic data tree.

The JNI helper is test-only. It does not launch app_process, Java
ZygoteInit, the framework SystemServer or installed APKs. The RAM guest
does not exercise Android SELinux app transitions, framework capability
assignment or package data isolation. Test those on the full product.

### ART under Android init on virtual SD

Append these options to the packed QEMU SD test in `polaroid/sd_boot.py`
using the same private staging tree as the RAM test.

```sh
--art "$ART_STAGE" "$AOSP/out-mid4x10/host/linux-x86/framework/d8.jar" --reboot
```

This grows the disposable ext4 system image to 160 MiB. The test uses
the runtime linker already on the disk and rejects inconsistent shared
libraries. The test disk has no apexd. Unpacked boot jars and ICU data
live under /system/framework/apex, outside the protected package staging
directory. Only the diagnostic copy of dalvikvm32 gets shell_exec.
No product policy changes are required.

On each boot, enforcing init runs the VM once in the shell domain as
UID/GID 2000 after mounting data. Java syncs and reads back a 16 KiB
worker result in /data/local/tmp. On the second boot Java first checks
every previous byte and then inverts byte zero before writing. The host
independently compares the entire file after each shutdown and checks
the service identity, PID and clean exit.

Both boots passed on one virtual Cortex-A7 with 512 MiB RAM, zram,
stock-aligned GPT, 4096 MiB external data, FUSE, quotas, USB FunctionFS,
firmware reload, touch and the Binder Sensors client enabled. This
exercises standalone ART under init. Framework zygote, installed apps
and physical SD boot remain unverified.

### Mounted runtime, ICU and time zone data

Add `--apex-mounts` to the SD `--art` test. This uses the ARM runtime,
i18n and tzdata APEX archives from the Android 17 checkout under
`prebuilts/runtime/mainline`. The host extracts only each ext4 payload
into the disposable disk and runs avbtool verification with the embedded
key. The i18n descriptor specifies zero stored tree bytes. In that case
avbtool compares the regenerated root digest with the signed descriptor
without requiring a stored tree. This tests consistency, not key provenance.

The guest's enforcing Android init mounts the three images read-only via
loop devices in post-fs, before mkswap needs the runtime linker.
The Java process checks its mount table and
requires mappings of the runtime linker, libc and ICU from the APEX
paths. It checks Europe/Warsaw offsets on 1 January and 1 July 2024.
The host also requires three distinct read-only loop mounts before ART
starts and rejects linker failures and segmentation faults.

Mixing the prebuilt runtime linker with separate platform Bionic copies
caused SIGSEGV in ART, Sensors and mkswap. The diagnostic disk now keeps
the linker, libc, libm and both libdl variants together, with the original
bootstrap binaries for early init. Its test linker configuration explicitly
includes the runtime Bionic directory and permits the mounted ICU libraries.

This path still uses the staged ART VM and boot jars. It exercises neither
apexd package activation nor the complete generated linker namespaces.
The minimal guest lacks apexd at shutdown, so its unmount-all command
is unavailable. Loop mounts belong only to the disposable VM. No changes
to device init, SELinux permissions or the live tablet are involved.

### Read the contents of the built image

Use the trusted AOSP output, e2fsprogs and the host simg2img binary.
Run the first command for the bootstrap build and the second for the
integrated board build after staging the optional private inputs.

```sh
python3 -B polaroid/audit_image.py "$PROD/system.img"
python3 -B polaroid/audit_image.py "$PROD/system.img" --aosp "$AOSP" --uncompressed --variant tablet --policy-inputs
```

The optional `--policy-inputs` check recomputes the AOSP 17 digest of
each CIL file concatenated with its mapping for platform, system_ext
and product. It compares both copies of each build record and checks
one-byte ODM placeholders for a newline. This targets the matching
platform and vendor policy version used here. It does not recompile
the policy or verify the precompiled binary.

Two private Wi-Fi test images had matching pairs of stored digests
but corrupted one-byte CIL files. Android could use its precompiled
policy while recompilation failed. The new check rejected both images
and passed on the tablet build and three independent VM images used
for AVC, touch and Surface tests. Rebuild inconsistent inputs from
the corresponding trusted output before modifying policy.

This checks the unmounted ext4 filesystem with read-only debugfs after
the sparse and e2fsck preflight. It checks root links, executable modes,
presence of the framework, SystemUI, Launcher3 and one package per listed
APEX name. The second command also compares all 20 board copy destinations
byte for byte against the fork and private inputs and checks the manifest
level, HAL binaries, graphics libraries, audio APEX and nine ODM
SELinux extended attributes. It also checks the supplicant executable
label, AIDL v5 ISupplicant/default fragment and six required vendor
libraries. The --uncompressed check verifies the
apexd.config.compressed_apex setting and looks for leftover CAPEX files
in system, product, system_ext, vendor and ODM APEX directories.
Use `--variant vm` instead for the disposable image below. The variant
check looks for the two reference HAL package names across those five
APEX directories, the timeout setting in their build.prop files and
the selected second-stage fstab.
These are packaging checks. They do not authenticate packages or demonstrate runtime behavior.

The first ARM32 AOSP 17 bootstrap image passed the base audit. Its 2 GiB
expanded filesystem fits the system slot exactly. The staged 27 CAPEX
packages require 290381824 bytes just for decompressed APEX files. This
build predates the board modules and lacks the second-stage fstab and
device manifest. Keep it separate from integrated builds.

A later tablet image staged from 902ebc3 passed e2fsck, the base
ARM32 audit, tablet variant check and uncompressed APEX inventory.
Its expanded size was 2,147,483,648 bytes. The full board audit
rejected the missing /dev/dri label. This image predates the graphics
policy changes and IPower addition. Do not install it.

An incremental build from 19f06e4 passed the individual IPower,
supplicant, mapper, uncompressed APEX and tablet variant checks. It
still installed a stale vendor_file_contexts without the /dev/dri rules.
When staging files over an existing build, avoid preserving older source
timestamps on changed policy inputs. Check the installed rules in the
image even after the build passes all APEX policy tests.

Rebuilding the same 19f06e4 input after refreshing the private staging
timestamps regenerated vendor_file_contexts and system.img. The expanded
2 GiB filesystem passed e2fsck, the full board audit with all 19 copied
files, the tablet variant check and the uncompressed APEX inventory.
The installed graphics labels passed. This snapshot predates the IPower
queue rules. Hardware KeyMint, Gatekeeper and actual boot remain unverified.

### ARM32 first boot without CAPEX expansion

Both product configurations now request ordinary signed APEX packages
on the read-only system. Check the actual Soong product expansion with
check_product.py and use the image check above after rebuilding. In
particular, avoid OVERRIDE_PRODUCT_COMPRESSED_APEX=true. Keep earlier
bootstrap and new board outputs separate.

The compressed VM guest had begun processing only 20 of 27 CAPEX
packages at the 600-second observation limit. In a separate disposable
bootstrap copy, replacing each CAPEX with its intact original_apex member
and updating the matching build property increased allocated filesystem
blocks from 272690 to 310509 of 524288 (4 KiB each). The modified copy
passed e2fsck and the uncompressed audit. The guest reported 41 packages
restored and APEXd activated at about 110 guest seconds without CAPEX
decompression. The user-zero initialization and art_boot processes then
exited with status 0. These timings depend on emulation and host load.

### External metadata and repeat boot

The earlier three-partition guest could activate APEX but failed to save
/metadata/apex/config/mount_before_data. The board now requests a
/metadata mount point and a separate external ext4 partition named
mid4x10-meta. The full-image runner's --metadata flag appends 64 MiB
after mid4x10-data on a newly created virtual card. Existing boot,
system and data offsets stay fixed. No formatting flag is present in
the Android fstab. Use the rebuilt product and matching first-stage
fstab together. Keep the three-partition layout for standalone SD
probes and older bootstrap images. Never append partitions to a live
card or to the tablet's eMMC with this test.

For new four-partition images the host also needs debugfs. On first
mount the root inode of the empty filesystem hides the label of the
mount point. An enforcing board-profile guest denied ueventd directory
search on the unlabeled root of partition 4 before restorecon. The
card builder now writes the expected metadata_file context to that
inode and verifies the entire attribute including its final NUL. The
test extracts the partition from the GPT image and checks inode 2 again.
Existing images and SELinux rules are unchanged.

A private diagnostic VM image included the mount point, matching fstab
and an init reboot action just after exec_start art_boot. Two independent
QEMU invocations used the same temporary writable card, retaining the
first guest's changes. The standard image_boot.py run discards its
snapshot and does not request that reboot. With a saved console from
each diagnostic invocation, run the focused check below.

```sh
python3 -B polaroid/check_metadata_boot.py "$FIRST_LOG" "$SECOND_LOG"
```

Android mounted mmcblk0p4 before switching root. On both boots the
platform aconfig initializer and art_boot exited successfully, APEXd
activated and init unmounted metadata. On the second boot aconfig reused
the system, system_ext, product and vendor stores. Read-only e2fsck
passed on both extracted metadata snapshots. The APEX marker and
aconfig record retained their inode generation and creation time.
These tests used the USB kernel with known kdevtmpfs denials, so the
independent strict console check still failed for that kernel.
The diagnostic ramdisk lacks /avb for DSU key copying. This test does
not verify DSU, verified boot, update rollback or a complete Android boot.

### SELinux paths with a single system partition

The stock-sized image places ODM policy under /system/vendor/odm/etc/selinux.
The platform labels cover /odm and /vendor/odm. The board file_contexts
assigns those same types to the seven nested policy files in the static
image. No additional read permissions are required. The audit checks
the actual security.selinux attributes using debugfs.

The logpersist denial for passwd in the ARM VM mapped to inode 3402 under
/system/vendor/odm/etc, even though /system/vendor/etc/passwd was already
correct. Both the VM and tablet images had empty passwd and group files
under the nested ODM path labeled vendor_file. Two exact file rules give
these files the platform type vendor_configs_file. Four small ext4 images
built with the original and updated contexts passed 20 label checks.
A private 2 GiB tablet image copy with only those two attributes corrected
passed e2fsck and the image audit. A clean rebuild and VM boot still need
verification.

The original bootstrap labeled all seven files vendor_file. Init and vold
both reported denied reads of odm_file_contexts. A disposable ext4 copy
with the nested labels applied passed the ODM audit and both denials
disappeared in ARM QEMU. Android mounted the external data partition.
This comparison does not address the separate kdevtmpfs denials or
the missing KeyMint implementation.

### Optional virtual entropy device

In an isolated guest without a hardware RNG, prng_seeder logged a timeout
opening /dev/hw_random and parked indefinitely. On a private copy of the
QEMU kernel build with virtio MMIO and no built-in HW_RANDOM, build the
upstream RNG modules from the matching kernel source.

```sh
polaroid/kernel/build-virt-rng.sh "$VM_BUILD"
```

Add `--virtio-rng` to the image_boot.py invocation using that build.
The option stages rng-core and virtio-rng in the VM ramdisk and connects
a virtio device backed by the host /dev/urandom. Defaults remain unchanged.
The modules are built out of tree, so Linux marks this test kernel tainted.

In a fresh ARM guest both modules loaded before switch_root, prng_seeder
started once and the previous timeout was absent. The QEMU virtio queue
reported 15 completed requests. The console check rejects missing modules,
repeated startup and known failure messages. It does not identify the
consumer of each request or validate the service socket, the tablet RNG
or a physical KeyMint implementation.

### Delayed HWRNG registration on ARM

Restage the board makefile and mid4x10-prng.rc together for both products.
Rebuild system.img before auditing it. Older images lack the required
/system/system_ext/etc/init/mid4x10-prng.rc copy. Android init reads the
system service first, then its system_ext override before early-init.
The override keeps the AOSP action, service identity, socket and source.
Only the AOSP retry arguments change. The 5 s budget applies to errors
between attempts and cannot interrupt a blocking driver read.

For a separate diskless test use an ARM product containing prng_seeder,
a kernel with HW_RANDOM and VIRTIO_MMIO built in, HW_RANDOM_VIRTIO
disabled and no active provider. Use the complete kernel build directory
with Module.symvers and source, then run from the fork root.

```sh
polaroid/kernel/build-virt-rng.sh "$VM_BUILD"
python3 -B polaroid/ram/seeder_smoke.py "$AOSP" "$PROD" \
    "$VM_BUILD/arch/arm/boot/zImage" "$VM_BUILD/virt-rng/virtio-rng.ko"
```

The test compares the installed AOSP declaration with the repository
override and runs the product binary under UID/GID 1092 with a simulated
init socket. It does not boot the full product or exercise SELinux.
On Linux 7.3.9, opening the 0400 device succeeded but reading returned
ENODEV. Both the default and retry trials dropped the client without
data, the latter after at least 5 seconds. The retry configuration served
a queued client after loading virtio-rng at 1.2 seconds and a fresh client
with the driver already loaded. Each received 496 bytes then EOF. No
payload is logged. This verifies socket behavior only. The VM module
must stay out of tablet images. Board entropy and KeyMint remain open.

### Isolated VM product for keystore testing

The private Android 5.1.1 system copy contains keystore.default.so.
Its ELF dependencies include libsoftkeymaster.so and it identifies itself
as the Keymaster OpenSSL HAL. This confirms a software implementation in
the stock image. It does not settle whether the SoC has a usable TEE.
A read-only check as the stock shell found keystore.default.so and
libsoftkeymaster.so, with no visible /dev/tee*, /dev/optee* or /sys/class/tee.
The matched boot and recovery kernel had no matches among 82,836 decoded
symbol names for common driver names such as optee, tee_client, trustzone,
trusty and tzdriver. This check cannot exclude proprietary interfaces,
an unloaded module or a component visible only to privileged software.

To check private copies offline, run from the repository root with GNU
cpio and debugfs available.

```sh
python3 -B polaroid/check_stock_keymaster.py "$STOCK_SYSTEM" "$STOCK_DTB" "$STOCK_BOOT"
```

Both archived system images contain optee.ko and optee_armtz.ko.
Their ELF machine type is AArch64 even though the kernel and the Mali
control module are ARM32. Neither OP-TEE module is loadable by that
kernel. Neither appeared under /sys/module during a stock shell check.
The audit also checks the OpenSSL backend, the keystore service and
common TEE startup commands in the boot ramdisk. It cannot determine
which HAL the running service selected or rule out another TEE interface.

Rockchip lists a [TOS image for RK3126](https://github.com/rockchip-linux/rkbin/blob/master/RKTRUST/RK3126TOS.ini)
and [release notes for version 2.04](https://github.com/rockchip-linux/rkbin/blob/master/doc/release/RK3126_EN.md).
Neither establishes compatibility with this boot chain, the OP-TEE
transport or a supported deployment path for a KeyMint trusted application.
The [OP-TEE Rockchip platform configuration](https://github.com/OP-TEE/optee_os/blob/589d7c6012ee3815bf7deb113d77af8b3e4ba814/core/arch/arm/plat-rockchip/conf.mk)
reviewed here does not list RK3126. The
[RK322x register map](https://github.com/OP-TEE/optee_os/blob/589d7c6012ee3815bf7deb113d77af8b3e4ba814/core/arch/arm/plat-rockchip/platform_config.h)
differs from our RK3126 DT for GICD, GICC, UART2, CRU and GRF.
For example, GICD is at 0x32011000 on RK322x and 0x10139000 in
our tree. Linux rockchip,rk3036-smp (arch/arm/mach-rockchip/platsmp.c)
and [RK322x PSCI](https://github.com/OP-TEE/optee_os/blob/589d7c6012ee3815bf7deb113d77af8b3e4ba814/core/arch/arm/plat-rockchip/psci_rk322x.c)
both write SRAM offsets +4 and +8 to start secondary cores. The
platform needs one agreed owner for this operation. The reference
2 MiB private and 1 MiB shared ranges fit in the simulated memory
layouts but are ordinary RAM there. Do not copy these addresses.
A supported firmware handoff and hardware protection against normal
world CPU and DMA access to private RAM remain unverified.

An independent ARMv7 client experiment built libteec.so from
[OP-TEE Client 4.9.0](https://github.com/OP-TEE/optee_client/tree/4.9.0),
a transport bridge and a Rust SerializedChannel object using the Android
17 kmr_hal library. Only a mock exercised the client interface.
The [reference KeyMint trusted application build](https://android.googlesource.com/tee/optee/ta/keymint/+/ffced1f039e08be5f25d588779cd9539f265bfa8/Makefile)
targets AArch64 with development settings. A compile probe using the
[reference initializer field list](https://android.googlesource.com/tee/optee/ta/keymint/+/ffced1f039e08be5f25d588779cd9539f265bfa8/src/main.rs)
against the ARM32 Android 17 kmr_common library failed with E0063
(missing mldsa). The full field list passed a type check only.
No trusted application or device HAL was deployed.

Reproduce the compile-only checks with the prepared out-of-tree ARM
kernel build and a fresh scratch directory outside both trees.

```sh
TEE_AOSP="$AOSP" TEE_KERNEL="$KERNEL_OUT" python3 -B -m unittest discover -s polaroid -p test_tee_version.py
scratch=$(mktemp -d)
src=$(realpath "$KERNEL_OUT/source")
cp "$KERNEL_OUT/.config" "$scratch/.config"
"$src/scripts/config" --file "$scratch/.config" -e TEE -e OPTEE
make -C "$src" ARCH=arm LLVM=1 O="$scratch" olddefconfig
grep -x CONFIG_TEE=y "$scratch/.config" && grep -x CONFIG_OPTEE=y "$scratch/.config"
make -C "$src" ARCH=arm LLVM=1 O="$scratch" -j2 drivers/tee/
```

Android 17 bionic and Linux 7.3.9 agreed on the ARM32 TEE_IOC_VERSION
encoding, identifiers and 12-byte layout. The driver archives built
with Clang 21, including the ARM32 SMC object. The regular kernel still
has TEE disabled and the SD device tree lacks a linaro,optee-tz node.
No firmware was loaded and no call reached a secure monitor. Verify
authenticated firmware support, isolated memory, the monitor interface
and a supported trusted application before enabling a board driver.

#### Diskless Cortex-A7 client session with OP-TEE

This isolated test uses real ARM32 firmware on **QEMU virt only**.
Use dedicated checkouts of [OP-TEE OS 4.9.0](https://github.com/OP-TEE/optee_os/tree/c2b0684fcd89929976a8726e6e3af922b48dd2c7)
and [Trusted Firmware-A v2.14](https://github.com/TrustedFirmware-A/trusted-firmware-a/tree/1d5aa939bc8d3d892e2ed9945fa50e36a1a924cc).
The QEMU platform defaults to Cortex-A15. Select TF-A's Cortex-A7
CPU library for this experiment. Use the arm-linux-gnueabihf GNU
toolchain, dtc, Python with pyelftools, cryptography and pycryptodome,
OpenSSL development headers, QEMU system ARM and a new private output
directory outside the source trees. Keep all generated firmware local.

```sh
polaroid/ram/build-virt-tee.sh "$OPTEE_OS" "$TF_A" "$VIRT_OUT"
# Start with the --android-btf board build and its patched Linux source.
mkdir "$TEE_OUT"
cp "$BOARD_OUT/.config" "$TEE_OUT/.config"
"$BOARD_SRC/scripts/config" --file "$TEE_OUT/.config" -e TEE -e OPTEE
make -C "$BOARD_SRC" O="$TEE_OUT" ARCH=arm LLVM=1 olddefconfig
make -C "$BOARD_SRC" O="$TEE_OUT" ARCH=arm LLVM=1 -j4 zImage
export TEE_AOSP="$AOSP" TEE_KERNEL="$BOARD_OUT" TEE_PRODUCT="$PRODUCT"
export TEE_VIRT_BIOS="$VIRT_OUT/virt.bin" TEE_VIRT_KERNEL="$TEE_OUT/arch/arm/boot/zImage"
export TEE_CONTROL_KERNEL="$BOARD_OUT/arch/arm/boot/zImage"
python3 -B -m unittest discover -s polaroid -p test_tee_version.py -v
```

With a single emulated Cortex-A7 and 1 GiB RAM, TF-A started OP-TEE.
The normal-world entry copied the firmware DT and entered Linux.
The Android 17 bootstrap linker and libc ran a client after the early
mounts. It discovered tee0 in sysfs, verified the GP, TZ and registered
memory capabilities via TEE_IOC_VERSION and opened and closed a public
session to the built-in device enumeration PTA. The same firmware
with the ordinary kernel reached early mounts but failed the client
test without an OP-TEE driver revision. The host stops observation
at the kernel restart message. This does not test reset behavior.

This development firmware warns about insecure configuration. It uses
QEMU-specific secure memory, a simulated boot chain and no user keys.
It does not implement KeyMint, validate isolated storage or establish
an RK3126 secure boot path. Never flash this firmware.

#### ARM32 KeyMint message transport in the diskless guest

Pass the Android 17 `system/keymint` directory as an optional fourth
argument to build a diagnostic early TA in a separate firmware image.
Keep the previous BIOS for the driver control. Rust 1.99.1 and the
`armv7a-none-eabihf` standard library were used for this no_std build.

```sh
rustup target add armv7a-none-eabihf
polaroid/ram/build-virt-tee.sh "$OPTEE_OS" "$TF_A" "$WIRE_OUT" "$AOSP/system/keymint"
export TEE_WIRE_BIOS="$WIRE_OUT/virt.bin"
python3 -B polaroid/ram/qemu_tee.py "$AOSP" "$PRODUCT" "$TEE_VIRT_KERNEL" "$TEE_WIRE_BIOS" --wire
python3 -B -m unittest discover -s polaroid -p test_tee_version.py -v
```

The optional firmware embeds an ARM32 ELF in OP-TEE.
The test TA uses its own UUID. It copies a three-byte request to
private memory, decodes DeviceGetHardwareInfo through AOSP kmr-wire
and encodes an explicit HardwareTypeUnavailable response. The
kmr-ta split_rsp helper produces one five-byte frame including the
final-message flag. Command 0 exercises only this helper from kmr-ta.
The test does not register a HAL, handle keys or satisfy keystore2.

The Bionic client passed four calls on one shared page using distinct
input and output offsets. The unknown operation returned bad parameters,
a four-byte buffer returned short buffer with the required length,
and five- and sixteen-byte buffers returned the exact same frame.
Each check compares the entire 128-byte test region including guards.
An earlier diagnostic firmware returning unframed CBOR failed this check.
The linker warned about enum widths in the Rust archive's aeabi_div0
object. The probe's Rust/C interface passes only pointers and a size.
Review that warning before extending the interface.

With a new build of the optional firmware, add `--info` to the QEMU
command or set `TEE_INFO_BIOS="$TEE_WIRE_BIOS"` in the test environment.
Command 1 accepts a restricted set of canonical, empty-argument requests.
It invokes Android 17 KeyMintTa::process and returns a single frame.
The client checks all 30 bytes including software level, version zero,
diagnostic name and author, and required timestamp token. It checks a
29-byte short buffer, exact and larger buffers, and rejection of the
GenerateKey opcode. The original `--wire` mode still works with the
earlier firmware. The diagnostic uses AOSP porting placeholders for
unavailable providers and cannot process keys.

With the session-aware firmware, use `--params` to include the checks
above plus GetSharedSecretParameters, the second allowed command 1
request. The updated guest supports the earlier `--info` and `--wire`
modes. To test all three modes with the same current firmware use

```sh
export TEE_INFO_BIOS="$TEE_WIRE_BIOS" TEE_PARAMS_BIOS="$TEE_WIRE_BIOS"
python3 -B -m unittest discover -s polaroid -p test_tee_version.py -v
```

The diagnostic keeps a separate KeyMintTa object for each OP-TEE
session and uses TEE_GenerateRandom for the nonce. In each of two
sessions a 43-byte buffer was rejected without changes and the exact
44-byte and larger 64-byte buffers returned identical frames with an
empty seed and a nonzero 32-byte nonce. A fresh diagnostic session
returned a different nonce. Values were compared in guest memory only.
The old info-only firmware failed the new check as expected.

This tests the lifetime of the diagnostic instance. A real service
needs a boot-scoped agreement across clients and reconnects. Neither
ComputeSharedSecret nor key generation is exposed. These results do
not establish entropy quality, key agreement or persistent storage.

#### Retain KeyMint parameters across client reconnects

Android 17 ISharedSecret.aidl requires the nonce to remain the same
during one boot. Keep the per-session firmware above as a negative
control and build a second QEMU image with an instance shared across
sessions. Use the same AOSP, TF-A, OP-TEE and kernel inputs as above.

```sh
polaroid/ram/build-virt-tee.sh --boot-state "$OPTEE_OS" "$TF_A" "$BOOT_OUT" "$AOSP/system/keymint"
export TEE_BOOT_BIOS="$BOOT_OUT/virt.bin"
python3 -B polaroid/ram/qemu_tee.py "$AOSP" "$PRODUCT" "$TEE_VIRT_KERNEL" "$TEE_BOOT_BIOS" --boot-state
python3 -B -m unittest discover -s polaroid -p test_tee_version.py -v
```

The optional mode uses a single, multi-session instance with keep-alive
and keep-crashed flags. Calls are serialized. The Rust object belongs
to the instance and is never freed by a client closing its session.
Two open file descriptions with separate shared pages returned identical
parameters. After both sessions closed, a new open and mapping returned
the same parameters again. Each client repeated the short and full
buffer tests. The original per-session image failed this check, and
the retained image failed the legacy different-nonce expectation.
Use matching modes on both sides. This checks three connections from
one process within one guest boot. It does not test Gatekeeper, a HAL
restart or shared key agreement.

#### Android 17 Rust HAL client over the OP-TEE channel

Build the helper against the completed VM Soong output. The script
reads vendor ARM32 dependency directories from the VM Ninja files and
links the AOSP kmr_hal and std Rust libraries with the diagnostic C
transport. It does not link the VM's local KeyMint implementation.
Use a new private destination outside the checkout and AOSP tree.

```sh
python3 -B polaroid/ram/build_tee_hal.py "$AOSP" "$VM_OUT" "$CLIENT_OUT"
export TEE_HAL_CLIENT="$CLIENT_OUT/libhal_check.so"
python3 -B polaroid/ram/qemu_tee.py "$AOSP" "$PRODUCT" "$TEE_VIRT_KERNEL" "$TEE_BOOT_BIOS" --hal "$TEE_HAL_CLIENT"
export TEE_IPC_CLIENT="$TEE_HAL_CLIENT"
python3 -B polaroid/ram/qemu_tee.py "$AOSP" "$PRODUCT" "$TEE_VIRT_KERNEL" "$TEE_BOOT_BIOS" --ipc "$TEE_IPC_CLIENT"
python3 -B -m unittest discover -s polaroid -p test_tee_version.py -v
```

With `--hal` the client calls the AIDL trait methods on kmr_hal devices in-process.
The Rust SerializedChannel uses a fresh OP-TEE session and shared
page on each request. It accepts only the two diagnostic read methods.
The guest checks the SOFTWARE metadata and requires empty seeds and
matching nonzero 32-byte nonces across two GetSharedSecretParameters
calls. The retained firmware passed. The per-session control failed
the same client check. No parameter values are printed.

The test uses the product bootstrap linker and the helper's transitive
ARM libraries. It covers serialization, the normal-world transport,
the TA dispatcher and HAL response decoding. There is no registered
Binder service, Gatekeeper participant or keystore2 process in this
diskless test.

With `--ipc` the child serves the generated KeyMint and SharedSecret
AIDL stubs. The parent closes its TEE descriptor before obtaining both
remote proxies over the kernel Binder driver. This isolated guest uses
a private context object with chained Binder extensions to transfer both
references with their stability metadata. It must not replace the Android
service manager on a product. The remote client repeats the same three
reads. Set TEE_PARAMS_BIOS for the negative control. The test requires
a validation failure on that firmware, so a broken IPC channel or linker
cannot satisfy the control. Neither mode computes a shared secret or
performs key operations.

#### KeyMint early boot transition on ARM32

Android 17 vold calls the keystore maintenance interface during
`vdc keymaster earlyBootEnded`. The implementation in
`system/security/keystore2/src/maintenance.rs` forwards this to KeyMint.
Exercise that last AIDL call on the isolated transport with a freshly
built `--boot-state` firmware and HAL helper. Retain the previous
read-only firmware separately for a compatibility check.

```sh
export TEE_EARLY_CLIENT="$CLIENT_OUT/libhal_check.so"
export TEE_PRIOR_BIOS="$READ_ONLY_BOOT_OUT/virt.bin"
python3 -B polaroid/ram/qemu_tee.py "$AOSP" "$PRODUCT" "$TEE_VIRT_KERNEL" "$TEE_BOOT_BIOS" --early-boot-ended "$TEE_EARLY_CLIENT"
python3 -B -m unittest discover -s polaroid -p test_tee_version.py -v
```

The boot-scoped test TA accepts the canonical empty DeviceEarlyBootEnded
request (0x1c) with a 64-byte response buffer. Diagnostic command 2 has
no arguments. It asks AOSP KeyMintTa to set a fixed, unverified, unlocked
boot description entirely within the test TA. Android supplies no boot
claims. Before the transition, acceptance returns BAD_STATE to the
question “has early boot ended?”. After each of two remote AIDL calls
a fresh session must observe exactly ErrorCode::EarlyBootEnded from the
same operation. The nonce must remain stable. Transport failures and
other errors fail the check. The previous firmware passed the original
IPC test and failed the new initial state check as expected.

This guest uses the SOFTWARE diagnostic and a private Binder context.
It tests the HAL operation independently of service discovery, vold and
keystore2. No key operations, secure boot handoff or RK3126 isolation
are established. The existing aeabi_div0 enum-width linker warning
remains. The additional Rust/C status uses a 32-bit integer.

To repeat the lifecycle check through Android 17 servicemanager, use
the same boot-scoped firmware, a fresh private output directory and the
compiled recovery policy used by the SD sensor guest. Put matchpathcon
on PATH. The registry exports are opt-in.

```sh
python3 -B polaroid/ram/build_tee_hal.py "$AOSP" "$VM_OUT" "$NEW_HAL" --registry
python3 -B polaroid/ram/qemu_tee.py "$AOSP" "$PRODUCT" "$TEE_VIRT_KERNEL" "$TEE_BOOT_BIOS" --registry "$NEW_HAL/libhal_check.so" "$POLICY"
```

Android init starts a diagnostic vendor HAL and a separate test client
in the keystore domain on a temporary GPT SD snapshot. The test checks
both PIDs, SELinux domains, both device VINTF lookups per process, remote
Binder calls, the client exit code and orderly shutdown. The guest labels
/dev/tee0 as tee_device and grants group keystore access. It adds no
SELinux allow rules. Kernel message rate limiting hid some discovery
records in the first run, so only this guest sets printk.devkmsg=on.
The Cortex-A7 guest with 1 GiB passed. The diagnostic reports SOFTWARE.
This checks discovery and lifecycle only, without starting keystore2
or provisioning keys. Do not ship the guest manifest or launchers.

#### Android 17 keystore2 on the diagnostic ARM guest

Append `--keystore` to the registry command to start the product binary
after the lifecycle probe. This uses the product init service definition,
framework VINTF entry, key contexts and ICU libraries from the unpacked
product i18n APEX. Only the disposable SD snapshot gets a fresh database
directory. Without `--module-hash` this guest has no activated APEX stack.

```sh
python3 -B polaroid/ram/qemu_tee.py "$AOSP" "$PRODUCT" "$TEE_VIRT_KERNEL" "$TEE_BOOT_BIOS" --registry "$NEW_HAL/libhal_check.so" "$POLICY" --keystore
```

On ARM32 with enforcing SELinux, the UID 2000 client in the dumpstate
domain found a remote IKeystoreService/default. Both the service and
the IKeystoreSecurityLevel returned by getSecurityLevel answered the
descriptor and AIDL V6 checks. Binder pings also succeeded for APC,
authorization, maintenance, metrics and legacykeystore. A single
keystore2 PID in the keystore domain survived until guest shutdown.
The test rejects a missing VINTF record, a client failure or a restart.

Keystore2 maps the default instance to the TRUSTED_ENVIRONMENT slot
in service.rs. Selecting that slot only tests how the service dispatches
a request. The diagnostic HAL still reports SOFTWARE. No application
key creation, provisioning or physical isolation was tested. This result applies only to the separate guest. The full board
image still lacks its production HAL.

#### Testing Android entropy input through the system PTA

Rebuild the boot-scoped firmware and registry client in new private
directories. The earlier registry guest remains available without the
entropy option. Run the combined test as follows.

```sh
python3 -B polaroid/ram/qemu_tee.py "$AOSP" "$PRODUCT" "$TEE_VIRT_KERNEL" "$TEE_BOOT_BIOS" --registry "$NEW_HAL/libhal_check.so" "$POLICY" --entropy --keystore
```

A separate keystore-domain process obtains 64 fresh bytes with Bionic
getentropy, matching the contribution size in AOSP keystore2/src/entropy.rs.
It checks rejection of a 63-byte request, sends 64 bytes via remote
IKeyMintDevice.addRngEntropy and repeats the SOFTWARE hardware info
query. No input bytes are logged. The diagnostic only accepts the
canonical 69-byte CBOR frame for this operation. Shared memory output
starts at offset 128 so that it cannot overlap this input.

The OP-TEE system PTA forwards nonsecure input to the Fortuna provider.
In the pinned source, core/crypto/rng_fortuna.c limits each event to
32 bytes. The TA submits two 32-byte events and requires success from
both commands before returning the AOSP response. A failed second call
can leave the first contribution in the pool. The check confirms PTA
acceptance, without measuring reseeding or entropy quality.

The combined guest passed with six services. The same client failed
the entropy check with the previous lifecycle firmware. To repeat both
cases set TEE_ENTROPY_PRIOR to that older firmware alongside the registry
test variables in polaroid/test_tee_registry.py. The regular keystore2
idle feeder waits for a security-level operation. This test invokes
the HAL directly and does not exercise that trigger, provision keys
or establish a hardware entropy source on RK3126.

#### Single-participant SharedSecret negotiation

Rebuild the boot-scoped firmware and registry client as above. Run
these two cases on separate disposable SD snapshots.

```sh
python3 -B polaroid/ram/qemu_tee.py "$AOSP" "$PRODUCT" "$TEE_VIRT_KERNEL" "$TEE_BOOT_BIOS" --registry "$NEW_HAL/libhal_check.so" "$POLICY" --agreement
python3 -B polaroid/ram/qemu_tee.py "$AOSP" "$PRODUCT" "$TEE_VIRT_KERNEL" "$TEE_BOOT_BIOS" --registry "$NEW_HAL/libhal_check.so" "$POLICY" --agreement --keystore
```

The boot-scoped TA generates an ephemeral key with TEE_GenerateRandom.
The AOSP KeyMint TA validates the local participant and performs its
standard CKDF and verification protocol. The new providers use OP-TEE
transient objects for AES-256-CMAC and HMAC-SHA256. Only the canonical
request for one empty seed and one 32-byte nonce is enabled. The
diagnostic exposes no provisioning or application key operations.

The first guest runs a Binder probe without keystore2. It requires
INVALID_ARGUMENT for a changed nonce and identical 32-byte checks
over two fresh connections with the original parameters. The second
starts the product keystore2 without installing the agreement probe.
Both use the same firmware. The secure console records one fixed line
for each complete success frame, without parameters, keys or checks.
The probe must produce two records and keystore2 must produce one.
Counting the frames matters because the Android negotiation thread can
reach its final log statement after a computation error.

The result covers one participating service in QEMU. It does not
establish inter-device agreement, StrongBox, Gatekeeper, hardware
protection on RK3126 or continuity across power cycles. The product
still needs its own trusted implementation and provisioning. To test
a previous firmware that supports entropy but lacks agreement, set
TEE_AGREEMENT_PRIOR to its path for test_tee_registry.py.

#### Module hash from active APEX packages

Rebuild the boot-scoped firmware and registry client. Use a completed
product tree with host/linux-x86/bin/deapexer under its output root.
The module test requires the product apexd, its init service file, the
three uncompressed APEX packages and external/avb/avbtool.py.

```sh
python3 -B polaroid/ram/qemu_tee.py "$AOSP" "$PRODUCT" "$TEE_VIRT_KERNEL" "$TEE_BOOT_BIOS" --registry "$NEW_HAL/libhal_check.so" "$POLICY" --keystore --agreement --entropy --module-hash
```

The disposable GPT disk adds a 64 MiB metadata volume and uses the
product fstab. The host checks each payload with avbtool and reads its
manifest with deapexer. This checks internal image consistency with
the embedded signing data. The guest has no verified boot chain.

On a Cortex-A7 with 1 GiB, apexd-bootstrap activated com.android.runtime
and com.android.i18n at version 1 and com.android.tzdata at 370399999.
Restoring the platform label on /apex/apex-info-list.xml fixed a
servicemanager access denial without adding SELinux permissions.
Regular apexd restored the three mounts and served getActivePackages.
The product keystore2 then sent MODULE_HASH over AIDL. The guest waits
for the actual activation and delivery properties. It sets neither.

A separate process first submits a different digest and requires
MODULE_HASH_ALREADY_SET. It then repeats the expected SHA-256 digest
computed independently from the DER set of module names and versions.
The TA must accept exactly two requests including the original one.
An earlier run without bootstrap set the delivery property for an empty
list. The verifier now requires all three mounts and their unmounts,
the property sequence, both secure console records and the probe exit.
Set TEE_MODULE_TEST=1 alongside the registry environment to run this case.

This covers a subset of the product modules through activation. The
guest retains its local linker setup, skips full APEX configuration
and does not reach the ready phase or framework startup. Without vold,
apexd waits for the checkpoint service and continues after a timeout.

#### Product volume daemon and the end of early boot

Add `--vold` to the preceding module test. Rebuild both the registry
client and the boot-scoped firmware for this mode. The test requires
the product vold, vdc, vold.rc and android.system.vold-service.xml.
Set TEE_VOLD_TEST=1 for the corresponding integration test.

In this mode the initial Binder client only discovers services and
checks the diagnostic level and shared parameters. It never calls
earlyBootEnded. Init runs the product command as UID 1000 after starting
vold and before starting regular apexd. Vdc calls vold, which invokes
keystore2 maintenance. The HAL reconnects to OP-TEE to check the state
after the KeyMint call. This matters because VoldNativeService can
return OK even when the maintenance call failed.

The ARM guest registered IVold/default in the vold domain and returned
status zero from vdc. Exactly one secure state confirmation preceded
module hash delivery. Apexd obtained the checkpoint service without
the earlier timeout. During the requested reboot, init issued both vdc
volume shutdown commands before stopping vold. Init logs a
reboot_on_failure warning after its explicit SIGKILL. A vold exit
before the shutdown request fails the test. Vold also reported three
busy loop devices already used by the three APEX mounts, which apexd
subsequently unmounted.

This guest uses the SD snapshot only. It does not validate checkpoint
recovery, boot-level key generation, encrypted user storage or the
tablet's eMMC. Without `--vold`, the earlier direct Binder lifecycle
test remains available.

The physical product has no confirmed secure-world KeyMint implementation.
In a disposable copy with the board fstab and manifest, init mounted the
external data volume read-write. Keystore2 still aborted during post-fs-data.
Guest logcat reported HARDWARE_TYPE_UNAVAILABLE while requesting the
mandatory default KeyMint service. The Android 17 service constructor in
system/security/keystore2/src/service.rs requires that connection.

The board-kernel experiment with the full tablet image reproduced this
failure. On a private copy only, creating /data/misc/logd and starting
logcatd before the blocking vdc call yielded seven distinct keystore2
processes with the same sequence. The compatibility service could not
create a TRUSTED_ENVIRONMENT device. Legacy Keymaster 4.0 and 3.0
discovery reported no hwservicemanager. The mandatory TEE constructor
failed with HARDWARE_TYPE_UNAVAILABLE, followed by a panic creating
IKeystoreService/default and SIGABRT in the same process. This identifies
the missing service in that image. It does not establish whether the
physical board supports a suitable trusted application. Keep logcat,
modified images and data partitions private.

In the Android 17 sources used here, the reference Rust KeyMint runs
its trusted application in the same process and reports
`SecurityLevel::TrustedEnvironment`. See `main.rs` and `ta/lib.rs`
under `hardware/interfaces/security/keymint/aidl/default`. Its APEX
includes a hardware keystore feature declaration at version 500.
The older C++ reference reports software at the HAL but requires the
V4 hardware feature XML. The comment at the security level request in
`system/vold/Keystore.cpp` describes how Keystore2 can present software
as TEE. Neither service registration nor a feature flag proves isolation.

In addition to the VM APEX checks, check_product.py rejects direct
selection of the AOSP reference KeyMint binaries and nonsecure
Gatekeeper in the normal and debug package lists. audit_image.py checks
for those standalone names under bin/hw in the inspected partitions.
These checks catch known packaging mistakes. They cannot recognize
renamed implementations or attest the security of an alternative HAL.

For disposable ARM virtual machines only, stage the entire device directory,
including sepolicy/vm, and use a separate output directory. Both products
share the device name and must not overwrite one another's artifacts.

```sh
export OUT_DIR=out-mid4x10-vm SOONG_NINJA=ninja
python3 -B polaroid/android/check_product.py "$AOSP" --full --vm
cd "$AOSP"
source build/envsetup.sh
lunch polaroid_mid4x10_vm-aosp_current-userdebug
m -j4 systemimage
```

On an emulated Cortex-A7 under parallel builds, netd reported an
iptables response timeout and exited during startup. The VM sets
`ro.hw_timeout_multiplier=50` directly in system/build.prop, matching
the non-native value in Cuttlefish's assemble_cvd/bootconfig_args.cpp.
Android 17 IptablesRestoreController uses 50 retries at 100 ms times
this multiplier. The nominal polling budget rises from 5 to 250 s.
Only clients of the property adjust their waits. The host observation
deadline and tablet defaults stay independent. Keep timing measurements
from emulation separate from physical acceptance.

In an enforcing ARM guest, the framework reached phase 600 and started
SystemUI for ImageWallpaper and the NetworkStack process. Then the
MobileDataStatsHandler thread killed system_server when the NetworkStats
map swap returned -97. The kernel README describes the PF_KEY regression
test. Check for process restarts as well as Launcher focus before
counting a successful boot.

After enabling CONFIG_NET_KEY, the same ARM guest profile finished
ActivityManagerStartApps and entered componentAlias without the RCU
failure. SystemUI and NetworkStack bound, and ActivityManager forked
com.android.provision for the first HOME request. Add `--start-apps`
to check_framework_boot.py for the ordered main-thread timings and
matching process bindings. Combine it with `--wifi-services --vm-timings`
on this image. A HOME request may target first-time provisioning.
Verify the actual launcher separately.

Provision disabled itself and Settings started FallbackHome while
waiting for user unlock. HWUI could not open card0 (graphics_device).
The mapper failed to import a 1024x600 buffer and RenderThread aborted
after the activity launch event. This event alone cannot establish
that a frame was displayed. The Bluetooth process also aborted in
hci_backend_hidl.cc after failing to find an HCI service.

For a VM-only Wi-Fi fixture, add --wifi-hwsim to image_boot.py with
an --android-vm kernel. It can coexist with --audio-loopback. First-stage
init must load ccm and the mac80211 dependencies before starting the
simulator with radios=2, all before switching root. This checks module
loading only. The Android 17 product has RELEASE_DISABLE_WIFICOND=true
and WifiInjector can use Nl80211Native directly when init.svc.wificond
is empty. The compatibility symlink alone does not establish a daemon
dependency or a working connection.

The VM vendor policy labels the PL031 and alarm timer wakeup directories
as sysfs_wakeup. Two guest runs matched all 20 denied inode/name pairs
for system_suspend with and without the audio card. The VM image audit
checks both generated genfscon entries. No extra access to generic
sysfs files is granted.

The VM product installs `fstab.mid4x10.vm` at /system/etc/fstab.mid4x10.
It adds `notrim` to /metadata and /data. The standard tablet fstab,
quota setup and first-stage mounts are unchanged. In the earlier guest,
vold trimmed 49,942,528 metadata bytes in 5,690 ms and started a data
trim while LockSettingsService was starting. Free sectors on the
emulated SD filled with 0xff and the sparse card grew by gigabytes.
The framework timing of 33 ms measured scheduling, not that I/O.

The Android 17 libfstab parser confirmed the two flags. In
system/vold/IdleMaint.cpp, addFromFstab skips these entries before
FITRIM and other maintenance using that helper. The VM audit checks
the installed file and rejects higher-priority ODM or vendor copies.
This diagnostic guest cannot establish real discard or maintenance
behavior. Add `--vm-timings` to check_framework_boot.py for a complete
first-boot batch followed by LockSettings, DeviceIdleController and
phase 480 on the same system_server main thread. The checker rejects
logged vold trim starts or completions on either VM volume in the batch.
Also check the installed fstab since logcat may lose records.

| Observed guest time (ms) | Default trim | VM notrim |
| --- | ---: | ---: |
| UpdatePackagesIfNeeded (97 packages) | 327894 | 385172 |
| StartLockSettingsService | 256132 | 5814 |
| StartDeviceIdleController | 100493 | 760 |
| OnBootPhase_480 | 1928 | 1033 |

In the first run vold reported 558968 ms for 4119171072 bytes on /data.
In the second, no trim was logged through phase 480 and the sparse card
still occupied about 1.4 GiB. These are individual runs under varying
build load with different audio probes. They do not predict tablet
performance or guarantee boot completion.

The VM variant requests AOSP's software reference KeyMint and Gatekeeper
APEXes only in its debug list. It labels the Gatekeeper shared-secret
instance and permits keystore to use the Gatekeeper HAL in that variant.
These services have no hardware isolation. Use synthetic data only and
never deploy the guest image on the tablet. Product expansion and rejection
of a user build have been checked. The ARM32 APEX subset passed the host
verifier, linker configuration and APEX policy checks. A disposable
bootstrap image with these two packages, the VM policy, corrected ODM
labels, diagnostic logging and synchronous data writes reached
post-fs-data on four virtual Cortex-A7 cores with 1 GiB RAM.

Run `python3 -B polaroid/check_vm_keystore.py "$CONSOLE"` on the saved
QEMU console. The checker correlates init PIDs with each service's
VINTF lookup and requires the vdc keymaster earlyBootEnded process to
exit with status 0. The earlier image without these HALs failed this
check. The new guest passed and continued decompressing APEX packages.
This narrow check does not validate SELinux cleanliness, hardware-backed
keys, a full VM product build or framework boot. Keep the independent
image_boot.py checks. The guest still logged access denials involving
kdevtmpfs, tune2fs and serialno_prop.

The VM-only KeyMint policy follows the read-only property access in
AOSP device/google/cuttlefish/shared/sepolicy/vendor/hal_keymint_default.te.
The AOSP nonsecure service reads ro.serialno in attestation_id_info().
Only use synthetic VM properties. BoardConfig limits sepolicy/vm to
the userdebug VM. Never pass the physical tablet identifier to the VM.

A follow-up boot with the new ext4 feature and VM policy on the older
USB kernel mounted the synthetic data volume read-write with journalled
quotas. The earlyBootEnded check passed again without the previous
tune2fs invocation or serial property denial. A further run using the Android
kernel configuration with CONFIG_DEVTMPFS disabled passed the strict
handoff check with no logged SELinux denials through the controlled
reboot after art_boot. The embedded kernel configuration matched the
new --android profile. This run ended before odsign and bpfloader.

In a longer diagnostic run, the older Tethering APEX still contained
the upstream NetBpfLoad executable. On Linux 7.3.9 ARM32 it returned
status 8, triggering reboot,bpfloader-failed. That image predates the
network patch. Subsequent runs on the same disposable system used an
APEX built by the ARM product with its original signer and APEX public
key. The host checked the package signature, AVB tree, SELinux label
and ext4 image. The guest used the VM-only security services.

* With the ARM product selection, map creation succeeded. The first
  offload program hit unimplemented ARM JIT opcode c3 and exited 38.
* With the ARM counter patch, offload, test and clatd loaded. The
  dscpPolicy@funcs variant still failed with kernel error 524.
* With inline AOSP dscpPolicy and netd objects, all five Tethering
  objects loaded. NetBpfLoad published bpf.progs_loaded and bpfloader
  exited 0. Kernel 7.3.9 still generated a non-LTS diagnostic and an
  unsupported call message. UprobeStats, timeInState, fuseMedia,
  kernelWakelockDuration and dmabuf probes reported separate errors.
  The subsequent netd1shot aborted in BpfHandler getsockoptTest, so the
  network daemon did not start in this run.
* With aligned SLUB updates, two clean-data guests passed the unchanged
  netd1shot test and launched netd. One was a diagnostic variant with
  logcat enabled. Both daemons subsequently exited with status 1.
  The logcat trace showed failures installing StrictController rules in
  iptables-restore and ip6tables-restore, triggering zygote restarts.
* Adding u32 matching, NFLOG and netlink logging let netd finish in
  57.73 seconds under emulation. The same PID registered NetdNativeService
  and MDnsService. SurfaceFlinger then aborted because this diagnostic
  image lacked a GLES implementation. The zygote restart killed netd.
  The replacement daemon also completed startup. The guest timed out,
  with additional sysfs denials for discard_max_bytes and block stats.

Check these milestones independently on the private guest console.
The default check requires a single netd launch after the self-test
and rejects the restart above. For the registration checkpoint provide
the matching private logcat in threadtime format with UID and microseconds.
It checks only the first daemon through startup, allowing later restarts.

```sh
python3 -B polaroid/check_network_boot.py "$CONSOLE" --loader-only
python3 -B polaroid/check_network_boot.py "$CONSOLE" --self-test-only
python3 -B polaroid/check_network_boot.py "$CONSOLE" --first-registration "$LOGCAT"
python3 -B polaroid/check_network_boot.py "$CONSOLE"
```

These checks do not test Internet access, physical Wi-Fi or Bluetooth.

### VM storage policy and Health startup

The VM uses the SDHCI controller at PCI 0000:00:01.0. Linux gives its card
a new four-digit relative address on each reset. A fixed genfs path can
work for one boot and fail on the next. The file contexts used by ueventd
match this address and the exact attribute names. Use both VM policy
directories with the userdebug VM product. The hardware product excludes
them. The removable slot uses a different controller. Its Linux host number
depends on the enabled controllers.

* Vendor policy allows init to open and write the root queue's
  discard_max_bytes. The platform boot action requests 134217728.
  It does not issue a discard or test the medium's discard capability.
* System extension private policy grants storaged read-only access to
  mmcblk0/stat. The domain is private to the platform. Android 17
  storaged_t::init_health_service returns early when uid_monitor cannot
  access /proc/uid_io/stats. The upstream guest kernel lacks that
  Android-specific interface, so disk_stats_monitor selects the sysfs
  fallback even with a declared Health service. This does not supply
  per-UID I/O accounting.

An enforcing ARMv7 diagnostic image used the AOSP Health V5 example
binary, its init and VINTF fragments and vendor libraries, the compiled
policy and updated file contexts. System extension policy and mapping
digests were generated together. The root queue write succeeded and
the Health process found IHealth/default in the device manifest.
A second guest with an extra temporary auditallow for the existing read
permission logged three granted reads from storaged, including the full
card path and mid4x10_vm_disk_stat context. The audit rule stays outside
the product. The VM reported no battery, as expected for this virtual
board. SurfaceFlinger still aborted on the diagnostic image without Mesa.
The physical fuel gauge, charging and real SD controller remain untested.

Run both full product checks above. To check the label boundaries with
the guest AOSP file contexts, set GRAPHICS_POLICY to the policy output
directory and run the following from the fork root.

```sh
python3 -B -m unittest discover -s polaroid -p test_vm_storage.py
```

### RK3126 removable SD statistics and queue limit

The isolated kernel removes eMMC and disables SDIO. Its boot disk is
mmcblk0 on 10214000.mmc. The stock kernel gives this slot another host
number. Keep the controller, host, four hex digits of card address and
whole-disk path together. Do not copy these rules to an eMMC path.

Install both storage.te and file_contexts from each of sepolicy/system_ext
and sepolicy/vendor with the board sources. Rebuild the system image and
policy together. The system extension lets storaged read the disk stat
file. Vendor policy lets init open and write only the discard_max_bytes
queue attribute for this rule. The AOSP boot action requests 134217728
bytes to bound long discard requests. This does not issue a discard.
The medium can impose a smaller limit.

In the 4 GiB OP-TEE DW-MMC guest, both accesses originally failed under
enforcing SELinux. With the statistics change alone, the read was granted
while the queue write was still denied. With both changes, the init
command succeeded and storaged gained read access again at a different
card address. Temporary auditallow rules in private split-policy images
confirmed the complete sysfs paths. Keep those diagnostics out of builds.
Both trials ended at the storage check. They did not measure throughput,
test a physical card or boot to the launcher.

For the host checks use the platform and vendor file contexts from the
reference policy directory, matchpathcon and the compiled board policy
without the temporary audit rules. Run from the repository root.

```sh
PATH="$OUT/host/linux-x86/bin:$PATH" GRAPHICS_POLICY="$POLICY_DIR" \
  DW_SD_POLICY="$PRODUCT/system/vendor/etc/selinux/precompiled_sepolicy" \
  python3 -B -m unittest discover -s polaroid -p test_vm_storage.py -v
```

For a split build point DW_SD_POLICY at the linked secilc output.
The tests also check neighboring attributes, partition names, SDIO,
eMMC and denied writes using sepolicy-analyze.

### APEX bootstrap on the SD kernel

On Linux 7.3 with CONFIG_BLK_DEV_WRITE_MOUNTED unset, holding a writable
block descriptor can prevent a filesystem mount even when the payload
itself is read-only. The Android 17 loop helper kept an O_RDWR descriptor
open and all four bootstrap mounts failed with EBUSY. The product patch
uses O_RDONLY for the loop block node on ro.hardware=mid4x10. It keeps
the loop control node and the standard APEX verification code unchanged.
Other hardware retains the AOSP open mode.

The unmodified bootstrap image reached apexd and rebooted. In a separate
private copy with only the rebuilt ARM32 apexd replaced, its original file
label and permissions preserved, the same kernel activated runtime, i18n,
tzdata and virt. apexd-bootstrap exited with status zero and vold started.
The bootstrap lacked the board fstab, leaving /data read-only. keystore2
then aborted repeatedly and init requested reboot. Passing this comparison
only establishes early APEX activation.

### Observe an existing Android system image on virtual SD

After the space preflight, put AOSP's host `simg2img` on PATH for sparse
input. Use a fresh private log path outside this repository and a temporary
directory with room for an expanded system, an 8 GiB sparse card and QEMU
snapshot writes. Use only a trusted local build.

Use a new output directory and the same patched Linux sources as for
the USB profile, including the [counter patch](../kernel/README.md#android-networking)
and [SLUB patch](../kernel/README.md#socket-storage-for-android-17). The Android profile removes CONFIG_DEVTMPFS so the
kernel does not create device nodes in parallel with Android ueventd.
It enables CONFIG_USERFAULTFD to match PRODUCT_ENABLE_UFFD_GC on both
products. Keep --usb for standalone probes that mount devtmpfs themselves.

```sh
export PATH="$AOSP/out-mid4x10/host/linux-x86/bin:$PATH"
polaroid/kernel/build-sd.sh --android "$PATCHED_LINUX" "$ANDROID_SD_BUILD"
python3 -B polaroid/image_boot.py "$ANDROID_SD_BUILD" "$PROD" \
    "$PRIVATE/MIDB147PCE51.dtb" "$PRIVATE/boot.img" "$PRIVATE/recovery.fixed" \
    "$PRIVATE/param2.bin" "$PRIVATE/guest-console.log" --metadata --bootconfig
```

To inspect ART after a guest reboot, add `--save-data "$GUEST_DATA"`
using a new path outside the repository. This runs on a private copy
of the virtual card and exports only the 4 GiB guest data extent as a
sparse file with mode 0600. Export follows normal QEMU exit, before
the console checks, so a service failure reboot can still yield useful
evidence. A timeout does not write this file. Treat all output as private.

For a separate crash snapshot add `--save-timeout-data "$INTERRUPTED_DATA"`.
Use a different new path outside the repository. This exports data only
after QEMU stops at the observation limit. The command still fails. The
guest may have unwritten buffers or an ext4 journal requiring replay.
Inspect only a disposable copy. The following commands assume a trusted
local VM image and a new private directory on the host.

```sh
umask 077
scratch=$(mktemp -d) || exit 1
cp --sparse=always --reflink=auto -- "$INTERRUPTED_DATA" "$scratch/data.raw" &&
    e2fsck -p "$scratch/data.raw"
e2fsck -fn "$scratch/data.raw"
```

Check the final read-only result before using any files. This is diagnostic
evidence only. Never reuse the interrupted image for a clean reboot test.
In a deliberately interrupted 51-second diagnostic run, only the private
timeout file was created (4 GiB logical size, mode 0600). A copy passed
the read-only check after journal replay. It contained 558 lines of
guest logcat output. That private build explicitly created /data/misc/logd
with the AOSP logcatd.rc ownership, started logcatd before earlyBootEnded
and used synchronous data writes. The runner does not enable logging or
change mount flags in the supplied image.

By default the input is `$PROD/system.img`. Use `--image FILE` to test
a different local image with the same ramdisk init. Sparse input must
use Android v1.0, 4096-byte blocks and bounded chunk lengths. The runner
checks expanded size, ext4 magic and read-only e2fsck. This does not
authenticate the build or verify sparse CRCs.

This path reuses stock-aligned GPT packing, four virtual CPUs, the logo
reservation and 1 GiB RAM. It takes init from the product ramdisk and
uses the fork's first-stage fstab with no test modules. The guest sees
a snapshot of a virtual card with a fresh 4 GiB quota-enabled data volume.
The runner never injects a test rc, policy or executable into system.
It streams the private console to a new mode 0600 file. The default
observation limit is 180 seconds, adjustable with `--timeout`. A timeout
returns a failure and retains the log, including for a running Android
guest that does not request reboot.

A positive result checks the handoff through UUID discovery, read-only
system mount, root switch, SELinux policy, second-stage init and ueventd.
It makes no assertion about boot completion or working hardware.

The diagnostic system with ART, mounted runtime payloads and Binder
passed as raw ext4 and after conversion with Android 17 img2simg. The
160 MiB raw round trip matched byte for byte. A resized diagnostic copy
also passed at the entire 2 GiB slot size with img2simg -s. A forced
two-second timeout preserved the partial console and returned failure.
The full product system image is still pending.

### SQLite and ART file locking on ext4

Rebuild the SD kernel with `CONFIG_FILE_LOCKING=y`. Add the following
options to the virtual SD test with `--art` and `--apex-mounts`.

```sh
--sqlite "$AOSP/out-mid4x10/soong/.intermediates" --reboot
```

The previous allnoconfig kernel omitted file locking. On 32-bit ARM,
Linux include/linux/filelock.h returns EACCES from fcntl_setlk64 in that
configuration. SQLite needs fcntl locks. ART's libartbase/base/scoped_flock.cc
also uses the independent flock API.

The probe uses the product's ARM32 libsqlite.so, linked with ICU. The
older prebuilt i18n APEX in this checkout lacks ucol_setStrength_android.
The SQLite test process therefore gets a dedicated linker configuration
with the matching Soong ICU libraries. If the final libandroidicu.so
is not available yet, the test links the Soong static implementation
with the AOSP version script and the matching libicuuc and libicui18n
in the temporary disk tree. This leaves the ART probe on its original
mounted APEX and does not change the product library search paths.

Two shell processes open separate connections in /data/local/tmp.
While one updates 41 to 42 inside a transaction, the other must read 41
and receive SQLITE_BUSY on BEGIN IMMEDIATE. The first process commits
with synchronous=FULL and exits without closing SQLite. It also checks
exclusive flock contention and release using independent descriptors.
After shutdown the host checks the main file and WAL on a private copy.
The first committed row must require WAL recovery. On restart SQLite
must recover 42, pass integrity_check and checkpoint 43 to the main
database before closing. These are isolated ext4 tests on virtual SD.

The old kernel failed in sqlite3_prepare_v2 for PRAGMA journal_mode=WAL
after resolving the ICU mismatch. The only change in the generated
kernel config was FILE_LOCKING. With that change both boots passed on
four virtual Cortex-A7 cores at 1 GiB, with SELinux enforcing, 4 GiB
external data, FUSE, quotas, mounted runtime payloads, ART and the
Sensors service. The packed diagnostic image occupied 10158080 of
12582912 bytes. This does not test the original eMMC.

### ARM32 kernel protections and process counters

Rebuild the SD profile with `build-sd.sh --usb` and add `--accounting`
to the `sd_boot.py --art ROOT D8_JAR` test above. The SD kernel enables
strict kernel page permissions, guarded stacks, strong stack protection,
fortified copies, hardened usercopy and randomized, hardened slab free
lists. Module builds also require strict module page permissions. Check
the actual image with the Linux source tree's `scripts/extract-ikconfig`
and compare the result with the build directory's `.config`.

The QEMU-only test runs in the shell domain as UID 2000. It uses
Android 17 libunwindstack to copy an unaligned 8 KiB buffer across three
pages of its own address space. The previous kernel lacked
`CROSS_MEMORY_ATTACH` and failed at ReadFully in this test. The next
checks compare wchar, syscw and write_bytes in /proc/self/io across
a synchronized ext4 write and parse all three fields of
/proc/self/schedstat. ProcessCpuTracker.getCpuDelayTimeForPid reads
the second field, which may legitimately be zero. CPU runtime and
schedule count must both be positive. The host checks the same init
service and PID from start through successful exit.

Both enforcing boots passed on four virtual Cortex-A7 cores at 1 GiB
with ART, mounted APEX payloads, SQLite WAL recovery, FUSE, quotas,
firmware reload and sensor streaming. The packed diagnostic image
occupied 10354688 of 12582912 bytes. This checks local memory access
and kernel counters. Full crash reporting and physical boot remain
untested.


### Prepare a writable VM system copy

Before replacing any files with debugfs, start with an intact local
AOSP VM system image. Android ext4 images may share data blocks across
files. Deleting a file with debugfs can release blocks still in use.
A later write then silently changes unrelated files. A clean filesystem
check alone cannot detect those content changes.

```sh
python3 -B polaroid/prepare_vm_copy.py "$VM_BASE" "$NEW_PRIVATE_RAW"
```

This accepts raw or Android sparse input and checks ext4 read-only.
It runs e2fsck with unshare_blocks only on a fresh temporary copy when
needed. The raw output is published outside the checkout with mode 0600
after a second feature check and a clean read-only e2fsck. Use a private
directory with space for expansion. Never use a previously damaged
working copy as the source. After staging, repeat e2fsck and compare
every regular file with the base image or its intended replacement.

Replacing SystemUI on a shared image affected 22 unrelated ODEX files.
One guest aborted in ART while opening service-wifi.odex. We discarded
the results from all three affected images. With blocks separated, two
new images contained exactly 13 and 15 expected changes respectively
among 2,709 regular files. This is a VM preparation check only.

### Verify ARM APEX APK preoptimization in the VM

Use a trusted Linux x86_64 VM build output, Python with memfd support,
debugfs and a matching raw 2 GiB system image. The generator compares
the 21 APKs in 15 APEX modules with the product output. It checks the
two boot images, reference ARM ODEX, shared library contexts, SDK 37,
CMC and 52 boot classpath entries. It runs the host dex2oatd64 with
one worker and the verify filter. Use a fresh private destination outside
the checkout and OUT. The input image is opened read-only.

```sh
python3 -B polaroid/android/build_apex_preopt.py --out "$OUT" --image "$VM_BASE" --output "$PREOPT"
```

For a disposable guest stage the 42 generated .odex and .vdex files from
$PREOPT/arm in /system/framework/oat/arm on a new copy. Keep the manifest
outside the image. Match the adjacent files (root:root, 0644 and
u:object_r:system_file:s0). Check free space and metadata before boot.
The standalone generator reproduced all 42 staged files byte for byte.

```sh
e2fsck -fn "$VM_STAGED"
MID4X10_PREOPT_OUT="$OUT" MID4X10_PREOPT_RESULT="$PREOPT" MID4X10_PREOPT_STAGED_IMAGE="$VM_STAGED" \
  python3 -B -m unittest discover -s polaroid -p test_apex_preopt.py
```

Use two fresh data volumes and matching Android 17 CP2A builds. Keep
the system images, logs and derived files private. Supply only nonempty
logcat segments from a single guest per group, oldest first.

```sh
python3 -B polaroid/check_preopt.py --before "$BASE_EARLY" "$BASE_LAST" --after "$OPT_LOG"
python3 -B polaroid/check_framework_boot.py "$OPT_CONSOLE" "$OPT_LOG" --preopt
```

The comparison pins 21 code-bearing APKs from APEX modules, one resource
APK and 75 system APKs. It checks matching package lists, ART selections,
ARM verify settings and zero fresh dex2oat calls in the candidate. A
SKIPPED line alone does not establish reuse. The default framework
checker still requires actual verification for a first-boot batch.
Use --preopt only with the matching 97-package VM profile.

Two QEMU boots reported 534115 and 97005 ms for UpdatePackagesIfNeeded.
The narrower ART interval from batch start to last result was 532.318
and 96.395 seconds respectively. Host load varied and both guests logged
RCU stalls. These are individual observations, not a whole-boot benchmark.


### Check the WebView child during application startup

```sh
python3 -B polaroid/check_framework_boot.py "$CONSOLE" "$OLDER_LOGCAT" "$LATEST_LOGCAT" --webview-preload
```

This includes --start-apps. The check requires a single WebView child,
a successful native ARMv7 Chromium library load and the child completion
message. A matching parent connection failure, a system_server crash or
a second Zygote start invalidates the run. This does not load a web page.

One guest completed preload in 8.02 seconds. Two more reached the
15-second ZygoteProcess.preloadApp socket timeout. In one, the child
logged completion after 15.43 seconds but the parent still received
IOException (Try again). WebViewZygote cleared its child, then getProcess
dereferenced null. Both system servers crashed and init restarted Zygote.
The preoptimization comparison above measures the preceding ART batch only.

For a disposable slow VM only, test `cmd activity set-app-zygote-preload-timeout 90000`
as shell after activity registration and before WebView starts. Confirm
the timeout change in system_server logs. This affects all child app
zygote preloads in that process and is separate from ro.hw_timeout_multiplier.
It does not fix the null dereference, and is not a tablet default.

See the [optional WebView framework patch and host regression test](webview/README.md).
The baseline JVM exercise reproduced the null dereference. The patched
version passed retry, concurrent startup, failure cleanup and protocol
tests. In the patched ARM guest without the shell override, one WebView
child reported preload completion before the same system_server that
reached AMS readiness sent USER_UNLOCKED. No retry was observed. This
covers the normal startup path only. Test a real page in that image
and exercise the timeout path separately.

### Verify WebView layout and window pixels

Build only for a disposable ARM VM. From the fork root, pass a new
output path outside the fork, AOSP tree and OUT_DIR.

```sh
python3 -B polaroid/android/build_webview_probe.py "$AOSP" "$PRODUCT" "$NEW_PRIVATE_OUTPUT"
```

The build uses public API 37 stubs and a local D8 limited to API 36
for DEX generation. The app requires and targets API 37. It has no
requested permissions. A temporary signing key is discarded after
each build. Use fresh guest data with each new signer.

Stage MidWebProbe.apk in a private system copy at
/system/app/MidWebProbe/MidWebProbe.apk. Set root ownership, directory
mode 0755, file mode 0644 and u:object_r:system_file:s0 for both. The
additional package changes the first-boot package count. Collect the
launcher evidence before starting the probe as the guest shell, with
user 0 unlocked and the display awake.

```sh
cmd activity start --user 0 -n org.mid4x10.webprobe/.Probe
```

In a separate disposable VM with showWhenLocked and turnScreenOn on
the probe activity, WebView 145 loaded and JavaScript reported DOM_OK.
The probe exhausted all 60 attempts and reported FAIL pixels. Launcher3
also crashed during the observation. This run establishes neither window
focus nor correct pixels. The MidWebPixels diagnostic now counts missing
layout, lost focus, rejected requests, PixelCopy errors and color mismatches
without recording any image or changing the pass condition.

A subsequent standalone run with the counters passed DOM_PIXELCOPY
about 403 seconds after START. All four samples matched and every
diagnostic counter was zero. The focused window belonged to the probe.
The older Launcher3 crashed in TaskbarNavButtonController during that
run. The result covers the local page only, independently of the desktop
test with the rebuilt Launcher3.

A later integrated run with the patched launcher passed DOM_PIXELCOPY
and the original Launcher3 main thread regained top state about 2.5 s
later. The process survived repeated taskbar teardown during that run.
The page started before BOOT_COMPLETED delivery finished, so the separate
post-broadcast memory comparison correctly excluded it.

With 512 MiB zRAM and confirmed broadcast completion, 29 attempts lacked
focus and 31 successful PixelCopy calls returned incorrect colors. The
original desktop resumed after the failed check. In the 768 MiB trial a
content provider ANR led to a SystemUI restart before the page test.
A repeat with 768 MiB zRAM passed the post-broadcast check. Six attempts
lacked focus and 30 returned incorrect colors before all four pixels
matched. The same Launcher3 process regained top state about 1.7 seconds
after the match. AudioFlinger had timed out during this boot and the
Wi-Fi check lacked a DHCP lease. These runs do not establish a preferred
zRAM size or a stable combined configuration.

The probe now requests
one redraw after missing focus and counts successful focused copies
with four identical samples. The same 60 attempts, timeout and four
expected colors still apply. No pixel values are logged.

In a post-broadcast run at 512 MiB zRAM, the probe requested a
redraw. Of 60 attempts, 28 lacked focus and 32 returned uniform
samples. The DOM check passed. The same Launcher3 process resumed
after the pixel failure. DHCP, local ping and Bluetooth adapter startup
passed in this VM.

For the next diagnostic, append `--canvas` to the build command above
and use MidWebCanvas.apk in place of MidWebProbe.apk in a fresh VM.
Only after reporting a failed pixel check, this variant logs whether
WebView drew after visual readiness and whether a hardware window frame
was committed. The frame callback covers the entire window. If the view
is still visible, focused, attached and unchanged in size, compare the
same four positions in a private software draw. Only a classification
is logged. A Canvas match cannot turn a failed window test into a pass.

The event used next-top-activity. Android 17 TaskFragment can request
an asynchronous process start before the outgoing activity pauses.
HostingRecord.isTypeActivity recognizes activity, top-activity,
next-activity and next-top-activity. All four require the same component,
owner, main thread and ordered page checks in this probe.

On the host, supply nonempty UID/threadtime logcat files in order.
The test requires one launch and four ordered markers from its main
thread. JavaScript sets four tile colors and checks computed styles.
PixelCopy then checks four samples from the focused window. It does
not save the bitmap. This is a local page test. Network browsing,
Chrome and YouTube require separate checks.

### ARM32 codec dimension policy

The first codec list generation in two ARM guests produced 87 read
denials each for media.resolution.limit.32bit. Further attempts added
more. In frameworks/av/media/libmedia/CodecCapabilitiesUtils.cpp the
32-bit branch of VideoSize::GetAllowedDimensionRange falls back to
4096 when that property is absent or unreadable.

Restage BoardConfig.mk and sepolicy/system_ext together. Both products
use the same private system extension rule. The VM also retains its
own storage policy. The compiled change grants only getattr, open,
read and map on media_config_prop files to mediacodeclist_generator.
This type covers 11 properties in the tested AOSP tree. No value is
set. Both product policies passed neverallow checks. In two fresh enforcing
ARMv7 guests MediaCodecListGenerator serialized a 13,548-byte list.
Unlike the original runs, neither the kernel audit logs nor the libc
logs showed denials for the dimension limit through the first post-boot
USB snapshot. Equal lengths do not establish identical codec lists.

### Verify HTML5 VP9 playback in WebView

The optional video build needs FFmpeg with libvpx-vp9. The original DOM
and canvas builds have no new dependencies. Build in a fresh directory
and stage the resulting APK as above. The default action still runs the
DOM test. Sending VIDEO to a build without video assets cannot pass.

```sh
python3 -B polaroid/android/build_webview_probe.py --video "$AOSP" "$PRODUCT" "$NEW_PRIVATE_OUTPUT"
python3 -B -m unittest discover -s polaroid -p 'test_webview*.py'
```

The host decodes the generated WebM and compares all eight 160×96 frames
to the source YUV planes. FFprobe and Node.js enable additional host tests.
Once the disposable guest has finished the user 0 BOOT_COMPLETED broadcast
and the unlocked, awake launcher has focus, run once in the guest harness.

```sh
log -t VMcheck 'starting web video probe after BOOT_COMPLETED'
cmd activity start --user 0 -n org.mid4x10.webprobe/.Probe -a org.mid4x10.webprobe.VIDEO
```

On the host, check ordered uid/threadtime logs from the same boot.

```sh
python3 -B polaroid/check_webview_probe.py --video "$OLDER" "$NEWER"
```

The page plays a four-second muted Blob without network access or seeking.
JavaScript samples four quadrants through Canvas before play and at the
ended event. It also checks playback time advanced. A slow guest may
report a single time update near the end. Passing does not establish
delivery of all intermediate frames, visible scanout, audio sync, codec
selection, streaming support or app compatibility.

The first video run started the WebView provider but timed out after
600 seconds without a first-frame marker. HWUI also logged buffer timeouts.
The log does not identify a decoder failure. For a separate diagnostic
build use `--video-debug` in place of `--video`. It keeps the same action
and verifier. MidVideoDiag reports loading, script evaluation and up to
12 changes in numeric player state without recording URLs or page content.
The diagnostic explicitly calls load(). If preload has stalled after
15 seconds, it requests playback at one eighth speed. It requires the
initial color check within the first 0.5-second frame, then restores
normal speed. Seeking, a later first sample or a color mismatch fails.
This variant cannot establish that the normal preload path works.

In the diagnostic ARMv7 run the evaluator returned after 120.033 s.
The player reported kick=1, ready=4 and error=0. The video checker
accepted both Canvas samples, advancing media time and the ended event
302.233 s after START. These timings include startup and polling.
Chromium reported GPU context loss about 100 s after PASS, following
the return to Launcher3, Activity destruction and isolated renderer
exit. A single playback does not establish reuse
of the context, smooth playback or recovery after a reload.

For one playback with Android window samples, build with `--video-window`
instead of `--video-debug`. Launch VIDEO as before and check the log with
`check_webview_probe.py --video-window`. The player pauses on the first
Canvas sample. PixelCopy must find all four expected tiles in the focused
window before the player resumes. After the ended event the second copy
must show the rotated pattern. Look for `WINDOW_FIRST`, `WINDOW_LAST`
and `PASS VP9_WEBM_WINDOW` in order. This measures the app window only.
Display presentation and physical panel output require separate checks.

Two four-core LVDS boots with the updated software EGL path passed
the separate desktop and WebView checks, including HTTP and Opus.
One opened Settings and Display and returned home before the video.
In this guest the shell prompt shared a line with the probe's
`am_proc_start` event. The serial monitor now removes that exact prompt
before the timestamped process record and retains all PID, UID, launch
order and duplicate checks. Both original logs passed
`check_web_audio.py --hal --gaps` with no confirmed interior silent
blocks and no reported HAL skips. The detailed AAudio callback trace
was unavailable. Both runs missed the early home interval. The first
focus probe succeeded after the boot broadcast had already finished.

One four-core `--video-window-play` guest failed before video launch.
The display thread of system_server reported a boot phase 1000 failure
in ConnectivityServiceInitializer. The captured stack ended before
the nested cause and the private snapshot lacked a crash record.
This is a boot failure and gives no playback result. The LVDS desktop
monitor now allows up to three seconds within the existing deadline for
the fatal stack to reach the serial log. It sends no additional probes
during that interval. The summary identifies the service only for the
matching system_server PID and adjacent exception, without relaying
arbitrary exception messages.

The first four-core HTTP guest stopped in the same phase before the
probe ran. This time the console captured a nested timeout from the
Bluetooth coroutine library after 10000 ms. check_system_crash reports
it only for a contiguous stack from the same PID. It cannot retroactively
identify the cause of the earlier truncated crash. In this source tree
ConnectivityServiceInitializer forwards the phase to NearbyService,
which initializes the Bluetooth adapter at PHASE_BOOT_COMPLETED.
Bluetooth ServerBinder.runOnServerThread has a 10 s dispatcher deadline.
The stack does not identify a specific Binder method. Trace queue delay
and execution time separately before changing scheduling or timeouts.

A second timeout with the same nested cause stopped the 1 GiB guest
with ALSA loopback after screen enable, before the WebView probe.
To trace the Bluetooth dispatcher, use a separate Android 17 VM build
tree and a fresh snapshot. Keep the 10 second deadline unchanged.

```sh
AOSP="$AOSP" PYTHONPATH=polaroid python3 -B -m unittest test_bt_timing
git -C "$AOSP/packages/modules/Bluetooth" apply --check "$PORT/polaroid/android/mid4x10-vm-bt-timing.patch"
git -C "$AOSP/packages/modules/Bluetooth" apply "$PORT/polaroid/android/mid4x10-vm-bt-timing.patch"
# In the configured VM build shell
m com.android.bt systemimage
```

The desktop log filter includes MidBt. Match the system_server PID
and the calling thread when available. queueUs includes coroutine setup
through entry on the service dispatcher. workUs includes suspension
inside the call. totalUs also includes return dispatch and cancellation.
All are elapsed microseconds. A pair of -1 values means that the block
never started. A missing line cannot establish whether a call completed.
The probe emits only static method names, outcomes and timings.

The patched ServerBinder compiled against the ARM product's APEX
classpath. A JVM test uses the same method with a single-thread executor.
A blocked executor released after 12 seconds delivered the timeout
without entering the operation. A permanently blocked executor did not
return within the 60 second host guard. The dispatcher must run to
unwind cancellation in this test. These results do not identify which
call timed out in the Android guest.

The isolated VM package passed host APEX verification. The signer,
public payload key and manifest matched the control. Only the service
JAR changed inside the payload. Recompiling the original JAR against
the VM boot images reproduced the original ODEX and VDEX byte for byte.
The rebuilt system changed only the Bluetooth APEX and this ARM pair.
All 152 desktop ODEX boot classpath checks passed.

Two boots with this package completed the user broadcast. Each reported
three successful registerAdapter calls and one isBleScanAvailable call
before the desktop check. The longest took 374,157 us in total, including
292,847 us before entering the dispatcher block. Neither boot reproduced
the earlier Bluetooth timeout. On the guest without a sound card, a
kernel audit rate-limit pair interrupted the home restart event. The
desktop reader requires the complete event and both audit lines before
the displaced newline. Both window samples passed on replay.

In the loopback guest the three pinned audio mappings totaled 1,318,912
bytes before WebView. A later listAudioPorts query still triggered
SIGABRT at 5033 ms. The timed service section lasted 3,454,497 us with
215,422 us of CPU time, six major faults and 2,015,327,157 ns of runnable
delay. Conversion accounted for 1,742,403,699 ns of that delay.
These are guest scheduler counters from a parallel VM run. The watchdog
covers a longer interval. Do not infer physical board latency or attribute
all remaining time to storage.

In the dual-core grid trial the first committed video sample was
`PATCHY`. All 60 reads missed with no copy errors or focus loss.
The player reported readyState 4 without a play request. To test whether
starting playback changes the first frame, build with `--video-window-play`
and check with `--video-window`. This profile calls play at 0.125× and
pauses on the playing event. It rejects a sample outside [0, 0.5) seconds
and retains both Canvas and window checks. A playing event alone does
not prove presentation. Use a separate APK for each layer control.

To separate the playing event from submission to the compositor, use
a third APK in another fresh guest.

```sh
python3 -B polaroid/android/build_webview_probe.py --video-window-frame "$AOSP" "$PRODUCT" "$OUT"
# Install this APK in the private guest and launch VIDEO as above.
python3 -B polaroid/check_webview_probe.py --video-window-frame "$LOGCAT"
```

This variant registers requestVideoFrameCallback before play. Neither
loadeddata nor playing can start the readback. The callback must report
a finite mediaTime in [0, 0.5) seconds. The paused player must still be
in that interval before and after the Canvas check. A missing API, late
frame or timeout leaves presentation unverified. The checker requires
one FRAME_CALLBACK from the activity thread before FRAME_FIRST, both
frame commits and the complete window playback sequence. Old logs can
still be checked with the generic window option.

Both dual-core timing trials stopped before the first window read.

* The play-first guest completed the boot broadcast and focused Launcher3.
  The probe requested playback but timed out without FRAME_FIRST. Its
  last diagnostic showed readyState 0 and no metadata. During this run
  TimeCheck reported 5442.8989 ms for listAudioPorts and init restarted
  audioserver after SIGABRT. Earlier, android.process.media had a provider
  ANR and restarted. Its launch record identified DownloadProvider.
* The callback guest focused Launcher3 but SystemUI stopped responding
  before the video launch. ActivityManager reported a ContentProvider ANR
  and terminated SystemUI. This gives no evidence about callback support.

The LVDS monitor still rejects a matched desktop process death. It adds
a ContentProvider ANR diagnosis only if the server, process and PID match
a complete report between that start and exit. It prints no free-form
guest reason. Recheck both profiles on a guest with continuous audio
service and a surviving desktop before comparing first-frame timing.

To isolate WebView layer rendering, use a separate APK in a fresh VM.

```sh
python3 -B polaroid/android/build_webview_probe.py --video-window-software "$AOSP" "$PRODUCT" "$OUT"
# Install this APK in the private guest and launch VIDEO as above.
python3 -B polaroid/check_webview_probe.py --video-window-software "$LOGCAT"
```

This changes only the WebView layer to software rendering. The window
still requires hardware acceleration, two frame commits and two matching
PixelCopy samples. The video element stays visible throughout playback.
The software-specific checker requires one draw on a software Canvas
from the same activity thread after provider selection and before the
first commit. The generic window checker still accepts older logs without
layer or commit diagnostics. Neither test establishes GPU acceleration
or hardware decoding.

The first dual-core software-layer trial recorded the draw marker and
the first commit. The matched default and software-layer boots each
reported 60 nonuniform mismatches, zero copy errors and zero unfocused
samples. Both stopped before resuming the video. Neither identified a
known color signature in the original four-point classifier. The
software layer alone did not correct the window output. Keep it opt-in.

In the single-core DW trial the first decoded frame passed the Canvas
check. All 60 focused window reads succeeded but returned nonuniform
samples outside the expected pattern. The clip stayed paused. A separate
Canvas-only boot with the same renderer reached EOS and passed the audio
service continuity check. Neither result proves correct window pixels.

One single-core run with the AssetManager timing probe finished boot
and reached the player. Its deferred play request ran (`kick=1`).
The probe reported `FAIL first` before any window sample. This is
a separate failure from the focused PixelCopy mismatches above.

The window test previously paused only after reading back the Canvas.
A Node regression advanced the active player from 0.1 to 2.1 seconds
during a slow draw and reproduced `FAIL first`. The window test now
pauses a running player before drawing and requires the position to
stay within the first half-second, without a seek or rewind. It checks
again after sampling and before resuming or replacing the video. The
Canvas-only profile still plays without a hold. This removes a race
in the test. The guest log does not establish that it caused the failure.

The window APK now logs up to four changes of `MidWebPixels` classification
per phase. Only a fixed name and the phase leave the app. No bitmap or
individual color value is logged. A signature is a diagnostic hint only.
The original four-color match still controls playback and the verdict.
With a JDK, Node.js and FFmpeg on PATH, run from the project root

```sh
python3 -B -m unittest discover -s polaroid -p test_webview_video.py
```

The host decodes all eight fixture frames unmodified and through fourteen
FFmpeg filter chains, then scales each to the 64×64 window sample size. Only the original passes. The Java matcher distinguishes
red/blue and U/V swaps, full-range and BT.709 conversion, horizontal and
vertical flips, half and quarter turns on both patterns.

If the four center pixels fail without a known signature, the probe
checks nine points inside each tile at offsets −8, 0 and +8 in both
directions. The following names describe the sampled image only.

| Name | Observation |
| --- | --- |
| PATCHY | At least one interior point differs from its center by more than 16 in a channel. |
| LUMA_ONLY | Neutral centers track the four expected grayscale levels in the current phase. |
| GRAY | Neutral centers differ from the expected grayscale pattern. |
| REPEATED | Two or more centers are within the per-channel tolerance. |
| COLOR_DRIFT | Four distinct centers retain the expected high and low RGB channel pattern. |
| FOUR_OTHER | Four distinct centers have a different channel pattern. |

Build a separate APK with `--video-window-viewport` to test a page
with device width, initial scale 1, no margin and a magenta background.
Check for `MidVideoDiag: DEVICE_VIEWPORT` in the probe process and run
the regular `--video-window` check. The playback logic is unchanged.
For a mismatch, the four counts cover the same 36 interior points.
`correct` counts the expected tile color, `misplaced` counts one of
the other three fixture colors, `magenta` counts the background color
and `other` counts all remaining points. These are aggregate color
observations only. No raw image data is logged. At most four changing
signatures are reported per phase. Magenta can also occur in a
corrupted video frame, so the count alone cannot prove a layout issue.

The shared-thread viewport run reached the first window commit.
The first mismatch was COLOR_DRIFT with 9 correct points, 0 misplaced,
0 magenta and 27 other. All 60 window copies missed without errors or
focus loss. The separate repeat of the play-first profile passed both
desktop checks and reached the first Canvas sample. Its 600 s deadline
expired before the first window commit. Neither run restarted audio.

Use `--video-window-srgb` to repeat the viewport experiment with explicit
BT.709 primaries and the IEC 61966-2-1 transfer function. This keeps the
SMPTE 170M matrix and limited range. On the host, ffprobe verified the
new fields and identical payload hashes and timestamps for all eight
packets. Among APK entries outside META-INF only assets/fixture.webm
changed. The video, viewport and window markers are shared. Keep the
APK with the private test record because the console alone cannot
distinguish the two streams. Use the same `--video-window` checks.

These observations do not identify a faulty decoder or surface by
themselves. They never qualify a failed sample for playback. FFmpeg
tests cover a localized patch, desaturation, inverted gray, duplicated
columns, reduced RGB intensity and inversion in both fixture phases.

#### WebView HTTP range test in an isolated VM

Build a separate APK outside the tree and stage it in the same disposable
VM as the sRGB window probe. Use a fresh data partition for each signer.

```sh
python3 -B polaroid/android/build_webview_probe.py --video-window-http "$AOSP" "$PRODUCT" "$NEW_DIR"
```

This variant adds INTERNET and permits cleartext only to 127.0.0.1.
An ephemeral listener serves the same generated WebM at /fixture.webm
for at most 32 connections. The page uses that origin, disables cache
and receives no embedded media. A full HTTP 200 response or a partial
slice alone cannot pass. The Activity checks that the listener flushed
a 206 response to the open-ended range starting at zero. It reports
HTTP_206_COMPLETE after the final window sample. The window checker
also requires both frame commits and the matching Activity thread.
The local sRGB profile keeps its original permissions and Blob source.

Use the normal DW desktop video launch with window sampling. For the
private no-pulse desktop with USB and audio checks, replay with

```sh
PYTHONPATH=polaroid python3 -B polaroid/tee_webvideo.py --window-http --usb \
  --audio-continuity --skip-pulse-system "$SYSTEM" "$LOGS/normal.log" "$LOGS/secure.log"
DW_VIDEO_HTTP_SYSTEM="$SYSTEM" DW_VIDEO_HTTP_LOGS="$LOGS" \
  PYTHONPATH=polaroid python3 -B -m unittest test_monitor_slot.SlotTest.test_dw_video_http
```

For separate uid/threadtime logcat files use check_webview_probe.py
with --video-window-http. Loopback does not exercise the Wi-Fi driver,
external routing, TLS, adaptive streaming, sound output or YouTube.

The first HTTP boot ended in the Bluetooth timeout described above.
On a fresh run of the identical system the desktop passed both Launcher3
checks. The probe recorded a full HTTP 206 transfer and both window
commits. PixelCopy matched both patterns without rejected samples,
focus loss, copy errors or color mismatches. The audio services survived
and the post-provider port query took 275947 µs. No rejected LVDS
presentation was observed. The interval from START to PASS was 468.16 s
on the guest clock including the frame holds. This is a functional test,
not a real-time playback benchmark.

#### VP9 and Opus in the same WebView

The separate unmuted profile uses the loopback HTTP setup above.
FFmpeg needs libopus in addition to libvpx. The video packets and their
timestamps stay identical to the sRGB clip. The mono 48 kHz audio
changes from 440 Hz to 880 Hz when the tiles rotate at two seconds.
Host tests compare both frequencies in all forty 100 ms blocks of
decoded PCM. The host checks rely on WebM packet boundaries because
the extra FFmpeg 8.0.1 parser also reports an Opus header error when
probing a standalone synthetic tone. Both native and libopus decoders
produced 192000 samples with demuxer boundaries.

```sh
python3 -B polaroid/android/build_webview_probe.py --video-window-opus "$AOSP" "$PRODUCT" "$NEW_DIR"
PYTHONPATH=polaroid python3 -B polaroid/tee_webvideo.py --window-opus --usb \
  --audio-continuity --skip-pulse-system "$SYSTEM" "$LOGS/normal.log" "$LOGS/secure.log"
DW_VIDEO_OPUS_SYSTEM="$SYSTEM" DW_VIDEO_OPUS_LOGS="$LOGS" \
  PYTHONPATH=polaroid python3 -B -m unittest test_monitor_slot.SlotTest.test_dw_video_opus
```

Only run this test in an isolated guest. Before resuming after the first
window sample the Activity requires no other active players. It listens
for Android's media playback callback and requires an unmuted video
element at full volume with a positive decoded audio byte count at end.
Use check_webview_probe.py --video-window-opus for separate logcat files.
The public callback is anonymized and cannot attribute a track to a
specific UID. Neither the callback nor the byte counter proves output
at the HAL, speaker or headphones. The pitch check runs on the host.

The first Opus run after the audio restart failed 60 first-window
samples despite a valid Canvas frame. The first grid was PATCHY with
all 36 points outside the palette. The test stopped before resume.
With the strategy snapshot patch the next run completed HTTP 206,
both Canvas and window checks with zero mismatches, and audio decoding.
It ended with FAIL media inactive. No USAGE_MEDIA callback was seen.
The service continuity check passed independently. The single observed
strategy query spent 1120 µs acquiring the lock, 6401 µs copying through
unlock and 17773 µs converting, with zero major faults. This single
run cannot establish a fix for intermittent audioserver restarts.

#### Shared AudioTrack memory on the split-policy desktop

A second boot of the same snapshot image reproduced FAIL media inactive.
The strategy query took 18990 µs. Both traces show an enforcing denial
of an app write to audioserver_tmpfs:file during WebView playback with
memfd_class=0. In the extended trace the denial for MemoryHeapBase was
followed by AudioTrack failing to retrieve its control block and AAudio
returning AAUDIO_ERROR_INTERNAL. To capture those errors on a private
guest, include AudioTrack:V AAudio:V AudioStreamTrack:V in the video
logcat filter. Keep raw logs private. The --window-opus replay now
reports the shared memory denial before checking playback markers.

For a new disposable split-policy userdebug VM with dummy USB use

```sh
PYTHONPATH=polaroid python3 -B -m unittest test_vm_codec_policy
python3 -B polaroid/prepare_vm_copy.py "$SYSTEM" "$NEW_SYSTEM" --vm-split-memfd "$PRODUCT"
```

This profile uses the platform memfd_file rules for the kernel's
dedicated class. It does not add an app allow rule. The host compiles
both policy variants with neverallow checks, compares the single
capability bit and verifies permissive domains. Only plat_sepolicy.cil
and its two digests changed in the test image. Init still compiles
the split policy on boot. Check for memfd_class=1 and repeat the
Opus test. This option is separate from --vm-codec-memfd for precompiled
policy images. Keep both experiments off the tablet until other memfd
clients have been checked.

The first split-policy boot with memfd_class=1 passed the standalone
video check with both PixelCopy samples, Opus decoding, active media,
HTTP 206 and uninterrupted audio services. AAudio opened and started
the resumed stream in the WebView process. AudioTrack.stop reported
1472460 frames after resume, exactly 330 bursts of 4462. In this build
AudioTrack.releaseBuffer increments mReleased and stop logs its value.
It counts client submissions, including possible silence, and cannot
prove how many unique frames reached the output. The guest supplied
no independent sink capture for this run.

The combined replay still failed the 50 percent brightness step.
The last display dump showed 0.7519685 and the 924 tick PWM write
arrived after the sweep ended. Do not count it as an in-time response.
The board checker now distinguishes Chromium C++ warnings in post-desktop
uid/threadtime logcat from kernel warnings. The observed DNS configuration
warning still matters for future internet tests.

A second boot with the same system also reached both window samples,
HTTP 206 and Opus decoding. AAudio opened and started after resume and
AudioTrack reported 1476922 frames (331 bursts). No media callback
was observed this time, so the Activity failed. To compare the resumed
client across extended traces with AAudio:V and AudioTrack:V use

```sh
python3 -B polaroid/check_web_audio.py "$LOGS/normal.log"
```

This reports the legacy stream burst size, client frame count and
callback presence between the two window markers. It checks the app
UID, PID, audio worker TID and AAudio stream number and rejects ambiguous
clients. It does not replace the strict playback or boot checks.

The repeated 50 percent brightness timeout occurred with a final dump
showing 0.5 but the PWM write again arrived after the test. Future
sweeps add a fixed MID4X10-brightness-wait category on timeout for
the last readback, setting, display dump or pending backlight state.
Host tests cover the wait categories. During the first mixer boot the
25 percent step reported changing, then PWM duty 458 after the timeout.
Launcher3 exited before the measurement. The matching Zygote reported
SIGKILL. This trace cannot identify the sender. The LVDS filter for
subsequent boots includes am_kill and lowmemorykiller records. The
desktop report separates the signal from matching ActivityManager
and lmkd events without copying free-form reasons.

After late writes at three brightness levels, the VM sweep now allows
two extra read-only checks six seconds apart. Each requires a preceding
complete display dump with the screen on, both brightness values at the
requested level, no pending screen update and a busy backlight modulator.
The guest logs MID4X10-brightness-settling for each such check. It still
requires the modulator to finish. The host checks PWM duty before the
next request or end of the sweep. Earlier timeouts remain failures.
With ALSA loopback the 75 percent step consumed both additional checks.
Duty 1390 appeared before timeout but the last dump still reported a
busy modulator. This is a failed sweep.

The control without a card passed the three PWM steps. Its final window
dump overlapped the death of a cached process. The desktop checker now
separates the Zygote signal from the complete focus field and the
ActivityManager message from the complete visibility field only when
the cached PID matches across both messages and the death event.
Both desktop checks passed on replay. The original guest stopped before
the video probe.

#### Measure the WebView fixture at the AudioFlinger mixer

This diagnostic is for a disposable VM playing only the synthetic
440 Hz and 880 Hz test clip. Use a separate Android 17 build tree with
the same audio strategy patch and split memfd policy as the control.

```sh
PYTHONPATH=polaroid python3 -B -m unittest test_tone_meter test_web_audio
cp "$PORT/polaroid/android/MidToneMeter.h" "$AOSP/frameworks/av/services/audioflinger/"
git -C "$AOSP/frameworks/av" apply --check "$PORT/polaroid/android/mid4x10-vm-tone.patch"
git -C "$AOSP/frameworks/av" apply "$PORT/polaroid/android/mid4x10-vm-tone.patch"
# In the configured VM build shell
m audioserver systemimage
```

Include AudioFlinger:I, AAudio:V and AudioTrack:V in the private
uid/threadtime video logcat filter. After the resumed Opus trial run

```sh
python3 -B polaroid/check_web_audio.py --mixer "$LOGS/normal.log"
```

The optional meter counts frames accepted by the normal playback sink
on one 44.1 kHz stereo thread. It reads PCM16 directly and converts
float samples to PCM16 in a private 64-frame buffer. It classifies complete 4410-frame
blocks by energy at both test frequencies. Silence means exact zeros.
An incomplete tail is reported separately. It logs cumulative counts
at one-second audio intervals and standby, without exporting PCM.
The host fixture decodes to 20 low and 20 high blocks. Leading silence
or timing shifts can move a transition inside a block. Other audio,
different channel levels and distortion can also fail classification.
Only use the totals with one complete mixer interval between the two
window markers. The diagnostic adds CPU cost on the mixer thread.
It cannot measure hardware output, unique samples or lip sync.

In a 1 GiB guest with no ALSA card, the PCM16-only version recorded
319 unsupported or failed writes and no accepted interval. WebView
reached the last window with Opus decoding and an active media callback.
AudioTrack reported 1,396,606 frames after resume. The independent
brightness test timed out while changing to 75 percent, before duty 1390.

The updated probe logs the first write of each kind with format, frame
size, byte counts and pipe selection. A negative result indicates a
write error. A positive result can still use an unsupported format.
A pipe write only confirms submission to FastMixer. The reader accepts
old traces without MidSink and checks stream identity and byte alignment
when present. Any rejected write invalidates the interval.

For the ALSA loopback comparison, include snd-timer and snd-aloop in
the VM ramdisk via input_modules(audio_loopback=True). Keep the same
synthetic HTTP fixture. Add AHAL_StreamPrimary:V and
AHAL_StreamAlsaMonoPipe:V to the video log filter, then run

```sh
python3 -B polaroid/check_web_audio.py --hal "$LOGS/normal.log"
```

This includes the mixer checks and requires one direct interval and a
matching HAL worker through PCM close. It counts logged skips only.
Zero logged skips cannot establish continuous playback. Do not subtract
them from tone counts or assume which samples reached the virtual card.

On the first loopback run with both video windows, the client reported
695,491 frames. The mixer accepted 774,144 stereo PCM16 frames at
44.1 kHz. Of 175 complete blocks, 19 matched 440 Hz, 18 matched 880 Hz,
133 were silent and five were unclassified. The remaining 2,394 frames
did not form a block. All 120 complete blocks after the first five
seconds were silent. The HAL logged 44 skipped transfers of 4,096 frames.
WebView decoded Opus and reached the last window but reported inactive
media. The strict playback check failed. The oversized output includes
a long silent tail. Client and mixer clocks and rates differ.

For a separate trial, rebuild the routed HAL with
mid4x10-audio-transfer.patch as described above. The private test uses
the playback route and header from 28150fa. The package passed APEX
and vendor SELinux label checks. Only the audio service executable
changed in the payload. This experiment does not test the microphone.

In Android 17 AudioManager.dispatchPlaybackConfigChange removes pending
configuration messages before posting a new one. With playback callbacks
on WebView's main looper, an inactive update can replace a pending active
update. The Opus probe now registers a separate HandlerThread only after
the first window and the idle check. It forwards positive media evidence
to the main queue. Lifecycle state, deduplication and verdict logging stay
on the activity thread. The observer stops on destruction. The original
HTTP, window and media verdict requirements remain in place.

Run `PYTHONPATH=polaroid python3 -B -m unittest test_web_playback test_web_audio test_webview_probe`
to check positive, duplicate, inactive and late events. The JVM harness
exercises the listener with a queued handler substitute. It cannot
establish why a previous guest callback was missing. The rebuilt APK
contains the same WebM bytes as the main-looper control.

With the separate callback and no deliberate skips, the VM logged
OPUS_MEDIA_ACTIVE and 802,489 client frames. The mixer accepted 872,448
PCM16 frames with 18 low, 19 high, 154 silent and six other blocks.
The output worker dropped 14 blocks of 4,096 frames before PCM close.
FRAME_LAST and ENDED preceded the timeout, with neither WINDOW_LAST nor
OPUS_DECODED. This trial failed. The log cannot identify which tones
reached the virtual card or isolate the effect of the two changes.

For this failure only, run
`python3 -B polaroid/check_web_audio.py --diagnose-timeout "$LOGS/normal.log"`.
The command prints the counters and exits with status 1. It requires a
complete mixer interval and checks the service and worker through PCM
close. The regular --hal check still rejects short writes and missing
window or decoder evidence.

In the repeat with the one-buffer retry HAL, both HOME samples passed.
AudioTrack reported 713,920 frames after resume and the mixer accepted
790,528 frames. There were 19 blocks of each tone, 136 silent blocks,
five other blocks and 1,138 trailing frames. The HAL worker reported
zero skips and zero dropped frames through PCM close. OPUS_MEDIA_ACTIVE
arrived. The clip reached ENDED but missed the last window before the
timeout. This is a failed playback run with no evidence of a short
write. It cannot establish continuity, synchronization or audible output.

The gap between EVALUATE and EVALUATED was 56.3 guest seconds. Only
43.0 seconds separated ENDED and FAIL timeout, while the initial window
had taken 103.0 seconds from FRAME_FIRST. The Opus profile now embeds
the packaged video.js in the initial document. It still polls only
after the expected loopback page finishes and requires the same HTTP
range, decoder, callback and window checks. Other profiles still inject
video.js after navigation. Rebuild with --video-window-opus. Compare
the WebM bytes and look for INLINE_PLAYER in the new guest.

The first inline run passed the standalone Opus window test in 455.9
guest seconds from START. This includes provider setup and both visual
checks for a four-second clip. The WebM bytes were unchanged. Both
original HOME samples, the active media callback, HTTP 206 delivery,
the decoder check and both window samples passed. The full boot replay
still failed the 50% brightness sweep. PWM duty 924 appeared too late.
The Health lookup had been split from the priority of a logcat filter.
The reader now recognizes the split only with the surrounding tag
fragments and matching terminal redraw. HAL identity, the simulated
battery sample and the framework report passed on the same console.

Run `python3 -B polaroid/check_web_audio.py --hal --gaps "$LOGS/normal.log"`
to check for silence between tones. This requires both tones and enough
mixer checkpoints. It excludes the first and last tone intervals, where
the order of blocks is unknown. A positive lower bound exits with status
1. Zero is inconclusive for short gaps. Older reports without --gaps
retain their original fields.

The inline run delivered 717,782 client frames and 794,624 mixer frames.
The meter counted 19 low, 19 high, 137 silent and five other blocks,
plus 824 residual frames. No skips or short writes were logged through
PCM close. Four 100 ms blocks in the second mixer second were silent,
with tones in earlier and later reports. The previous timeout run had
three such blocks. These are aggregate minima, not necessarily contiguous.
Decoding the same APK asset on the host at 44.1 kHz stereo produced
176,400 frames without an all-zero 100 ms block. Trace the client and
mixer timing before attributing silence to decoding or underruns.

#### Correlating mixer decisions with silent output

For the optional ARMv7 VM diagnostic, start with the tone patch above
and apply the feed patch to that same private source. Keep all other
audio policy and HAL settings fixed. No raw samples are logged.

```sh
cp "$PORT/polaroid/android/MidFeed.h" "$AOSP/frameworks/av/services/audioflinger/"
git -C "$AOSP/frameworks/av" apply --check "$PORT/polaroid/android/mid4x10-vm-feed.patch"
git -C "$AOSP/frameworks/av" apply "$PORT/polaroid/android/mid4x10-vm-feed.patch"
m audioserver systemimage
PYTHONPATH=polaroid python3 -B -m unittest test_mixer_feed test_web_feed test_web_audio
python3 -B polaroid/check_web_feed.py "$LOGS/normal.log"
```

The optional meter counts ordinary mixer decisions by the number of
44.1 kHz output frames submitted before each decision. Six seconds of
output are required. The counters are printed at standby. Each second
reports accepted decisions (mixed), the subset with fewer input frames
than desired (short), and underrun decisions with zero (empty) or some
(partial) input. Repeated decisions may concern the same data. The
counters cannot be converted into lost frames or milliseconds.

The reader checks the 48 kHz input port against AudioTrack.stop, which
logs mPortId in this AOSP version. It checks the original mixer process
and thread, the interval and the order through HAL shutdown. Multiple
ports or rate changes during the six seconds invalidate the sample.
A buffer can cross a second boundary. Use the per-second silence deltas
to find correlations only. An empty bucket does not prove continuity.
The command reports the counts and returns failure on confirmed
interior silence, skipped transfers or short writes. Use
--diagnose-timeout only for an ended clip missing its final window.
Keep the independent boot and window checks even when this test passes.

In the first instrumented four-core run only audioserver changed.
The original Opus replay passed including the simulated Health report,
all three PWM targets, USB, both HOME samples, the HTTP response and
both VP9 windows. Audio service continuity checks for process survival.
The separate feed test failed on silence and one dropped transfer.

| Output second | Accepted | Short subset | Empty | Partial | Silent blocks (100 ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 | 10 | 0 | 2 | 0 | 3 |
| 2 | 11 | 0 | 0 | 0 | 2 |
| 3 | 11 | 0 | 0 | 0 | 0 |
| 4 | 11 | 0 | 0 | 0 | 0 |
| 5 | 10 | 0 | 0 | 0 | 2 |
| 6 | 11 | 0 | 0 | 0 | 10 |

AudioTrack reported 722,844 frames on the same input port. The mixer
accepted 798,720 frames, including 19 blocks of each tone. The second
interval contained at least 200 ms of interior silence despite full
input availability at each recorded decision. The HAL reported a
4,096-frame drop after the second progress record and before the third.
That downstream event cannot explain earlier all-zero mixer output.
Measure client-side PCM before release to distinguish supplied silence
from changes inside the mixer. The port check alone cannot do this.

#### Checking PCM supplied through the client track

Apply this optional measurement after the tone and feed patches in the
private VM build. Rebuild both Tracks.cpp and Threads.cpp together.
Leave the APK, the strategy policy and the audio HAL unchanged.

```sh
cp "$PORT/polaroid/android/MidInput.h" "$AOSP/frameworks/av/services/audioflinger/"
git -C "$AOSP/frameworks/av" apply --check "$PORT/polaroid/android/mid4x10-vm-input.patch"
git -C "$AOSP/frameworks/av" apply "$PORT/polaroid/android/mid4x10-vm-input.patch"
m audioserver systemimage
PYTHONPATH=polaroid python3 -B -m unittest test_mixer_input test_web_input test_web_feed
python3 -B polaroid/check_web_input.py "$LOGS/normal.log"
```

Track::releaseBuffer examines consumed client PCM just before returning
the shared buffer. Each mixer thread keeps its own counters and resets
them at standby. No samples are retained. The input window covers the
first 288,000 consumed frames at 48 kHz, including any leading zeros.
A frame is silent only if every channel is zero. Both signs of floating
point zero count. The low bit of the 60-bit mask describes the first
4,800 frames. The longest exact zero run between nonzero frames excludes
leading and trailing silence, even across buffer boundaries.

The reader checks the input port, worker, format, bounds and order.
It rejects an interior run of at least 100 ms as well as the feed test
failures. The client and output clocks advance independently. A matching
second number alone cannot locate a specific client buffer on the output
timeline. A gap here establishes that zeros reached AudioFlinger through
the track. It cannot identify which upstream component supplied them.

Two four-core boots of the same ARMv7 image reached WINDOW_FIRST and
ENDED, then timed out before WINDOW_LAST. Run the following on each log.
Exit status 1 is expected even when the diagnostic report is available.

```sh
python3 -B polaroid/check_web_input.py --diagnose-timeout "$LOGS/normal.log"
```

| Run | Mono float first / last index | Longest interior zero run at 48 kHz | Minimum mixed silence |
| --- | --- | --- | --- |
| RCU stall during bootstrap | 1 / 244511 | 52513 frames (1094 ms) | 800 ms |
| Brightness cycle timeout | 1 / 250787 | 58789 frames (1225 ms) | 900 ms |

The WebM extracted from the installed APK matched the generated fixture
byte for byte. Host FFmpeg produced 192000 frames with no float zeros
and at most one consecutive PCM16 zero. In both guests the inclusive
active span minus the longest gap was 191998 frames. This does not
prove sample identity or explain the full AudioTrack delivery totals
(744532 and 753448 frames). Both runs used the slow-start fallback.
Compare against a run without the initial rate transition while keeping
the same window checks, audio format and timeout.

#### Comparing the AAudio callback with the mixer input

Use a disposable VM with the three AudioFlinger measurements above.
Keep the same WebView APK and audio policy. The optional fourth patch
runs inside the application process. It observes successful legacy
AAudio output callbacks before the block adapter and never reads the
recording path. The scan and one log write on the audio thread can
affect timing. Omit all four patches from a device build.

```sh
cp "$PORT/polaroid/android/MidInput.h" "$AOSP/frameworks/av/media/libaaudio/src/legacy/"
git -C "$AOSP/frameworks/av" apply --check "$PORT/polaroid/android/mid4x10-vm-callback.patch"
git -C "$AOSP/frameworks/av" apply "$PORT/polaroid/android/mid4x10-vm-callback.patch"
m libaaudio_internal_legacy systemimage
PYTHONPATH=polaroid python3 -B -m unittest test_web_callback test_web_input test_web_feed test_web_audio
python3 -B polaroid/check_web_callback.py "$LOGS/normal.log"
```

Include AAudio:V in the existing log filter. Each callback thread keeps
counters for one stream at a time. A stream change resets them. The
first 288000 returned frames at 48 kHz must match the consumed track
in format, first and last nonzero positions, longest interior zero run
and 100 ms silence mask. The call count includes the callback that
completed the window. Matching summaries cannot prove bitwise equality.
A divergence requires checking the two frame origins and any adapter
buffering before assigning a cause. Missing or ambiguous reports fail.
The same continuity and HAL checks apply as in check_web_input.py.
Use --diagnose-timeout only after ENDED without WINDOW_LAST. It still
exits with failure.

The first guest with callback measurement passed VP9_WEBM_WINDOW and
check_web_callback.py. Over 36 callbacks the first 288000 mono float
frames matched the track summary (first 1, last 191999, no interior
zeros). The mixer saw both tones with no confirmed interior gap. The
HAL reported no losses. AudioTrack still reported 691610 frames at
stop, so the full trailing interval remains unexplained. BOOT_COMPLETED
finished inside the early window dump. Both dumps showed Launcher3
focus but strict early timing failed.

The comparison APK changed the initial fallback rate to 1. Its log
showed kick=0 at FRAME_FIRST, so the modified branch did not execute.
The Canvas check passed while the actual WIN0 capture still showed
the play poster. PixelCopy rejected all 60 attempts. The rate hypothesis
remains untested. See the [native captures](../gallery/README.md).

#### First complete VP9 window run in the four-core VM

The first sRGB run passed on four virtual ARMv7 cores with 1 GiB RAM,
OP-TEE, shared WM Shell, audio pins, the original scalar Mesa build
and the diagnostic system without the pulse animation.
It used the same SystemUI APK as the failed viewport run. The additional
thread listing was omitted and host load differed. This pair does not
isolate the cause of the earlier color drift.

Both Launcher3 samples, user 0 boot completion, USB enumeration and
brightness passed. The post-provider port query took 688058 µs inside
the service. The original audio services remained up. After a hardware
commit for each pattern, PixelCopy matched the first and last frames
without a mismatched sample, focus loss or copy error. The four-second
muted WebM at 160×96 and 2 fps took 410.56 guest seconds from Activity
START through PASS including WebView initialization and the first-frame
hold. No LVDS present rejection was observed. This does not measure
real-time playback, audible output, streaming or the physical panel.

Replay the paired private raw system and console directory. Use the same
FFmpeg build as the APK builder for byte comparison. The environment
variables below refer to the system partition and the directory holding
normal.log and secure.log. Do not publish these artifacts.

```sh
python3 -B polaroid/tee_webvideo.py --window --usb --audio-continuity \
  --skip-pulse-system "$DW_VIDEO_SRGB_SYSTEM" \
  "$DW_VIDEO_SRGB_LOGS/normal.log" "$DW_VIDEO_SRGB_LOGS/secure.log"
export DW_VIDEO_SRGB_SYSTEM DW_VIDEO_SRGB_LOGS
PYTHONPATH=polaroid python3 -B -m unittest test_monitor_slot.SlotTest.test_dw_video_srgb
```

The separate NEON callback trial reached Launcher3 twice but timed out
in listAudioPorts and restarted audio. The player reported FAIL end
without a first-frame marker. The successful sRGB trial used neither
the NEON experiment nor the callback profile.

To isolate first-frame window mismatches, build a separate diagnostic APK
in a fresh private output directory and use it in a copy of the guest image.

```sh
python3 -B polaroid/android/build_webview_probe.py --video-window-control "$AOSP" "$PRODUCT" "$OUT"
```

Run the same window test. After three successful, focused PixelCopy reads
that disagree with the paused video, the page replaces the video with the
already checked Canvas. The probe checks viewport coverage and center hit
testing, waits for visual state and frame commit, then samples the same
window up to five times with focus and unchanged dimensions.
`MidWebPixels: control=MATCH` means the visible Canvas reproduced the
pattern. `MISMATCH` means all five samples disagreed. `VIDEO_MATCH` means
the video matched before the switch. Bounds, state, surface, resize, script
errors or a timeout leave the comparison inconclusive. The control never
resumes playback and deliberately fails video acceptance even on a Canvas
match. Keep the ordinary `--video-window` APK for playback tests.

In the single-core window control, the first focused PixelCopy disagreed
with the first decoded frame. It did not match a known error signature.
The timeout expired before three mismatches, so no visible Canvas was
tested. A separate USB run with pulse disabled recorded 32 nonuniform
mismatches and no copy errors before timeout. The software-layer trial
lost Launcher3 in ReferenceQueueDaemon during renderer destruction.
The pause-on-kick trial lost system_server in ApkAssets.nativeDestroy.
Both stopped before the video probe started.

On two cores the paused video produced three mismatches followed by
`control=MATCH` when the same window displayed the checked Canvas.
The parallel video-only run recorded 60 mismatches. Neither run
reported copy errors, loss of focus or uniform samples. Both failed
video acceptance. This localizes a difference between the two rendering
paths without establishing its cause.

New window builds wait for a WebView visual state callback and a
hardware frame commit before the first PixelCopy of each pattern.
These callbacks do not prove video presentation. A successful log
still needs both window matches. When present, `committed=first` and
`committed=last` must both come from the same main thread just before
the corresponding window verdict. Older logs without either marker
retain their original checks.

For the repeated test build with `--video-repeat` instead of
`--video-debug`. Launch the same VIDEO action once. After the first
ended event the Activity destroys the WebView, waits 120 seconds and
creates another WebView. Each document must have its expected body ID
and no existing video element or probe state. Allow 600 seconds per
playback plus the intervening wait. Check with
`python3 -B polaroid/check_webview_probe.py --video-repeat "$OLDER_LOGCAT" "$LATEST_LOGCAT"`.
The two independent sample sequences must share one Activity and main
thread. An isolated renderer may exit between views.

The ARMv7 run passed both sequences in 349.275 s including the pause.
The first isolated renderer exited after CLOSED 1. The same application
process and main thread opened a fresh page 120.012 s after close.
The first pass used the preload fallback (kick=1), the second did not.
Launcher3 resumed in its original process. No audioserver restart
was observed in this run. Both pages used the same local video without
sound. This test does not measure continuous playback or streaming.

```sh
python3 -B polaroid/check_webview_probe.py "$OLDER_LOGCAT" "$LATEST_LOGCAT"
JAVA_HOME="$AOSP/prebuilts/jdk/jdk21/linux-x86" python3 -B polaroid/android/build_webview_probe.py --host-only
python3 -B -m unittest discover -s polaroid -p test_webview_probe.py
```

### Full product with diagnostic KeyMint in secure ARM virt

Use the registry library and boot-state firmware from the vold test.
Build the OP-TEE virt kernel with the VM-only mid4x10-vkms-test.patch
and built-in HW_RANDOM, HW_RANDOM_VIRTIO and DRM_VKMS. Keep the matching
TEE and OPTEE drivers built in. Make simg2img, debugfs, e2fsck, fdtput,
QEMU and the SD image tools available on PATH.

```sh
python3 -B polaroid/tee_image.py "$AOSP" "$PRODUCT" "$TEE_VIRT_KERNEL" "$TEE_BOOT_BIOS" "$NEW_HAL/libhal_check.so"
python3 -B -m unittest discover -s polaroid -p test_tee_image.py
```

The runner expands a sparse 2 GiB system partition in a temporary directory.
Only that copy receives the vendor diagnostic service, library, init and VINTF
fragments, device label and permissions. It checks the files and ext4 before
booting a disposable SD snapshot with one Cortex-A7 and 1 GiB RAM. No SELinux
allow rules were added. Two runs reached the SurfaceFlinger process launch.
The check correlates the HAL PID with both manifest lookups, requires a
successful vdc earlyBootEnded exit, APEX activation and three TA events,
and rejects missing or restarted services through that observation point.
The VM stops there. This does not verify graphics output, framework readiness,
persistent keys, or secure execution on RK3126. Never flash the diagnostic copy.

#### Continue to changing frames on the virtual display

The default PID check stops before EGL setup. Continuing with the tablet's
Lima libraries on VKMS gave EGL_NOT_INITIALIZED, then SIGSEGV in
SurfaceFlinger and an init restart of Zygote. To reproduce the graphics
test, use the unmounted raw ext4 system image from the matching ARM VM
build with the VKMS EGL patch, Mesa softpipe and minigbm render patches.

```sh
python3 -B polaroid/tee_image.py "$AOSP" "$PRODUCT" "$TEE_VIRT_KERNEL" "$TEE_BOOT_BIOS" "$NEW_HAL/libhal_check.so" --vm-graphics "$VM_RAW" --timeout 360
```

Only four graphics libraries are read from that image. They replace EGL,
Gallium, the mapper and minigbm gralloc in the temporary copy. Its init,
SELinux policy and system services stay in place. The VM's reference KeyMint
and Gatekeeper packages are not imported. After the replacements, e2fsck
reconciles free block counts on the temporary image before the read-only
check. The test requires two different nonuniform VKMS frame checksums
after SurfaceFlinger starts. One run attached Virtual-1 as primary display
and recorded 7bc5c15d and 7092f4b7 during boot animation. This is a scanout
test only. The log still showed an odsign key generation failure, no
Gatekeeper device, and sysfs denials for discard tuning and storage stats.
It does not establish a working lock screen, Launcher3 or physical Mali output.

#### Follow the product to SystemServer.run

Use the same VM-only inputs as the frame test. For a two-CPU guest,
rebuild the entire firmware with the matching core count. The original
one-core OP-TEE configuration cannot bring up CPU1. Keep the existing
one-CPU build separate. For a single CPU omit both occurrences of
`--dual` and use the single-core firmware.

```sh
bash polaroid/ram/build-virt-tee.sh --dual --boot-state "$OPTEE_OS" "$TF_A" "$NEW_OUT" "$AOSP_KEYMINT"
python3 -B polaroid/tee_image.py "$AOSP" "$PRODUCT" "$TEE_VIRT_KERNEL" "$NEW_OUT/virt.bin" "$NEW_HAL/libhal_check.so" --vm-graphics "$VM_RAW" --dual --framework --timeout 840
```

The optional framework check uses logcat on the local QEMU userdebug
serial console. It matches the preload start and end to the init-reported
Zygote PID and requires the child PID in both SystemServer's entry log
and boot_progress_system_run. It also checks the previous graphics and
OP-TEE milestones. With one CPU a diagnostic trace showed 18,596 classes
loaded, a preload interval of 202712–270980 ms uptime and the child
reporting 396892 ms elapsed since boot. The initial 420 s observation
expired while the child was reading configuration. A separate single-core
run with filtered serial logcat passed the framework check at 238200 ms.
Variability is substantial under emulation. This is neither a
boot completion time nor a measurement of tablet performance.

With two CPUs, the kernel reported two online cores, the OP-TEE driver
initialized and the diagnostic TA confirmed SharedSecret, earlyBootEnded
and MODULE_HASH. The dual-core run passed the frame and framework checks
with preload from 120284 to 150703 ms and system_server at 166607 ms.
BootAnimation still encountered SELinux denials on the primary DRM node.
This tests PSCI at initial boot only. It does not cover
hotplug or the RK3126 secondary CPU startup method.

#### Boot-level and odsign HMAC on disposable data

Rebuild both the registry library and the boot-scoped firmware in new
directories. Keep the two-CPU kernel configuration from the preceding test.

```sh
python3 -B polaroid/ram/build_tee_hal.py "$AOSP" "$VM_OUT" "$NEW_HAL" --registry
bash polaroid/ram/build-virt-tee.sh --dual --boot-state "$OPTEE_OS" "$TF_A" "$NEW_OUT" "$AOSP_KEYMINT"
python3 -B polaroid/tee_image.py "$AOSP" "$PRODUCT" "$TEE_VIRT_KERNEL" "$NEW_OUT/virt.bin" "$NEW_HAL/libhal_check.so" --dual --boot-hmac
```

The check uses a fresh VM disk. Add `--framework --vm-graphics "$VM_RAW"
--timeout 840` to continue to system_server. The early check ends when
odsign moves from HMAC to its separate signing key. Neither
odsign.key.done nor the start of Zygote proves successful signing.

The original commands retain their existing sizes. Command 3 is available
only with the boot-scoped TA. It accepts up to 512 input bytes and a
1024-byte reply buffer in disjoint regions of one shared page. The TA
copies and decodes each request before processing it. It allows generation
of the SOFTWARE HMAC-SHA256 profiles for EarlyBootOnly and MaxBootLevel 30.
AOSP handles authorization, keyblob format and HKDF. OP-TEE supplies
random bytes, HMAC and authenticated AES-256-GCM for keyblobs.
The independent root key lives for this TA instance only. Discard the VM
disk at shutdown. These keys cannot unlock data after a reboot.

The first full run completed boot-level key setup and generated the
odsign HMAC key. The next request for RSA-2048 failed. That version lacked
RSA signing key and X.509 certificate support. The same VM reached
package manager startup. This is diagnostic only and unsuitable for
physical storage, provisioning or verification of installed applications.

Both mixed pairs (previous HAL with the new TA and new HAL with the
previous TA) passed the existing vold earlyBootEnded test. Neither
mixed pair provides the new HMAC flow. Rebuild both sides before running
`--boot-hmac`. Older firmware rejects the additional command.

#### First-boot odsign on ARM with diagnostic OP-TEE

Rebuild the registry HAL and dual-core boot-state firmware as above.
Use a fresh disposable SD snapshot for every run. Do not install this
service or use these keys for physical device data.

```sh
python3 -B polaroid/tee_image.py "$AOSP" "$PRODUCT" "$TEE_VIRT_KERNEL" "$NEW_OUT/virt.bin" "$NEW_HAL/libhal_check.so" --dual --odsign --timeout 420
```

The check requires boot-level HMAC, a successful RSA certificate response,
subsequent signing operations and the same odsign process reporting key
initialization and completion. A temporary system init rule logs a marker
only when odsign.verification.success and odsign.verification.done both
equal 1. The rule does not set either property. Two fresh ARM guests
passed these checks. This covers initial signing only. Reusing the keys
across boots and verifying previously installed artifacts remain untested.

The TA owns one transient OP-TEE RSA-2048 signing object per boot.
Only the opaque identifier and public modulus enter the AOSP keyblob.
AOSP constructs the X.509 certificate. OP-TEE performs SHA-256 and
PKCS#1 v1.5 signing. A failed keyblob or certificate creation releases
only a newly allocated slot. The service still reports SOFTWARE and
the virtual boot remains unverified. No hardware attestation is implied.

Command 4 allows up to 1024 request bytes and 2048 response bytes for
the eleven-parameter RSA creation request and larger operations. Existing
command 3 retains its original bounds. The HAL selects the buffer before
dispatch. It never retries key creation after a short response.
Both mixed-version ARM boots (new HAL with the previous TA and previous
HAL with the new TA) passed `--boot-hmac`. RSA requires both updates.

For extended runs add `--framework --vm-graphics "$VM_RAW" --vm-runtime
--timeout 1200`. The optional VM profile applies the existing emulation
timeout multiplier of 50, skips shader cache priming, uses the VM fstab
with notrim and stages the platform widget declaration if missing from
an older product. Only the expanded copy changes. Without this profile
two earlier ARM tests reached package manager readiness but the Android
watchdog killed system_server after 65 and 67 seconds of main thread
delay. The framework check stops before that point. Passing it does not
establish ActivityManager readiness or a usable launcher.

#### ActivityManager on the secure ARM VM

Use the same fresh image and dual firmware as the odsign check above.

```sh
python3 -B polaroid/tee_image.py "$AOSP" "$PRODUCT" "$TEE_VIRT_KERNEL" "$NEW_OUT/virt.bin" "$NEW_HAL/libhal_check.so" --dual --odsign --vm-graphics "$VM_RAW" --vm-runtime --ams-ready --timeout 1200
```

This extends the framework check through PackageManager readiness, ActivityManager's
`System now ready` log and the AMS event, in order from the original system_server
PID. The first extended trace reached these milestones at 193855 ms (framework),
234146 ms (packages) and 368874 ms (AMS). SystemUI and NetworkStack started.
A longer observation then caught a fatal exception in LockSettingsService during
first-user setup. SyntheticPasswordCrypto could not import its AES key via
KeyMint. A pass at the AMS cutoff therefore says nothing about user unlock,
BOOT_COMPLETED or launcher visibility. Times are guest uptime on emulated ARM.

#### LockSettings AES probe for a fresh VM user

Rebuild the diagnostic registry HAL and the boot-state TA together. Use
the registry test kernel, local policy and the disposable VM inputs.

```sh
python3 -B polaroid/ram/qemu_tee.py "$AOSP" "$PRODUCT" "$TEE_VIRT_KERNEL" "$TEE_BOOT_BIOS" --registry "$NEW_HAL/libhal_check.so" "$POLICY" --protector --keystore --agreement --entropy --module-hash --vold
```

The optional probe runs in its own keystore process. It requires a real
Binder reply for rollback resistance unavailable (-67), then imports
the decrypt-only AES-256 RAW profile used by SyntheticPasswordCrypto
for a fresh user without a credential. It uses a public zero-key
AES-GCM test vector, checks that update emits no plaintext, verifies
the result on finish and requires VERIFICATION_FAILED (-30) after
changing one bit in the authentication tag. The TA logs the successful
import without parameters or key data. The existing command 3 retains
its bounds. An older TA failed the new probe as expected.

The framework chooses whether to retry without rollback resistance.
The HAL never removes the request. This diagnostic backend has no
persistent root, secure deletion, Gatekeeper or credential-bound AES
profile. Use only disposable data. A successful Binder probe does not
demonstrate storage recovery after a reboot.

The previous HAL with the updated TA still passed the registry tests
for entropy, shared secret, vold and module hashes. The updated HAL with
the old TA reached these lifecycle checks but failed the AES probe.
Deploy both together for this test.

For the full product, replace `--ams-ready` with `--first-user` in the
extended command above. It additionally requires the import in OP-TEE
and both LockSettings initialization messages from system_server. The
first extended trace with AES reached AMS at 318848 ms, reported
ROLLBACK_RESISTANCE_UNAVAILABLE, completed the framework's own fallback
and successfully initialized user 0. Settings then started FallbackHome.
This checkpoint precedes the final launcher and BOOT_COMPLETED.

#### Wi-Fi MAC randomization signing profile

In the first full boot with working AES, WifiService failed to create
its MAC randomization secret. Its KeystoreWrapper requests HMAC-SHA256
for signing only. The seven parameters include creation time instead
of the early-boot-only authorization. The updated TA accepts that exact
profile without changing the existing early boot or odsign profiles.

Add `--wifi-mac` to the registry command above with the rebuilt HAL and
TA. The new Binder client requires a 32-byte result, equal tags for two
identical synthetic inputs and a different tag for a different input.
This passed together with the AES, SharedSecret, entropy, APEX and vold
checks. The previous TA failed the new Wi-Fi probe. The previous HAL
can already send these requests to the new TA. Rebuild the client for
the optional probe. No addresses, keys or resulting MACs are printed.
This tests one KeyMint dependency, with no radio or persistence claim.

#### Boot completion and the launcher process

Replace `--first-user` with `--boot-completed` for the user 0 broadcast
callback. The check requires the init property action, screen enable,
USER_UNLOCKED and the system_server callback for the whole user. It
rejects a package-only callback or the death of the first bound Launcher3
process. A service binding alone cannot establish desktop visibility.

The original product copy enabled the screen at 383823 ms and set
sys.boot_completed. After USER_UNLOCKED the first launcher reached
onResume but crashed at TaskbarNavButtonController.java:289 during
a queued bubble update. ActivityManager started a replacement. This
is a failed launcher trial even though Android sent BOOT_COMPLETED.

Add `--vm-launcher` to stage the rebuilt Launcher3QuickStep from the
same private raw image used for VKMS. This optional regression test
pins all three SHA-256 values for the tested Android 17 r1 VM build.
The APK includes the bubble lifecycle patch described above. A different
build requires rechecking the APK and both ARM ART files together.
Only the temporary expansion is changed. The default retains the
original launcher.

#### Launcher3 layout XML ownership

Android 17 Launcher3 at `c612e6e` iterates XML children lazily. Reading a
root tag alone is too early to release the parser. In a separate build
with the bubble lifecycle patch, apply the following change before
building Launcher3QuickStep. Leave the icon shadow patch out of this
comparison. Use an unmodified AOSP tree for the test.

```sh
AOSP="$AOSP" PYTHONPATH=polaroid python3 -B -m unittest -v test_launcher_layout
git -C "$PRIVATE_AOSP/packages/apps/Launcher3" apply "$PWD/polaroid/android/launcher/layout-xml.patch"
# From the configured Android 17 build shell
m Launcher3QuickStep
```

The change closes parsers opened for the resource-backed layout, nested
includes, partner folders and external folder items on return or failure.
The externally supplied layout and inline folder remain caller-owned.
The host test exercises the patched methods with lazy parser doubles.
Compiling both Java files against the Android 17 classpath preserved
public and protected signatures across 19 classes.

Use the original VM product and raw system with the pinned bubble fix.
Pass the new APK separately. The experiment is optional and mutually
exclusive with `--vm-launcher-speed`.

```sh
python3 -B polaroid/prepare_vm_copy.py "$DW_SYSTEM" "$LAYOUT_SYSTEM" \
  --vm-layout-launcher "$VM_PRODUCT" "$LAYOUT_APK"
DW_LAUNCHER_BASE="$DW_SYSTEM" DW_LAUNCHER_LAYOUT="$LAYOUT_SYSTEM" PYTHONPATH=polaroid \
  python3 -B -m unittest test_prepare_vm_copy.PrivateCopyTest.test_layout_launcher_readback
```

The new APK matched the original manifest and signing certificate.
The tool accepts only the checked build, verifies the source launcher
and boot dependencies and regenerates ARM ODEX and VDEX with the
original verify filter. It checks all three files, modes and SELinux
labels before publishing a private copy. The previous speed experiment
retains its original APK and VDEX. Both copies passed readback on the
2 GiB guest system. A separate signed build with the icon shadow change
was rejected by this comparison as intended. No build artifacts are
distributed.

The four-core SD trial with the kernel TLB change used the original
taskbar-fixed APK, confirmed by extracting it from the guest system.
HWUI reported image reader error -30001. Launcher3 then died in
TouchInteractionService with a null reference in generateIconShape at
GraphicsUtils.kt line 206. In a separate two-core trial the watchdog
reported WindowContext.finalize after ten seconds. Its stack sampled
ContextImpl.destroy calling Class.getSimpleNameNative. This sample does
not measure time spent in the native method.

For a separate comparison keep the four-core kernel, loader and priority
experiment. Build with both layout-xml.patch and icon-shadow.patch in
addition to the taskbar lifecycle fix. The priority product must include
the regenerated service-wifi ODEX from the services step. Use a private
product copy. The original XML-only and speed options still require their
original ART files and cannot be combined with this option.

```sh
python3 -B polaroid/prepare_vm_copy.py "$PRIORITY_SYSTEM" "$SHADOW_SYSTEM" \
  --vm-shadow-layout-launcher "$PRIORITY_PRODUCT" "$SHADOW_APK"
DW_LAUNCHER_PRIORITY_BASE="$PRIORITY_SYSTEM" DW_LAUNCHER_SHADOW_LAYOUT="$SHADOW_SYSTEM" \
  PYTHONPATH=polaroid python3 -B -m unittest \
  test_prepare_vm_copy.PrivateCopyTest.test_shadow_layout_launcher_readback
```

The signed combined APK matched the original manifest and certificate.
DEX disassembly showed a null check after createHardwareBitmap and the
conditional createSoftwareBitmap call. The private 2 GiB ext4 system
passed e2fsck and readback of APK, ARM ODEX and VDEX including file
modes and SELinux labels. Bytes outside the system partition matched the
previous virtual SD card before launch. This only checks staging.

For copies with shared ext4 blocks, put the system e2fsck before the
AOSP host tools on PATH. On the 16 MiB test fixture the AOSP binary
left the shared_blocks feature set after unshare_blocks. Selecting
only /usr/sbin/e2fsck fixed the test with all other tools unchanged.
Both binaries reported 1.47.2. The copy tool rejects any remaining
shared blocks.

The single-vCPU layout trial failed the early focus check. The window
dump showed null focus and Launcher3 reported a fatal ten-second
ApkAssets finalizer timeout at nativeDestroy. AMS recorded the death of
the same Launcher3 process before the video check. To inspect completed
samples even if a subsequent process death invalidates the usual report,
run the following command on the private console.

```sh
python3 -B polaroid/check_apkassets_time.py --scheduler --before-launcher-timeout "$GUEST"
```

The reader matches the first Launcher3 fatal report by PID, package,
exception and native frame and checks startup and PID continuity up to
that point. The longest completed Launcher3 cleanup before that report
took 27,694,309 us including 60,349 us of thread CPU time. The measured
run queue delta was 27,633,618 us with a 1,903 us margin. At least
27,631,715 us were spent runnable. The sample has no object identifier
linking it to the watchdog report. This trial does not establish that
closing the parsers caused the failure or prevented other failures.

#### Preverify APEX APKs for the secure product copy

Use the expanded ODSign test with a trusted local Android 17 product at
`$OUT/target/product/mid4x10`. The output tree must include its host
dex2oatd64 and the matching ARM boot classpath inputs. As with the
standalone generator, keep TMPDIR private and outside the checkout.
The optional mode uses the host compiler from that output tree.

```sh
python3 -B polaroid/tee_image.py "$AOSP" "$PRODUCT" "$TEE_VIRT_KERNEL" "$NEW_OUT/virt.bin" "$NEW_HAL/libhal_check.so" --dual --odsign --vm-graphics "$VM_RAW" --vm-runtime --vm-launcher --preopt --first-user --timeout 1200
```

The generator compares dependencies and all 21 source APKs with the
temporary system expansion before generating 42 files (2377956 bytes
on the tested build). The generated manifest stays outside the guest.
The serial verifier checks all 97 first-boot results, the 21 specific
ART selections and absence of new dex2oat work in this batch. Brief
logcat records establish order only. The existing timestamped log
comparison is still required for elapsed times.

The pinned VM Launcher3 ODEX has a different boot image checksum.
Without preoptimization the tablet product selected the matching VDEX
instead. Combining `--vm-launcher` and `--preopt` keeps the signed APK
intact and rebuilds both ART files using the tablet's boot images and
the system_ext library locations in its original launcher ODEX.
The host test compares the boot classpath, class loader context,
compiler filter, APK and VDEX.

```sh
TEE_PRODUCT="$PRODUCT" TEE_VM_RAW="$VM_RAW" TEE_STAGED_RAW="$PRIVATE_STAGED_COPY" python3 -B -m unittest discover -s polaroid -p test_tee_image.py
```

#### Compile Launcher3 ahead of time in an isolated ARM guest

In the first USB guest without a boot animation, ART selected the
up-to-date Launcher3QuickStep ODEX with filter `verify`. The initial
focused desktop check passed and the matching HOME launch event reported
88,565 ms to first draw. That interval starts at activity launch, not
kernel entry. The earlier pulse guest had no unambiguous draw time.

Use the product directory of the pinned VM build, including the matching
host dex2oat and Soong inputs under its original OUT. The tablet build
has different boot image checksums. Start from the private VM system
with the original Launcher3 APK, ODEX and VDEX.

```sh
python3 -B polaroid/prepare_vm_copy.py "$DW_LAUNCHER_BASE" "$DW_LAUNCHER_SPEED" \
  --vm-launcher-speed "$VM_PRODUCT"
DW_LAUNCHER_BASE="$DW_LAUNCHER_BASE" DW_LAUNCHER_SPEED="$DW_LAUNCHER_SPEED" \
  PYTHONPATH=polaroid python3 -B -m unittest test_prepare_vm_copy
```

This optional profile changes only the Launcher3 ODEX on an unshared
copy. It compares boot images, window libraries, Wi-Fi ODEX and launcher
inputs with the product before compiling for Cortex-A7. Two compilations
yielded identical ARM code files. ODEX size rose from 164,448 to
30,803,660 bytes. The signed APK, 412,580-byte VDEX and Wi-Fi ODEX
matched the original after staging. This is a storage cost, not a RAM
measurement. The default compiler filter remains unchanged.

For a matching second pair use `--vm-skip-pulse` on both inputs before
card assembly. Run fresh snapshots, check ART's selected filter and
compare `verify_early_home` results only for successful, unambiguous
launcher samples. Check audio and later focus independently. A completed
build or a boot event alone does not establish a performance improvement.

Both USB guests (pulse enabled and skipped) reported an up-to-date
Launcher3 ODEX with filter `speed`. The two matching controls reported
`verify`. In all four batches of 98 packages ArtService reported
`actualCompilerFilter=verify` and `SKIPPED` with zero dex2oat work for
Launcher3. Only MidWebProbe required compilation. The artd inspection
reports `executable 'false'`. It identifies the artifact, without proving
which pages the running launcher executed.

Neither speed run yielded a comparable first-draw duration. With the
pulse, the first StatusBar sample was still DRAW_PENDING. Without it
Launcher3 held focus at the first check, then its ApkAssets.finalize()
exceeded the 10-second deadline in nativeDestroy. The process death
event matched the launcher PID. Keep that failure even if HOME restarts.

For the private serial log, validate the first-boot batch before AMS
readiness and match its server to the focused desktop. Use `verify` for
a control and `speed` for a precompiled guest. A missing duration remains
`None` and must be excluded from timing comparisons.

```sh
PYTHONPATH=polaroid python3 -B - "$GUEST" speed <<'PY'
from pathlib import Path
import sys
from tee_image import verify_early_home
print(verify_early_home(Path(sys.argv[1]).read_bytes(), web_launcher=sys.argv[2]))
PY
```

#### First-boot verification of the private video probe

In two four-core virtual SD boots, first-boot ART reported one PERFORMED
result among 98 packages. It compiled the existing MidWebProbe APK with
PCL[] and verify. The respective dex2oat wall times were 54,939 ms and
50,713 ms. These are individual guest operations, not predicted boot
time savings. Keep the original desktop as the control.

```sh
python3 -B polaroid/prepare_vm_copy.py "$SHADOW_SYSTEM" "$PREVERIFIED" \
  --vm-web-preopt "$PRIORITY_PRODUCT"
python3 -B polaroid/check_finalizer_image.py "$PREVERIFIED" trial --desktop --web-preopt
PYTHONPATH=polaroid WEB_PREOPT_SYSTEM="$PREVERIFIED" python3 -B -m unittest test_web_preopt test_preopt
```

The staging test left the APK intact. Only MidWebProbe.odex and
MidWebProbe.vdex were added among regular files. All 153 ODEX references
matched. The unmodified desktop profile still requires 152. Compare
two brief guest console logs using the same verify Launcher3 build.

```sh
python3 -B polaroid/check_preopt.py --web-preopt --before "$CONTROL_LOG" --after "$PREVERIFIED_LOG"
```

The optional profile checks both full package maps, probe path, ARM
compiler filter and actual dex2oat activity. Without the option the
original timestamped 97-package comparison remains unchanged.

| Four virtual cores with restored Rockchip render node | Control | Preverified |
| --- | ---: | ---: |
| Matching first-boot results | 98 | 98 |
| Tracked APKs with current system artifacts | 22 | 23 |
| dex2oat invocations for MidWebProbe | 1 | 0 |
| dex2oat wall time for MidWebProbe in ms | 13246 | 0 |

ART reported PERFORMED on the control and SKIPPED with kOatUpToDate on
the trial. The brief console omits timestamps, so the batch duration
remains unknown. This comparison does not measure total boot time or
video playback. To require a focused desktop as well, pass
web_launcher="verify" and web_preopt=True to verify_early_home on the trial.

#### Why staging must unshare ext4 blocks

The original Android sparse image has the ext4 shared_blocks feature.
The launcher ODEX and service-wifi.jar ODEX both referenced physical
block 85073 in the test build. Removing the former with debugfs and
allocating replacement files changed the latter starting at byte 28673
(one-based). A clean e2fsck result did not detect the altered content.
ART aborted in OatDexFile::GetOatClass while starting the Wi-Fi service.

Always prepare the independent copy before any edits. The staging
tool now uses prepare_vm_copy, checks the feature is clear, reads back
every staged file and compares the Wi-Fi ODEX with its pre-edit bytes
and the product reference when available. Discard disposable edited
images made by the older launcher replacement code. Unsharing an
already damaged copy cannot restore the contents. Start again with
the untouched product. No change to the original system.img is needed.

The first serial comparison counted 21 fresh dex2oat calls before
preoptimization and zero after it, with all 97 results and 21 exact
prebuilt selections. The latter guest subsequently failed at the
unrelated shared block issue. That comparison covers ART selection
only. A complete boot needs separate confirmation on a clean copy.

Two fresh unshared expansions retained the original Wi-Fi ODEX after
editing. A separate staging run checked the bytes of all 53 existing
framework ODEX files against product output. Set PRIVATE_STAGED_COPY
above to a retained expanded.raw from stage() for this optional check.

On a clean copy with the rebuilt launcher and preoptimization, the
two-core OP-TEE guest passed the first-user check. Framework startup
was logged at 127525 ms and ActivityManager readiness at 202848 ms of
guest uptime. All 97 ART results were present with 21 prebuilt selections
and zero fresh dex2oat calls in that phase. A further diagnostic run
reported the launcher ODEX up to date and reached user unlock. That
run was stopped before the final broadcast after serial output stalled.

For a separate desktop check replace `--first-user --timeout 1200` above
with `--desktop --timeout 1800`. Use a fresh disposable userdebug guest
with no screen credential. The serial shell waits for the user 0
BOOT_COMPLETED callback and enables stay-on while plugged in on the
temporary guest only. After waking the display it checks mStayOn, the
screen state and the completed OFF to LOCKSCREEN transition. Only a
single user 0 with CredentialType NONE permits one dismissal request.
The test polls for launcher focus before the final WindowManager dump.
No HOME event is injected. The check
requires the original Launcher3 and SystemUI processes, the top-resumed
home activity and matching drawn windows for home and the status bar.
This option implies `--boot-completed`. A timeout or incomplete window
dump leaves desktop readiness unconfirmed. No ADB connection is used.

The desktop check also listens for wm_activity_launch_time in the events
buffer. Android 17 ActivityMetricsLogger.logAppDisplayed writes
windowsDrawnDelayMs for warm and cold transitions. The event alone cannot
distinguish them. Report the duration only for one unambiguous Launcher3
activity start, with the same system_server PID, user, activity token
and component as the checked window. A hot resume may have no event.
Never substitute a FallbackHome duration, the screen enable timestamp
or a time measured on the host. Missing timing leaves the separate
visibility and process checks in force.

The private guest also samples `dumpsys activity start-info com.android.launcher3`
before the final window observation. ActivityMetricsLogger uses uptime
nanoseconds for both the launch observer and the first frame. If the
event is absent, use the integer millisecond delta from ApplicationStartInfo
keys 0 and 4 only for one completed HOME activity record with the same
PID, UIDs, user and component. This history lacks an activity token, so
multiple activity records are ambiguous. A service start, missing or
duplicate timestamps, a cancelled transition or conflicting durations
cannot establish first-frame latency.

#### Comparing ordinary broadcast concurrency in a private desktop VM

During the late four-core unlock described above, ActivityManager
logged 19 process starts between the dismissal request and the first
LOCKSCREEN to GONE transition. Fifteen were for broadcast receivers.
These events overlap the wait and do not establish its cause. In this
Android 17 tree, BroadcastConstants defaults to two ordinary queues on
low RAM devices. Urgent dispatch has its own extra capacity.

To compare one ordinary queue with the same existing no-pulse VM,
use a new output outside the checkout. The source must have the VM
timeout and shader settings, one low RAM declaration and no queue
override in any of the checked property files.

```sh
python3 -B polaroid/prepare_vm_copy.py "$BASE_VM" "$QUEUE_VM" --vm-single-queue
DW_QUEUE_IMAGE="$BASE_VM" PYTHONPATH=polaroid python3 -B -m unittest test_prepare_vm_copy
```

Use the same kernel and fresh data for both runs. For the limited
guest pass `single_queue=True` to `monitor_slot.boot` with health and
desktop enabled. Its ActivityManager check requires both foreground
and background limits to read back as one. Keep the early and final
focus checks, the user completion callback and the original timeout.
Compare process starts and watch for MediaProvider ANRs. The restored
image should differ only at /system/build.prop. The board and the
default VM retain their original queue policy.

In one four-core pair, the default guest passed both HOME checks
with three process starts (two for broadcasts) during the wait. The
limited guest reported both limits as one. It logged 22 starts (18
for broadcasts) in the same event interval. It timed out waiting for
the 50% display level, then showed duty 924 of 1856. NotificationShade
retained early focus. Only the final HOME window passed and WebView
did not start. Neither log showed an am_anr event. The intervals had
different lengths. These counts do not measure throughput. Keep the
default policy until a repeatable benefit is demonstrated.

In a single-core SD guest with one normal broadcast queue, Launcher3
started as a Quickstep service before the warm HOME activity. The first
HOME record had only key 0. While the virtual display reported awake
and powered, keyguard held a sleep token and the activity reported
`reportedDrawn=false`. The start record subsequently changed to
STARTUP_STATE_ERROR without key 4. A top-resumed callback from the same
PID followed. This does not measure a successful first frame. Manual
diagnostics included temporary WindowManager logging. A monotonic logcat
query also triggered a shell syslog_read denial. The automated sampling
uses only ActivityManager and does not request kernel log access.


In the two-core run with rebuilt Launcher3, system_server started at
188278 ms, ActivityManager was ready at 278062 ms and screen enable
was logged at 349335 ms of guest uptime. User 0 unlocked and finished
BOOT_COMPLETED with the first Launcher3 process still bound. The earlier
fixed-delay check failed. The dump showed mSleeping=true, mAwake=false
and NotificationShade with focus. The FallbackHome draw time of 30503 ms
does not measure Launcher3. At 906.687 s init reported SIGABRT for
audioserver, followed by service restarts. The recording did not contain
the abort reason. A desktop result cannot certify audio stability.

### OP-TEE desktop and audio service checks

The dual-core 1 GiB ARM guest with the original audio package reached screen
enable at 424217 ms. The initial command failed during ART log parsing.
A USB kernel message followed an otherwise complete GetBestInfo record.
Replaying both captured consoles after the parser fix passed all checks,
including 97 ART results, 21 prebuilt APKs and no batch dex2oat calls.
After wake and keyguard dismissal the original Launcher3 window had focus,
both it and the status bar were drawn, and SystemUI retained its PID.
Screen enable time is not launcher draw latency.

Add `--audio-continuity` to the OP-TEE desktop invocation to require one
launch per audio HAL, effects HAL and audioserver, distinct PIDs and matching
VINTF lookups before the window sample. This passed on that recording and
rejected an earlier run with an audioserver abort. AudioFlinger needed a
second timeout interval during wake. These checks do not prove playback.

In another dual-core test with the tablet product and virtual graphics,
Launcher3 was focused and the status bar drawn after BOOT_COMPLETED.
Audio continuity failed. TimeCheck recorded 6015.6 ms for
IAudioFlinger::setParameters against a 5000 ms limit. The guest restarted
audioserver and the core HAL. The desktop check now runs before the
optional audio checks so a restart still fails the test and the desktop
result remains visible. The same log contained two RCU timer wakeup
delays of 7979 and 28155 ticks at 100 Hz. Causality remains unconfirmed.

On a Linux host add `--vm-watch-loop` to the tee_image.py command to
sample the QEMU main thread's /proc/PID/schedstat counter at each console
check. This passive check rejects an unchanged runtime for at least 3 s
or an RCU stall, missed timer wakeup or starvation report. Three seconds
is a diagnostic threshold for this active boot workload. A sleeping host
thread alone cannot establish deadlock. A stall between samples can be
missed. A busy vCPU is independent of the main thread.

A short ARM boot with OP-TEE passed with 51 samples and a longest observed
quiet interval of 1.51 s. Replaying three desktop kernel logs separately
rejected all three for RCU stalls. In one dual-core diagnostic boot the
main thread and one vCPU stopped accruing runtime while the second vCPU
continued. After an external QMP status query the console resumed with
an RCU report at 976.5 s. The passive check sends no QMP requests and
does not change guest options or timeouts.

To isolate idle handling, add `--vm-poll-idle` to the same VM command.
This requests `nohlt` on the temporary guest command line. Use a kernel
with CONFIG_GENERIC_IDLE_POLL_SETUP=y. The check rejects missing,
conflicting or explicitly unrecognized options and reported RCU stalls.
It cannot prove every timer fired. Polling consumes host CPU even at idle.
Keep it out of physical boot arguments and power measurements.

A dual Cortex-A7 run with the same product and kernel, this time with
`nohlt`, reached ActivityManager readiness at 334797 ms and screen enable
at 451086 ms. The guest finished BOOT_COMPLETED and woke to a focused
Launcher3 with the status bar drawn. All three audio processes retained
their original PIDs through the check. No RCU stall or missed timer wakeup
appeared in this run. The idle check was replayed on the complete serial
log. The first draw delay was unavailable. This is a single comparison
with variable host load and does not establish a fix on the tablet.

A later run on the rebuilt product reached the end of BOOT_COMPLETED
but lost audioserver after a setParameters timeout. Both polling vCPUs
were confined to one logical host CPU, unlike the preceding run with two
available host CPUs. The harness now reports guest count and inherited
CPU affinity with `--vm-poll-idle` and warns about oversubscription. It
does not change affinity. Check CPU topology and contention separately.
This difference alone cannot establish the cause of the restart.

The rebuilt product was rerun with the same arguments on two host
logical CPUs. The guest reached ActivityManager readiness at 429442 ms,
enabled the screen at 527267 ms and finished user 0 BOOT_COMPLETED.
After sleep and wake the desktop and audio checks passed in the live
harness. All three original audio processes survived through the focused
Launcher3 and drawn status bar sample. The separate log copy missed the
end of the window dump. The overall run failed the idle polling check.
RCU reported stalls at 66, 217 and 842 seconds, including a missed
timer wakeup on CPU 1. Host affinity alone does not ensure a stable
guest. Keep the hardware boot arguments unchanged.

For the delayed wake comparison, add `--vm-audio-wake`. This implies
`--audio-continuity`, enables monotonic audio and Binder logs, and waits
100 seconds in the guest shell after user 0 finishes BOOT_COMPLETED
before the usual wake command. It expects screen-off dispatch before
that broadcast finishes, followed by screen-on dispatch before the
awake marker, from the original audioserver to default, r_submix and
bluetooth. A dispatch log does not prove that the device played sound.

In the routed dual-core 1 GiB guest with the touch resume fixture,
the earlier wake trial hit a 5.56 s setParameters timeout. With the
extra wait and logs, Binder reported 3214 ms for the transaction during
screen-off and 1216 ms during screen-on. The three audio services stayed
up through the desktop sample and the application received all eight
touch events. Screen-on still took 19.704 s in emulation. The two
runs differ in instrumentation and host load. This is a diagnostic
comparison, with no change to the audio timeout or normal wake policy.

For the routed build add `--vm-audio /private/path/com.android.hardware.audio.apex`
to the same command with `--vm-graphics`. This implies the desktop and audio
checks. The base must match the pinned original. Two pinned replacements
are accepted. The newer package includes the built-in microphone route.
It passed host_apex_verifier, vendor SELinux checks, outer signer and AVB
verification. All 27 dynamic dependencies matched the original service.
Both replacements passed the input check against the expanded base product.
The preoptimized SD comparison uses a different base APEX and is excluded.

With the newer playback and capture package, a dual Cortex-A7 1 GiB
guest enabled the screen at 457803 ms and finished BOOT_COMPLETED.
Launcher3 gained focus and the status bar was drawn. The core HAL,
effects HAL and audioserver passed the continuity check. This was a
diagnostic run. After an extended quiet period we queried uptime and
timer interrupts over the serial shell. The kernel reported an RCU
stall around 1008 s. Draw latency was unavailable. No audio stream was
recorded or played by this desktop check.

The following boot results apply to the earlier playback-only package.
That replacement was linked from the ARM service with the playback patch,
stripped, repacked with apexer and signed with SignApk. APK signer identity,
AVB signature and hash tree, vendor APEX verification and SELinux tests passed.
Only the service executable changed among 69 files. The temporary ext4 copy
preserved root ownership, mode 0644 and the vendor APEX SELinux context.
In a separate dual-core 1 GiB run with this replacement, Android enabled
the screen at 419180 ms and completed BOOT_COMPLETED for user 0.
The original Launcher3 window regained focus and the status bar was drawn.
Core and effects manifest lookups passed with no observed restart of either
HAL or audioserver through the sample. This does not exercise the physical
mixer. Launcher draw latency was unavailable. No tablet partitions are involved.

### ART free-space experiment on the 1 GiB guest

Add `--vm-compact-heap` to the `tee_image.py --vm-runtime` desktop
experiment to apply three ART properties to the private VM copy only.
The targets follow AOSP's `frameworks/native/build/tablet-7in-hdpi-1024-dalvik-heap.mk`.
The original image must retain Go's 128 MiB growth limit and 256 MiB
large heap limit. The experiment leaves both limits and the initial heap
size unchanged. Existing free-space targets on the source system partition
cause staging to stop. Verify the effective values with guest `getprop`.

| Property | ART source default | Trial |
| --- | ---: | ---: |
| dalvik.vm.heapminfree | 8 MiB | 512 KiB |
| dalvik.vm.heapmaxfree | 32 MiB | 8 MiB |
| dalvik.vm.heaptargetutilization | 0.60 | 0.75 |

The defaults come from `art/runtime/gc/heap.h`. These are inputs to GC
policy, not guaranteed savings. Smaller free-space targets can increase
collection frequency. Compare with the same audio APEX, 512 MiB zRAM,
two guest CPUs and fresh data. Record process restarts and
`lowmemorykiller` events as well as PSS. From the disposable guest shell
around 595 seconds uptime, collect sequential samples with

```sh
for process in com.android.systemui system_server com.android.launcher3
do
    dumpsys -t 45 meminfo -s "$process"
done
```

With the routed audio APEX and unmodified heap settings, SystemUI measured
145361 KiB PSS at 596398 ms, system_server 157047 KiB at 605094 ms,
and Launcher3 90092 KiB at 609042 ms. The samples were taken before user
0 finished BOOT_COMPLETED. There were eight logged lowmemorykiller kills
before 595 seconds. LatinIME also restarted. The Android exit record showed
signal 9 with unknown subreason and no matching lowmemorykiller record.
Do not attribute its exit to memory pressure based on this run.

The first compact-heap guest reported all three requested values via
`getprop`. The host paused the VM during early init for thermal control,
so elapsed boot times are not comparable. Relative to the screen-enable
event, lowmemorykiller logged seven kills in the next 176 seconds with
default settings and two with compact settings. The baseline had one
additional kill before that event. Broadcast delivery was still in
progress in both samples and did not necessarily advance at the same rate.

| Process | Default PSS KiB (seconds after screen enable) | Compact PSS KiB (seconds after screen enable) |
| --- | ---: | ---: |
| SystemUI | 145361 (177) | 131719 (230, local retry) |
| system_server | 157047 (186) | 155690 (199) |
| Launcher3 | 90092 (190) | 87743 (206) |

The initial SystemUI query timed out. The retry used
`dumpsys -t 45 meminfo --local -s com.android.systemui` to avoid a remote
dump. A later local Launcher3 sample reached 92583 KiB at 240 seconds.
Do not infer a sustained PSS reduction from these snapshots. Keep the
tablet defaults until repeated runs can compare equivalent workloads.

Both 1 GiB guests finished user 0 BOOT_COMPLETED delivery. Launcher3
had focus after wake, the original SystemUI drew the status bar and the
audio server and both audio HAL processes retained their original PIDs.
Across the captured boot and desktop sessions, lowmemorykiller reported
38 distinct victim PIDs with the default heap and 30 with the compact
heap. Only the default run showed a LatinIME restart. Its SIGKILL cannot
be attributed to lowmemorykiller from these observations. The compact
guest paused for 263 seconds during early init. Host load and observation
windows differed, so these totals establish neither a kill rate nor a
boot speed improvement.

### ARM virt console at secure firmware handoff

The OP-TEE diskless and full-image launchers pass
`console=ttyAMA0,115200n8`. With no serial options the Linux 7.3.9
PL011 setup path calls `pl011_console_get_options` and divides by
`64 * IBRD + FBRD` on this virtual UART. Supplying the options selects
`uart_parse_options` instead. On the same single-core guest with the
same Android 17 ARM32 client ramdisk, the original command line produced
one division-by-zero stack trace and the explicit rate produced none.
Both runs enabled the console, completed the OP-TEE client session and
rebooted. The dual-core diskless input test also completed without the
trace. This setting applies to QEMU only. Physical RK3126 UART routing
remains unchanged.

Run the optional regression with the single-core virt firmware and
kernel and the same AOSP environment used for the diskless test.

```sh
PYTHONPATH=polaroid TEE_AOSP="$AOSP" TEE_PRODUCT="$PRODUCT" \
    TEE_VIRT_KERNEL="$TEE_VIRT_KERNEL" TEE_VIRT_BIOS="$TEE_VIRT_BIOS" \
    python3 -B -m unittest test_tee_image.ProductTest.test_pl011_boot_with_android_client
```


### ARM32 init imports for BoringSSL self-tests

Android 17 init opens imported configurations with O_NOFOLLOW. In the
initial product the two zygote32 imports were symbolic links. Both
failed with ELOOP even though their targets existed. The two configure
patches install regular files from the same zygote64_32 sources. They
preserve the existing 64-bit modules, no_zygote aliases, ABI conditions
and init file handling. Use a fresh OUT_DIR to avoid stale symlinks.

Run the optional packaged-image check with AOSP `simg2img` on PATH for
sparse images. It requires both
imports and their source files to be regular files with matching contents
and the expected SELinux labels. It checks the three ARM32 triggers.
Existing image audits without this flag retain their previous scope.

```sh
python3 -B polaroid/audit_image.py "$PRODUCT/system.img" --boringssl-init
```

The tablet build based on 96799b8 included the Launcher3 and early DropBox
changes and predated the two packaging patches. It passed the base image
audit but failed this additional check. In a disposable SD snapshot with
the test KeyMint service, virtual OP-TEE, radio firmware and virtio RNG,
both imports failed with ELOOP even though Zygote and SurfaceFlinger
started. The earlier unshared copy with regular files passed the additional
check. Static checks do not prove that the self-tests ran.

The subsequent product built from 9f9bbfa2 in a fresh output directory
passed the packaged-image check. Relative to the prior image, the only
regular file changes were the two new regular imports and the rebuilt
vendor audio APEX. In a dual-core ARM guest with virtual OP-TEE, the
vendor, system and Conscrypt self-tests exited with status 0 in order.
The VM used the product imports and audio package without replacement.
This verifies packaging and execution on ARM in QEMU only.

For a rebuilt product append `--verify-boringssl` to a tee_image.py
run with `--vm-graphics`. This checks the staged files and the three
ordered service starts and exits, including the late Conscrypt test.
For an existing private serial log use:

```sh
python3 -B polaroid/check_boringssl_boot.py "$CONSOLE" --product "$PRODUCT"
python3 -B -m unittest discover -s polaroid -p test_boringssl_boot.py
```

The unmodified image failed both imports. In a private unshared ext4
copy, replacing just those two links with regular files containing the
same bytes and preserving their labels restored all three tests. The
first run stopped at SurfaceFlinger launch and captured only two exits.
The longer run recorded status 0 for vendor and system, then status 0
for boringssl_self_test_apex32 after APEXd became ready. The split
monitor also reached two different nonuniform 1024x600 VKMS frames
(7bc5c15d and 85d62120) on this boot. The checker
rejected the original staging tree and both incomplete logs. The
Blueprint patches passed apply and formatting checks. The boot evidence
is from the edited copy. A fresh Soong product with the patches still
needs the same check.
