# Polaroid MIDB147PCE51.112 Android bring-up

Bring-up baseline, 2026-12-19. The only demonstrated Android here is stock
5.1.1 on CE10_YK98VQ-RK3126-V2.1. Denver's boot scripts, DT, PMIC setup and
partition offsets are unsafe assumptions for this board. Keep all private
inputs and generated images outside this checkout.

## Physical acceptance

Run the host tests from the repository root. Once Android 17 has booted
on the tablet, connect just that tablet over authorized USB debugging.
The second command is read-only and does not change settings or launch apps.

```sh
python3 -B -m unittest discover -s polaroid -p 'test_accept*.py'
python3 -B polaroid/accept_device.py --adb adb
```

The check pins one USB transport ID and prints only named results. Exit 2
means no unique authorized target or a missing model, product, ABI,
release, SDK or boot match. The stock tablet stopped at the model check.
Exit 1 means at least one observation was unavailable or failed. Check
permissions before interpreting absent data as a driver failure. Exit 0
covers the current snapshot only. Product properties are not attestation.
A boot flag alone cannot establish that the launcher works after a cold
start. Keep recordings, device output and user data outside this repository.

| Area | Automated evidence | Required physical trial |
| --- | --- | --- |
| Startup | Product, ARMv7, Android 17 API 37, boot flag, enforcing SELinux, ADB authentication | Power off fully, unplug the host, start from the power key and reach a responsive launcher. Repeat after data persistence tests. |
| Display and input | Native size, awake display, focused Launcher3, one Silead event device with slots and both MT axes, separate ADC (volume and Back) and GPIO (power) evdev capabilities, STK8312 accelerometer in SensorService | Check all four corners, two simultaneous contacts, lift and tracking, buttons, rotation and wake. |
| Network | Wi-Fi enabled, global-scope IPv4 and default route on wlan0, Bluetooth adapter ON | Reconnect after sleep, browse HTTPS, pair and play Bluetooth audio while Wi-Fi carries traffic. |
| Apps and graphics | Exact Chrome and YouTube package names and launcher resolution for user 0 | Verify current releases, open real pages, play and seek streaming video with synchronized sound, record actual GPU and decoder paths. |
| Audio and cameras | Card 0 MID4X10 playback and capture PCM, distinct internal camera IDs with Front and Back API1 entries | Switch speaker and headphones, record and replay microphone audio, capture and reopen front and rear photos. |
| Storage and USB | Primary user 0 volume mounted and visible for writes, directory and FUSE filesystem type from stat | After recovery is proven, verify checksums after reboot for disposable files on internal and removable storage, then transfer a file by USB. |
| Power and reliability | Live BatteryService, present battery, 0–100 percent, 2500–5000 mV sanity range, USB or AC online | Check charging and discharge telemetry, repeated sleep and wake, and sustained mixed usage under 1 GiB without crashes, I/O errors or service restarts. |

The storage check reads just the emulated;0 header and flags from
`dumpsys -t 10 mount` and uses `stat` twice on /storage/emulated/0.
It does not list files, create data or confirm write access. In the
four-core SD guest all three checks passed after two failed mount
attempts and a notification timeout. We replayed the serial responses
without interleaved kernel and logcat lines. A separate diagnostic
`sm list-volumes emulated` invocation aborted in app_process because
the early serial shell lacked the boot class path. The acceptance
commands use native tools and did not trigger that abort. A successful
snapshot cannot override earlier session failures.

When the tablet boots independently of the card and Android manages it as
removable storage, add <code>--public-sd</code> to the acceptance command.
It requires a public MMC volume for user 0, mounted and visible for writes,
linked to the SD disk on the RK3126 controller at 10214000. The shell
filters out labels and partition GUIDs. This check does not write a file,
mount or format media. The current SD boot layout reserves that card for
Android partitions. Do not expose the boot card to vold as removable storage.
Leave this option off for boot-card tests. The default checks are unchanged.

The audio check expects the HAL's card 0 and PCM device 0. Camera IDs and
orientation come from the provider's static API1 description. Neither
check opens a stream. The voltage range filters implausible readings,
without certifying safe charging. A USB connection without external
power will leave the power input check unconfirmed.

## Reproduce the baseline

Use Python 3 and device-tree-compiler (dtc and fdtget) on Linux. From the
repository root, pass the original extracted binary tree and local copies.

```sh
python3 -B -m unittest discover -s polaroid -v
python3 polaroid/check_stock.py /private/MIDB147PCE51.dtb /private/boot.img /private/recovery.fixed
```

The check compares selected vendor properties, both embedded DTBs byte for
byte against the reference, and the kernels and RSCE sections against each
other. A recompiled DTS can preserve the profile while changing the bytes.
It checks structure only. It cannot authenticate images, identify swapped
ramdisks, validate compressed contents or prove bootability.

### Check external SD detection on the running stock tablet

Only run this when recovery work has stopped and the intended USB device
is already running stock Android 5.1.1. Run from the repository root.

```bash
set -o pipefail
probe=$(python3 -B polaroid/check_stock_sd_host.py --shell) &&
    adb -d shell "$probe" | python3 -B polaroid/check_stock_sd_host.py
```

The probe reads properties and sysfs metadata only. The stock kernel calls
controller `10214000` **mmc1**. The SD-only test kernel calls it **mmc0**.
Never infer the medium from that number alone. The stock snapshot matched
eMMC on `1021c000` and SDIO on `10218000` with no SD detected on `10214000`.

Exit 0 reports an SD disk and its capacity. Exit 1 from the parser means
no card was enumerated. An absent card and a detection fault can produce
the same result. Exit 2 or a transport failure is inconclusive. Even a
positive result leaves readability, BootROM selection and recovery untested.
Do not write a card or reboot based on this check.

For a 4 GiB userdata simulation, save the complete stock snapshot
outside the checkout. After moving the same spare card to a Linux
reader, compare the two reported capacities. Supply a whole removable
disk name such as `sdb` or a native SD name such as `mmcblk0`. The
optional comparison reads host sysfs only.

```bash
count=$(python3 -B polaroid/check_stock_sd_host.py --reader "$READER" < "$PRIVATE/stock-mmc.txt") &&
    printf 'QEMU options  --dw-data-mib 4096 --dw-sectors %s\n' "$count"
```

Only matching geometry with 512-byte logical sectors in the supported
range produces a sector count. Equal capacity cannot establish card
identity, data integrity, bootability or permission to overwrite media.

### Stock recovery is unsuitable for a read-only rescue

Run this offline check against private files. It does not unpack files
onto disk, run Android commands or connect to a device.

```sh
python3 -B polaroid/check_recovery_mounts.py "$STOCK_DTB" "$STOCK_RECOVERY"
```

Exit 1 identifies the known risk. Exit 2 means unknown input or policy.
Neither result authorizes a boot. The checker reads the gzip/newc ramdisk
inside the recovery image. The stock init script imports a boot-mode
script and triggers fs. The eMMC branch requests an ext4 mount of the
internal cache partition at /cache. The unknown branch uses mtd@cache.
Both request discard and omit ro. These are mount instructions, not
evidence of successful mounts or actual writes. A bootloader selecting
SD does not change those scripts. Do not start the stock recovery to
test a write-free path. Use a separate diagnostic ramdisk with no
storage mounts and a kernel that cannot write to eMMC. Keep the
original firmware backups unmodified.

### Diskless recovery diagnostic in QEMU

The optional `build(recovery_diagnostic=True)` produces a standalone
ARMv7 PID 1 that reports the kernel release and MemTotal on its inherited
console and waits. It mounts proc read-only with nosuid, nodev and noexec.
It does not start Android, configure USB, open block devices or request a
restart. The normal probe retains its original behavior. The diagnostic
rejects extra archive entries and first-stage or stock-disk modes.

From polaroid, with clang, LLD and QEMU installed, use a separate ARM
virt kernel with PL011 console and initramfs support. The second test
also needs the private recovery replay inputs described below.

```sh
RECOVERY_VIRT_KERNEL=/private/virt/zImage python3 -B -m unittest test_ram_abi
python3 -B -m unittest test_stock_slot_reads.SlotReadTest.test_recovery_diagnostic_layout
```

The first test ran the diagnostic under Linux 7.3.9 in a 1 GiB guest
without storage or network. PID 1 printed MemTotal of 1015500 kB and
waited until host termination. The second test repacks only a temporary
fixture using the original 3.10 kernel and resources. The observed 862-byte
ramdisk used two sectors instead of 5596. U-Boot fetched the tree from
LBA 128771 and the stock kernel reserved the new ramdisk at 0x65bf0000.
That test stops at paging_init before drivers or PID 1. The stock kernel
still has storage drivers. Neither test establishes a write-free physical
recovery path. No replacement partition image is published.

Before considering any recovery-from-boot patch, compare the manufacturer's
declared image pair with the local archives. Use only a private 2 GiB
ext4 system image. The checker reads install-recovery.sh as data through
debugfs and never runs it or applies a patch.

```sh
python3 -B polaroid/check_recovery_pair.py "$SYSTEM" "$STOCK_DTB" "$BOOT" "$RECOVERY"
```

Exit 0 means both active prefixes match the script, 1 means a digest
mismatch and 2 means invalid input or an unrecognized declaration.
The original system candidate and reconstructed copy both declared
9,322,496 bytes for boot and 10,764,288 for recovery. Both lengths
match the Android headers. Both legacy SHA-1 comparisons failed on
both copies, also when checked against the raw partition prefixes.
This is not evidence that the archived pair is corrupt. The script
could refer to a different packaging stage. Do not rely on that
incremental patch as a restore path. Retain the original images and
seek an independently matched full factory package for this board.

Measured legacy ANDROID! header with 16384-byte pages. Kernel at 0x60408000
(7175120 bytes), ramdisk at 0x62000000, second at 0x60f00000 (696832 bytes,
RSCE containing rk-kernel.dtb and logo.bmp), tags at 0x60088000.
The second layout in the stock parameter file uses 512-byte sectors.
These are relative offsets. The live Linux starts for boot, recovery and
system are 90112, 114688 and 614400 respectively (8192 sectors higher).
The other layout in the same file describes a 1 GiB system at 0x292000
and does not match the live device. Never use these tables as write commands.

| Partition | Starting sector | Capacity | Current gzip ramdisk | Maximum by partition alone |
| --- | ---: | ---: | ---: | ---: |
| boot | 0x14000 | 12 MiB | 1413868 B | 4685824 B |
| recovery | 0x1a000 | 32 MiB | 2864840 B | 25657344 B |
| system | 0x94000 | 2 GiB | — | — |

The ceilings keep the current kernel and second section, with page rounding.
Loader limits, reserved memory and any trailer still need verification.
The stock LZO kernel reports Linux 3.10.0. No embedded IKCFG_ST was found.
Both RK818 and AXP192 are marked enabled. Only AXP192 was bound at I2C0 0x34 during the live check.
Verify each rail before touching regulators. Samsung MAG4FA eMMC has unreliable reads.

## Android target decision

Target [Android 17 userspace](android/README.md), tag android-17.0.0_r1. The source manifest and
build/make tree were checked, including the aosp_arm product. Start with
an ARM32 build to validate the toolchain. A separate board product, kernel
and HALs are still required. Stock Android 5.1.1 remains installed.

* [Chrome Help](https://support.google.com/chrome/answer/95346?co=GENIE.Platform%3DAndroid&hl=en)
  specifies Android 10+. [YouTube Help](https://support.google.com/youtube/answer/3227660?co=GENIE.Platform%3DAndroid&hl=en)
  lists 9+, but sampled ARMv7 packages for
  [Chrome 156](https://www.apkmirror.com/apk/google-inc/chrome/google-chrome-156-0-8078-47-release/google-chrome-156-0-8078-47-10-android-apk-download/)
  and [YouTube 21.38.130](https://www.apkmirror.com/apk/google-inc/youtube/youtube-21-38-130-release/youtube-21-38-130-3-android-apk-download/)
  both require 10+. Recheck ABI, density, Play services and actual playback
  on the resulting system. AOSP alone supplies neither these apps nor Play
  certification. Test mobile web playback separately.
* [Android 17 generic ARM](https://android.googlesource.com/platform/build/+/refs/tags/android-17.0.0_r1/target/board/generic/BoardConfig.mk)
  still declares armv7-a-neon. The [17 CDD](https://source.android.com/docs/compatibility/17/android-17-cdd)
  handheld 32-bit WSVGA threshold is 592 MB available to kernel and userspace
  (7.6.1/H-2-1). Measure after carve-outs on this 1 GB board. These two
  facts establish neither a working build nor compliance. A generic system
  image cannot supply the missing board support and vendor interfaces.

### Private Chrome and YouTube APK checks

Use trusted, lawfully obtained APKs outside the checkout. Run one
command per application, passing one base and its selected APK splits
as individual files. For a standalone APK omit the split arguments.

```sh
aapt="$OUT/host/linux-x86/bin/aapt2"
python3 -B polaroid/check_app_apks.py --aapt2 "$aapt" chrome "$chrome_base" "$chrome_arm"
python3 -B polaroid/check_app_apks.py --aapt2 "$aapt" youtube "$youtube_base" "$youtube_arm"
DW_VM_OUT="$OUT" python3 -B -m unittest discover -s polaroid -p test_app_apks.py
```

This checks the exact package, a common version code, distinct split
names, minimum SDK up to 37 and ARM32 ELF headers in armeabi-v7a.
An APK without direct ARMv7 code needs separate investigation of
missing splits or shared libraries. A rejected set does not establish
that the app cannot run on ARMv7. No APK is installed or published.
The tool does not verify signing identity, distribution eligibility,
the latest version, shared dependencies, Play services or playback.

The local AOSP WebView control reported minimum SDK 29 and two ARM32
libraries. Both application checks rejected it by package name.
The Chrome and YouTube cases use synthetic metadata pending actual APKs.

### ARMv7 split APK on Android 17 in QEMU

Use a fresh disposable QEMU snapshot with a private MID4X10 API 37
userdebug system and empty app data. Keep the system copy, logs and
APKs outside the checkout. Never put this test copy on a tablet.
The OP-TEE VM uses the tablet product. The image check identifies that
product and SDK, so it cannot distinguish the physical target from QEMU.

With the matching AOSP build, clang, lld and e2fsprogs, create a new copy
of the system partition. The two APKs share a temporary signing key.
Only the base contains DEX. Only the ABI split contains libmidabi.so.
The three staged files under /system/etc are inert until explicitly used.

```sh
PRODUCT="$OUT/target/product/mid4x10"
python3 -B polaroid/prepare_vm_copy.py --vm-split-probe "$AOSP" "$PRODUCT" \
  "$PRIVATE/source.raw" "$PRIVATE/split.raw"
DW_SPLIT_SOURCE="$PRIVATE/source.raw" DW_WIDGET_AOSP="$AOSP" DW_VM_OUT="$OUT" \
  python3 -B -m unittest discover -s polaroid -p test_split_probe.py
```

Use split.raw as the system partition in the private SD image. Boot with
snapshot writes, wait for user 0 to finish BOOT_COMPLETED and for Launcher3
to take focus. In the **QEMU serial shell** (UID 2000, SELinux enforcing),
run once and allow 90 guest seconds after launch for the foreground check.

```sh
echo MID4X10-split-start
sh /system/etc/install_split.bin && echo MID4X10-split-pass || echo MID4X10-split-fail
```

On the host, run `python3 -B polaroid/check_split_probe.py "$PRIVATE/normal.log"`.
The script checks two streams in one PackageInstaller session, compares both
installed files byte for byte, and checks the activity, its PID-specific JNI
result and the same foreground process after the delay. Discard the snapshot
after [capturing the screen](gallery/README.md). This exercises the installer
and native code path for our own package. Chrome and YouTube still need
their own APKs and online tests.

In the four-core 1 GB OP-TEE run, Android streamed 12,689 and 8,610
bytes, committed the session and started the activity. The 32-bit JNI
check and the 90-second PID and focus checks passed. User 0 completed
boot and Launcher3 had focus before installation. Both desktop samples
came after BOOT_COMPLETED, so this run missed the early observation.
After opening App info, sending BACK and waiting 15 guest seconds, the
same process had focus. The captured lower 568 rows matched the probe
screen before Settings. Android reclaimed cached processes and HWUI
reported buffer timeouts during the switch. Smooth switching on 1 GB
still needs testing.

## RAM-only ARM probe

See [the RK3126 kernel build and private packaging rehearsal](kernel/README.md)
for the Linux 7.3.9 probe and Android Binder tests. The generic smoke
test below also works with a kernel without Binder.

Use Python 3, clang, lld and qemu-system-arm. Supply an ARMv7 zImage with
QEMU virt, PL011 console and gzip initramfs support. The test used Debian
13 armhf netboot vmlinuz (6.12.117+deb13-armmp), QEMU 10.2.1, Cortex-A7
and 1024 MiB. Build to a new file outside the repository.

```sh
python3 polaroid/ram/build.py /tmp/polaroid.cpio.gz
python3 -B polaroid/ram/smoke.py /path/to/armhf/vmlinuz
```

The test builds twice, compares bytes and boots the archive without a disk.
The static init opens no block devices. It mounts proc, prints the kernel
release and memory total, probes binderfs and requests a reboot after
20 seconds. The test requires the PID1 marker and a guest-initiated
restart within 45 seconds. This archive alone is **not flashable**.
It does not include an ADB daemon.

## Evidence by environment

* Stock hardware, read-only ADB: Linux 3.10.0, NEON, 1022712 KiB MemTotal,
  ttyFIQ0, fb0 1024x600 at 32 bpp with 4096-byte stride, gslX680 and
  gc0329 drivers bound, battery reporting charging. The camera service
  lists one front device. See the [V4L2 sensor tests and clock conflict](kernel/README.md#parallel-cameras). The stock kernel
  failed to read the rear GC2145 chip ID. Confirm power sequencing and
  sensor identity before assuming rear camera support. Stock dmesg reports
  39.6 MHz LCD clock (56 fps) despite the requested 42 MHz, and reserves
  32 MiB for the U-Boot logo at 0x9dc00000. The vendor framebuffer address
  0x10000000 is IOMMU-mapped. Do not treat it as a physical RAM address. No new kernel, app, radio or media tests on hardware yet.
* QEMU only: ARM PID 1 and proc succeeded on Debian armmp. The custom
  Linux 7.3.9 build also confirmed Binder protocol 8 on all three nodes.
* [Android 17 service discovery](android/README.md#platform-binder-service-discovery)
  passed with enforcing SELinux on virtual SD. The board HAL returned the
  STK8312 descriptor through the platform registry. No physical samples yet.
* [Keys and accelerometer](kernel/README.md#physical-keys-and-motion-sensor)
  compares stock wiring with the SD profile. The ADC and STK8312 drivers
  passed ARM32 Bionic tests with virtual inputs. Physical wake and rotation
  remain unverified.
* [Silead firmware and ARM input test](kernel/README.md#silead-touch-input)
  uses a virtual I2C controller. Physical touch under the new kernel is pending.
* [Polaroid display build](kernel/README.md#isolated-polaroid-display-build)
  tracks the physical stock GPIO, PWM and pixel clock across wake and sleep.
  The Android 17 Bionic page flip test uses virtual KMS.
* Installation and restore remain unverified. Keep the original loader,
  recovery and private backups intact. Do not write the damaged system
  dump. Verify restored data and matching firmware before any flash.

## ARM boot memory check

QEMU virt supplies its own device tree. The standard Linux
7.3.9 profiles use an external DTB. They disable ATAGS and appended DTB
support. Passing an RSCE container alone does not establish a valid
DTB pointer in register r2. See arch/arm/boot/compressed/head.S and
arch/arm/kernel/devtree.c in the kernel checkout.

Run with nm and fdtget on the host. Use the actual build directory with
its unstripped compressed/vmlinux, Image, zImage and board DTB. Add
`--image "$PRIVATE_SLOT"` only for a matching private boot slot.

```sh
python3 -B polaroid/check_boot_memory.py "$BUILD" "$BOARD_DTB"
python3 -B polaroid/check_boot_memory.py "$BUILD" "$BOARD_DTB" --r2 0x68008000
```

For a build without a known DTB location, use
`python3 -B polaroid/check_boot_memory.py "$BUILD" --bounds-only`.
This separate check reports the space left before the assumed ramdisk.
It rejects DTB, image and r2 arguments so it cannot silently skip an
explicit handoff check.

The first command in the block above tests two hypotheses, the stock tags address and
the DTB inside the second payload. Exit 1 means an overlap, 2 rejects
unsupported input and 0 means no overlap under the supplied assumptions.
For the small probe and the larger Android diagnostic build the inflated
Image overlaps 0x60088000. The latter also covers 0x60f00600. In these
builds the relocated decompressor and heap end at 0x60814a30 and
0x619a1768 respectively. Both left the example 0x68008000 free under
this model. Neither that example nor a header address proves the actual
handoff. Confirm loader relocation, r2, fixups, firmware reservations
and the actual initramfs range before attempting a board boot.

### Single-core RAM probe with an appended tree

Work from the fork root. Keep the original probe build, kernel sources and
firmware unchanged. Use a private directory on the same host as a completed
Linux 7.3.9 probe build. The clone contains a source symlink.

```sh
set -eu
umask 077
lab=$(mktemp -d)
export TMPDIR="$lab"
out="$lab/appended"
mkdir "$out"
cp -a --reflink=auto "$PROBE_BUILD/." "$out/"
python3 -B polaroid/ram/build.py "$lab/pid1.cpio.gz"
gzip -cd "$lab/pid1.cpio.gz" >"$lab/pid1.cpio"
"$LINUX/scripts/config" --file "$out/.config" --enable ARM_APPENDED_DTB \
    --disable ARM_ATAG_DTB_COMPAT --set-str INITRAMFS_SOURCE "$lab/pid1.cpio" \
    --enable INITRAMFS_COMPRESSION_NONE
nice -n 18 make -s -C "$LINUX" O="$out" ARCH=arm LLVM=1 olddefconfig
diff "$PROBE_BUILD/.config" "$out/.config" || test $? = 1
nice -n 18 make -C "$LINUX" O="$out" ARCH=arm LLVM=1 -j2 zImage
export APPENDED_BUILD="$out" PYTHONPATH="$PWD/polaroid"
python3 -B "polaroid/check_appended.py" "$out" "$lab/pid1.cpio" \
    "$out/rk3126-midb147pce51-probe.dtb"
python3 -B -m unittest test_appended
```

The check models a DTB appended at _edata, with 32-byte end padding for
the ARM backwards copy. It does not modify the kernel file or boot slot.
The probe embeds its static initramfs because the appended DTB bypasses
firmware changes to /chosen such as linux,initrd-start and linux,initrd-end.
The in-memory experiment assumes the complete combined payload has been
loaded. Whether firmware loads those extra bytes or supplies additional
required reservations is unknown. A guest would require its own QEMU
tree for a separate experiment, as the RK3126 tree describes real devices.
Never use this as a general Android boot configuration or installation image.

### Execute only the ARM decompressor

The following QEMU check uses the Polaroid tree without asking Linux to
initialize the board. It starts stopped, uses the generic raw loader with
an explicit entry and an initially zero r2, and arms a GDB hardware
breakpoint at the first instruction of the uncompressed Image before
continuing. The guest has no disk or network and the debugger uses only a
local Unix socket in a temporary private directory. The script compares
the complete Image and tree at the breakpoint and terminates the guest
without resuming. No physical firmware, USB or tablet boot is exercised.
Use a short TMPDIR for the Unix socket. QEMU 10.2.1 passed both entries.

```sh
export APPENDED_QEMU_BUILD="$out" PYTHONPATH="$PWD/polaroid"
python3 -B "polaroid/qemu_handoff.py" "$out" "$lab/pid1.cpio"
python3 -B -m unittest test_qemu_handoff
```

The 2,589,776-byte zImage and 24,081-byte tree occupied 2,613,888
bytes with tail padding. Both runs matched all 5,788,544 uncompressed
Image bytes and all DTB bytes at PC 0x60008000.

| Assumed zImage entry | Decompressor relocation | Observed r2 |
| --- | --- | --- |
| 0x60408000 (stock boot header) | +0x185b20 | 0x60805f70 |
| 0x62000000 (alternate load address) | none | 0x62278450 |

The alternate entry models a 32 MiB offset from RAM base. It occupies
the stock header's ramdisk address and only works in this experiment
because there is no separate ramdisk. Do not combine the two layouts.
The Rockchip
reference U-Boot revision 1ab854d can replace header addresses in
`common/cmd_bootrk.c` and relocate the FDT in `common/image-fdt.c`.
Neither entry has been measured on the tablet. Keep the existing boot
packer restricted to its original external-tree format.

### Android kernel with a separate DTB and ramdisk

Static analysis of the recovered U-Boot Android partition path explains
why the entry in the header alone is insufficient. Payload offsets
0x185ec–0x18688 select 0x62000000 for the initial kernel read and a
runtime address for the ramdisk. Under the assumption that the RAM
probe reaches its 128 MiB cap, the modeled ramdisk destination is
0x65bf0000. Stock boot reads 14,014 kernel sectors and 2,762 ramdisk
sectors. Recovery uses the same kernel size and 5,596 ramdisk sectors.
The loader obtains the tree from the RSCE index and can relocate it
and the ramdisk. The final r2 depends on runtime memory allocations.

Use an unstripped Linux 7.3.9 SMP SD build with the Android profile.
This experiment loads an external DTB at each assumed address, sets
r2 in QEMU and checks it after decompression. No OEM bytes are needed.

```sh
python3 -B polaroid/qemu_external.py "$ANDROID_BUILD"
EXTERNAL_QEMU_BUILD="$ANDROID_BUILD" python3 -B -m unittest discover -s polaroid -p test_qemu_external.py
```

With a single emulated Cortex-A7 stopped at 0x60008000, the full
18,963,568-byte Image, 29,407-byte board DTB and 1,414,144-byte
synthetic ramdisk matched in all four cases below. Placing either
input at 0x60108000 instead caused
detectable corruption. This exercises the decompressor only, without
executing the SMP kernel, testing firmware fixups or establishing
that any layout is safe on the board.

| Modeled boot condition | r2 (DTB) | Ramdisk |
| --- | --- | --- |
| Default initrd_high keeps ramdisk in place | 0x65600000 | 0x65bf0000 |
| Relocate ramdisk first, no extra stack usage | 0x65400000 | 0x655ce000 |
| Earlier stress case above loader bank | 0x68008000 | 0x65bf0000 |
| Earlier stress case inside stack reservation | 0x67e00000 | 0x65bf0000 |

#### Checking relocation with the recovered ARM code

With Unicorn 2.1.4 and a local, verified four-slot U-Boot backup, the
optional test executes the pinned relocation routine at payload offset
0x1dc58, the loader memory allocator and the FDT copy in isolated RAM.
It checks both returned pointers against the modeled layout and compares
the copied tree byte for byte except for the expanded totalsize field.
Keep both firmware inputs outside the checkout.

```sh
export SD_SELECTOR="$PRIVATE/uboot-verified.private" STOCK_DTB="$PRIVATE/MIDB147PCE51.dtb"
export EARLY_QEMU_BUILD="$ANDROID_BUILD" EARLY_QEMU_PRODUCT="$PRODUCT"
python3 -B polaroid/check_fdt_relocation.py "$SD_SELECTOR" "$STOCK_DTB"
python3 -B -m unittest discover -s polaroid -p test_fdt_relocation.py
python3 -B polaroid/qemu_early.py "$ANDROID_BUILD" --full-stock "$STOCK_DTB" --rockchip-fixups --loader-fdt "$SD_SELECTOR"
python3 -B polaroid/qemu_early.py "$ANDROID_BUILD" --full-stock "$STOCK_DTB" --rockchip-fixups --loader-fdt "$SD_SELECTOR" --product "$PRODUCT" --synthetic-sd
```

With a synthetic 128 MiB loader bank, a 56 MiB low exclusion and a
64 KiB stack guard, the 79,866-byte stock tree expanded to 92,154 bytes.
Moving the simulated stack from 0x65626800 to 0x656267f8 changed the
returned address from 0x65600000 to 0x65400000. Allocating space for
the boot or recovery ramdisk first also selected 0x65400000. The
29,673-byte SD tree gave the same two nominal addresses.

With `--loader-fdt`, QEMU-specific edits are applied after relocation.
The emulator then runs the recovered image setup code at 0x1e064 with
a synthetic DRAM descriptor and ramdisk bounds. The ARM code writes
the memory bank, shrinks the FDT, adds 128 bytes of capacity, reserves
both ranges and sets the linux,initrd-start and linux,initrd-end cells.
The harness checks the cells and reserve map before passing the result
to the kernel. Without the private loader, the Python model remains
available through `--rockchip-fixups` alone.

The boot path at 0x189dc calls the command-line builder at 0xbd78,
which calls the initrd filter at 0xa624. The test invokes the filter on
the isolated legacy parameter `initrd=0x62000000,0x00800000`. It removes
that parameter. A negative control skips the filter and supplies the
parameter through the emulated bootargs environment. The original chosen
node routine appends it to the guest command line. Linux then reserves
8 MiB at 0x62000000 and finds zero bootconfig nodes despite correct DT
cells. The filter matters for this kernel.

Both normal diskless placements preserved the 23,159,888-byte kernel
Image, final 32,896-byte DTB and 1,261,568-byte ramdisk. Linux parsed
five bootconfig nodes in each case. With the 1,589,248-byte Android
ramdisk in place, first-stage init mounted the synthetic metadata and
system partitions and rejected a wrong boot UUID on a separate start.

By default the harness supplies the environment, one scratch allocation, stack,
initial reservations, board memory descriptor and kernel entry registers.
It suppresses console and global state updates. By default the harness
tests only the isolated filter. The optional
SD argument test below also executes the normal argument builder. BootROM
media selection, image acceptance and the final physical r2 remain unknown.

#### Returning from virtual OP-TEE into stock U-Boot

Use the single-core virtual RK RAM monitor and recovered four-slot
U-Boot file described below. This test needs ARM GNU binutils and
QEMU system ARM with TCG instruction tracing (tested with 10.2.1).

```sh
python3 -B polaroid/qemu_stock_reset.py "$RKRAM_WORK" "$SD_SELECTOR"
```

The secure stub passes 0x60000000 directly as the return address to
OP-TEE. The guest has no storage devices. The debugger observes the
unmodified private loader in RAM and stops it before executing the
board routine at 0x60000f08. All 47 traced instructions ran in
nonsecure ARM SVC mode with the low PSR byte 0x93 (IRQ masked,
FIQ unmasked), including after the CPSR writes. The vector base
operand was 0x60000220. The initial stack top at 0x68000000 is
4 MiB below the virtual private region. SP reached 0x67ffff20 with
0x60000534 saved at SP+4.

To check the earlier MiniLoader entry separately, build QEMU 10.2.1
using the GIC patch below. Supply the pinned RK3126 input directory.
The command starts two independent guests, first MiniLoader and then
the ordinary U-Boot reset test.

```sh
python3 -B polaroid/qemu_stock_reset.py "$RKRAM_WORK" "$SD_SELECTOR" \
    --mini "$MINI_QEMU" "$RKBIN_INPUTS"
PYTHONPATH=polaroid python3 -B -m unittest test_qemu_stock_reset
```

Only the first guest requests MID4X10_MINI_SRAM. It maps a synthetic
1 KiB window at 0x10080000 immediately below the stock DT SRAM node
at 0x10080400. Its initial contents are zero. OP-TEE returns to the
unmodified pinned MiniLoader 2.25 at 0x60000000. The debugger checks
the entire input, VBAR operand, 224 copied vector bytes, remaining
800 untouched bytes, IRQ stack 0x63284014 and SVC stack 0x632b4014.
The code at 0x63001000 matches input offsets [0x3bc, 0xf478).
Unpatched QEMU failed the SRAM comparison.

All 33 traced ARM instructions outside the copy loops ran nonsecure.
The low CPSR byte was 0x93 in SVC and 0x92 in IRQ. Execution stopped
at the relocated Thumb entry 0x6300d014 with 0xb3. The separate
Unicorn run reaches that address with 0xf3. FIQ remains unmasked in
the OP-TEE guest despite the MiniLoader mask request. Do not equate
the two CPU states.

Run two additional guests to test interrupt routing at the Thumb entry.

```sh
python3 -B polaroid/qemu_mini_irq.py "$RKRAM_WORK" "$MINI_QEMU" "$RKBIN_INPUTS"
```

Use the matching OP-TEE 4.9 ELF with symbols and cross nm. Breakpoints
depend on this build's instruction layout. At the monitor return the
SCR operand is 5 (NS and FIQ set, FW clear). The debugger configures
the virtual GICv2 and triggers PL011 TX interrupt 33 at Thumb entry.
In group 1 the masked IRQ remains pending. In group 0 the monitor
receives the FIQ, adjusts the return link to 0x6300d014 and dispatches
ID 33. OP-TEE reports the unhandled source once, masks it and clears
its active state. In both guests the first Thumb load changes only
r5 and PC. The test compares r0 through r15 and CPSR.

This stimulus uses QEMU virt addresses and interrupt groups. It does
not establish physical interrupt routing, test storage access or
demonstrate a complete monitor-to-Android boot.

This tests a proposed ordering. The VM preloads RAM and starts the
monitor itself. Neither the physical first stage nor the clock and
memory controller setup is exercised. The later bootrk replay is a
separate test. The gap between these tests includes U-Boot relocation.

With Unicorn 2.1.4 installed, append `--clocks` to continue from
the QEMU breakpoint. The harness transfers r0-r15, CPSR and 224 bytes
of live stack to a fresh ARM emulator with the same pinned loader.
It models the clock register reads and a synthetic GRF chip tag of
0x3136. The model does not transfer CP15 state or emulate TrustZone.

For a 24 MHz input, the stock integer dividers select APLL 300 MHz,
CPLL 400 MHz and GPLL 594 MHz. The check covers 31 ordered register
accesses including slow and normal mode transitions and two reads
per lock bit. No DDR PLL write occurs here. With each lock withheld
in turn the corresponding wait loop still ran at the 5000-instruction
limit. This does not test the much longer firmware timeout.

With all three locks asserted on the second read the stock code clears
54 words at 0x67ffff28, assigns r9 and records the U-Boot memory size
0xa6edc at offset 0x3c. The test stops at 0x600008fc before SoC
identification. These results cover register programming intent only.
Actual oscillator rates and the effects of changing clocks while
OP-TEE runs on the board remain unverified.

#### Checking stock U-Boot relocation

```sh
python3 -B polaroid/qemu_stock_reset.py "$RKRAM_WORK" "$SD_SELECTOR" --relocate
```

This includes the clock test. In two separate runs the same pinned
loader read synthetic ROM words 0x33313043 and 0x33313044 at 0x10103ff0
and stored 0x31260000 in global data. Neither ROM word was read from
the tablet. Eleven callbacks including peripheral setup, environment
and console operations return success in the harness. A synthetic
DDR record at 0x62000000 describes 1 GiB with the 16 MiB OP-TEE gap.
The actual RAM sizing loop probes only the low 128 MiB modeled here.
The board descriptor retained both supplied banks.

The reservation routines selected 0x65949000 for the loader, 0x65737a20
for the stack ceiling and 0x65bf0000 for the ramdisk buffer. The RAM
probe left the first word of the original code zero. The test compares
the entire relocated copy with a separate calculation from that source,
including 2987 R_ARM_RELATIVE fixups, cleared BSS and adjacent guards.
The relocated board entry was reached at 0x6595c9f8. The harness then
calls the relocated board descriptor setup and Linux dispatch in isolation.
It supplies a synthetic boot image descriptor and suppresses environment,
progress, console and shutdown calls. The final BLX sets LR to 0x6594eb34.
No storage I/O, kernel execution or protection of secure RAM is tested.

#### Replaying the factory Linux jump

With the private four-slot U-Boot capture, Unicorn and QEMU, opt into
the normal direct jump. The earlier --loader-fdt mode remains available
without this additional step.

```sh
python3 -B polaroid/qemu_early.py "$ANDROID_BUILD" --full-stock "$STOCK_DTB" \
    --rockchip-fixups --loader-fdt "$SD_SELECTOR" --loader-entry \
    --trust-gap --product "$PRODUCT" --synthetic-sd
```

The pinned ARM code initializes the machine ID at offset 0x10be4 and
overrides the kernel and ramdisk load addresses at 0x185ec. The replay
resumes at 0x18b18, after device shutdown calls. It runs the bootrk tail,
Linux dispatch, ramdisk allocation, DT relocation and fixups, then stops
at the kernel PC after the indirect call at 0x5b30. The final tree must
match the independent relocation run byte for byte. The model supplies
the stack, initial memory reservations and loaded tree, assumes no machid
override and controls initrd_high. Storage, console, progress reporting,
bulk ramdisk copy and hardware shutdown are simulated or skipped.

For the linked U-Boot base of 0x60000000 the observed PC was 0x62000000,
LR was 0x60005b34 and the Linux arguments were r0=0, r1=3066 and
r2=0x65600000. Moving the ramdisk changed r2 to 0x65400000. QEMU loads the zImage,
DTB and ramdisk separately from the Unicorn memory model. It takes
these five registers from the replay and checks r0-r2 at decompressed
Image entry. The synthetic card mounted with the expected UUID and
failed with the wrong UUID. With the Android PARM, virtual RNG and
private 2 GiB tablet image, the checked 11059200-byte legacy slot
reached logd and servicemanager, then stopped on repeated keystore2
aborts without KeyMint.

LR here points back into U-Boot. The OP-TEE reset stub instead sets LR
to a nonsecure continuation before entering the monitor. A direct
Linux jump cannot substitute for that earlier handoff. The virtual
monitor test below models both steps. The separate SD guard experiment
still excludes `--loader-entry`. The 16 MiB
exclusion models a memory map only. Actual U-Boot relocation, secure
state, DDR protection and physical boot remain unverified.

#### Early kernel checks

Run a separate diskless test to continue through the MMU switch,
board FDT selection, early argument handling, initrd reservation and
Linux bootconfig parsing. This requires vmlinux with symbols, Image,
zImage, the SD DTB, fdtput and ARM QEMU. Use the Android SD profile
with forced bootconfig parsing. The original decompressor tests still
stop before entering the uncompressed kernel.

```sh
python3 -B polaroid/qemu_early.py "$ANDROID_BUILD"
EARLY_QEMU_BUILD="$ANDROID_BUILD" python3 -B -m unittest discover -s polaroid -p test_qemu_early.py
```

With a smaller 1,261,568-byte synthetic ramdisk, the board kernel
reserved 0x65bf0000 in place or 0x655f3000 after relocation. Both
cases parsed five nodes and 103 bytes including the Android hardware
name and synthetic boot UUID with no androidboot arguments in the DT.
The negative control adds the legacy initrd argument from the parameter
layout. It overrides the correct FDT range with 8 MiB at 0x62000000.
No bootconfig nodes were found there.

The running tablet's Android 5.1.1 kernel command line contained no
initrd argument. The live chosen properties were unavailable through
/proc/device-tree. This observation covers the stock boot only. It
does not establish the final DTB or argument fixups for external boot.
The emulator stopped after setup_boot_config, before interrupt
initialization, device drivers or userspace.

#### Comparing the stock handoff with the running tablet

The already mounted debugfs on the physical tablet allowed a shell user
to read two memblock files without a reboot. Keep the captures private.
Skip this check if debugfs is unavailable or data recovery is active.

```sh
adb -d exec-out cat /sys/kernel/debug/memblock/memory > "$PRIVATE/memory"
adb -d exec-out cat /sys/kernel/debug/memblock/reserved > "$PRIVATE/reserved"
uv run --no-project --with unicorn==2.1.4 python -B polaroid/check_memblock.py "$SD_SELECTOR" "$STOCK_DTB" "$STOCK_BOOT" "$PRIVATE/memory" "$PRIVATE/reserved"
```

With the stock DTB unedited and the exact ramdisk length from boot.img,
the recovered ARM setup code reproduced both reservations in the live
1 GiB bank. Debugfs prints inclusive endpoints.

| Candidate | Live range | Bytes |
| --- | --- | ---: |
| Final FDT including 128 bytes of capacity | 0x65600000..0x6561407f | 82,048 |
| Boot ramdisk in place | 0x65bf0000..0x65d492eb | 1,413,868 |

The sector-rounded transfer length would fail this comparison. The
ranges support the in-place model for this stock boot. Memblock does
not identify the contents or record r2. A different tree, ramdisk or
loader path on microSD still requires its own validation.

To measure the memory map for valid initrd placements, run one or both
profiles. The second requires the verified private stock DTB. It uses
1536 MiB of virtual RAM because QEMU virt starts 512 MiB below the
board bank. The kernel sees only the board's 1024 MiB.

```sh
python3 -B polaroid/qemu_early.py "$ANDROID_BUILD" --memory
python3 -B polaroid/qemu_early.py "$ANDROID_BUILD" --full-stock "$STOCK_DTB"
```

| Board profile | Unreserved after bootconfig | Managed at entry to init_IRQ |
| --- | ---: | ---: |
| 512 MiB | 475,248 KiB | 474,792 KiB |
| 1024 MiB | 961,696 KiB | 960,856 KiB |

Both placements gave the same totals. The test compares the union of
4 KiB pages reserved by memblock and the no-map ranges with Linux's
managed page count. Both profiles include 24 MiB reserved for CMA.
The full profile also excludes 32 MiB for the stock logo. At the final
breakpoint 204,800 KiB of the full profile was high memory. Later CMA
activation and driver allocations can change the totals. Neither figure
measures MemAvailable or Android app headroom. The stale initrd control
still stops immediately after bootconfig parsing.

To continue the in-place layout through interrupt controller setup,
compare the board register addresses with QEMU virt's GICv2 addresses.

```sh
python3 -B polaroid/qemu_early.py "$ANDROID_BUILD" --full-stock "$STOCK_DTB" --irq
```

With the board addresses, QEMU reads all ones from unmapped registers.
Linux still installs a handler, reports 1020 interrupt IDs and records
a CPU0 mask of 0xff. Moving only the distributor and CPU interface in
a temporary DTB gives 288 IDs and mask 0x01. The test checks both
results with two emulated CPU interfaces and only CPU0 running. It stops
at time_init entry, before testing interrupt delivery or physical hardware.

To follow the first periodic tick with the same control and remapped GIC, run

```sh
python3 -B polaroid/qemu_early.py "$ANDROID_BUILD" --full-stock "$STOCK_DTB" --timer
```

The test sets the QEMU CPU counter to the 24 MHz rate verified in both
trees. At HZ=100 Linux programmed a 240,000-cycle interval. The physical
ARM timer in QEMU raised PPI 14 (hardware ID 30, Linux IRQ 26 in this
build). On CPU0 the counter advanced and jiffies increased by one across
tick_periodic. The two Rockchip timer probes returned zero. The tick came
from the ARM timer. The board's oscillator, PLLs and timer registers
remain untested. This test ends before userspace.

An advancing periodic tick is insufficient to validate the scheduler
clock. The second Rockchip timer can replace the ARM counter as the
source of sched_clock. QEMU virt has no corresponding hardware at
0x20044020. In the first full-system run, the CPU0 run queue clock
remained at 4,731,249 ns across 17,452 context switches. BootAnimation
consumed about 97% of a 10.21 second observation window.

The `--tablet-system` path disables /timer@20044020 on its temporary
guest tree and compares two sched_clock return values before the
Android handoff. The original DTB and the two-probe `--timer` test
remain unchanged. The unmodified emulated layout failed this check.
With the emulation fix the run queue clock reached 36 seconds and
logd-reinit exited successfully. The tablet system image still failed
at the mandatory KeyMint connection.

For the first userspace syscall, provide clang and ld.lld on PATH and run

```sh
python3 -B polaroid/qemu_early.py "$ANDROID_BUILD" --full-stock "$STOCK_DTB" --pid1
```

This extends the timer test with a small, static ARM EABI probe in
the external initramfs. The kernel unpacks the second CPIO after
removing bootconfig, executes /init and returns 1 from getpid in user
mode. No block device or network is attached. The full profile requests
four CPUs, but QEMU virt starts at MPIDR 0 and the board DT starts at
0xf00. Linux falls back to one possible, present and online CPU. The
test checks this fallback. It does not validate SMP on the board.

To replace the syscall probe with the tablet's Android 17 first stage,
point PRODUCT to the tablet build containing ramdisk/init.

```sh
python3 -B polaroid/qemu_early.py "$ANDROID_BUILD" --full-stock "$STOCK_DTB" --product "$PRODUCT"
```

This is a negative test without a disk. It packs the product executable
with the SD first-stage fstab and metadata enabled, boots it in Thumb
mode and checks the arguments and return values of eight early mounts.
These include /proc, /sys and /sys/fs/selinux. They do not include
/system. Android waited 10,005 ms for the synthetic boot partition UUID
and failed device creation as expected. The test stops at that log entry,
before a reboot. There is no recovery flag, no physical storage and no
second stage. Keep the missing-disk case as a control for storage tests.

To test SD partition discovery and mounts on the same board profile, run

```sh
python3 -B polaroid/qemu_early.py "$ANDROID_BUILD" --full-stock "$STOCK_DTB" --product "$PRODUCT" --synthetic-sd
```

The test creates a temporary 256 MiB GPT image with an empty ext4 system
partition. It exposes QEMU's PCI SDHCI controller only in the temporary
device tree, with a separate snapshot per boot. Android finds the boot
partition by UUID, mounts partition 4 at /metadata read-write and partition
2 at /system read-only. The test checks both syscall results and kernel
messages. Flipping one bit in the bootconfig UUID leaves the four
partitions visible but prevents both mounts. The test stops before
switch_root. It does not exercise the physical Rockchip SD controller.

To follow the tablet product into second-stage init, use a private 2 GiB
raw ext4 system image from the same build as the ramdisk.

```sh
python3 -B polaroid/qemu_early.py "$ANDROID_BUILD" --full-stock "$STOCK_DTB" --product "$PRODUCT" --tablet-system "$TABLET_RAW"
```

This mode copies the image into a temporary 4 GiB GPT disk with fresh
data and metadata partitions. QEMU writes to a snapshot. The probe checks
both init execs, the data mount and early service messages. In the first
full-image test, init reached servicemanager and logd. The probe then
exited with status 1 after two distinct keystore2 processes received
SIGABRT while Android waited for android.security.maintenance. The kernel
log alone does not establish why. A separate warning reports a timeout
opening /dev/hw_random. Even a clean exit covers only the early observation
window. It cannot certify boot completion or physical key storage.

To test the legacy slot together with second-stage init, add three
private inputs from the same tablet. Keep the originals and all
temporary files outside the checkout.

```sh
python3 -B polaroid/qemu_early.py "$ANDROID_BUILD" --full-stock "$STOCK_DTB" \
    --product "$PRODUCT" --tablet-system "$TABLET_RAW" --qemu-dual \
    --stock-slot "$BOOT" "$RECOVERY" "$PARM"
```

This option verifies both factory containers and the 4096-byte PARM
record. The temporary GPT uses the factory boot and system offsets
(44 and 300 MiB), eight parameter copies and a blank loader area.
The host reads the new slot back, checks its RSCE tree and compares
the extracted kernel and ramdisk against the build and current GPT
boot UUID. Only then does QEMU load the extracted bytes at modeled
addresses. The tree gets the usual virtual hardware and initrd fixups.
The default test still leaves the boot slot blank.

With the size-optimized BTF board build and the tablet system with
memfd_class=0, the slot occupied 11,010,048 of 12,582,912 bytes.
Adding the two test RNG modules increased it to 11,190,272 bytes.
The latter reached Android second stage, mounted data and reported
servicemanager and logd before repeated keystore2 aborts (exit 1).
A run without those modules failed the scheduler clock check while
another guest was running. A separate repeat without RNG modules
passed the clock check and matched the full 1,589,248-byte ramdisk
at 0x65bf0000. It reached the same services and keystore2 failure,
with an additional timeout opening /dev/hw_random. The cause of the
intermittent clock failure is unknown.

With the SD GPIO and PMU restart changes, the ARM Image grew by
128 bytes. The SD slot used 11,042,816 bytes including the guarded
1,589,248-byte ramdisk in the private packing check. In a separate
QEMU run with Android PARM, the physical kernel build and the tablet
system with the SettingsLib LE Audio patch, the ARM handoff matched
the 23,161,104-byte Image and 32,896-byte DTB. Android mounted metadata,
system and data, then started servicemanager and logd. Without the
virtual RNG and secure monitor, prng_seeder timed out and keystore2
aborted repeatedly. This run did not reach SystemUI.

These tests do not establish BootROM behavior or image acceptance.
Keep this diagnostic disk off physical media.

#### Replaying the legacy SD command line

The stock parameter record also carries settings for Android 5.1.1.
To reproduce the failure and the correction, run the preceding
`--stock-slot` command twice with the following additional options.
Use the private loader from the relocation test and Unicorn 2.1.4.

| Additional options | Observed on Android 17 userdebug, ARM32, two virtual CPUs |
| --- | --- |
| `--rockchip-fixups --loader-fdt "$SD_SELECTOR" --loader-args stock` | Mounted metadata and system, then init reported `security_setenforce(false) failed` before second stage. |
| `--rockchip-fixups --loader-fdt "$SD_SELECTOR" --loader-args android` | Entered second stage with enforcing SELinux, mounted data and started servicemanager and logd. Repeated keystore2 aborts still stopped the test. |

Both runs used the same 2 GiB system image. The Android mode edits the
active CMDLINE in a temporary 4096-byte PARM copy, retaining the legacy
ramdisk geometry and partition table. It recalculates the Rockchip CRC
and verifies the layout and all eight copies. The original, commented
line and other metadata stay private. The card loader area remains blank.
Without `--loader-args` existing slot tests retain their previous behavior.

The harness exercises the SD selector with a RAM-only marker. The
pinned ARM loader reads 128 sectors at physical LBA 8192 from a copy
of the temporary card's first parameter area. Its CRC check, parser
and partition lookup ran for both stock and Android records in the
private input tests. All 13 partition starts, 12 fixed lengths and the
parsed command line matched. The absent-card control selected simulated
eMMC and stopped before the parameter read. Controller I/O, allocation
and console output are simulated. This does not establish BootROM media
priority, image acceptance or fallback to redundant copies.

The optional no-card test continues through the eMMC parameter parser
using local captures. Use the private directory with the original 8 MiB
prefix and complete boot and recovery partition files, plus the separate
RockUSB samples directory. No raw device or physical card is needed.

```sh
SD_SELECTOR="$SD_SELECTOR" EMMC_BACKUP="$PRIVATE" LOADER_SAMPLES="$SAMPLES" python3 -B -m unittest discover -s polaroid -p test_emmc_parm.py -v
```

For the full partition replay also export STOCK_DTB, STOCK_BOOT and
STOCK_RECOVERY pointing to the matching board tree, boot.img and
recovery.fixed before running the command above. Check that
test_partition_readback runs. A synthetic SD marker in RAM selects
the read path. ARM code translated the requested logical sectors
81920 and 106496 to 90112 and 114688, reading 12 and 32 MiB in
128-sector chunks. The boot capture matched the entire local boot image.
The 10,764,288-byte recovery reference matched a prefix only. The rest
is checked for transfer consistency against the capture itself, without
an independent reference. The test rejected fallback to eMMC, a one-sector
shift and a missing final sector. The harness supplies the ranges. It
does not exercise BootROM selection, automatic recovery entry or restore.

**Do not clone the eMMC prefix onto a boot card.** In a separate run
the simulated SD controller returned the unmodified four sectors at
LBA 64 from the validated eMMC prefix. Stock ARM code initialized only
SD, made one identification read, selected SD and printed
`SDCard Update.` (mode 2). The independent update predicate returned
true. No partition read or update was attempted. This tests U-Boot
after entry, without creating an image or predicting BootROM priority.

With the card absent, ARM selected device 2 and parsed the original
parameters. The harness called StorageReadLba with each partition lookup.
Both 4096-byte headers at physical sectors 90112 and 114688 matched
independent RockUSB samples at logical sectors 81920 and 106496.
Changing either expected sample failed the comparison.

Export STOCK_BOOT, STOCK_RECOVERY and STOCK_DTB alongside those captures
to run test_emmc_parm.EmmcTest.test_fallback_image_readback. With no SD
card and with an SD error after one or four sectors, the harness requested
the complete Android images through the selected eMMC driver in that
same ARM instance. StorageReadLba returned 9,322,496 boot bytes and
10,764,288 recovery bytes from local partition captures into non-executable
RAM. Both matched the separate image files. Flipping only the last byte
of either reference failed comparison. Only the headers have independent
RockUSB samples. The test excludes partition padding, physical media
reliability, execution of the images and actual return to Android.

Set `EARLY_QEMU_BUILD` to the directory containing the SD test DTB and
export it before running the same command to include the fallback test.
It replays an absent card and a failed SD header read after transferring
zero through four sectors into a zero-filled buffer. Each run checked
the eMMC driver, false update predicate, partition table and both RockUSB
samples. A separate bootrk replay uses the observed driver word, SD mode
and parsed stock line with the test tree. All six resulting
`/chosen/bootargs` contained exactly one `storagemedia=emmc`, including
when the console announced SD update. Successful simulated SD reads with
either parameter record gave `storagemedia=sd`.

With `sfdisk` and `mkfs.ext4` installed the same suite also covers a
successful read of a GPT card without a Rockchip boot marker. It uses
the actual four zero-filled sectors at LBA 64–67 of the generated card.
The selector made only that one SD read. The parser used eMMC for the
parameter table and both image headers, and the normal boot arguments
selected eMMC. This covers the generated layout only. A GPT signature
does not guarantee that the four sectors on an arbitrary card are blank.

This checks the normal boot branch only. The test tree is a fixture for
inspecting arguments, never an eMMC boot candidate. On the running tablet
the stock shell could not read /proc/cmdline or the chosen boot arguments.
The boot medium field remains unconfirmed on physical hardware.

The parsed line feeds a separate run of the pinned ARM normal boot
path from 0x189c0 up to setenv at 0x18b04.
The run models SD boot, the stock logo reservation and an absent serial
environment. The ARM code removes initrd, adds storage, logo and loader
timestamp arguments, and feeds the result through the chosen node routine.
The harness supplies the parsed parameter line and simulated board state.
It does not execute the physical PARM reader or the whole firmware.

The old `androidboot.selinux=permissive` survives the loader filter.
AOSP 17 userdebug checks it in `system/core/init/selinux.cpp` even with
bootconfig present. The board kernel disables SECURITY_SELINUX_DEVELOP.
Keep enforcement enabled and take Android hardware and boot UUID from XBC.
A separate local control removed only the permissive argument. The first
attempt stopped at an unexpected SD mount. The repeat reached second
stage, mounted data and started both services. The repeat did not meet
the repeated-abort threshold within twelve samples. Neither that result
nor the two active CPUs establishes KeyMint readiness or a completed boot.
Both second-stage variants reported a timeout opening /dev/hw_random.

Check the conversion and final ARM arguments against private inputs
with the same loader and SD build.

```sh
STOCK_PARM="$PARM" SD_SELECTOR="$SD_SELECTOR" EARLY_QEMU_BUILD="$ANDROID_BUILD" python3 -B -m unittest discover -s polaroid -p test_loader_cmdline.py
```

With `--tablet-system`, append `--qemu-dual` to test two emulated
Cortex-A7 cores. Only the temporary virt tree replaces the Rockchip CPU
IDs (0xf00 through 0xf03) with IDs 0 and 1, drops the board PMU and
selects PSCI over HVC. The default one-core check remains available.
The probe verifies the PSCI start of CPU1, both logical IDs and CPU masks,
and checks that both cores remain online at the final sample. It requires
user plus nice time to advance on each core during Android startup.

With the VM control below and no VKMS, the two counters advanced by
10.66 and 7.80 seconds through the early service check. These are CPU
times. This does not test the physical Rockchip secondary CPU startup
sequence or demonstrate a boot speedup.

### Check the early Android seeder command

After rebuilding the product with mid4x10-prng.rc, check that Android
actually applies the system_ext override. Use one emulated CPU without
the SD guard for this optional trace. Omit --check-seeder-args for
older products without the override. The virtual RNG is optional.

```sh
python3 -B polaroid/qemu_early.py "$ANDROID_BUILD" --full-stock "$STOCK_DTB" \
    --product "$PRODUCT" --tablet-system "$TABLET_RAW" --check-seeder-args \
    --qemu-rng "$PRIVATE_KERNEL_BUILD/virt-rng"
```

The ARM trace matches CPU0's current task at sys_execve, bprm_execve
and its return. It checks the exact argument vector after Linux has
read the user pages and requires a successful exec. No environment,
argument strings or RNG data are printed. This requires the ARM kernel
with CONFIG_CURRENT_POINTER_IN_TPIDRURO and the bprm_execve symbol.
The separate seeder_smoke.py probe checks client responses.

On a private copy of the 2 GiB tablet image the only additional file
was the system_ext override. All 2660 previous files matched. The
7.3.9 guest executed the daemon with the 5000 ms / 100 ms options.
The previous image failed the argument check as expected. With the
virtual transport, the new image reached logd and servicemanager
without an observed seeder timeout. The command still returns an
error on repeated keystore2 aborts without KeyMint. This is a partial
startup test and does not qualify a physical provider.

### Virtual RNG transport

To exercise the virtual random device, build its modules in a private
copy of the matching kernel build tree. It needs the source link, build
headers and Module.symvers, VIRTIO_MMIO enabled and HW_RANDOM either
unset or built in. With the built-in core leave HW_RANDOM_VIRTIO unset
and supply only virtio-rng.ko. The build script creates a fresh virt-rng
directory. Keep all VM modules out of the physical image.

```sh
polaroid/kernel/build-virt-rng.sh "$PRIVATE_KERNEL_BUILD"
python3 -B polaroid/qemu_early.py "$ANDROID_BUILD" --full-stock "$STOCK_DTB" \
    --product "$PRODUCT" --tablet-system "$VM_CONTROL_RAW" --qemu-dual \
    --qemu-rng "$PRIVATE_KERNEL_BUILD/virt-rng"
```

Repeating the command above with each of the refreshed tablet images
in place of `$VM_CONTROL_RAW` brought up CPU0 and CPU1 and reached
second-stage init, /data, servicemanager and logd. The kernel reported
`memfd_class=0` for HW184 and `memfd_class=1` for HW184M. Both probes
exited 1 after at least two distinct keystore2 PIDs received SIGABRT
while Android waited for android.security.maintenance. The earlier HW76
control also hit this stop. This comparison checks the loaded policy
and early services only. It does not exercise the sensor queue.

The probe adds a temporary virtio-mmio transport and sets
`printk.devkmsg=on` in the guest so that rate limiting cannot hide
the switch-root and service PID messages. The first run without that
setting failed the evidence check. The repeat loaded rng-core and
virtio-rng in order before switch-root, observed a single prng_seeder
PID and no timeout, and recorded a positive transfer from QEMU.
The trace counts bytes and does not capture their contents. It does
not identify a particular recipient or test the tablet's entropy source.

For a **QEMU-only control**, use the tablet kernel with a separate
disposable VM system image containing the software KeyMint and Gatekeeper
services. Never deploy that image or the instrumented module to a tablet.
Build the external module in a new private directory with the matching
configured ARM kernel and its Module.symvers.

```sh
polaroid/kernel/build-qemu-vkms.sh "$ANDROID_BUILD" "$NEW_PRIVATE_DIR"
python3 -B polaroid/qemu_early.py "$ANDROID_BUILD" --full-stock "$STOCK_DTB" \
    --product "$PRODUCT" --tablet-system "$VM_CONTROL_RAW" \
    --qemu-vkms "$NEW_PRIVATE_DIR/vkms.ko"
```

The measured control used the tablet ramdisk and a 2 GiB copy of the
Android 17 ARM VM system. On this private copy only, init.rc waited for
`logd.ready` to become `true` after `start logd`. It also ran
`mkdir /data/misc/logd 0750 logd log` and `start logcatd` just before
the vdc keymaster earlyBootEnded call. Preserve the init.rc label, use
a copy with unshared blocks and check ext4 after edits. The command above
does not edit the supplied image. It adds VKMS to a temporary ramdisk
and enables printk.devkmsg for observation.

Without VKMS the graphics allocator repeatedly exited. With VKMS the
probe matched both allocator and composer manifest lookups to their
service PIDs and saw Zygote and SurfaceFlinger start. The logd audit
message was present after the readiness wait, but logd-reinit returned
194 and the private logcat file remained empty. No composition sample
was confirmed in that run. This control does not validate Rockchip DRM,
the panel, or secure storage on the tablet.

For a stricter composition check, append `--vkms-seconds 300` to
the VKMS command. This requests 60 five-second observation intervals.
The probe accepts multiples of five from 5 through 600 and requires at
least two different checksums of nonuniform 1024×600 frames. It ignores
uniform frames and de-duplicates overlapping kernel ring snapshots.
The kernel reports a 32-bit checksum as eight hexadecimal digits.
The raw ring can contain trailing bytes after the record.

In an extended trial, sample 31 showed a uniform frame. Sample 32
included a nonuniform frame by about 179 seconds of kernel uptime.
Sample 40 contained 13 distinct nonuniform checksums. A separate 300-second
run passed the strict check with 12 distinct nonuniform checksums. The animation
can produce these samples before the desktop is ready. This is separate
from the full Launcher3 window check in the general ARM VM.

In a separate extended observation with two virtual CPUs, VKMS and
the virtual RNG, ART processed 97 packages (76 skipped and 21 performed).
SystemUI and Launcher3 both bound to system_server. The first Launcher3
binding was for TouchInteractionService. WindowManager reported animation
completion at 830,834 ms of guest uptime and Android sent
`LOCKED_BOOT_COMPLETED` for user zero. The wall clock changed during
boot. Use event uptime for this measurement.

The initial log passed the locked-boot check. The longer recording from
that same boot failed it. Three distinct Launcher3 processes crashed in
`TaskbarNavButtonController.onRecentsButtonLayoutChanged` after a bubble
location callback. UserController finished processing BOOT_COMPLETED
between crashes two and three. This control used the old launcher.
A separate boot with the [Launcher3 lifecycle patch](android/launcher/bubble-lifecycle.patch)
and preoptimized apps reached animation end at 690,816 ms uptime.
The same Launcher3 process survived through the completion of the
user-zero BOOT_COMPLETED broadcast without a recorded crash. The widget received an update.
The activity stopped when the display slept. The safety check for a
credential-free disposable guest did not confirm readiness. There was
no dismissal request in that trace. Multiple dequeueBuffer timeouts
were recorded. The display was on but the keyguard was still showing.
NotificationShade held window focus despite Launcher3 being the focused app.

A later dual-core test with the tablet kernel and disposable VM system
reached animation end after 669,157 ms of guest uptime. The harness
allowed up to 48 checks at 20 s intervals before its single dismissal
request on a fresh, credential-free guest. This matters because the
previous 22 checks had finished before the lock screen transition.
The framework relaunched the home activity in the same process and task.
The activity was destroyed and created again before it resumed. SystemUI
finished the transition to GONE and user 0 completed BOOT_COMPLETED.
The first subsequent window capture showed Launcher3 focus, drawn home
and status bar, display awake and no visible keyguard. All five capture
hashes matched. This checks Android window state, not the physical panel,
continuous activity lifetime or the timing of the initial home launch.

Use the matching console, ordered logcat and post-broadcast window dump
from this same run. The separate recreation diagnostic also requires
the matching task token and the application's lifecycle callbacks.

```sh
python3 -B polaroid/check_launch.py "$CONSOLE" "$LOGCAT" --recreated-window "$WINDOW"
```

To check the milestone independently, pass private uid/threadtime logcat
files from a single guest, oldest first, including the initial preload.
The long observation used a private copy of the runner with a persistent
disposable SD overlay and a longer sampling interval than the public
600-second limit. Extract logs only from a separate consistent copy.

```sh
python3 -B polaroid/check_locked_boot.py "$OLDER_LOG" "$NEWER_LOG"
python3 -B polaroid/check_locked_boot.py --through-broadcast "$OLDER_LOG" "$NEWER_LOG"
```

The check requires one 32-bit preload, a single system server fork,
ordered framework events, matching UI process bindings and increasing
uptimes through the animation end. It rejects UI crashes and restarts.
The optional second check also requires the same system server to post,
send and finish BOOT_COMPLETED for user zero after locked boot. It passed
the patched guest and rejected the older crash trace. Neither check
establishes window focus or physical boot.

The private loader's bootrk path and the Rockchip reference at 1ab854d
(common/cmd_bootrk.c, common/image-fdt.c and lib/lmb.c) support a
conditional estimate. Assume the loader's 128 MiB sizing cap is reached,
no bootm or fdt_high overrides, and no extra memory reservations. The
bank starts at 0x60000000. Exclude its first 56 MiB and the range from
SP minus 64 KiB to the top. The initial stack ceiling of 0x65737a20
minus the known 640-byte bootrk frame gives the nominal stack pointer.
The allocator subtracts the tree length plus 12 KiB, then rounds down
to a 2 MiB boundary. With a 79,866-byte stock tree, SP must be at least
0x65626800 (8-byte aligned) for the default prediction. A lower stack
can move the result by another 2 MiB. The moved ramdisk case also
reserves page-aligned space below the stack guard first.

These estimates use stock geometry. The decompressor test supplies
the smaller SD tree at the predicted addresses. The actual stack,
active environment, tree fixups and register at handoff remain unknown.

Repeating the four decompression tests with the later 18,963,888-byte
Android board kernel also preserved the 29,407-byte tree and ramdisk.
The board build uses NET_KEY, modular VKMS and no mac80211_hwsim.
The Android ARM NetworkStats synchronization probe returned zero in
QEMU with this kernel. The SD tree excludes the internal eMMC node.

## Gates to first boot

1. Preserve the running system. Fastboot reports a locked device.
   Establish a verified restore path before any destructive operation. If unavailable, stop at host
   tests. Preserve boot, recovery and partition table. The vendor
   header ID and padding have been reproduced offline.
2. First Linux proof: stock kernel and RSCE, tiny static ARM initramfs,
   console marker and memory report, no storage mounts or writes. Verify
   console transport first. Compare a clean reboot into stock.
3. Build a separate RK3126 DT for a maintained kernel using the Denver
   LVDS work as reference. Verify IRQs, clocks and rails. Bring up the
   1024x600 panel at the observed 39.6 MHz and GSLX680 on I2C2 at 0x40 with matching firmware.
   Check Binder ABI and devices, memfd, SELinux, seccomp, cgroups,
   zram, graphics allocator and composer before Android init and SurfaceFlinger.
   Measure system image size against 2 GiB. Prefer external test storage
   if validated, avoiding repartitioning.
4. Prioritize SDIO rtl8723bs_vq0 (AXP GPIO 3) and Bluetooth (AXP GPIO 4).
   See the [radio build](kernel/README.md#polaroid-sdio-and-bluetooth) for the UART1 mapping.
   Verify the VQ0 firmware and calibration. Test reconnect, simultaneous
   Wi-Fi transfer and BT audio, suspend and resume. Verify Chrome rendering,
   YouTube playback at 360p then 480p, dropped frames, audio sync and
   memory pressure. Check VPU decode before assuming higher resolutions.
5. Test rk312x-codec speaker, headphone and mic loopback. Probe rear GC2145
   and front GC0329 before camera HAL work. The tree describes candidates,
   not successful probes. Check rotation, charging, battery and sleep.

## Recovery status and system copy audit

The stock tablet rebooted during read-only diagnostics following repeated
MMC command timeouts. Android subsequently reported boot complete. The
new raw system capture stopped at 675282944 bytes. A separate local
shared-storage copy is not a full userdata backup. No verified full
restore image exists yet. Do not erase or overwrite eMMC.

To inspect the known read-error pattern on a Linux host, pass a full
2 GiB candidate followed by optional full images or captures beginning
at byte zero of the same partition. The tool reports sector-aligned
`!RR!` markers and exits 1 if any occur in the reference. It never writes
to a copy or treats missing bytes as a match.

```sh
python3 -B polaroid/audit_system.py /private/candidate.img \
  /private/system.img /private/mmcblk0p11.partial
```

### Factory key selection before Android

Use Unicorn with the private, matched four-slot U-Boot capture and
the factory DTB on the host. This test never opens USB or a block device.

```sh
SD_SELECTOR=/private/uboot-verified.private STOCK_DTB=/private/board.dtb \
  python3 -B -m unittest discover -s polaroid -p test_loader_keys.py -v
```

The running factory system binds rk29-keypad below 2006c000.adc.
Thirty passive IIO samples of channel 2 at rest all read 1023. The
factory DTB gives nominal counts 1 for volume up, 512 for volume
down and 768 for back. Pressed levels have not been measured.

The matched ARM key code initializes three ADC descriptors and takes
ten samples per candidate. At least nine must be in range. Replaying
all 1024 stable levels with and without simulated USB VBUS gave these
decisions with an ordinary eMMC selection and zero reboot word.

| ADC channel 2 | VBUS absent | VBUS present |
| --- | --- | --- |
| 0–30, including nominal volume up | Recovery | Calls RockUSB with timeout flag |
| 170–180 | No key action | Fastboot request |
| All other counts, including volume down, back and idle | No key action | No key action |

A simulated RockUSB return of 1 selected recovery. A pre-existing
recovery request or the SD update state bypassed key polling. The
RockUSB handler itself is stubbed before USB initialization. No
physical button sequence, USB enumeration or boot was tested here.

Storage initialization precedes the late board routine in the init
list. With all three driver probes returning failure, U-Boot selected
the invalid driver and printed a failure. Its wrapper still returned
zero to the list. This does not cover a stalled read, the intervening
callbacks, or getting U-Boot into RAM in the first place. This route
cannot substitute for verified independent recovery from failed eMMC.

### RockUSB reset in isolated ARM memory

Run `python3 -B -m unittest discover -s polaroid -p test_rockusb_reset.py`
with Unicorn and `SD_SELECTOR` pointing to the verified factory U-Boot
partition. The test begins at the stock command dispatcher with an
in-memory request and endpoint. It checks status preparation and
resumes at the reset check without issuing a USB transfer.

For mode 3, the stock ARM code cleared the request and wrote the
MaskROM marker to the loader flag and GRF OS_REG0. This agrees with
the public [RockUSB reset branch](https://github.com/rockchip-linux/u-boot/blob/1ab854d6bb36a46c10ef93f36a8040145faceb25/common/cmd_rockusb.c#L1515-L1523)
and [RK3126 flag setter](https://github.com/rockchip-linux/u-boot/blob/1ab854d6bb36a46c10ef93f36a8040145faceb25/board/rockchip/common/platform/chipDepend.c#L60-L67).
Mode 0 requested reset without those marker writes. In both paths the
code masked IRQ and FIQ, selected the eMMC teardown callback which
returned immediately, and wrote the GRF and CRU reset registers. The
test stops just after the CRU write. It stubs delay and cache calls.
Mode 1 exited this decision without reset, unlike the later public
source. Do not extrapolate other modes from the reference code.

These observations require a running U-Boot. They do not prove that
the ROM consumes the flag, that a physical device re-enumerates, or
that USB recovery works if the eMMC loader cannot start. No physical
reset or flash test was performed here.

### Isolated host protocol test

On Debian-family x86-64 Linux, install bubblewrap, a C compiler,
libusb development headers and Python Unicorn. Set `ROCKUSB_HOST` to
the Debian Pine64 rkdeveloptool binary (1.32+pine64git20240226.17823e9-2),
`MINI_LOADER` to the pinned 2.25 comparison file and `SD_SELECTOR` as
above. Run `python3 -B -m unittest discover -v -s polaroid -p test_rockusb_host.py`.
Missing fixtures skip the tests. Check that both cases ran.

The client runs only in an isolated namespace with a synthetic /dev,
a substitute libusb, a temporary trace file and no host USB bus.
The mock advertises 2207:310d with synthetic bcdUSB values 0201 for
Loader and 0200 for MaskROM. The two reset packets reproduced the ARM
results above when injected at the command buffer. The simulated ROM
received 4096 bytes at index 0x471 and 45056 at 0x472 in 4096-byte
chunks, each stage followed by its own two-byte CRC. Both streams
matched the USB entries byte for byte. The client exited with status 1
on a failed reset response, a first-stage I/O error or a short transfer
at the start of stage two. These are separate simulated sessions.
They do not test physical re-enumeration, DDR initialization or execution
of the USB plug on the board. Keep all traces private.

### Physical RockUSB recovery checks

On the original Android 5.1.1 build the bootloader reboot argument
selected USB 2207:310d. The USB name database called it Mask ROM but
rkdeveloptool list identified Loader, with bcdDevice 0100. Check the
same physical USB port and a single Rockchip target. The device node
requires read/write USB transactions even for a storage read. A local
container with only that USB node, no network and no additional
capabilities successfully ran the tool. ADB fastboot and this Loader
are distinct modes.

The installed utility is the Pine64 variant reporting version 1.0.0.
Its read arguments are a logical sector index and a **byte count**.
Other builds can count sectors instead. Do not copy commands between
variants. The device test passed. The optional capability query failed
and subsequent USB requests stalled. Resetting that USB connection alone
restored communication. Avoid the capability query on this loader.
No storage write, unlock or replacement loader was requested.

The private samples are 4096 bytes each, named sample-N for decimal
logical sector N. The full physical eMMC offset is N + 8192 sectors.
Use only existing samples for repeat checks, especially the damaged
blocks. Do not read those areas repeatedly on the running tablet.

| Loader sector | Linux sector | Checked content |
| ---: | ---: | --- |
| 0 | 8192 | Active Rockchip parameter record and CRC |
| 81920 | 90112 | Start of boot |
| 106496 | 114688 | Start of recovery |
| 606208 | 614400 | System ext4 superblock |
| 1499816 | 1508008 | libmdnssd candidate range |
| 1507720 | 1515912 | libpac candidate range |
| 1540520 | 1548712 | AAC encoder candidate range |

~~~sh
python3 -B polaroid/check_loader.py "$LOADER_SAMPLES" "$REFERENCES" \
    /private/final/system.incomplete
~~~

The three boot records matched their private captures. The system
header matched outside mount time, mount count, last mount directory
and lifetime KiB written. Both superblocks had EXT4_ERROR_FS set.
The three library blocks each returned four marked sectors at the
expected offsets. Their other halves matched. These are still
provisional repairs. The checks cannot establish write reliability,
automatic recovery after a failed flash or a working MaskROM path.

The Loader reset command returned to USB 2207:0011 and stock ADB.
This did not immediately restore a working Android session. Normal
startup stalled on eMMC command timeouts (-110). The first failing
read spanned Linux sectors 1245520 through 1246031, including the
known unreadable WebView range 1245604 through 1245607. Further
errors included sector 1551560 in the MPEG4 encoder and 4957400 in
userdata. The latter is outside system. Do not treat ADB enumeration
or an unchanged build fingerprint as evidence of a complete boot.
Preserve the private archives and avoid bulk reads and eMMC flashing.

The stock kernel subsequently reported a CMD25 timeout at the first
userdata sector and aborted the mmcblk0p13 journal. Further ext4 data
writes failed. The mount table still showed rw after the abort. A lower
writeback count can include failed requests. It does not confirm that
pending writes reached storage. Both pre-reboot PAX archives passed
their saved SHA-256 checks again on the host. Keep those copies separate
from any later captures. A failing eMMC cannot serve as a reliable
installation or rollback target even if the stock UI starts again.

#### Stock return after the journal abort

After a further restart, ext4 replayed its journal and still reported
filesystem errors. The Android 5.1.1 system server kept crashing with
`Unable to find android system package`. The framework package entry
was present in packages.xml. The owner profile in /data/system/users/0.xml
was unreadable and userlist.xml contained no user. This distinguishes
the observed failure from a missing framework APK.

Only for this verified failure, the recovery sequence was to stop zygote,
save both damaged files privately, compare both pre-failure captures,
stage their two matching XML records next to the originals, verify bytes,
mode 0600, system ownership and system_data_file labels, sync, rename
each file and sync again. The pair of renames is not atomic. Both files
matched on readback before restarting zygote. ADB was returned to shell.
Do not synthesize a user or transplant records between devices.

Stock reached sys.boot_completed=1 with the original build fingerprint,
boot animation stopped and Launcher3 focused. A second observation
confirmed the same system_server and launcher processes. This was an
assisted recovery. No cold boot or durable eMMC repair is established.

For a passive check in the running stock shell, sample the following twice
roughly two minutes apart. Confirm the same boot, mount and device first.
Use the journal counter only on this stock ext4 layout.

```sh
cat /proc/uptime
grep ' /data ' /proc/mounts
grep ' mmcblk0p13 ' /proc/diskstats
cat /proc/fs/jbd2/mmcblk0p13-*/info
```

With userdata mounted read-write, over 108.43 seconds the first journal
counter increased from 708 to 710 transactions and field 10 of diskstats
increased from 24,209,792 to 24,210,016 sectors written. No test writes,
sync, raw reads or remounts were requested. The first 95 seconds showed
no change in either counter. Idle samples are inconclusive. These counters
show activity only. They cannot verify the contents of the writes or the
integrity of the rest of the flash. Keep the independent recovery requirement.
The host checker now verifies both owner records for this specific
snapshot before the private restoration rehearsal.

### Offline early loader identification

Use the original 8 MiB prefix, parameter reference and 64 MiB backup
partition capture. The comparison input is the 117070-byte
`rk3126MiniLoaderAll(L)_V2.25.bin` from the
[third-party RK3126 archive](https://github.com/Fast0n/Rockchip_RK3126_Bootloader/tree/56d055ba7e90da0c9f0a454e6979d7f376f9a5f6).
Keep all inputs outside the checkout. The checker only reads local
files. It does not execute, extract or upload any loader.

```sh
python3 -B polaroid/check_miniloader.py "$CAPTURES/mmcblk0.raw" \
    "$REFERENCES/param2.bin" "$MINI_LOADER" --backup "$CAPTURES/mmcblk0p7.raw"
```

The [ID metadata layout](https://github.com/rockchip-linux/u-boot/blob/1ab854d6bb36a46c10ef93f36a8040145faceb25/board/rockchip/common/rkloader/idblock.h#L84-L113)
and [BCD fields](https://github.com/rockchip-linux/u-boot/blob/1ab854d6bb36a46c10ef93f36a8040145faceb25/board/rockchip/common/rkloader/idblock.c#L239-L250)
identify version 2.25 dated 2015-05-27. The checker compares all five
512 KiB copies at physical sectors 64, 1088, 2112, 3136 and 4160.
It checks the [BOOT directory](https://github.com/rockchip-linux/u-boot/blob/1ab854d6bb36a46c10ef93f36a8040145faceb25/board/rockchip/common/rkloader/rkimage.h#L39-L64),
CRC and pinned public file digest. Each copy matches FlashData at
relative sectors 4–11 (4096 bytes) and FlashBoot at 12–135 (63488
bytes). This compares the stored bytes directly. The information
sector at relative offset 136 and four header sectors are excluded
from the payload comparison.

The complete BOOT file at byte 4096 of the backup partition matches
the archive's **2.19** package dated 2014-10-31, including its CRC.
The 2.19 and 2.20 files both failed the active loader check. Version
2.20 even has identical FlashData to 2.25 but different FlashBoot.
Do not restore the older package or copy an ID block to SD.

#### Independent Rockchip payload comparison

Rockchip's [2.25 release](https://github.com/rockchip-linux/rkbin/commit/554424a6101a4b4c9716ba54af9599dde7189ae2)
specifies DDR 2.05. Rebuilding with those inputs matched USB plug and
FlashBoot but differed in both DDR sections. With the earlier
[DDR 2.03 release](https://github.com/rockchip-linux/rkbin/commit/b9c1492f7b3d04afdaf6d979e5b0f6fa2f87bcfb)
all four stored sections matched, including the 4096-byte USB DDR and
45056-byte USB plug entries. The reference package and the rebuilt
container differ in merger version, timestamp, header flag at offset
44, first transfer delay, USB plug label and CRC. Do not treat them
as interchangeable.

To repeat offline, place these seven original files in one private
directory with unchanged names and line endings.

* From [rkbin 2.25](https://github.com/rockchip-linux/rkbin/tree/554424a6101a4b4c9716ba54af9599dde7189ae2),
  take `RKBOOT/RK3126MINIALL.ini` and three files from `bin/rk31`:
  `RK3126_DDR3_300M_V2.05.bin`, `rk3126usbplug.bin` and
  `rk312xminiloaderall.bin`.
* From [rkbin b9c1492](https://github.com/rockchip-linux/rkbin/tree/b9c1492f7b3d04afdaf6d979e5b0f6fa2f87bcfb),
  take `RK3126_DDR3_300M_V2.03.bin` from the root.
* From [Rockchip U-Boot tools](https://github.com/rockchip-linux/u-boot/tree/1ab854d6bb36a46c10ef93f36a8040145faceb25/tools),
  take `boot_merger.c` and `boot_merger.h`.

```sh
python3 -B polaroid/check_rkbin.py "$RKBIN_INPUTS" "$MINI_LOADER"
```

The check pins all input digests before compiling the host tool with
GCC. The temporary packages are discarded. No target code runs and
nothing is sent over USB. Payload equality does not establish BootROM
acceptance, storage side effects, a working MaskROM recovery route,
the copy selected at reset or current eMMC readability.

### DDR 2.03 entry and memory handoff

With Unicorn, `RKBIN_INPUTS`, `SD_SELECTOR` and `SD_DTB` set to the
pinned inputs, private factory loader and board SD tree, run
`python3 -B -m unittest discover -v -s polaroid -p test_ddr_entry.py`.
This separate Cortex-A7 simulation starts after the four-byte platform
tag at a synthetic SRAM address. It uses chip tag 0x3136 and models ROM
delay, UART status, controller setup, training and size probes.

The GRF OS_REG0 value captured from the factory MaskROM reset path
caused an early return of 1 with no PLL requests or RAM table writes.
Ordinary reset with initially clear GRF requested 300 and 600 for
PLL indices 0 and 1 and reported DDR3 300 MHz. Even with both lock
bits held clear, 2000 delay calls led to the same success return when
the simulated memory checks passed. Do not infer PLL stability from
this return. A zero capacity or failed final probe reached the failure
loop without publishing a bank.

For 512 MiB and 1 GiB the executable emitted one bank at 0x62000000.
Feeding the 1 GiB record directly to the factory ARM parser and FDT
fixup produced a single range starting at 0x60000000. The record
cannot satisfy the two-bank OP-TEE configuration. This checks the
record format without running intervening MiniLoader board setup.
It does not establish physical RAM training or ROM reset behavior.

### MiniLoader storage decision before U-Boot

Set `RKBIN_INPUTS` to the above private input directory and `MINI_CARD`
to a regular diagnostic file from `board_sd.py --selector-record`.
With Unicorn installed run
`python3 -B -m unittest discover -v -s polaroid -p test_mini_storage.py`.
Set `SD_SELECTOR` to the verified factory U-Boot partition and
`RK_SD_DIAGNOSTIC` to a separate private image with four verified
U-Boot copies. Check that all eight tests ran. The pinned 2.25 executable
starts at 0x60000000 on an emulated Cortex-A7 with initialized RAM.
Its ARM entry sets VBAR and copies 224 bytes to 0x10080000 and 61628
bytes to 0x63001000. The harness verifies both ranges, Thumb SVC state,
SP 0x632b4014 and entry at 0x6300d014. The isolated selection tests
resume directly at storage initialization, omitting board setup.
The baseline simulates controller initialization, I/O, logging and board
callbacks. The model assumes absent NAND. It runs the
storage decision and medium getter, then separately exercises the header
scan and the branch taken when a boot attempt returns.

* The code tried NAND, eMMC port 2 and SD port 0. Both SD modes 0
  and 1 selected type 4 with the expected marker. Blank media, mode 2,
  SD initialization failure or a failed SD sector 64 read did not.
  A failed SD sector 8064 read still allowed selection. With neither
  eMMC nor SD available, the pointer retained the NAND default even
  though initialization failed. A zero return alone is insufficient.
* The stored card record selected SD both with a successful eMMC read
  and with an injected eMMC sector 64 read failure. The separate scan
  requested four sectors at each physical LBA 16384 through 23552 in
  steps of 1024. None of the eight locations contained a LOADER header.
* When the SD attempt was modeled as returning, the caller tried the
  eMMC descriptor even if eMMC initialization had failed. That retry
  does not establish a successful fallback. No payload was executed.

The two controller timeout tests also execute the MiniLoader port-2
initialization and command dispatcher. Simulated DesignWare registers
self-clear reset bits. The synthetic timer advances 24000 ticks per read
during that call, so the counts below do not measure real wait times.
SD initialization and sector reads still use the host model.

| Injected eMMC fault | Observed ARM path |
| --- | --- |
| START stays set on the first clock update | 3004 command register reads across three attempts, return 0x1000 |
| Controller accepts commands but reports response timeout | Three rounds of three clock updates, CMD0 and three attempts each at CMD8, CMD5, CMD55 and CMD1, return 0x20 |

Both faults left the eMMC descriptor inactive. The code only requested
sectors on SD, selected the normal SD record, and reached the U-Boot
reset routine from copy four with the first three payloads unreadable.
A blank SD record or failed SD initialization left the inactive NAND
default. These cases start **after** MiniLoader reaches RAM. They cannot
recover from a failure to load MiniLoader itself.

A separate in-memory overlay supplied the verified 4 MiB U-Boot
partition in place of the empty range. Four 1 MiB copies aligned with
every second search location. The reader requested 642 sectors after
the four header sectors and placed the expected 328604 payload bytes
at 0x60000000. Each injected payload failure resulted in three attempts
before moving on. With the first three copies unreadable the fourth
still matched. With all four unreadable the scan exhausted all eight
positions and the destination retained the original MiniLoader bytes.
The reader returns no U-Boot payload in this case. The overlay test stops
before payload validation or execution. Neither input file is modified.

For a populated private card, the separate transfer test checks the four
matching slots and pinned U-Boot build before running the MiniLoader
scan prologue. This path executes the original startup flag initialization
at file offset 0xc3d0 and resumes at 0xc41e, assuming normal boot after
the skipped board setup. The caller runs storage initialization, records
the selected type 4 at 0x63010040 and calls the scanner at offset 0x46bc
from 0xc444. The test checks the return address and original stack and
continues from the actual call target. A blank selector or SD init failure
fails the SD handoff check before the harness allows a payload read.
This is a test guard, not a claim that the firmware halts on those faults.

The model uses an unprovisioned virtual eFuse controller
and a downcounter that advances 24 ticks per read. The vendor code checks
the loaded image, restores the 504-byte parameter area from the original
MiniLoader mapping and branches to 0x60000000 in ARM SVC mode with IRQ
and FIQ masked. The emulator observes R0 = 0 and R1 = 0x60000000. All
four copies followed the same 47 instruction addresses as the separate
QEMU test, ending at 0x60000f08 with SP = 0x67ffff20. The interrupt masks
differ from the QEMU OP-TEE return. SVC does not identify the security
world. This test neither reads the tablet's fuses nor establishes which
images the physical device will accept.

This model starts after ROM and DDR setup and does not prove cold boot,
media acceptance or recovery independent of eMMC. Keep the diagnostic
image off physical media.

### Offline boot-region recovery

Use only private, previously captured regular files. Keep the original
checksums and inputs unchanged. The capture directory contains the first
8 MiB as `mmcblk0.raw` and full partition files `mmcblk0pN.raw` for
N = 1 through 7 and 10. The reference directory contains `param2.bin`,
`uboot.orig`, `boot.img` and the active recovery image `recovery.fixed`.
The optional output is a new private 4 MiB U-Boot partition copy. Omit
the last argument pair for inspection with no persistent output.

~~~sh
python3 -B polaroid/recover_boot_regions.py "$CAPTURES" "$REFERENCES" \
    "$STOCK_DTB" --output "$PRIVATE/uboot-verified.private"
~~~

The two stock U-Boot captures contain the same 36 marked sectors in the
first 1 MiB slot. The other three slots agree byte for byte, including
padding. The tool checks their build, address, payload size, Rockchip
CRC and legacy image identifier. It only replaces aligned marked sectors
of the first slot, refuses a damaged header and rejects any unmarked
difference. No header or signature is regenerated. All four reconstructed
slots passed an independent check with Rockchip's
[CRC implementation](https://github.com/rockchip-linux/u-boot/blob/1ab854d6bb36a46c10ef93f36a8040145faceb25/lib/crc32_rk.c).
This verifies consistency, without authenticating a factory release.

Five 512 KiB ID block regions match. All eight parameter records agree
with the separate capture and pass CRC. Use the single active CMDLINE,
ignoring the commented example. The physical LBA is the firmware LBA
plus 8192 sectors. The stock Linux layout has boot at 90112, system at
614400 (2 GiB) and userdata at 4939776. **Do not restore the parameter
record in backup.** Its CRC passes but it describes another layout,
including a 768 MiB system partition and a different userdata location.

The standalone KRNL payload passes CRC and matches both Android images.
The active RSCE data matches in all three locations. Four marked resource
sectors lie beyond the active extent. The recovery comparison covers its
active 10764288-byte image only. Preserve the remaining bytes separately.
The backup and kpanic captures retain 12 and 32 marked sectors respectively.
No complete userdata image or verified end-to-end restore is available.
No private image from this procedure is approved for flashing.

**Do not clone the eMMC prefix to microSD.** The stock U-Boot contains
messages for both SD boot and SD update. In the public Rockchip
[SD reader](https://github.com/rockchip-linux/u-boot/blob/1ab854d6bb36a46c10ef93f36a8040145faceb25/board/rockchip/common/mediaboot/sdmmcBoot.c#L120-L143)
the captured ID block mode would select the update path. The reference
[boot selection](https://github.com/rockchip-linux/u-boot/blob/1ab854d6bb36a46c10ef93f36a8040145faceb25/board/rockchip/common/rkboot/fastboot.c#L167-L177)
then routes normal startup to recovery. This source is a comparison
point, not a confirmed match to the 2015 tablet binary. The disposable
GPT test card defaults to compact offsets. The optional
[stock layout test](android/README.md#stock-layout-test) matches boot and
system to the active table. QEMU still supplies the extracted kernel.
Physical SD boot remains unverified.

### Stock SD selection in an isolated ARM emulator

Use only the recovered four-slot private file from the earlier U-Boot
check. Install Unicorn 2.1.4 in a separate Python environment. The
test checks the slot CRC, identifier and exact payload SHA-256 before
running any instructions. It needs no tablet or physical SD card.

~~~sh
python3 -B polaroid/check_sd_selector.py "$PRIVATE/uboot-verified.private"
SD_SELECTOR="$PRIVATE/uboot-verified.private" \
    python3 -B -m unittest discover -s polaroid -p test_sd_selector.py
~~~

To exercise the separate host setup path using the same private input, run

~~~sh
SD_SELECTOR="$PRIVATE/uboot-verified.private" \
    python3 -B -m unittest discover -s polaroid -p test_sd_host_setup.py
~~~

Starting at the SD initialization entry with a simulated 594 MHz GPLL,
the ARM code selected a CRU divisor of 62 and wrote 24 to DW CLKDIV.
It disabled the card clock, changed the divider and enabled the clock
with three update commands. The first card command calls were CMD0 and
CMD8 with argument 0x1aa for CMD8. The clock test returns success for CMD0
and stops before submitting CMD8. The original ARM retry loop runs with START
held high at one selected clock update per failed attempt. Each failure
produced 1000 delay calls and status 0x1000. All 12 combinations with
one or two failures reached CMD0 and CMD8 on the next attempt. All 27
three-failure combinations returned 0x1000 to the caller without issuing
a card command. These are deterministic fault injections, not measured
failure rates. Registers, interrupts, FIFO,
timing and command responses are simulated.

The SD path wrote zero to PWREN twice plus once per failed attempt.
It left the register clear through the first CMD2 call or the tested failure.

The separate negotiation test emulates individual transfers while retaining
both stock retry loops. A CMD8 echo of 0x1aa and three CMD5 timeouts led
to CMD55 and ACMD41 with argument 0x40ff8000. With APP_CMD set in the
CMD55 reply, the last of 1020 polls could still reach CMD2. A card busy
through all 1020 polls exited the routine before CMD2.

| Simulated ready OCR after two busy replies | Stock U-Boot observation |
| --- | --- |
| 0xc0ff8000 or 0xc0ff8080 | Requested CMD2 |
| 0x80ff8000 or 0x80ff8080 | Requested CMD2 |
| 0xc0ff0000 | Exited before CMD2 despite overlap with requested voltage window |

If a physical card stalls here, compare the actual ACMD41 reply with
these values. This negotiation test stops before returning a CID.

To exercise the full storage callback, use a private regular file from
the 31,116,288-sector guarded Android build with an SD boot marker.

~~~sh
SD_SELECTOR="$PRIVATE/uboot-verified.private" SD_HOST_IMAGE="$PRIVATE/lvds-test.raw" \
    python3 -B -m unittest discover -s polaroid -p test_sd_host_setup.py
~~~

With synthetic CID, RCA, CSD v2 and SCR replies, the original code
selected normal SD boot in both one-bit and four-bit trials. Only the
wide trial issued ACMD6 and set CTYPE to 1. Both left PWREN clear.
The driver read four sectors at LBA 64, then its firmware-relative
entry read PARM, the system header, the final sector and the entire
12 MiB boot slot in 192 transfers of 128 sectors. All buffers matched
the file. The raw read routine rejected a zero count, the first sector
past the end and a two-sector request starting on the last sector
without issuing a command. The simulator supplies data at the command
boundary. This checks addressing and selection logic, leaving actual
card responses, DMA, electrical behavior and BootROM selection untested.

Linux 7.3.9 sets bit 0 at MMC_POWER_UP in drivers/mmc/host/dw_mmc.c.
The Linux test tree omits the power pin from its SD pin group. Check
slot power across handoff before changing pinmux or enabling a regulator.
Neither the register value nor this test establishes physical voltage.

The December 2015 binary's storage loop tries SD controller 0 before
eMMC controller 2. The test executes the original ARM instructions for
the board storage callback, pin selection, FIFO polling, controller
retries, card identification and logical sector translation. Interrupt
setup, host setup, card responses, sector reads, capacity queries,
flash information and console output are simulated. The reference
[storage table and loop](https://github.com/rockchip-linux/u-boot/blob/1ab854d6bb36a46c10ef93f36a8040145faceb25/board/rockchip/common/storage/storage.c#L192-L238)
and [LBA reader](https://github.com/rockchip-linux/u-boot/blob/1ab854d6bb36a46c10ef93f36a8040145faceb25/board/rockchip/common/mediaboot/sdmmcBoot.c#L293-L316)
help identify those functions. The emulator checked these outcomes.

| Simulated SD response | Selected medium | Reported mode |
| --- | --- | --- |
| Absent, blank or failed initial read with zero buffer | eMMC | None |
| Failed boot record read after one sector, remaining bytes zero | eMMC | Update |
| Failed boot record read after two, three or four sectors, remaining bytes zero | eMMC | Boot |
| Update record | SD | Update |
| Boot record | SD | Boot |
| Recognized tag, unknown mode value 2 | SD | None |

For each row, the emulator also calls the original ARM media getter
and update predicate after selection. The getter returned 2 for eMMC
and 4 for SD. Only the update case returned true from the predicate.
Neither query issued another sector read.

The GRF trace sets GPIO1_B6/B7 and GPIO1_C0..C5 to function 1. This
covers the stock SD power pin as well as command, clock, detect and data.
No captured write in this storage path selects the WLAN SDIO pads.
A zero mode makes the outer callback select UART2 on GPIO1_C2/C3
(DAT0/DAT1). This also happens with a recognized tag and an unknown
mode even though the SD driver remains selected. The harness stops
before logical readback in that case. Modes 2, 256 and 0xffffffff in
the on-disk field all triggered this guard. Use 1 for normal boot.

Before each modeled card initialization attempt, the original code
checks both DesignWare FIFO status registers at offset 0x48, first
SD (0x10214000), then eMMC (0x1021c000). A nonempty FIFO causes a
controller reset request on CTRL bit 1. If this bit stays set, the
routine returns 0x1000 after 10,001 polls. The caller still tries
the card. The test forces this timeout independently on each host.
With a successful simulated card response the selector still chose SD.
Three read-only runs against the private 4 GiB diagnostic image matched
12,652,544 bytes per run (PARM window, boot slot and system header)
with both FIFOs empty, both resetting, or the eMMC reset stuck.
This assumes register reads return. A bus stall, hardware reset effects
and actual SD transfers remain untested. Disabling eMMC in the Linux
tree cannot prevent earlier U-Boot controller accesses.

In all four partial or late failures the SD controller returned an error
after copying the indicated prefix. The first sector contains the tag,
but the mode byte is in the second sector. With only one sector transferred,
the console announced an update while the selected driver was eMMC and
the update predicate returned false. Returning success for the same buffer
selected SD and made the predicate true. A console banner alone cannot
establish the active medium.

A separate run of the board callback injected an eMMC controller
initialization error and supplied a readable, unrecognized descriptor
to the third driver. With no SD, a blank SD or a failed SD transfer
of zero through four sectors, the board callback returned zero in all
seven cases. Both nested storage routines returned -1, the console
reported storage initialization failure, the active driver was the
inactive placeholder and the medium getter returned zero. Even the
partial transfers that announced SD boot or update left no usable
medium. With a successful synthetic SD boot or update response the
same callback returned zero, both nested calls succeeded and only SD
received a sector read. Check the driver and nested status before interpreting
a successful board callback. The emulator stops before any subsequent
writes. It does not establish the descriptor supplied on the tablet,
BootROM behavior or a working recovery path.

The recovered image contains
the second-level loader banner and the `storagemedia=` string. In the
[reference command line builder](https://github.com/rockchip-linux/u-boot/blob/1ab854d6bb36a46c10ef93f36a8040145faceb25/common/cmd_bootrk.c#L471-L508),
`storagemedia=sd` describes U-Boot's selection. It cannot identify the
source of the first code loaded by BootROM.

A malformed mode cannot be relied on to fall back to eMMC. The public
source routes updates to recovery, but this test stops before that step.

Add `--selector "$PRIVATE/uboot-verified.private"` to the diagnostic
`sd_boot.py --stock-layout` command to test the generated card. The
on-disk loader area must remain blank. Only the simulated controller
supplies a synthetic boot marker in memory. The original LBA routine
then reads the 4096-byte parameter record, complete 12 MiB boot slot
and first 4096 bytes of system from the private disk file. All bytes
matched, including the 8192-sector translation. Two subsequent QEMU
boots passed on the same layout with 1 GiB RAM and 4 GiB external data.

The [RK3126 datasheet, §1.1.3](https://rockchip.fr/RK3126%20datasheet%20V1.0.pdf#page=8)
lists SDMMC as a BootROM source. The [Rockchip storage guide, §4.3](https://blog.armsom.org/articles/099-rockchip-storage-application/)
lists eMMC ahead of SD0 for RK3126(B). The exact ROM revision and
fallback behavior on this board are unknown. If ROM accepts the eMMC
loader and that loader stalls, ROM might never try the card.

A passive stock Android 5.1.1 check at 166508 seconds of uptime found
mmc0 on 1021c000 (MMC), mmc1 on 10214000 (no enumerated child), and
mmc2 on 10218000 (SDIO). Only mmcblk0 was visible and /data was mounted
read-write. This does not distinguish an empty slot from a detection
failure. Match controller addresses across kernels, since the DW guest
numbers the SD host mmc0. In the verified stock shell, inspect the
symlinks and child types without reading any media or card identifiers.

```sh
for h in /sys/class/mmc_host/mmc*; do
    readlink "$h"
    for t in "$h"/mmc*:*/type; do
        if [ -r "$t" ]; then cat "$t"; fi
    done
done
```

The selector test establishes priority **after U-Boot is running**. BootROM,
DDR setup, early loader availability with failing eMMC, physical card
detection, image acceptance and actual kernel handoff remain untested.
The virtual card is not a standalone boot medium. Do not write it to
a device or infer that the board can cold boot without working eMMC.

### Private board SD diagnostic without virtual device edits

`board_sd.py` creates a **private diagnostic file only**. Never
write it to a tablet or card. By default the stock selector chooses eMMC
when it reads the blank sectors at LBA 64. In this default profile only
the simulator supplies the SD marker. The virtual monitor provides
the initial reset snapshot and simulated split RAM description. It
is absent from the output. The default omits U-Boot. Only the explicit
`--sd-idblock` profile includes DDR initialization and MiniLoader code.

Use the Linux 7.3.9 SD build with GPIO2_A3 detection, the matching
product ramdisk, a raw Android 17 tablet system, and the private inputs
from the single-core monitor test. Use clang with LLD, ARM binutils,
dtc tools, QEMU, Unicorn, e2fsprogs and util-linux. Choose a new filename
in a private directory outside the checkout.

```sh
python3 -B polaroid/board_sd.py "$TEE_SD_OUT" "$PRODUCT" "$TABLET_RAW" \
    "$STOCK_DTB" "$BOOT" "$RECOVERY" "$PARM" "$SD_SELECTOR" \
    "$RKRAM_WORK" "$PRIVATE/board-diagnostic.raw"
BOARD_SYSTEM="$TABLET_RAW" python3 -B -m unittest discover -s polaroid -p test_board_sd.py
```

Rebuild older Android board kernels with the same non-VM Android
profile of `kernel/build-sd.sh` before using this command. These builds
now set `CONFIG_PANIC_TIMEOUT=0` so that a panic does not schedule another
boot from the inserted card. The default builder checks the embedded
configuration inside zImage and reads `panic_timeout` at `init_IRQ` after
Linux has parsed the loader arguments. It rejects a panic override in
the final device tree. For archived `--alias-qemu` runs only,
the builder also accepts the previous 10-second setting, warns
and skips the zero-timeout assertion for those kernels.

To exercise the kernel independently, supply its build directory.
This runs a broken initramfs on QEMU virt without storage. The positive
reset control passes `panic=1` directly to QEMU. No card is involved.

```sh
SD_ANDROID_BUILD="$TEE_SD_OUT" PYTHONPATH=polaroid \
  python3 -B -m unittest test_probe_panic.PanicTest.test_android_sd
```

With the Android VDPU, TEE and RNG profile, the previous kernel announced
a reboot after 10 seconds and exited QEMU with `-no-reboot`. The updated
kernel reached the same missing-init panic, stayed in QEMU through the
16-second observation and exited on the one-second control. The diskless
USB and panel kernels passed the same checks. In a separate board replay
with one RAM bank and a stored ID block, Linux reported a zero timeout
at IRQ initialization. The 4 GiB DW-MMC replay also verified the value,
observed PL330 transfers for both partitions and reached Android 17
second-stage init. The original backing file remained unchanged.

For the 31,116,288-sector run, use the stored ID block profile with
`--single-bank --alias-qemu "$IRQ_QEMU" --dw-card --dw-dma --dw-sectors 31116288 --dw-data-mib 4096`.
All four pre-IRQ samples read zero. Both the adjacent-capacity control
and the altered data UUID reached partition enumeration and paused
before block mounts. The accepted card reached SELinux setup and
second-stage init with read-only system and writable metadata.
All sectors in the backing image matched after the run. The emulator
supplies the interrupt controller, timer and storage model.

This setting does not prevent power loss, an external watchdog reset,
a firmware reset or an explicit Android reboot. It does not establish
a recovery route.

For the second diagnostic profile add `--selector-record` and choose a
different private output name. After confirming that the loader area
is blank, the builder stores a four-sector normal-mode test record at
LBA 64 and checks that the remaining space up to PARM is still zero.
The record has no executable loader. Both the linked and the relocated
ARM controller callbacks now read the record and PARM from the same
file as the boot slot. A missing, truncated, update or modified record
fails this profile. The parameter window must match its initial read.

For a third private profile add both `--selector-record` and
`--store-uboot "$RKBIN_INPUTS"` to the build command with a new output
name. The input directory must contain the pinned MiniLoader used for
the storage test above. The builder requires a blank U-Boot extent,
then stores and reads back the four matching local copies at LBA 16384
through 24575. Keep this image private. It contains factory binaries.

On this file the simulated MiniLoader reader recovered each U-Boot
copy in turn and exhausted its scan with four unreadable copies.
The first normal read supplied the bytes for a separate virtual OP-TEE
reset after an exact match against the pinned factory payload. These
are separate CPU runs. Only the Unicorn run continues directly from
MiniLoader into U-Boot. QEMU starts a fresh virtual monitor. Relocated bootrk fetched 17146 kernel sectors, 3104
ramdisk sectors and a 29681-byte board DTB from this same file. The
kernel reached the pre-IRQ checkpoint with the board tree. This run
stopped before Android init. Do not write the file to physical media.

#### One firmware bank and a DT no-map region

Add `--single-bank` to the private board command to use one contiguous
1 GiB DDR record instead of the default two-bank handoff. This matches
the layout produced by the DDR 2.03 model. The builder stores a
`/reserved-memory/optee@68400000` node with a 16 MiB `no-map` range
in the boot resource before packing. It checks the original RAM bank
and reservation after the relocated factory ARM code updates the FDT.

With the normal SD ID block and four stored U-Boot copies, bootrk
loaded a 29737-byte board tree. Linux marked both the 16 MiB test
region and the separate 32 MiB logo range MEMBLOCK_NOMAP after XBC
processing and before IRQ initialization. The final managed count was
940052 KiB. The checker rejects a missing region, an ordinary mapped
range or overlapping Linux reservations. This keeps those pages out
of normal Linux mapping. It does not configure the memory controller,
prevent DMA access, install OP-TEE or prove hardware isolation.

Combining `--single-bank` with `--store-uboot` checks two paths to Linux.
One starts U-Boot through virtual OP-TEE. The other keeps the first
successful MiniLoader transfer in the same Unicorn CPU through clock
setup, relocation to 0x65949000 and the modeled bootrk sequence. It
preserves the MiniLoader memory at 0x63000000 through 0x632fffff during
relocation. The harness still supplies the DDR record and ROM ID,
models peripherals and calls selected firmware routines directly.
The two runs must agree on R0–R2, LR, kernel entry, initrd base and every
byte of the final DTB before QEMU decompresses the kernel once.
The final DTB matched across all 32896 bytes. The last-copy regression
also covers failed eMMC initialization, three failed U-Boot reads and
a second synthetic ROM ID through relocation.

#### Check IRQ delivery with the board DTB

For a private emulator build, use a fresh
[QEMU 10.2.1 source archive](https://download.qemu.org/qemu-10.2.1.tar.xz).
The commands below assume a C toolchain, Python, Ninja, pkg-config,
GLib, zlib and libfdt development files. Keep this build outside the
repository. Set `PORT` to the absolute path of this checkout before
changing directories.

```sh
echo 'a3717477d8e2c84d630bfffbc20f6cd3293eb45aa1e6dac6d0cc27689991c9e1  qemu-10.2.1.tar.xz' | sha256sum -c -
tar xf qemu-10.2.1.tar.xz
cd qemu-10.2.1
patch -p1 < "$PORT/polaroid/qemu-10.2.1-gic.patch"
printf 'CONFIG_%s=y\n' ARM_VIRT CXL PXB CXL_MEM_DEVICE PCIE_PORT GENERIC_LOADER SD PL330 VIRTIO_RNG >> configs/devices/arm-softmmu/default.mak
mkdir build && cd build
../configure --target-list=arm-softmmu --without-default-features \
  --without-default-devices --enable-tcg --enable-fdt=system \
  --disable-download --disable-debug-info --disable-tools --disable-docs \
  --disable-guest-agent --disable-user --disable-werror
ninja -j4 qemu-system-arm
IRQ_QEMU="$PWD/qemu-system-arm"
```

Append `--alias-qemu "$IRQ_QEMU"` to the board command above. Keep
the regular QEMU binary on PATH for the OP-TEE reset. The extra build
is only used for the two Linux runs. Both receive the same board DTB,
ramdisk and kernel. The second run exposes the first 4 KiB of the
virtual GICv2 distributor and CPU interface at 0x10139000 and 0x1013a000.
This overlays part of the virtual PCI window. Use it only for this
diagnostic. Neither run changes the card's register descriptions.

For `board_sd.py --dw-card`, rebuild the patched emulator before
running the updated harness. The regular board tree keeps both timer
nodes. The second run now supplies the free-running 32-bit downcounter
at 0x20044020, with a 24 MHz clock derived from QEMU virtual time.
Linux writes 0xffffffff and 0 to the two load registers, enables the
counter, then reads the low word at offset 8. This limited model does
not supply timer interrupts. It is inactive for the stock 3.10 profile
and for boots without a DW card.

An older emulator delivered a physical ARM timer tick while two
sched_clock calls before do_initcalls both returned 7525833 ns.
A later sampling run repeatedly stopped in rk_timer_sched_read while
a boot animation Binder thread accumulated kernel time. Do not infer
scheduler progress from jiffies or a bootanim PID. With timer1 mapped,
the same pre-initcalls check returned 373028872 and 373239455 ns.
The harness now rejects a stationary or backward clock at that point.
The test does not check physical oscillator accuracy or later scheduling.
Exercise the register callbacks, including the wrap at about 179 seconds,
with `python3 -B -m unittest discover -s polaroid -p test_dw_clock.py`.

Both runs use two emulated GIC CPU interfaces. The DTB exposes only CPU0
and the kernel command line keeps the secondary offline. With a single
interface the CPU mask was zero and the check rejected the run. The
unmapped control reported 1020 IDs and mask 0xff. With aliases Linux
reported 288 IDs and mask 0x01. The 24 MHz ARM counter advanced, the
physical timer PPI 14 reached hardware ID 30 and Linux IRQ 26, and one
240000-cycle interval incremented CPU0 jiffies exactly once. This does
not test a physical GIC, the Rockchip timer block or Android init.

The aliased guest continues to PID 1. Check the command line during
early parameter parsing because Linux frees its original buffer with
the init sections. The test verifies both CPIO extents, successful
unpacking of the external archive, a single online CPU, execution of
`/init` and the read-only proc and sysfs mounts. Without either SD option the backing file serves only the firmware
model and Linux sees no emulated RK3126 SD host. The guard completed 100 successful nanosleeps of 100 ms,
unmounted sysfs and paused without mounting any block device, starting
`/init.android` or requesting a reboot. Unexpected mount, exec, reboot,
early unmount or extra wait stops the test. This is the missing-card
case, separate from the positive Android run with a virtual PCI SD host.

#### Isolated microSD host with no media

Rebuild the patched QEMU above from clean sources and add `--empty-slot`
alongside `--alias-qemu "$IRQ_QEMU"`. This adds two register windows
to the second run only. Neither has a backing device or access to the
host's storage. No new devices are added to the DTB.

* With the GIC aliases alone, Linux read 0xffffffff as the GPIO version
  and deferred 10214000.mmc because supplier 20084000.gpio was unavailable.
* In the GPIO-only diagnostic, a zero-initialized GPIO v1 page with
  GPIO2_A3 high (absent, active low) let the Rockchip driver probe.
  The unmapped controller timed out resetting all three blocks and
  returned -ENODEV. This is a simulator result.
* With both windows active, the synthetic DesignWare 2.40a controller
  completed reset. Linux reported PIO, a 32-bit interface, 256 FIFO
  entries, logical IRQ 38 in this run and GPIO card detection. The driver returned success
  and the MMC core ran mmc_rescan. The only active host was mmc0.
  PID 1 still waited for media and paused. The test checks the kernel log
  before exec and rejects reset errors, unexpected hosts and block media.

The controller version, clock rate and IRQ number are simulated.
GPIO edge interrupts, DMA and physical transfers remain untested.

#### Check Linux SD pin selection and power

Rebuild QEMU 10.2.1 with the current GIC patch. For a single-core DW
Linux guest, set `MID4X10_SD_MUX=1` in the QEMU environment. The feature
is off by default. This is a Linux handoff test only. The stock loader
uses different power sequencing. Older emulators ignore the variable.

The model maps GPIO1_B and GPIO1_C at 0x200080bc and 0x200080c0 with
upper-half write masks. The synthetic initial state leaves B6 on function
1, puts UART2 on C2/C3 and starts the other pins as GPIO. Commands time
out without PWREN bit 0, CLKENA bit 0, CLK or CMD routing. Data commands
also need DAT0 in one-bit mode or DAT0 through DAT3 in four-bit mode.
Clock updates remain possible before enabling the bus. The model
does not infer voltage from B6 or simulate the power rail.

To check the binary directly, set `DW_MUX_QEMU` to its absolute path.
The qtest uses a paused CPU with an empty slot and with a disposable
sparse 4 GiB card. On the old DW model, GPIO2_EXT_PORT at 0x20084050
reported bit 10 low in both cases. This represented a held KEY_POWER
on the active-low GPIO2_B2 input. The corrected model leaves bit 10
high while bit 3 (card detect) follows media presence. The test checks
both mux modes with a card and checks CMD0 separately. It does not
simulate button edges or prove physical wakeup.

On a separate boot with that binary, mux checks, a card and dummy_hcd,
`dumpsys -t 90 input` after BatteryService listed both gpio-keys and
adc-keys in the input reader with zero keys down. This is a snapshot
of Android input state, not evidence of delivery of either edge.

For an active press, enable `MID4X10_POWER_KEY=1` only in the DW QEMU
process with the GIC alias and card or empty slot. The regular monitor
clears inherited values. This redirects the 100 ms QMP power button
from PL061 to GPIO2_B2 and models the v1 level interrupt for that pin
only. Leave virtio-mmio transport 22 unused because it shares SPI 38.
The register test checks the mask, raw status, EOI, both polarity
changes and GIC pending bit. No OS or disk is needed for this part.

For the separate Android capture use a disposable SD guest only.
In that copy add `input` to the console service groups in
`/system/etc/init/hw/init.rc` before building the image. Keep the shell
UID and SELinux policy. The stock console groups yielded permission
denied on both event nodes. Give QEMU a private Unix QMP socket and
run the following line on the guest serial console.

```sh
echo MID4X10-key-ready; timeout 60 getevent -lt -c 4 && echo MID4X10-key-end
```

After the ready line and gpio-keys device announcement, negotiate
qmp_capabilities and issue system_powerdown once on that VM socket.
Replay the captured serial output together with the register test.

```sh
DW_KEY_QEMU="$IRQ_QEMU" DW_KEY_LOG="$PRIVATE/normal.log" PYTHONPATH=polaroid \
  python3 -B -m unittest test_dw_irq.DwIrqTest.test_power_key_bank_irq \
    test_power_key.DwPowerKeyTest
```

In the ARMv7 SD guest with OP-TEE the gpio-keys device reported
KEY_POWER DOWN at 157.544368 s and UP at 157.644659 s, each followed
by SYN_REPORT. This tests evdev delivery. Framework sleep, resume and
physical switch behavior remain unverified.

To check the Linux writes, add the following argument to QEMU for
each of the four negative SD guard cases, substituting the case name
from the parent directory of its secure.log. Use a private trace directory.
The cases are wrong-medium, wrong-uuid, wrong-card and short-data.

```sh
-trace "enable=memory_region_ops_write,file=$DW_MUX_TRACES/$case.trace"
```

```sh
DW_MUX_QEMU="$IRQ_QEMU" DW_MUX_TRACES="$PRIVATE/traces" PYTHONPATH=polaroid \
  python3 -B -m unittest test_dw_irq.DwIrqTest.test_command_gate \
    test_dw_irq.DwIrqTest.test_sd_linux_handoff
```

The four traces reached the first CMD18 with B6 preserved, four-bit
mode active and UART2 replaced by SD data pins. All four malformed
media tests still rejected the inputs. The valid guest reported 400 kHz
then 37.125 MHz, recognized SDHC, accepted the slot and entered Android
second-stage init. These are simulated rates.

#### Android first stage through the DesignWare SD host

Use the revised patch on a clean source tree and include CONFIG_SD
as shown above. Add `--alias-qemu "$IRQ_QEMU" --dw-card` to the private
board command. Do not combine with `--empty-slot`. The tested profile
also used `--single-bank --selector-record --store-uboot "$RKBIN_INPUTS"`
and `--sd-idblock "$RKDEV_SRC" "$MINI_LOADER"`. Choose a fresh private
output for every run.

The second guest connects the 4 GiB file to a QEMU SD card with
`snapshot=on`. The GPIO2_A3 input goes low. The DesignWare model at
0x10214000 translates commands to the QEMU SD bus, delivers SPI 14
and transfers FIFO words in PIO mode. It handles the long CID and CSD
responses, multiblock reads and writes and explicit CMD12 stops. No
PCI SDHCI device is attached. The full backing file SHA-256 matched
before and after the test. The snapshot is discarded on exit.

Linux enumerated mmc0 and all four GPT partitions. The PID 1 guard
verified the card, partition geometry and boot UUID before exec.
Android init ran in Thumb user mode, mounted eight early filesystems,
identified the same card under 10214000.mmc by partition UUID, then
mounted mmcblk0p4 at /metadata read-write and mmcblk0p2 at /system
read-only. The debugger verified both successful execs of
/system/bin/init with selinux_setup and second_stage. The default
`--dw-card` observation ends at that handoff.

To exercise external DMA, build the board emulator with CONFIG_PL330
and add `--dw-dma` alongside `--dw-card` in the LVDS command below.
Keep the default PIO run as a separate control. The DMA profile sets
the DesignWare HCON interface field to 1. Linux 7.3.9 uses the rx-tx
DMA binding from the existing board tree. During each of the two ext4
mounts the observer requires dw_mci_edmac_start_dma, pl330_irq_handler
and dw_mci_dmac_complete_dma, in order, with the same nonzero host
pointer on submission and completion. It rejects a PIO fallback.

The one-core Android 17 diagnostic passed both mount traces, the DRM
check and both execs of /system/bin/init. The 4 GiB backing digest
remained unchanged. This covers a DMA transfer per mount in the model.
It does not establish that all I/O used DMA or that the physical
controller has this HCON value. The later desktop runs using PIO are
separate. No secure monitor service or hardware entropy is required for
this first-stage observation.

Add `--dw-services` for the longer test. It currently fails and leaves
no output image. Android mounted mmcblk0p3 at /data and started logd
and servicemanager. The conditioner timed out after prng_seeder opened
/dev/hw_random. Two distinct keystore2 processes received SIGABRT
while the system waited for android.security.maintenance. This path
does not inject the virtual KeyMint used by the separate PCI SD guest.

#### Rockchip DRM on the private SD image

Rebuild the alias emulator from clean QEMU 10.2.1 with the current
qemu-10.2.1-gic.patch. Use the Android SD kernel with the Polaroid
[display patches](kernel/README.md#isolated-polaroid-display-build)
including mid4x10-phy-power.patch. The default tree keeps the display
off. The opt-in variant below changes only a private copy after the
SD routing and memory checks. Keep this diagnostic file off hardware.

```sh
# Stage the image on the destination filesystem for the final hard link.
export TMPDIR="$PRIVATE"
python3 -B polaroid/board_sd.py --lvds --dw-card --alias-qemu "$IRQ_QEMU" \
    --single-bank --selector-record --store-uboot "$RKBIN_INPUTS" \
    --sd-idblock "$RKDEV_SRC" "$MINI_LOADER" \
    "$RNG_SD_OUT" "$PRODUCT" "$TABLET_RAW" "$STOCK_DTB" "$BOOT" \
    "$RECOVERY" "$PARM" "$SD_SELECTOR" "$RKRAM_WORK" "$PRIVATE/lvds-test.raw"
PANEL_BUILD="$RNG_SD_OUT" STOCK_DTB="$STOCK_DTB" PYTHONPATH=polaroid \
    python3 -B -m unittest test_sd_panel
```

For the combined board check, append
`--dw-dma --dw-sectors 31116288 --dw-data-mib 4096` to this LVDS command.
With the zero-timeout Android kernel and all three display fixes, the
two invalid cards paused before mounts. The accepted card reached
Rockchip DRM minor 0 with the VOP and LVDS bound. The observer saw
PL330 and DW DMA completion on metadata and system, then Android 17
SELinux setup and second-stage init. The backing image was unchanged.
All four IRQ initialization samples had panic_timeout zero. This check
stops before Android selects a display mode. See the separate
[diskless panel test](kernel/README.md#optional-diskless-lvds-indicator)
for the simulated register and pixel checks.

**First-stage radio drivers on the SD image.** Add `--dw-radio "$RADIO_PRIVATE"`
to the combined DW card command above. Use the
[private firmware and module layout](android/README.md#rtl8723bs-first-stage-modules-and-firmware)
and the [combined radio kernel build](kernel/README.md#combined-wi-fi-and-bluetooth-sd-build).
Pass its output directly to board_sd.py. Keep the same output for
`check_wifi_sd.py --h5 --rejoin` after packing to verify both drivers
in the card image. Use `--disconnect` instead of `--rejoin` for the
seven-patch Wi-Fi profile. Omit both flags for earlier images.
The packer strips debug information from in-memory module
copies with llvm-objcopy. It checks module metadata, not patch provenance.
Keep this diagnostic image private. It sets `printk.devkmsg=on` because
the default burst limit hid the later module and boot UUID messages.

In QEMU the boot slot used 11,321,344 of 12,582,912 bytes. Both the
wrong capacity and wrong data UUID stopped boot before mounting.
With the matching card, init loaded all six drivers and dependencies
in order before confirming the boot partition and reaching second stage.
We compared 13 ramdisk files with the prepared inputs and reran the ARM
association, join, scan, probe, resume and address tests on the extracted
r8723bs.ko.
The loader handoff keeps radio SDIO and UART disabled. Unlike the
synthetic radio test, this run loads no test module and proves neither
firmware requests nor a working wireless link.

**Board Silead payload.** With the combined `--radio-touch` build in
`kernel/README.md`, skip manual patching below. Extract the private
firmware once. Add `--dw-silead "$touch_dir/midb147pce51.fw"` to the
`--dw-card --dw-radio "$RADIO_PRIVATE"` LVDS diagnostic. This checks the
disabled I2C node at Linux entry and requires one first-stage Silead
module load before SD UUID discovery. It does not bind the physical
controller. Its ID, power sequence and coordinate mapping need hardware
verification. Use a separate output with `--dw-touch` in place of
`--dw-silead` to exercise the driver on a virtual bus.

**AXP192 battery monitor in the combined SD image.** Add `--dw-power`
to the `--dw-radio` command above. This loads the board monitor before
the radio modules. The physical PMIC, I2C0 and monitor nodes stay disabled.
To reproduce the ramdisk on readback add `--power` to `check_wifi_sd.py`,
retaining `--h5` and `--silead` when testing the combined image.

To exercise the same monitor on a virtual AXP192, build a separate test
bus against the same Android kernel. Keep the original module output.

```sh
pmic_out=$(mktemp -d "$PRIVATE/pmic.XXXXXX")
make -C "$RNG_SD_OUT" ARCH=arm LLVM=1 M="$PWD/polaroid/kernel/axp192" \
    MO="$pmic_out" MID4X10_TEST=1 modules
```

For this disposable run replace `--dw-silead` with `--dw-touch`, keep its
firmware argument and append `--dw-pmic-test "$pmic_out/mid4x10_bus_test.ko"`.
Keep `--dw-power` and `--dw-radio`. Only the test monitor is redirected to
the virtual supplier. The radio GPIO provider still points to the disabled
physical PMIC. With no simulated IRQ, the Linux MFD and monitor must
read the voltage and both current channels without PMIC writes between
first-stage init and boot partition discovery. The separate IRQ test in
`ram/pmic_smoke.py` expects MFD interrupt mask and status writes.
The combined test stops before Health or BatteryService reads the supplies.

**Follow the monitor into Android Health.** Use the same disposable
PMIC test command with the userdebug ARMv7 VM system image containing
software KeyMint and Gatekeeper. Add these arguments for the charging
case, then rerun with `discharge` instead of `charge`. Keep the rebuilt
bus module and board monitor identical in both runs. Leave
`--dw-vm-graphics` off.

```sh
--dw-services --dw-jitter "$AOSP" "$lab/jent" --dw-vm-keystore --dw-vm-health charge
```

The two boots use separate starting conditions. The second sets
`discharge=1` on the virtual bus module only. The real board monitor
reads the emulated registers through the Linux AXP192 MFD. The VM test
checks 24 overlapping kernel snapshots at five-second intervals after
second-stage init. The shorter 12-sample keystore trial ended before
Health started. Look for one service PID, its IHealth VINTF query and
the matching healthd reading together in one snapshot. On ARM Linux
7.3.9 the record IDs occupy the low 30 bits of the word before each
text block. Order by ID distance because the ring can wrap between
the launch and the query. Repeated snapshots of one reading do not
establish periodic updates.

| Virtual AXP192 input | Expected level | Voltage | Current | AC and USB |
| --- | ---: | ---: | ---: | --- |
| Charging | 97% | 4127 mV | +434 mA | Both online |
| Discharging | 56% | 3850 mV | −251 mA | Both offline |

For a live unplug and reconnect test, rebuild the virtual bus module
and use `--dw-vm-health cycle` with the same arguments. This sets
`cycle=1` on the QEMU bus only. The first userspace discharge-current
read outside init and ueventd arms the trial. Its process ID must match
the Health service. The next input-status read at least ten guest seconds
later switches the emulated inputs to battery power. After at least
another fifteen seconds an input-status read restores external power.
No host USB device is involved. The simulator does not notify Android
directly or override BatteryService. The board monitor polls every
five seconds.

The cycle check uses 30 samples. It requires the initial Health lookup
and reading together, then a new matching report after each input change.
Repeated snapshots of a single printk record count only once.
Replay private 128 KiB kernel ring captures (each sample prefixed with
one zero byte) with `DW_PMIC_HEALTH_LOG`, `DW_PMIC_DISCHARGE_LOG` and
`DW_PMIC_CYCLE_LOG` set when running `test_sd_health.py`.
Do not publish the captures. These tests cover Health HAL reporting.
BatteryService, the status bar and charging hardware need separate checks.

**Disposable Silead integration test.** Before building the Android SD
kernel above, apply the four driver patches to a fresh private Linux
7.3.9 tree with the LVDS fixes. Keep the firmware outside the repository.

```sh
for change in resume frames power-word read-word; do
    git -C "$LINUX" apply --unidiff-zero \
        "$PWD/polaroid/kernel/mid4x10-silead-$change.patch" || exit 1
done
touch_dir=$(mktemp -d "$PRIVATE/touch.XXXXXX")
python3 -B polaroid/extract_touch.py "$STOCK_DTB" "$BOOT" "$RECOVERY" "$touch_dir"
```

Append `--dw-touch "$touch_dir/midb147pce51.fw" --dw-dma` to the LVDS
command. The default 4 GiB guest and the larger variant with
`--dw-sectors 31116288 --dw-data-mib 4096` both reached second-stage init.
Use a fresh output name even though the packer discards this VM image.
Only this disposable test and the existing VM render option add the
dummy-virt compatible string to the LVDS tree. Physical I2C touch stays
disabled. The fixture checks firmware retained and reloaded, masks the
IRQ on a reset error and checks recovery on the next resume. The driver
must issue five four-byte power writes across these callbacks. This
exercises driver callbacks during module load, without system sleep or
touch injection. A 4 GiB control with the original Linux Silead module
stopped at kernel panic before the mount checks completed.

The packer enables the VOP, its IOMMU, display subsystem, LVDS, PHY,
panel, fixed regulator, PWM0 and backlight. It rechecks their links
after the firmware handoff. The 32 MiB logo reservation and 16 MiB
trust reservation remain no-map. eMMC is absent. GPU, video codec,
HDMI and DSI remain disabled. The two simulated boot paths delivered
identical Linux inputs with the original 1 GiB memory bank.

The previous emulator stalled in rockchip_pd_power polling a power
status of 0xffffffff. Modeling the VIO handshake let Linux proceed,
but the VOP IOMMU failed its directory register reset test and GPIO0
reported an invalid version. Only the LVDS guest now supplies the
PMU handshake, MMU directory, paging, reset and stall registers and
memory-backed GPIO0, VOP, PWM and PHY windows. The VIO domain starts
off. This model does not translate DMA, simulate panel voltages or
render pixels.

With these registers the ARM kernel added the VOP to an IOMMU group,
bound VOP and LVDS and initialized Rockchip DRM on minor 0. Both
planes warned about missing alpha blend mode configuration. The
guest mounted system and metadata, passed selinux_setup and executed
second_stage. The 4 GiB backing file remained unchanged. This test
ends before Android composition. The bootloader framebuffer lifetime,
translated scanout and panel sequencing still need hardware tests.

For Android display discovery, rebuild QEMU with the current
qemu-10.2.1-gic.patch. Use the kernel built with the panel drivers
above and prepare the [two private graphics builds](android/README.md#rockchip-lvds-in-the-arm-guest).
Append these arguments to the shared monitor test with KeyMint,
`--dw-jitter` and `--check-all-uprobes` described below.

```sh
--dw-lvds --dw-lvds-mesa "$lab/lvds-mesa/mesa-package" \
  --dw-lvds-gralloc "$lab/lvds-alloc/libminigbm_gralloc.so"
```

The runner validates the panel tree after the loader fixups, checks
the four SD rejection cases, waits for SurfaceFlinger through Binder
and reads both display dumps. The test requires the composer PID
to attach LVDS-1 as primary and the same internal display to be on at
1024×600, 55.80 Hz. Replay a saved private console with LVDS_GUEST_LOG
and test_sd_panel.SdPanelTest.test_private_android_panel.

In the control run with the product EGL libraries, initialization
failed and SurfaceFlinger crashed in libEGL. With only the software
Mesa override, the composer lacked DRM master and created a headless
1024×768 display. With both overrides the composer attached LVDS-1
but the original register-only VOP timed out waiting for vblank.
The timing model uses the programmed horizontal and vertical totals,
the panel's fixed 39.6 MHz pixel clock and SPI 9. The frame timer
runs in virtual time while frame interrupts are enabled outside
standby. Writing the clear bits acknowledges the pending sources.
The next run passed the panel and jitter checks without the vblank
warning. SELinux denied the composer read access to bl_power, and
HWC logged missing display bounds during initialization. This test
cannot validate DMA, pixel content or physical backlight.

With the [PWM backlight policy](android/README.md#pwm-backlight-policy)
and updated vendor ueventd.rc, add `--dw-backlight` to the above flags.
The test requires the same composer PID to report the 255 maximum and
hardware encoding and to associate the backlight with display 0.
The test image used a private copy with the new vendor CIL rules,
a linked binary policy and both ueventd entries. The old policy
failed the association check. The new one passed with powered=no
at discovery and SurfaceFlinger powerMode=On later. Neither value
proves brightness writes or light output. The display bounds warning
and unrelated SELinux denials for discard_max_bytes, stat and uevent
remain. The VM test stops before boot completion.

#### Two virtual CPUs with the shared DW monitor and LVDS

In the single-bank DW LVDS command replace `--boot-cpu-only` with
`--qemu-dual` and use the [two-core monitor build](kernel/README.md#android-sd-kernel-with-the-op-tee-client-built-in)
as the first argument of `--qemu-monitor`. Keep the stored selector,
U-Boot, relocated entry, shared monitor and SD guard. The card retains
its isolated board CPU and limits. After the ARM resource read, the
in-memory VM tree gets Cortex-A7 CPUs 0 and 1, PSCI over SMC and
`maxcpus=2 nr_cpus=2`. CPU1 stays parked during the reset handoff.
This uses the virtual interrupt controller and debugger. It does not
exercise secondary reset on physical RK3126 hardware.

In a run with the USB fixture and early home request, Linux reported two
CPUs and initialized the OP-TEE driver in all five boots. Only the valid
card reached Android. Init started Zygote and SurfaceFlinger at 123 and
130 guest seconds. This checkpoint does not require desktop completion.
The dual desktop test has no single-core receiver deadline extension.

For replay, save the normal and secure consoles as `guest.log` and
`tee.log` in a private directory. Prefix both names for the negative
cases with `wrong-medium-`, `wrong-uuid-`, `wrong-card-` or `short-data-`.
Run from the repository root with `DW_DUAL_LOGS` set to that directory.

```sh
PYTHONPATH=polaroid python3 -B -m unittest test_shared_monitor.SharedMonitorTransferTest.test_dual_dw_handoff
```

#### Four virtual CPUs with the shared DW monitor and LVDS

In the same guarded single-bank DW LVDS command replace
`--boot-cpu-only` or `--qemu-dual` with `--qemu-quad` and select the
separate `--virt-rkram-quad` build as the first argument of
`--qemu-monitor`. Use a kernel built with `CONFIG_NR_CPUS=4`. Keep
the stored one-CPU device tree unchanged. Only the virtual copy after
the ARM resource read receives four CPU nodes, PSCI over SMC and
`maxcpus=4 nr_cpus=4`. The loader checks both limits again.

On the private finalizer trial image, the shared reset and relocated
bootrk path reached Android init. OP-TEE logged three secondary handoffs
and Linux brought four CPUs online. The four separate rejection runs
used the relocated tree and bootrk registers with the same virtual
monitor profile. Each reached SMP and refused the invalid card or boot
configuration. This verifies the virtual boot path only. Physical RK3126
secondary startup and desktop stability remain unverified.

Save the five pairs with the same filenames as for the dual run and
set `DW_QUAD_LOGS` to that private directory.

```sh
PYTHONPATH=polaroid python3 -B -m unittest test_shared_monitor.SharedMonitorTransferTest.test_quad_dw_handoff
```

#### DW command interrupt ordering in QEMU

Rebuild the private emulator after changing `qemu-10.2.1-gic.patch`.
The original model raised CMD_DONE and RXDR or TXDR together. Linux
7.3.9 handles FIFO requests before CMD_DONE in `dw_mci_interrupt`.
The simulated FIFO can stay ready for the entire transfer. Meanwhile
another CPU can run `dw_mci_cto_timer` and observe a pending command
interrupt. The resulting latency warning alone does not indicate
a failed SD read.

The model now delivers an enabled command completion first. Acknowledging
it recalculates the interrupt level and exposes the pending FIFO request.
Masking CMD_DONE leaves the data interrupt available. Linux timeout values,
the SD guard and the physical device tree are unchanged.

Use the dual DW LVDS run with the USB fixture. Save both consoles as
above. The C test compiles the model from the patch. The replay requires
two CPUs, the guarded Android slot and no DW latency warning through
the first SurfaceFlinger start.

```sh
DW_IRQ_LOGS="$DW_DUAL_LOGS" PYTHONPATH=polaroid python3 -B -m unittest test_dw_irq
```

Through the first SurfaceFlinger PID announcement two controls had
121 and 273 such warnings. Changing host affinity alone did not remove
them. The rebuilt guest passed the same five handoffs, the SD slot
checks and the replay with zero warnings up to that point. Zygote and
SurfaceFlinger started at 235.5 and 244.7 guest seconds. These timings
were slower than both controls on different host CPUs. This is an IRQ
ordering result, not a throughput improvement. A separate single-thread
TCG control timed out in the first negative boot and is excluded.

#### Android framework brightness test on LVDS

For a separate test through DisplayManager append `--dw-brightness`
to the `--dw-backlight` command. Use the original HWC or the corrected
HWC **without** the VM probe. Use a matching OUT/target/product/mid4x10
product, including OUT/host and OUT/soong inputs for the 21 APEX APKs.
The launcher adds the preoptimized artifacts to the disposable image.
It leaves the Android watchdog timeout unchanged. The emulated primary
node needs the boot animation permissions from the VM profile. Keep those
out of the hardware policy.

The userdebug console waits for both sys.boot_completed=1 and
mBootCompleted=true in dumpsys power. Only on the disposable VM, it
sets the screen timeout to ten minutes, sends WAKEUP and requires
mScreenState=ON. The host allows 2700 seconds for this test. The
launcher requires a power readiness marker before the first request.
The console asks Android for linear brightness 0.25, 0.75 and 0.5.
The checker requires both
the corresponding framework readback and a matching final PWM0 write
for each request. The final write must precede the next request or
the end of the sweep. It may follow the framework readback. In one
LVDS boot the console reported 0.5 before PWM0 reached 924 ticks,
then the display dump confirmed an ON screen at 0.5. A later change
within that step to a different duty fails the check. Writes outside
the step cannot satisfy it. QEMU stderr joins the normal console only for this
test. Replay it with `python3 -B polaroid/check_pwm.py normal.log`.
Standalone replay accepts old logs without the readiness marker.
Both checks reject a boot override reported in the display dump.
A timeout, framework restart or missing duty transition is a failure.
The regular `--dw-backlight` stop at discovery remains available.

Waiting only for the display and power Binder services led to
CONTROL_DISPLAY_BRIGHTNESS permission failures before package readiness.
With a later check but without the preoptimized artifacts, the watchdog
killed system_server after 63 seconds blocked in first-boot dexopt.
An earlier run with incorrect PLL divisors also hit the watchdog in
HandlerThread.getLooper while SdkDexVerifier constructed its injector.
This stack alone does not identify a deadlock or its cause. Neither
control validates the Android brightness slider.

With the default timeouts and preoptimized artifacts, ART selected
all 21 expected ODEX files and skipped all 97 first-boot results with
zero dex2oat time. The watchdog still reported a 63-second main
thread block. The test stopped at the kill message before capturing
the stack, so the cause is unknown. The runner now waits for the
diagnostic footer or service death. Either outcome fails the sweep.
Replay just the ART and LVDS evidence with
`LVDS_PREOPT_LOG=/path/to/normal.log python3 -B -m unittest discover -s polaroid -p test_preopt.py`.

To test animation load separately, add `--qemu-low-rate` to the
brightness test with VM Mesa. This reuses the 192×32 indicator on
the disposable system image. Playback must be logged by the actual
bootanim PID. Leave out `--dw-vm-runtime` for standard timeouts.

To distinguish a slow emulated CPU from an early crash, repeat the
brightness test with `--dw-vm-runtime`. This opts into the existing
VM profile on the disposable SD copy only. It sets
`ro.hw_timeout_multiplier=50`, skips shader cache priming and uses
notrim for metadata and data. Android applies the multiplier to
standard Watchdog checkers. This is a separate diagnostic and changes
more than one variable. Keep the default run as a control.

With the VM runtime profile, Android reached boot_progress_ams_ready
and returned all three requested settings during startup. The panel
was ON but dumpsys display showed mBrightnessReason=override(boot)
and mScreenBrightness=0.39763778, matching the unchanged 735 active
ticks. PowerManagerService holds the default brightness until
PHASE_BOOT_COMPLETED. An ON display alone starts the test too early.

Replay the boot handoff separately with
`python3 -B polaroid/check_pwm.py --handoff normal.log`. With the old
default 102 the duty changed from 931 to 735 before AMS readiness.
With 129 it stayed at 931 through the screen transition and AMS
readiness. After power boot completion, both runs passed the three
requests on replay. The first request briefly produced 458 ticks and
settled at 465. BrightnessSynchronizer maps a float to 1..255 with
Math.round, so 0.25 can return as 64/254 (0.2519685) and 0.75 as
191/254 (0.7519685). The checker accepts only the requested value or
its exact synchronized representation and requires the duty for the
actual readback. The final duties were 465, 1390 and 924. A kernel
message interrupted one start marker. Replay handles this specific
timestamped suffix on the start marker or a numeric result. No physical panel measurements were made.

A dual CPU run with USB passed both Launcher3 focus checks, boot completion
and the LVDS present check. Eight seconds after requesting 0.5 the setting
was correct but the ON display still reported 0.7519685. PWM0 reached 924
ticks after the end marker. Replay this negative control from polaroid with
`DW_DELAYED_PWM_LOGS=/private/run python3 -B -m unittest test_monitor_slot.SlotTest.test_delayed_pwm_after_focused_desktop`
using guest.log and tee.log. The sweep now checks the setting and the ON
display's applied level after eight seconds and retries up to three times
with three seconds between attempts. Dump execution adds to that time.
The loop allows up to 30 attempts after sys.boot_completed becomes 1,
with at most 12 failed probes. A single-core video trial stopped before
launch after 12 dumps contained both mBootCompleted=true and
mBootCompleted=false. PowerManagerService prints the first field under
Power Manager State. BatterySaverStateMachine prints another later in
the same dump. The probe now reads the power service section through
mSystemReady=true. It requires exactly one boot flag in that section.
A complete pending response uses only the overall attempt budget.
A missing or duplicate field, partial dump, permission failure or
timeout consumes a failed probe. A stale or failed read cannot advance
to the next level. The independent
PWM check still requires the expected duty inside each request window.

In a second dual-CPU USB trial, both the setting and mScreenBrightness
reported 0.5 before PWM0 reached 924 ticks. DisplayPowerState updates
mActualBacklight before the call that applies it returns. The test now
requires matching mActualBacklight, no pending screen update and no
backlight change in progress. This is a guest-side synchronization check.
Only the independent PWM trace can confirm the duty in QEMU.
Replay the second control from polaroid with
`DW_PENDING_PWM_LOGS=/private/dual python3 -B -m unittest test_monitor_slot.SlotTest.test_late_pwm_despite_matching_screen_level`.
The same run passed both focus checks, USB, lock status and clean WebView
warmup without the shell timeout override.

A later single-CPU run reached the power milestone and reported
0.2519685 and 0.75 with PWM duties 465 and 1390. The final request for
0.5 timed out. A subsequent display dump still showed 0.7519685.
The trace does not establish which component retained that value.
The guest now retries once if the setting reads back as the preceding
step or its synchronized equivalent. It logs MID4X10-reapply, keeps
the same four polls and still requires the final display state and PWM
duty for each step. A fresh run passed all three levels with 465, 1390 and 924 ticks.
The guest did not need the retry, so only shell fixtures exercised
that branch. This run lacked the health HAL lookup in the console
and did not pass the independent health check.

Another single-CPU run exercised the retry. After the 0.75 readback
the guest requested 0.5, logged one `MID4X10-reapply=0.5`, reached
924 ticks and read back 0.5. The matching PWM write must follow
the retry. An extra retry, a retry outside its step or one at the first
level fails validation. The same run passed the simulated Health and
panel checks. Replay this section independently from polaroid with
`DW_PWM_RETRY=/private/guest.log python3 -B -m unittest test_pwm.PwmTest.test_single_retry_after_stale_level`.

One single-CPU run with asset timing enabled passed the full LVDS desktop
test, including both focused Launcher3 samples, all three PWM steps and
the user 0 boot completion callback. The screen enable event occurred at
614243 ms of guest uptime. USB was disabled. A different single-CPU image
with the WebView retry patch passed the initial credential and focus checks
but the original Launcher3 later died. The watchdog reported a ten-second
WindowContext.finalize timeout in ContextImpl.destroy at getSimpleName.
The stack is a sample at timeout and cannot establish where the delay
started. The later process restart invalidates that desktop result.
Replay the successful and negative controls separately from polaroid:

```sh
DW_PHASE_LOGS=/private/phase python3 -B -m unittest test_monitor_slot.SlotTest.test_lvds_complete_phase_run
DW_WEBVIEW_LOGS=/private/restart python3 -B -m unittest test_monitor_slot.SlotTest.test_lvds_timeout_after_focus
```

To exercise the desktop in the same VM, add `--dw-desktop POWER_TEST_KO`
to the extended brightness command. Build the fixture separately:

```sh
cp -r polaroid/kernel/axp192 "$PRIVATE/axp192"
make -C "$LINUX" O="$OUT" M="$PRIVATE/axp192" ARCH=arm LLVM=1 MID4X10_TEST=1 modules
POWER_TEST_KO="$PRIVATE/axp192/mid4x10_power_test.ko"
```

This adds linux,dummy-virt only to the isolated guest tree. The first
standalone ramdisk lacked /lib/modules. After adding parent directories
before the module, healthd reported the simulated 97% and 4127 mV.
BatteryService reported the same values through the Health HAL in
the LVDS guest. A serial shell redraw interrupted the console at the
HAL lookup. Replay splits a timestamped servicemanager record after
terminal backspaces and still checks the exact caller PID and domain.
The full test also requires BatteryService, BOOT_COMPLETED and focused,
drawn Launcher3 windows. Keep this separate from VKMS results. Settings
aborted in SkiaOpenGLPipeline::getFrame without an EGL surface in both
brightness runs. SELinux denied HWUI access to card0. Keep primary
node restrictions in place while investigating the render path.
The no-battery control also recorded a fatal SystemUI RenderThread
failure and a Launcher3 NullPointerException in generateIconShape
at the shadowLayer argument. Starting or binding the launcher process
alone is insufficient. The desktop test now rejects fatal HWUI and
RenderThread failures even if a replacement process draws a window.
The [isolated render experiment](android/README.md#isolated-lvds-render-node-experiment)
booted to LVDS discovery with the Rockchip render node enabled.
After AMS readiness system_server crashed with a NullPointerException
in WebViewZygote.getProcess. The log did not prove a socket timeout.
In the next two tests, PackageManager readiness preceded publication
of the activity Binder service. The shell returned "Can't find service:
activity" in both. The first log captured IOException in
ZygoteProcess.preloadApp while reading the child reply, followed by
the fatal system_server exception. The second showed WebView child
completion, with no evidence of a timeout override. Both ran with the
original framework. These trials cannot measure a timeout change.

For the disposable DW desktop profile the console now checks for
the activity service up to 30 times, one second apart, before setting
the app-zygote timeout to 90000 ms. Replay requires the ZygoteProcess
acknowledgement from the same system_server PID after package manager
readiness and before the WebView child starts. Use
`--dw-stock-preload` to omit the override entirely, including when
testing the [WebView retry patch](android/webview/README.md). Neither
mode changes the physical build.

In the second trial with the render node and corrected Mapper5,
Settings launched FallbackHome in 43742 ms of guest time. Replay with
`LVDS_FALLBACK_LOG=/private/normal.log python3 -B -m unittest test_monitor_slot.SlotTest.test_lvds_fallback_log`
from polaroid with Unicorn installed. It checks display discovery,
the original Settings process binding, matching activity token, top
resume and launch time. This temporary window can appear before
user unlock. Binding Launcher3 for TouchInteractionService separately
does not establish that the launcher was drawn.

In the two LVDS desktop traces, QuickstepLauncher became top-resumed
while the user was unlocked. SystemUI completed its transition from OFF
to LOCKSCREEN around 732 and 941 seconds of guest uptime. UserController
posted BOOT_COMPLETED around 1158 and 1484 seconds respectively. These
are intervals estimated from adjacent kernel messages, not launch times.
The default desktop probe waits for the completion callback before
requesting focus. A delay there can include work by unrelated receivers.

In the second trace, the original system_server finished processing
BOOT_COMPLETED for user 0 between kernel messages at 2550.997 and
2554.998 seconds. The paired normal and secure logs passed
`verify_boot_completed`, the LVDS renderer, animation, battery and PWM
checks. The guest used the 90000 ms WebView preload override. SurfaceFlinger
also reported repeated `NOT_VALIDATED` present failures. The callback
alone cannot confirm a focused desktop or successful frame presentation.
The 2700-second observation expired without the final window dump.
There were 65 rejected presents on display 0 and 65 reports of a
previously validated composition left unpresented. HWC3 can reject a
present after a refresh invalidates validation. The capture does not
identify the refresh source. The [idle refresh experiment](android/README.md#lvds-idle-refresh-experiment)
tests one possible source without bypassing the validation check.

The DW desktop runner starts with 2700 host seconds. On a single CPU, once a minute
after launch it checks for new broadcast processes started and bound
after the user 0 BOOT_COMPLETED dispatch. Both events must match the AMS
server, user, process name and PID. Each new name allows up to 600 seconds
from observation, capped at 5400 seconds total. These processes may serve
other broadcasts. They only affect the observation deadline, never the
pass criteria. Other profiles retain their original deadlines.

Add `--dw-early-home` to the DW desktop command to sample windows twice
in a fresh QEMU snapshot. After the brightness sweep, the runner requires
the init boot property, USER_UNLOCKED from the AMS server and a finished
lockscreen transition. The existing wake command checks for one user
with no credential before requesting a single dismissal. The first
window dump must end before the user boot callback. The second runs
after the callback without another dismissal. Both samples require a
focused, drawn Launcher3 window and a visible status bar. A first sample
alone cannot pass the full test.

Focus preceded drawing in two single-CPU recordings. The first had a
pending StatusBar, the second a pending Launcher3 surface. After the
focus probe and activity start-info, the guest now polls the windows
section up to three times, ten seconds apart. Each retry prints
`MID4X10-draw-wait`. Both windows must report shown and HAS_DRAWN
in the same poll to stop waiting early. After the wait the full dump
still has to pass all original checks. A timeout does not waive them.
Replay from polaroid with the three private guest.log directories.

```sh
DW_DRAW_PENDING_LOGS=/private/launcher DW_WEB_PAGE_LOGS=/private/statusbar \
  DW_PHASE_LOGS=/private/drawn python3 -B -m unittest \
  test_monitor_slot.SlotTest.test_early_draw_recordings
```

The pending Launcher recording subsequently failed again. During the
user 0 broadcast the reference queue watchdog timed out while targeting
HardwareRenderer$DestroyContextRunnable in Launcher3. The original process
died and a new PID appeared. A sample at the early boundary and the full
trace must therefore fail for different reasons. This is separate from
the WindowContext.finalize timeout. Neither observation locates the
underlying delay.

The serial shell sometimes leaves its idle prompt immediately before
a complete logcat event. In the USB guest with the experimental audio
port library, this hid the Launcher3 restart activity record. Replay
accepts one literal user prompt before restart or top-resumed records
and still checks the server and launcher PIDs, component, token, task,
focus and draw state. Both desktop observations then passed. The live
test had already stopped before VIDEO. The audio service restart still
fails continuity in the corrected replay.

To test local muted VP9 playback on this path, stage the private
[WebView probe](android/README.md) with `--video-debug` in the disposable
VM product, then add `--dw-web-video` to the `--dw-early-home` command.
For window verification, build the APK with `--video-window` instead
and run the same command with both `--dw-web-video --dw-web-window`.
Use `python3 polaroid/tee_webvideo.py --window GUEST SECURE` to replay
the saved low-rate logs. The original and window profiles each require
their own APK and matching log sequence.

For a combined run add `--qemu-monitor-usb` to the guest command.
The dummy host, UDC state label and split policy compilation are
VM-only. Replay the two consoles from that same boot with

```sh
python3 -B polaroid/tee_webvideo.py --window --usb --audio-continuity GUEST SECURE
```

The optional USB check requires a single ADB bind and enumeration,
the manager's applied, connected and configured flags and a running
daemon with authorization enabled before the final desktop boundary.
It also rejects unexpected new FunctionFS setup attempts during video.
The audio check requires the original core HAL, effects HAL and
audioserver processes throughout the log, including after desktop
startup. It rejects audio Binder TimeCheck timeouts. Neither option
changes the original video-only replay. MidVideoDiag contains fixed
page events and numeric player state, which cannot replace frame samples.

The earlier dual-core Canvas log passed with `--audio-continuity`.
In a single-core PixelCopy trial after WebView provider startup, the
5 s TimeCheck for `IAudioPolicyService::listAudioPorts` expired at
5015.9 ms. The captured stack was converting a device descriptor to
an audio port. Audioserver received SIGABRT and init restarted the
audio services before the first Canvas frame. The audio check rejected
this log. This observation does not establish a hardware stall or
prove that WebView caused the restart. The clip is muted.

In a separate single-core trial with dummy_hcd the High Speed device
enumerated at 119.27 s. USB state, audio continuity, the PWM sweep,
both desktop checks and LVDS presentation passed through the final
window sample. After WebView reported its provider, listAudioPorts
hit the same 5000 ms deadline at 5041.77 ms. The TimeCheck call stack
was empty. The matching audioserver thread received SIGABRT and the
combined replay rejected the run with the audio continuity flag.
Canvas then reached FRAME_FIRST, but all 49 PixelCopy comparisons
failed despite focus and zero copy errors. No sample was uniform.
The paused clip timed out before playback resumed.


This option sets the initial guest timeout to 4500 seconds. A dual-core
trial reached the final focused desktop and logged MidWebVideo START,
but the host deadline expired during WebView startup. The monitor now
reserves up to 900 seconds from the first verified video request if
the existing deadline would be earlier. The original hard limit of
twice the initial timeout still applies. Retries and log traffic cannot
renew this allowance. Guest timeouts and frame checks are unchanged.

After the final focused home sample it checks enforcing mode and requests one
VIDEO activity for user 0. The secondary logcat reader must include the
buffered UserController callback from the same system_server, the shell
trigger, activity creation, process start and main-thread Canvas events.
Missing evidence fails the check. The original desktop checks remain
mandatory. The single-core DW guest completed user 0 delivery and both
focused desktop samples. The muted WebView video reported the first and
last expected Canvas frames, time advancement and end of playback.
Between provider startup and the recorded Canvas result, DRM HWC logged
a fence timeout (errno 62), two EBUSY commits and a failed LVDS-1
composition. SurfaceFlinger reported BAD_DISPLAY on display 0.
The previous check only caught NOT_VALIDATED and unpresented validations.
The corrected gate rejects any display 0 present failure. The overall
run therefore fails even though the Canvas test passes. It cannot verify
Chrome, YouTube, network streaming, audibility or sustained frame rate.

From polaroid, replay with DW_VIDEO_BUSY_LOGS pointing to the private
guest.log and tee.log directory and run
`python3 -B -m unittest test_monitor_slot.SlotTest.test_video_canvas_despite_busy_display`.

For saved DW runs with stock preload settings, check both private logs
from the same guest. This includes the SD boot, screen, brightness,
user 0, early and final desktop, WebView sequence and display errors.

```sh
python3 -B polaroid/tee_webvideo.py "$run/guest.log" "$run/tee.log"
```

A second single-core guest with a diagnostic 60-second finalizer timeout
passed the combined replay with no observed rejection. The live checker
had failed on a USB message adjacent to a window marker. The corrected
reader accepted the same saved bytes. The START to PASS log interval was
389 seconds in guest time, including WebView initialization. The final
Canvas events were logged together. They cannot measure playback speed
or frame timing. The experimental finalizer limit is absent from the
tablet product.

A two-core repeat with the original 500 ms DRM fence waits and default
ART finalizer timeout passed live and in replay. Use the two-core monitor
and replace --boot-cpu-only with --qemu-dual. The trace confirmed user 0,
both focused home samples, the PWM sweep and muted VP9 Canvas playback.
One sync_wait timed out before the brightness sweep. There were no
failed DRM commits or rejected presents in the trace. START to PASS
took 124 guest seconds including WebView initialization. Replay this
specific observation with DW_VIDEO_DUAL_LOGS and
test_monitor_slot.SlotTest.test_dual_video_after_early_fence_timeout.

In a single-core diagnostic with both DRM waits extended to 2000 ms,
Launcher3 died in ApkAssets.finalize before the video. This cannot
establish an effect on fence timeouts. Neither wait changed in the
product. To save time, long LVDS desktop runs now stop on an exact
user 0 SystemUI or Launcher3 death event matching a prior start by
system_server. A replacement process cannot satisfy this check.

In the two-core USB control, Android completed the user 0 broadcast,
but NotificationShade retained window focus in both samples despite
QuickstepLauncher being the focused activity. The console reported
an awake display and no successful dismissal request. That trace
cannot distinguish the credential check from a failed window command.

The guest now reports `MID4X10-lock-check` with a fixed result only.
A timeout, denial, unsuccessful dump or mismatch stops the probe before
dismissal. A complete dump for a single user 0 with no credential yields
`ready`. Only a successful window command then yields `MID4X10-requested`.
The original credential dump stays out of the console. These markers
do not establish window focus.

Two single-core traces now reproduce the failure. Both reported awake,
lock-check=timeout and wake-result=1 without a dismissal request.
NotificationShade retained focus while QuickstepLauncher was the
focused activity. Use DW_LOCK_TIMEOUT_LOGS pointing to either private
guest.log directory with test_monitor_slot.SlotTest.test_early_lock_timeout.
The early probe now allows 90 seconds for one lock_settings read while
the ordinary wake probe retains 30 seconds. Shell tests still reject
partial dumps, nonzero exit, denial, another user or a configured PIN.
This changes only the host-driven guest observation.

A fresh single-core guest with the 90-second limit reported awake, ready,
one request and a successful focus check. The original SystemUI process
completed OFF to LOCKSCREEN and LOCKSCREEN to GONE. The original Launcher3
window and status bar were drawn. Replay with DW_LOCK_READY_LOGS pointing
to that run and test_monitor_slot.SlotTest.test_early_lock_ready. It checks
only the interval through the first window sample. Later crashes and
user 0 delivery remain part of the full desktop check.

A separate control with a longer VM finalizer timeout captured the full
early window end marker immediately followed by the timestamped kernel
message "read descriptors". Replay preserves both lines in this exact
case. It rejects a truncated end marker, extra suffix or timeout.

A separate DW WebView trial reached a drawn home after one draw retry.
Launcher3 then reported a ten-second ApkAssets.finalize timeout in
nativeDestroy. The video observation cannot pass after this failure.
The desktop checker rejects a fatal AndroidRuntime exception from the
original Launcher3 or SystemUI PID even before am_proc_died arrives.
Replay the boundary with DW_DRAW_FATAL_LOGS and
test_monitor_slot.SlotTest.test_fatal_after_draw. A different run
logged a SystemUI timeout in VirtualRefBasePtr.nDecStrong. Neither
stack alone distinguishes CPU starvation from blocked native cleanup.

In the first early trial, SystemUI completed LOCKSCREEN to GONE about
267 guest seconds after the dismissal request. The display was fully
awake and the focused app was QuickstepLauncher, but mCurrentFocus was
null. The ten-second window dump timed out and a second top-resume event
arrived after the sample. ApplicationStartInfo recorded a warm HOME
launch with startupState=1 (error), so no first-frame time can be inferred.
After BOOT_COMPLETED dispatch system_server died in FinalizerWatchdogDaemon.
The ten-second ApkAssets.finalize timeout sampled nativeDestroy.
This stack does not distinguish CPU time from waiting.

The early probe now allows 16 focus polls after the same single dismissal.
The DW desktop window dumps use a 90-second deadline. A timeout still
fails either sample. Other desktop profiles keep the old bounds.

A single-core LVDS run without the USB fixture used the native APK
cleanup probe and the original idle timer. It passed the brightness
sweep and early window check. Android reported the original Launcher3
process on top with a focused, drawn window and a visible status bar.
There was no reliable first-frame time. Through that sample the trace
contained 20 failed presents and 20 unpresented validations. The user
boot callback was still outstanding at the first sample. It subsequently
finished and the second sample also passed the Launcher3 and status bar
checks without restarting either process. The full log contained 38
failed presents and 38 unpresented validations. The stricter desktop
check rejects this run. Set `LVDS_FOCUS_CONTROL` to the directory with
the complete guest.log and tee.log and run
`PYTHONPATH=polaroid python3 -B -m unittest test_monitor_slot.SlotTest.test_focused_desktop_still_rejects_bad_presents`.

To replay this negative desktop
control, set `LVDS_EARLY_LOG` to the private console ending immediately
after the standalone `MID4X10-early-window-end` line and run
`PYTHONPATH=polaroid python3 -B -m unittest test_monitor_slot.SlotTest.test_lvds_early_focus_with_present_errors`
from the repository root.

To inspect just the early sample from
a private log, run this from polaroid with the guest dependencies.

```sh
python3 -B -c 'from pathlib import Path
from sys import argv
from tee_image import verify_early_home
delay = verify_early_home(Path(argv[1]).read_bytes())
print("Early windows verified. First frame delay (ms)", delay)' "$CONSOLE"
```

A delay of None means no unique first-frame measurement was available.
The optional probe changes the timing of the guest interaction. It is
not a measurement of unattended startup or a physical unlock procedure.

In two standard-timeout trials Zygote received SIGABRT during class
preload, once with each animation. Both runs showed two distinct
WIN0 samples. The low-rate run also passed the playback PID check.
The logs did not identify the abort cause. The serial filter now
retains fatal messages regardless of tag and warnings from ART and
the main process. Keep these logs private.

#### Checking the WIN0 framebuffer in QEMU

On CFG_DONE the LVDS model can inspect page-aligned WIN0 buffers at
1024×600 with a 4096-byte stride and 32-bit RGB pixels. It requires
both AXI translation and active, unstalled VOP paging. The observer
walks the Rockchip v1 directory and all 600 readable page mappings
inside guest RAM. It samples 32 pixels per row, ignores alpha and
reports only two counters, one for the first nonuniform sample and
another for a different nonuniform sample. No pixels are exported.
This checks buffer contents at commit time, before any physical
scanout. It cannot verify colors, panel wiring, or the backlight.

Run the C regression and replay a private merged brightness trace with
`WIN0_LOG=/path/to/normal.log python3 -B -m unittest discover -s polaroid -p test_vop_sample.py`.
Without WIN0_LOG only the synthetic mappings are exercised.

For the WebView window test, rebuild QEMU with the current GIC patch
and set `MID4X10_VIDEO_TILES=1` in the environment of the DW SD monitor
with LVDS enabled. This keeps checking WIN0 after the two counters.
Each commit must still map all 600 rows. The additional check reads
six rows and compares nine interior points per quadrant against the
first and last synthetic VP9 layouts with a tolerance of 16 per RGB
channel. Alpha is ignored. A match emits `MID4X10-TILES phase=0 order=RGB`
or the corresponding phase 1 or BGR variant once per layout. BGR means
the red and blue channels are exchanged relative to the expected RGB
word. Compare the log sequence with the window probe and any Canvas
control. Either source can produce these layouts. The markers alone
establish neither frame order nor playback. A missing marker can also
mean that the guest never reached the probe. PixelCopy acceptance
criteria are unchanged.

With the VM runtime profile and software Mesa, the composer attached
LVDS-1 as the primary display and init started bootanim. Both WIN0
markers followed the successful panel query. The private replay passed
with 19,200 sampled pixels per buffer. The synthetic regression also
rejects stale RGB with alpha changes, invalid page entries and
out-of-range physical addresses. This observation requires neither a
completed Android boot nor a successful framework brightness request.

#### DesignWare SD with a diagnostic in-process jitter source

To repeat the no-monitor experiment above, add
`--dw-card --dw-services --dw-jitter "$AOSP" "$lab/jent"` to the
board_sd.py command with the private alias emulator. Use the clean
[Jitterentropy 3.7.0 checkout](kernel/README.md#cpu-jitter-timing-on-the-physical-rk3126)
and an already built ARM product in AOSP/out-mid4x10 with the final
Rust linker response file retained. Use a private path without spaces.
The output argument still selects the parent of the temporary directory.
The jitter experiment never exports a card, even on success.

The script checks three AOSP source hashes, patches only temporary
copies and replays the final ARM binary build with the pinned library
at -O0. The private system copy keeps the service UID, socket, file
labels and SELinux policy. A separate wrapper previously failed with
an execute_no_trans denial. The diagnostic binary instead runs the
collector in process, requires --source qemu-jitter and fails on a
short read or library error. It uses no hardware RNG fallback and
does not credit entropy to the kernel. The normal product is unchanged.

Android early-init created the service socket. During init a oneshot
client connected to /dev/socket/prng_seeder. The service conditioned
192 bytes and the client confirmed 496 bytes followed by EOF. Neither
sample nor reply is printed. The full test still fails when keystore2
repeatedly aborts waiting for android.security.maintenance. A control
with mode 0700 instead of 0755 caused status 127 and repeated starts.
The DW services test now rejects a missing startup, failed exec or
restart even if other services appear healthy.

This tests a single exchange under emulation. The separate diskless
FIFO test covers reseeding of the original service. It does not cover
reseeding of this modified binary. Do not deploy this diagnostic or
infer physical entropy quality from guest timing.

#### Software KeyMint without a monitor in the Linux guest

Use only a disposable ARM VM with synthetic identifiers and no personal
data. Start with the LVDS board command above. Replace TABLET_RAW with
a private 2 GiB raw system from the userdebug polaroid_mid4x10_vm build
and add these switches to the same invocation.

```sh
--dw-dma --dw-services --dw-jitter "$AOSP" "$lab/jent" --dw-vm-keystore
```

The test used an older VM image with the AOSP nonsecure Gatekeeper and
Rust KeyMint APEX packages under /system/vendor/apex. In a private
unshared copy, the system fstab and system_ext init override were
synchronized with the current fstab.mid4x10 and mid4x10-prng.rc.
Both had mode 0644 and the system_file label. Check the copy with
`e2fsck -fn` first. The disposable jitter path never exports a card.

The firmware replay still uses a virtual monitor for the earlier
U-Boot comparison. The separate Linux guest boots without an OP-TEE
service or virtio RNG. With ordinary printk rate limiting, HAL lookups
were visible but init service starts were missing. The VM keystore
option adds printk.devkmsg=on to the temporary DT. The check requires
all three service starts, matching VINTF lookup PIDs and SELinux domains,
then a successful vdc keymaster earlyBootEnded exit within one kernel
ring sample. It rejects a second PID or exit of a security service in
any sample. The guest also mounted data and completed the initial
Jitterentropy client exchange. This observation ends before a desktop
check. It says nothing about secure storage, hardware-backed keys or
entropy quality on the physical board. Keep this profile out of tablet
images.

To continue the software HAL trial, add `--dw-vm-graphics` to the same
command with `--lvds` and `--dw-vm-keystore`. This takes 36 kernel log
samples at five-second execution intervals. Sampling overhead is extra.
The check requires a single observed PID for each of Zygote,
SurfaceFlinger, the allocator and the composer. It matches both graphics
HAL lookups to their PIDs and SELinux domains. It rejects exits and
restarts observed during sampling. The earlier DRM check still requires
the Rockchip VOP and LVDS path.

One private run also recorded the bootanim start request from the
SurfaceFlinger PID. The older VM fixture still logged UprobeStats load
errors and a missing fuseMedia program type. This test checks process
startup and HAL lookups only. It cannot verify buffer presentation,
Launcher focus or completion of boot. Sampling may miss messages that
leave the kernel ring between reads.

A subsequent trial on the older VM image reached the same service
milestone. The first 34 samples included a bootanim request from
SurfaceFlinger. Sample 35 recorded SIGABRT for the same process.
The full trace fails the graphics check. Replay the private negative
control from polaroid with
`DW_VM_SF_ABORT=/private/ring.bin python3 -B -m unittest test_board_sd.BoardSdTest.test_surfaceflinger_abort_after_bootanim`.
Each sample in that recording is a NUL delimiter followed by the raw
128 KiB kernel ring. Keep those snapshots outside the repository.
The signal alone does not identify the cause.

In another negative control, sample 55 showed SurfaceFlinger exiting
with SIGABRT and a second PID starting. A disposable copy retained
guest writes for postmortem analysis, while the original 4 GiB card
remained unchanged. The matching RenderEngine thread in the tombstone
reports an invalid writable 384 by 384 RGBA texture. The stack reaches
GaneshBackendTexture from Cache::primeShaderCache. This matches the
buffer requested in AOSP frameworks/native/libs/renderengine/skia/Cache.cpp.
The report alone does not identify the failing driver.

Add `--dw-vm-animation` alongside `--dw-vm-graphics` for 105 samples.
Require one bootanim PID distinct from the existing services and a start
request from the observed SurfaceFlinger PID and executable. Continue
checking for exits and restarts through the last sample. This checks
process startup only. A successful replay used the private LVDS Softpipe
build from tee_image.lvds_libraries, the tested LVDS Mapper5 and the
matching libminigbm_gralloc.so. Replace the corresponding files under
/system/vendor/lib in an unshared VM copy with mode 0644 and the
same_process_hal_file label, then verify every byte and run e2fsck -fn.
The original EGL library targeted VKMS. Four libraries differed between
these two trials. A fresh run using the new CLI passed the same checks
and verified the 4 GiB backing image was unchanged.

For the longer framework test, add `--dw-vm-system-server` to the
animation command. This collects 300 kernel snapshots five seconds apart.
A single system_server PID must appear as UID 1000 in the system_server
SELinux domain. Require both IPower/default and IHealth/default VINTF
lookups by that caller in one snapshot. A health HAL finding its own
declaration is insufficient. Neither lookup proves a working sensor,
a successful binder transaction or completed boot.

In the 165-snapshot control before timer1 emulation, bootanim started
but no system_server caller was visible. With the corrected scheduler
clock, both PL330 and PIO showed two distinct nonuniform WIN0 samples
and system_server found IPower. The health HAL saw its own declaration.
Neither trace passed the paired lookup check. For private regression
tests set DW_VM_STALLED, DW_VM_POWER and DW_VM_PIO_POWER to the three
respective captures (each record is a zero byte then 128 KiB from the
kernel ring). These single-core runs used the LVDS software renderer,
disabled shader cache priming and VM-only software key services.

A repeat PL330 run with the initial 165-sample budget passed both
lookups and verified all 4 GiB unchanged after the snapshot. In a PIO
run with a low-rate boot indicator, system_server first found IPower
in sample 86, IHealth in 110 and ISensors in 111. Set DW_VM_SERVER
to that private trace to replay the paired check before and after the
first health lookup. Timing varies across runs, so these sample numbers
are specific to the regression fixture. The production checker does
not require particular sample numbers.

For a longer check add `--dw-vm-boot-property` to
`--dw-vm-system-server`. The 360-sample check requires a normal exit
of the observed bootanim PID and the exact sys.boot_completed=1 action
from /system/etc/init/hw/init.rc in one kernel sample. The PL330
low-rate control reached this pair at sample 246. This is earlier
evidence than completion of user 0 broadcast delivery. It is not
a stability check. The control had no virtual OP-TEE or render node.

In that control a private snapshot recovered after journal replay
contained a Settings RenderThread SIGABRT in SkiaOpenGLPipeline::getFrame.
During FallbackHome, HWUI reported a failed import with an uninitialized
driver, failed 1024×600 allocation and no surface. SELinux denied card0
to system_app. Set DW_VM_BOOT_PROPERTY to the directory containing this
private.log and tombstone for test_board_sd.BoardSdTest.test_boot_property_despite_settings_failure.
The trace minus its final sample fails the property check.

Keep the primary device restrictions. To try the
[isolated render kernel](android/README.md#isolated-lvds-render-node-experiment)
add `--dw-vm-render` to the VM graphics command. The disposable tree
retains both board compatibles before linux,dummy-virt. The first run
verified the kernel render-node marker, DRM, DMA and Android second stage.
This does not prove a successful import or hardware acceleration. Only
use with the matching render client and Mapper5. The ordinary SD tree
and the Denver configuration are unchanged.

For a crash check, add `--dw-vm-check-data` to the boot property
command. Install qemu-img and e2fsprogs and allow temporary space for
a private qcow2 overlay, a 4 GiB raw copy and a 1536 MiB data partition.
QEMU writes to a throwaway overlay. The strict check rejects init records
for reaped crash_dump32 or crash_dump64 helpers, even on exit status zero.
A dump request alone cannot establish the cause. The property-only check
still reports its own milestone independently. The longer system_server
and boot property trials stop at the first sampled allocator, composer,
SurfaceFlinger or Zygote exit. After QEMU exits, the checker validates
the overlay and partition layout even if the Linux observer reported
a validation error. It preserves that error and chains any disk failure.
The checker replays the journal on the extracted data copy, then rejects files in
/tombstones or /anr and crash, watchdog, tombstone or ANR tags in
/system/dropbox. Names and report contents stay private. The original
SD image is still checked byte for byte by digest. Without the option
the previous snapshot mode remains unchanged.

The complete disk check caught the Settings crash on a saved overlay.
In the preverified control init reported SIGKILL for crash_dump32 despite
empty diagnostic directories. Both this run and the 42-file control fail
the stricter log check. A longer control without a render node also left
two Settings native crash reports and two Launcher3 crashes in DropBox.
Both QuickstepLauncher and TouchInteractionService failed at
GraphicsUtils.generateIconShape when constructing the icon shadow.
A separate framework-stage control had empty diagnostic directories.
A clean sample cannot rule out events still buffered by the guest,
disabled reporting, later failures or a nonfunctional desktop.

#### User 0 on the disposable software HAL guest

Use the matched userdebug software HAL image with the WebView retry
patch, widget declaration, Rockchip EGL and preverified apps from the
same build. Pass `--vm-logcat` to `prepare_vm_copy.py` when making the
private copy. This starts logcatd before the earlyBootEnded call.
Keep the copy and all logs outside the checkout. Never deploy this image.
Add `--dw-vm-render --dw-vm-check-data --dw-vm-user-boot` to the
`board_sd.py --dw-vm-boot-property` trial with the render kernel.
The observer reads up to eight consecutive logcat files from the same
overlay, oldest first, and checks the Zygote fork against the PID
requesting both HALs in the sampled kernel log. Missing rotations,
wrong activity tokens, missing search widget attachment or incomplete
user 0 broadcast delivery fail the check. The separate desktop tests
still require window evidence.

The PL330 run without virtual OP-TEE reached the init property in sample
102 of 360. The full crash check passed and no additional ART files for
the 21 preverified apps appeared in the data cache. Replaying the same
overlay and kernel samples confirmed Settings FallbackHome launch timing
(33436 guest ms), SystemUI startup, Launcher3 search widget attachment,
initial top-resumed callback and completed BOOT_COMPLETED delivery.
The display timed out and Launcher3 later stopped. Logcat recorded one
NOT_VALIDATED present failure on display 0. This test reports the present
failure count separately and makes no claim of sustained visibility,
successful hardware acceleration or secure key storage.

Changing only the private composer to the VM idle timer variant cleared
the observed display 0 present error in one run. User 0 completed boot,
but the strict data check failed. The registerClient Binder transaction
took 5911 ms against the default 3000 + 2000 ms TimeCheck budget.
Audioserver received SIGABRT and init started a second PID. No causal
link to the composer has been established. The strict check now requires
one audioserver PID across overlapping kernel samples and no recorded
exit, even if a crash report does not reach the overlay. This checks
service lifetime only. Playback and capture require separate tests.

#### Install a user APK and check software AVC on the SD guest

Use an unmodified private software HAL VM input with no prior wake
helper or logcat override. Add the following options to the private
copy step, with the matching AOSP root and its ARM product directory.

```sh
--vm-wake --vm-install-codec "$AOSP" "$PRODUCT"
```

This builds the repository's API 37 MidCodecProbe with a fresh
temporary signer. FFmpeg and libx264 generate four synthetic frames.
The APK is stored as a data file under /system/etc outside the package
scan directories. Keep this copy private and out of tablet builds.

Add the following to the full DW user boot command with the software
HALs, jitter and render node. Omit the repeat, gesture and GiB options.

```sh
--dw-vm-wake --dw-vm-install-codec --dw-sectors 15523840 --dw-data-mib 4096
```

After user 0 finishes booting and Launcher3 has focus, the VM shell
requires enforcing SELinux, API 37, shell UID and no matching package.
It streams the APK through PackageManager, records the user install
path and starts the test Activity. The stopped guest audit compares
the installed base.apk with the original fixture byte for byte. It
also requires one new activity process and checks the four timestamps
and end of stream from its decoder thread. A successful install alone
cannot pass this test. Software AVC does not exercise Hantro, Surface
presentation, Google services or online playback.

On the first 4 GiB userdata run, Android reached boot completion
and the wake helper reached installation. PackageManager rejected a
trailing `-` as an unknown option before creating a session. Supply
`-S` and the byte count without a pathname so Android 17 selects
standard input internally. The helper now uses that syntax.
Earlier in the same boot, the audio policy volume call exceeded
the 5 s TimeCheck limit at 5.146 s. The audio service aborted and
restarted before user 0 completed boot. Replay both failures with
`DW_INSTALL_REJECT` pointing to the private folder containing the
stopped data.raw and run test_codec_log.

The next trial reached Launcher3, installed the same signed APK under
/data/app, launched the Activity and logged its START marker. The
audioserver PID was unchanged in 3,482 scheduler samples. The decoder
lookup failed. This older VM lacked `media.c2.hal.selection=aidl`.
Only __ApexCodecs__ was visible to the app. Replay this negative control
with `DW_INSTALL_NO_AIDL` pointing to its system.raw and data.raw.

For this installation trial only, prepare_vm_copy adds the product's
AIDL selector to the private vendor build.prop if absent. Existing
conflicting or duplicated assignments fail the check. The board test
also checks the property before boot. Recreate earlier VM copies with
the installation option. Other profiles and existing images are unchanged.

With AIDL the installed user app selected c2.android.avc.decoder.
The first codec configuration buffer failed with error 14. The enforcing
guest denied mediaswcodec read and write access to memfd:MessageQueue
labelled appdomain_tmpfs. No frame passed. Set `DW_INSTALL_AIDL` to
the private system.raw and data.raw directory for test_vm_codec_policy.

For the matching Linux 7.3.9 software VM only, add `--vm-codec-memfd`
alongside `--vm-install-codec` during preparation. Use the Android 17
202604 userdebug profile with matching secilc and sepolicy-analyze in
the product output. This option recompiles the image's CIL with
neverallow checks and requires a byte-identical baseline. It adds
the same policycap as android/mid4x10-vm-memfd.patch, requires only
the expected capability bit to change and checks that the permissive
domain list remains limited to userdebug su. It updates the platform
CIL, precompiled policy and corresponding digest pair together on the
temporary copy. Keep the option off for other VM tests. This changes
classification for all memfd users and requires separate assessment
before use on the physical board.

In a subsequent single-core ARMv7 trial with 1 GiB RAM and the same
signed APK, the kernel reported memfd_class=1. The 360-sample run
completed user boot, wake and Launcher3 focus. The installed base.apk
matched the signed input. The app opened c2.android.avc.decoder and
verified all 368,640 visible YUV samples across four 320×192 frames,
timestamps 1.0 through 1.3 seconds and EOS. No crash markers or display
present failures were found. All 3,462 audio scheduler records had
one audioserver PID. This does not resolve earlier audio timeouts.
The backing SD image remained unchanged.

For replay, set `DW_INSTALL_MEMFD` to a private directory containing
the staged system.raw, the stopped and journal-replayed data.raw and
the host board.log. Run test_vm_codec_policy from polaroid. Keep these
artifacts outside the checkout. The default wake window stays at 480
samples.

#### Installed AVC app with SurfaceView

Keep the wake, installation and memfd options above. Add
`--vm-codec-surface` when preparing the private copy and
`--dw-vm-codec-surface` when running the board test. These select the
SURFACE action in the same signed APK. Without both switches the
default pair still tests YUV output and a mismatched pair fails before
boot. Use `DW_INSTALL_SURFACE` with the same three files as above for
replay. Each replay rejects the other launch mode. PixelCopy checks
the decoder's SurfaceView buffers independently of the physical panel.

The 360-sample single-core ARMv7 run with 1 GiB RAM reached Launcher3
after wake, installed the signed APK and launched the SURFACE action.
PixelCopy returned four 320×192 frames from c2.android.avc.decoder with
the expected timestamps and EOS. Across the four frames, 237,632 pixels
matched with alpha 255 and tolerance 6 per RGB channel. The check omits
four rows and four columns at internal color boundaries. START to PASS
took 19.72 seconds in the guest, including activity setup, codec startup
and readback. This is a correctness test and gives no playback rate.
All 3,478 scheduler samples showed one audioserver PID. No crash markers
or display present failures were found. The backing SD image was unchanged.
Physical scanout, hardware decoding and streaming remain untested.

#### Repeat the display cycle

For a second explicit display cycle, add `--vm-repeat` to `--vm-wake`
during image preparation and `--dw-vm-repeat` to `--dw-vm-wake` during
observation. These flags are paired and specific to the disposable VM.
The helper checks the first full dump for focused Launcher3, sends SLEEP,
waits for DisplayManager to report OFF and repeats the wake and lock checks.
It writes a separate repeat.txt and repeat-windows.txt under /data/local/tmp.
The host requires four window samples, the same desktop task and process,
two distinct foreground losses and recoveries, and a hidden keyguard in
both final dumps. The single-cycle checker rejects an additional cycle.
In the first two-cycle guest the sleep button request preceded the loss
of foreground by 65 ms. The screen-off event followed the loss by 313 ms.
Use the sleep request from the same system_server as the start of this
transition. A loss before the request still fails. All four window samples
matched but the first run failed because early pipe closure interrupted
the display dump. The revised helper consumes the full output and requires
one OFF state and successful completion before requesting wake.

A fresh overlay passed both cycles after the reader fix. The same Launcher3
task and status bar were drawn in four samples. The second screen-on event
was followed by a gain at 0.54 s, a loss at 15.46 s and a final gain at
36.60 s in Android log time. The two screen toggle events were only 4.7 ms
apart in logcat. The display service had reported OFF before the WAKEUP
request and the simulated PWM reached zero twice. The event timestamps
alone do not measure time asleep. No audio restart, display 0 present
failure, ANR, tombstone or DropBox crash was observed over 480 samples.

The repeated wake check also pairs each system_server input focus transfer
with the matching Launcher3 main thread's ViewRootImpl callback. On replay
the input delays from the two screen-on events were 56.66 and 72.45 guest
seconds. After the second wake NotificationShade took focus. SystemUI
finished LOCKSCREEN to GONE at 59.44 s. The Launcher window got input
35.85 s after the activity's final top-state gain. These times measure
window focus only. A physical touch and its response remain untested.

The second dismissal now waits for the latest completed transition to end
at LOCKSCREEN after the first LOCKSCREEN to GONE. A boot-time OFF to
LOCKSCREEN record alone would be stale. Missing history stops the helper.

To replay from polaroid, set `DW_WAKE_REPEAT` to the private directory
with the matching private.log and journal-replayed data.raw and run
`python3 -B -m unittest test_board_sd.BoardSdTest.test_repeated_desktop`.
The original single-cycle check rejects this trace. Two fresh overlays
using the updated lock check passed both cycles. Their input times were
70.46 and 58.62 seconds, then 66.94 and 66.69 seconds.

For a functional gesture test add `--vm-gesture` during preparation and
`--dw-vm-gesture` during observation, retaining both repeat flags and all
wake prerequisites. Only the disposable guest runs the script. It sends a
900 ms touchscreen swipe from (512, 405) to (512, 35) on the 1024×600
display, then Back. The three private activity dumps must identify the
same Launcher task, token, user, UID and PID as the boot trace. The
workspace must be loaded and transitions complete in Normal, AllApps
and Normal respectively. Keep the dumps private.

To compare animator settings, use separate fresh guest overlays.
Pass `--vm-animator-scale 1.0` for the control and `--vm-animator-scale 0.0`
for the comparison. Supply the matching `--dw-vm-animator-scale` value
during observation. Each setting applies only after the second wake
dump, ten guest seconds before gesture capture. The observer checks
the exact settings readback in the private data image. Omitting both
options preserves the previous script. Discard these overlays after
analysis. Earlier crashes cannot be attributed to this setting.

The original 350 ms swipe from (512, 490) to (512, 80) opened
QuickSearchBox in both animator trials. The search widget spans
x=109–914 in the hotseat starting at y=443. The revised swipe starts
above that area. Replay either failure with `DW_GESTURE_SEARCH`.
The control also lost audioserver during the first screen-off, before
the animator setting. All three HAL modules logged the off state before
the fatal AudioFlinger timeout. Replay this trace with `DW_SLEEP_AUDIO`.
Neither trial establishes an effect of animator settings on latency.

The first pair with the revised swipe completed both wake cycles and
480 samples per run. At 1.0, Launcher opened All Apps in 28.333 guest
seconds and returned in 7.269. At 0.0 it logged
`LAUNCHER_WORKSPACE_LONGPRESS` between the two input dispatches.
All three activity dumps showed Normal. Replay this rejection with
`DW_GESTURE_HOLD`. The control's second wake took 91.924 seconds to
deliver window focus. Neither trial reported a display present failure.
In this AOSP build, InputShellCommand injects each motion event with
WAIT_FOR_FINISH and measures the swipe duration from before DOWN.
A slow DOWN can leave too little time for MOVE events. These traces
do not establish the individual event delivery times or prove that
the animator setting caused the long press.

One earlier 480-sample trial with the original swipe passed the gesture and both wake cycles. Android
logged both inputs against the same focused window. From input dispatch
to LauncherStateManager transition end, opening took 0.573 guest seconds
and returning took 13.927 seconds. InteractionJankMonitor and FrameTracker
reported timeouts. This demonstrates navigation through the framework
without validating frame pacing or the Silead controller. Replay with
`DW_WAKE_GESTURE` pointing to the matching private directory and run
`python3 -B -m unittest test_board_sd.BoardSdTest.test_post_wake_gesture`
from polaroid. The test rejects missing dispatches, incomplete actions
and reused home dumps in place of AllApps.

This exercises screen state changes. It cannot verify SoC suspend or
physical power use.

For the optional post-boot desktop trial, use `prepare_vm_copy.py --vm-wake`
instead of `--vm-logcat`. Add `--dw-vm-wake` to the full user boot command
above. Use a fresh, empty VM data overlay. The helper runs once as shell.
It waits for user 0 broadcast completion from the observed system_server,
requests wake and only asks to dismiss a keyguard after verifying a single
user with no credential. The first check captures the windows after the
focus request, and the second uses a full window dump after a 90 second
guest sleep. Both must show the same focused Launcher3 task and drawn
status bar. The wake profile collects 480 five-second kernel samples.
The other profiles retain their original durations.

The wake check requires an on-off-on screen sequence with broadcast
completion during the off interval. Launcher3 must regain top-resumed
state after wake with the same activity token and process. A prior
resume while the screen was off cannot satisfy that condition.
Two earlier fixed-delay runs failed with a Launcher3 finalizer timeout
and a focused notification shade respectively. In the first trial
waiting for broadcast completion, delivery took 475.95 guest seconds.
The display turned back on 16.00 seconds later. The same Launcher3
regained top state after activity recreation. Observation stopped after
452 of 480 samples without both window dumps. The disk audit found no
crash reports, but the desktop result remains unverified.

A fresh replay from the saved Linux handoff stopped after 203 samples.
User 0 finished booting, then system_server reported a ten-second
ApkAssets.finalize timeout in nativeDestroy and Zygote exited. The
last nine samples before the final sample all observed RenderEngine
on the boot CPU. Sampling cannot establish uninterrupted execution
or prove that scheduling caused the timeout.

To compare software rendering on a single virtual CPU, add
`--vm-render-other` to the private copy command. This requests
`debug.sf.disable_sched_fifo_re=true` before SurfaceFlinger starts.
AOSP FlagManager reads that property and RenderEngineThreaded selects
SCHED_OTHER instead of SCHED_FIFO. No ART watchdog limit changes.
The option is restricted to the userdebug software HAL copy. Keep the
physical product unchanged until scheduling and frame latency are measured.

For a scheduling diagnostic, add
`--dw-vm-audio-trace "$private/audio.jsonl"` to a single-CPU
`--dw-vm-wake` run. Use a fresh path outside the repository. This
requires bpftool and the matching ARMv7 vmlinux with BTF, SCHED_INFO
and the tested task and timekeeper layouts. The host checks offsets
before sampling. During each five-second interval the debugger pauses
QEMU ten times instead of once. Compare to an uninstrumented run.
The original boot checks, crash checks and audio timeout still apply.

Each private line contains guest wall time in nanoseconds, the
audioserver PID and per-TID counters. Match the thread named in
TimeCheck, not the reporting watchdog thread. Only compare adjacent
samples from the same process and thread across a continuous clock.
Android advances the clock to the build date during startup. The
timekeeper reading can lag the event by a kernel tick. CPU time and
run-queue delay are cumulative nanoseconds. Delay can be charged at
the end of a wait spanning multiple samples. Use the queued and state
fields and context-switch counts as corroboration. A sampled wait
cannot by itself identify a stalled HAL or prove why a timeout fired.

A traced repeat of the 1.0 control passed both wakes and navigation.
There were 4,630 private samples for one audioserver PID with up to
13 threads. The first screen-off request took 351 ms from the default
DeviceHalAidl log to the Bluetooth module update. The surrounding
scheduler observations spanned 1,020 ms.
The issuing thread accumulated 15.2 ms of CPU time and 246.6 ms of
run-queue delay in that window. These are different intervals. All
five screen updates reached all three modules. The previous abort
did not recur. Opening and returning took 26.610 and 8.948 guest
seconds. One pair cannot isolate the overhead of tracing.

Replay from polaroid with `DW_AUDIO_TRACE` pointing at the private
directory with sched.jsonl, private.log and data.raw. Set
`DW_AUDIO_VMLINUX` to the corresponding kernel ELF and run
`python3 -B -m unittest test_vm_audio_sched`. The replay matches each
screen change to the guest PID and TID, checks the module sequence
and rejects a clock jump inside a measurement window.

The single-CPU software HAL replay with that property passed all 480
samples from the saved Linux handoff. User 0 broadcast delivery took
175.91 guest seconds. The screen came on 4.13 seconds later. The same
Launcher3 activity regained top state after another 25.65 seconds.
Both window dumps showed the focused home task and drawn status bar.
No rejected display 0 presents, audioserver restarts, dump helpers,
ANRs, tombstones or DropBox crash records were observed.

Two more fresh overlays passed the same 480-sample checks, including the
stricter launcher lifecycle and lock screen checks. The unmodified Bluetooth
repeat took 146.35 guest seconds to deliver BOOT_COMPLETED and 31.01 seconds
from wake to Launcher3 gaining top state. With the Bluetooth wait patch the
times were 162.13 and 42.81 seconds. CPU use fell while waiting for HCI, but
these runs do not show a wake latency improvement. All three used the
same RenderEngine option. Its effect on ART finalizer deadlines remains
unproven. No physical suspend or wake was exercised.

Two additional runs with the patched Bluetooth service failed different
checks. Both finished with Launcher3 focused and the keyguard hidden.
The final window alone would have given two false positives.

* Default RenderEngine scheduling. All 74 samples that caught RenderEngine
  on CPU showed SCHED_FIFO at RT priority 2. AudioFlinger timed out on
  setParameters during wake. TimeCheck reported 12615.7 ms elapsed against
  5000 ms, with DeviceHalAidl::setParameters pending. The default,
  r_submix and bluetooth modules all logged the screen-on update before
  the fatal report. The later stack showed the Binder thread pool. This
  does not prove a deadlock inside the audio driver. Audioserver restarted
  and left a native crash report.
* Ordinary scheduling. All 49 RenderEngine observations showed SCHED_OTHER.
  The audio process survived. Launcher3 resumed and paused without gaining
  top state before wake. It gained top state only on the later launch.

Each guest ran for 480 samples. These observations use the current task's
policy and rt_priority fields from the matching kernel debug symbols.
The comparison cannot establish why either failure occurred. To replay
both negative controls set `DW_WAKE_AUDIO` and `DW_WAKE_LATE` respectively
to the private trial directories and run `python3 -B -m unittest test_board_sd`
from polaroid. Each directory needs private.log and data.raw.

Replay with `DW_WAKE_DESKTOP` pointing to the private directory containing
`private.log` and the journal-replayed `data.raw` from the same observation.
Run `python3 -B -m unittest test_board_sd.BoardSdTest.test_post_boot_desktop`
from the polaroid directory. The test also rejects a missing focus record
or a truncated sample window. The same Launcher3 instance must gain and
lose the foreground before wake, then resume and regain it after wake.
The final window dump must explicitly show the keyguard as hidden.

To isolate EGL, the next control kept the old Gallium, mapper and gralloc
libraries byte-identical and replaced only libEGL_mid4x10.so. The 105
samples passed the bootanim replay. After journal recovery on a copy
of the disposable data partition the tombstone directory was empty.
This does not prove that the graphics stack continued to make progress.

Reproduce the EGL-only substitution with a trusted unshared or shared
VKMS VM system as input and a fresh output outside the checkout.
The input must contain both nonsecure APEX packages. The helper checks
the ARM32 library, preserves the EGL SELinux label, checks the bytes
and runs e2fsck before publishing the private output. The general
copy command without the option does not change EGL.

For an existing LVDS software HAL guest without /system/media, use
`python3 -B polaroid/prepare_vm_copy.py "$LVDS_RAW" "$lab/low.raw" --low-rate`.
This optional edit creates a silent 192×32 three-frame pulse with a
29-frame pause at 10 fps. It verifies both SELinux labels, modes and
archive contents. Existing media directories are rejected. The option
also works alongside --lvds-egl on the VKMS input.

A longer low-rate PL330 trial sampled dex2oat and the artd service
exited successfully after 448.76 guest seconds. This is the service
lifetime, not a measure of compiler CPU time. To prepare a comparison,
generate the 21 APEX application pairs from the matching AOSP output.
Use the OUT directory containing host, soong and target. Work only
with trusted private inputs outside the checkout.

```sh
python3 -B polaroid/prepare_vm_copy.py "$lab/low.raw" "$lab/preverified.raw" \
  --preopt-out "$OUT"
DW_VM_OUT="$OUT" DW_VKMS_SOURCE="$VKMS_RAW" DW_LVDS_MESA="$MESA_VM_BUILD/mesa-package" \
  python3 -B -m unittest discover -s polaroid -p test_prepare_vm_copy.py
```

The helper checks the software HAL profile and uses build_apex_preopt
to verify image dependencies and embedded APKs. It installs 42 files
in /system/framework/oat/arm and checks their contents and labels before
the final e2fsck. A mismatched product failed the TelephonyProvider.odex
comparison without publishing a copy. File presence cannot establish
that ART reused them or that startup became faster.

With the render node enabled on the preverified copy, sample 151
contained the boot property and bootanim exit. Sample 191 contained
SIGKILL for Zygote. No dump helper appeared, but DropBox recorded a
Launcher3 exception at CustomWidgetManager.getAndAddInfo line 182.
AppWidgetManager was null. The system_server crash report was empty,
so its cause remains unknown. The archived software HAL image lacks
the app_widgets declaration already included by both current products.

To restore that one file on this old image, use the matching AOSP tree.
The opt-in copy checks the platform XML digest, metadata and contents
and rejects an existing declaration. The current products need no edit.

With widgets restored, a private logcatd trace confirmed
StartAppWidgetService completed in 146 guest ms. Next, the framework
logged IOException in WebView preload and a fatal system_server null
dereference at WebViewZygote.java line 58. A separate control without
the widget file showed the same fatal frame in DropBox. Both used the
older framework. See the [WebView retry experiment](android/webview/README.md).
The first trace stopped before it could verify Launcher3.

```sh
python3 -B polaroid/prepare_vm_copy.py "$lab/preverified.raw" "$lab/widgets.raw" --widgets "$AOSP"
DW_WIDGET_AOSP="$AOSP" DW_VKMS_SOURCE="$VKMS_RAW" python3 -B -m unittest discover -s polaroid -p test_prepare_vm_copy.py
```

In two PL330 trials of the same low-rate system without the render
node, init handled sys.boot_completed=1 in sample 246 without preopt
and in sample 153 with it. Samples are five seconds of host observation
apart plus debugger overhead. The service lifetime reported for artd
was 448.76 and 118.49 guest seconds respectively. The earlier control
snapshot taken during startup had 42 matching .dex and .vdex names in
/dalvik-cache/arm. The preverified run's stopped snapshot had none.
The explicit data check counts only the 21 known APEX APK pairs.
These are two observations at different times under shared host load,
not a device benchmark. Both task traces include crash_dump32, even
though the stopped preverified snapshot had no tombstone. Replay the
comparison with DW_VM_BOOT_PROPERTY and DW_VM_PREOPT pointing at the
corresponding private directories and run
test_board_sd.BoardSdTest.test_preopt_data_comparison.

The first named-overlay attempt timed out in the debugger while
waiting for an init exec. The VM property profile now allows 120 seconds
per debugger request only during the two init execs, then restores
the original timeout. The guest watchdog is unchanged.

```sh
python3 -B polaroid/prepare_vm_copy.py "$VKMS_RAW" "$lab/lvds.raw" \
  --lvds-egl "$MESA_VM_BUILD/mesa-package"
DW_VKMS_SOURCE="$VKMS_RAW" DW_LVDS_MESA="$MESA_VM_BUILD/mesa-package" \
  python3 -B -m unittest discover -s polaroid -p test_prepare_vm_copy.py
```

The older userdebug image lacks service.sf.prime_shader_cache=0.
The current VM product already sets it. Keep this difference in mind
when comparing RenderEngine CPU usage. Leave the tablet default intact.

Replay the positive ring trace and the second negative control from
polaroid. The private crash directory holds private.log and the plain
text tombstone from /data/tombstones/tombstone_00 in the disposable VM.

```sh
DW_VM_ANIMATION=/private/ring.bin DW_VM_RENDER_ABORT=/private/crash \
  python3 -B -m unittest test_board_sd.BoardSdTest.test_vm_animation \
  test_board_sd.BoardSdTest.test_vm_render_abort
```

#### DesignWare SD with a virtual secure monitor

Build the patched QEMU above with VIRTIO_RNG enabled. Use a private
product containing the updated UprobeStats package and the built-in RNG
core kernel. Run the following from the repository root with the shared
monitor inputs and SD ID block prerequisites described below.

```sh
python3 -B polaroid/qemu_early.py "$EARLY_QEMU_BUILD" \
  --full-stock "$STOCK_DTB" --rockchip-fixups --loader-fdt "$SD_SELECTOR" \
  --dw-monitor-qemu "$IRQ_QEMU" --single-bank --sd-idblock "$RKDEV_SRC" "$MINI_LOADER" \
  --product "$PRODUCT" --qemu-monitor "$WORK" "$AOSP" "$CLIENT" \
  --stock-slot "$STOCK_BOOT" "$STOCK_RECOVERY" "$STOCK_PARM" --loader-args android \
  --qemu-rng "$RNG_OUT" --boot-cpu-only --relocated-entry --same-monitor \
  --qemu-sd-guard --selector-record --store-uboot "$RKBIN_INPUTS" --check-generic-uprobes
```

This temporary guest keeps the board GIC addresses through aliases,
routes SPI 14 to the SD host and uses GPIO2_A3 for card detection.
Linux assigned different logical IRQs across boots. Each guest attaches
the private 4 GiB card to mid-sd with snapshot writes. The default
monitor path still uses PCI SDHCI. The wrong medium, UUID, card and
short data partition were rejected in separate boots.

With one OP-TEE startup across the stock reset and Android handoff,
the trace showed a positive transfer to virtio-rng. The seeder stayed
running through SurfaceFlinger. The trace cannot identify which process
consumed the bytes. With test KeyMint,
`vdc keymaster earlyBootEnded` returned 0 at 27.7 s. Zygote and
SurfaceFlinger started at 63.4 and 67.1 s of guest uptime. This
comparison changes both the secure environment and the RNG. It cannot
isolate the cause of the earlier failure or establish hardware support.

To isolate the virtual RNG, append `--dw-withhold-rng` to the same
command, keeping `--qemu-rng` so the driver stays in the initramfs.
Only the shared guest omits the virtio-rng device and its trace. This
negative control requires the driver load, root switch, seeder start
and explicit conditioner timeout in order. The regular RNG check
rejects this log. Neither test changes the tablet.

In the control guest, the seeder reported it would hang at 24.2 s.
The test KeyMint still confirmed early boot ended, vdc exited with
status zero at 27.5 s, and Zygote and SurfaceFlinger started at 75.4
and 80.9 s. The missing virtual device reproduces the seeder failure
without reproducing the keystore2 crash in this configuration.
This does not validate any other entropy source or a secure device boot.

For replay with test_shared_monitor, set DW_MONITOR_LOGS to a private
directory with normal.log, secure.log, rng.trace and the four rejection
logs named wrong-medium.log, wrong-uuid.log, wrong-card.log and short-data.log.
Set DW_CONTROL_LOGS to a separate directory with normal.log and secure.log
from the control run.

#### DesignWare SD with test KeyMint and jitter reseeding

In the qemu_early.py shared monitor command above, replace
`--qemu-rng "$RNG_OUT"` with `--dw-jitter "$lab/jent"` and use
`--check-all-uprobes` with the updated product. This command already
receives the AOSP path from --qemu-monitor. Use the same build inputs
as the [single exchange test](#designware-sd-with-a-diagnostic-in-process-jitter-source).
Do not combine it with --dw-crypto-v1 or --dw-withhold-rng.

The accepted guest uses the virtual OP-TEE test HAL. The launcher
omits the virtio RNG device and virtual Rockchip Crypto provider.
The temporary client opens 257 connections to the socket created
by Android init. For each one it reads exactly 496 bytes, checks EOF
and clears the reply on drop. The in-process service obtains a fresh
192-byte input for the reseed after request 256. The reseed marker
is emitted only after the DRBG accepts that input. No bytes are logged.

One ARMv7 trace recorded the first reply at 23.55 s, reseed at
28.83 s and completion of the 257th exchange at 28.83 s of guest
uptime. The client and vdc earlyBootEnded exited with status zero.
Zygote and SurfaceFlinger started at 71.83 and 75.37 s. The test stops
at service startup. It does not show rendered frames, verify a physical
KeyMint implementation or qualify timing noise as an entropy source.
No product files or physical firmware are changed. To replay private
normal.log and secure.log captures, set DW_JITTER_LOGS to their directory
and run test_shared_monitor with PYTHONPATH=polaroid.

#### Pending seeder connections on ARM

Use the private `jitter/probe` generated by the diagnostic build script.
Run the build inside a fresh private directory with an unmodified raw
product image. Keep the temporary system copy off physical devices.

```sh
PORT=$PWD
(
  cd "$PRIVATE_WORK"
  bash "$PORT/polaroid/ram/build-jitter-init.sh" "$AOSP" "$JENT" "$SYSTEM_RAW" reseed
)
python3 -B polaroid/ram/seeder_queue.py "$AOSP" "$PRODUCT" \
  "$EARLY_QEMU_BUILD/arch/arm/boot/zImage" "$PRIVATE_WORK/jitter/probe"
```

This separate diskless guest uses the product Bionic libraries, a
listening socket and UID 1092 with a 64 KiB memory lock limit. The
first 16 connections are pending before the service starts. The harness
then submits batches of 16 and one final request, checks each response
length and EOF, and stops the same service process. Two ARM kernel
builds passed 513 connections across two reseeds. No reply bytes are
logged. This measures service availability without Android init or
SELinux policy enforcement. The collector remains VM-only. These checks
do not establish the quality of an entropy source on the board.

#### DesignWare SD with the virtual Crypto v1 provider

Rebuild the patched IRQ emulator and use a complete local Linux build,
including source, configuration, System.map, Module.symvers and the
ARM build tools. Use the Android VDPU TEE RNG BTF profile with the
counter, wakelock, SLUB and ADC window patches from the kernel guide.
Run the [virtual Crypto v1 probe](kernel/README.md#android-seeder-through-virtual-crypto-v1)
first. Use the same pinned driver source.

In the shared monitor command above, replace `--qemu-rng "$RNG_OUT"`
with `--dw-crypto-v1 "$PRIVATE_WORK/rockchip-rng.c"`. Omit
`--dw-withhold-rng`. The runner checks the linked Android kernel
and the emulator's own generated device tree before adding a virtual
window to the temporary guest tree. The kernel module is compiled
outside the checkout. The shared guest has no virtio RNG device.
Keep this diagnostic initramfs and tree off the physical tablet.
Set DW_CRYPTO_LOGS to a separate private folder containing normal.log
and secure.log to replay the checks in test_shared_monitor.

The local ARM 7.3.9 build produced an 8,775,864-byte zImage with
1,512,688 bytes of decompression margin. The SD guard rejected the
four invalid media configurations. With the accepted card, the kernel
recorded three 64-byte reads from prng_seeder at 17.6 s, followed by
a successful vdc earlyBootEnded at 26.2 s. The Tethering loader loaded
all five expected BPF objects, netd1shot returned zero and netd
started. Zygote and SurfaceFlinger started at 68.6 and 74.2 s.
The kernel build still emitted resolve_btfids warnings. In the guest
ArtTest, ProcessManagement and DisruptiveApp failed to load in that image.
The subsequent [ARM32 Quick build](android/README.md#arm32-quick-entry-probes)
loaded all seven objects. Replace `--check-generic-uprobes` with
`--check-all-uprobes` to require all 15 maps and 25 programs.
This run ends before boot completion and does not test a Wi-Fi link.

#### Sizing the private board image for SDHC

The default diagnostic stays at 4 GiB. Merely extending that file
leaves a short protective MBR and a secondary GPT at the wrong LBA.
In a sparse-file experiment, sfdisk relocation fixed the active GPT
but left the old secondary signature at the 4 GiB boundary.

For a file-only capacity rehearsal use the exact count of 512-byte
sectors, not the advertised capacity. The example is a synthetic size.
Use a private directory outside the checkout. The input must be the
0400 board diagnostic with the normal SD ID block, four checked U-Boot
copies, empty legacy misc command and the four stock-aligned extents.

```sh
python3 -B polaroid/fit_sd_image.py "$RK_SD_DIAGNOSTIC" "$PRIVATE/fitted.raw" --sectors 15523840
sfdisk --verify "$PRIVATE/fitted.raw"
python3 -B -m unittest discover -s polaroid -p test_fit_sd_image.py -v
```

The supported range is above 4 GiB through 32 GiB in 1024-sector
increments. The tool creates a new sparse file. It moves the backup
GPT to the last 33 sectors, updates both headers and the protective
MBR, keeps all partition entries and compares the intervening bytes
with the original. Additional space stays unallocated. In particular
the SD guard still expects the original data length. The 15,523,840
sector image passed the ARM selector replay with the eMMC probe set
to both success and failure. This tests sector reads from the file,
not a real controller's capacity response.

For QEMU add `--dw-gib 8` to the stored-ID-block `--dw-card` command.
The QEMU handoff uses a private temporary directory next to the SD
image if TMPDIR is on a different filesystem. Allow writes in the image
directory or export TMPDIR on the same filesystem as the image. This
keeps the hard link without copying the card. The debugger socket stays
under /tmp. Use the current
timer1-capable emulator. The builder now grows the image before
MiniLoader starts. It reopens that file read-only for the boot block,
metadata, four U-Boot copies, PARM, misc, kernel, ramdisk and device
tree. The DW snapshot uses the same backing file. The rebuilt
guest reported 8.00 GiB, matched the boot UUID, used PL330 for metadata
and system, and reached the Android second-stage exec. The backing
file digest was unchanged. The existing
4 GiB-only tests still require the original source. Both files are
private diagnostics. Neither qualifies a physical card for a restart.

The stored controller model supplies the file length in sectors for
request 7. The pinned ARM routine at offset 0xf98c returns the sector
count minus the 8192-sector firmware offset. This additional diagnostic
call checks the result in both the linked and relocated U-Boot. For
4 and 8 GiB the returned counts were 8,380,416 and 16,769,024. The
15,523,840-sector file returned 15,515,648 in the linked parser.

With a single bank and a full ID block the builder also runs the
MiniLoader with an eMMC response timeout and three unreadable SD copies
of U-Boot. The fourth copy continued through clock setup, relocation,
preboot and bootrk. Linux registers, ramdisk address and final tree
matched the normal path and the separate monitor handoff for both
sizes. Only one Linux run is needed per matching handoff. This starts
with MiniLoader in RAM and cannot establish BootROM fallback or DDR
training. The sector count is simulated, not read from a real card.

#### Checking the exact capacity before Android starts

For a capacity-bound private test, replace `--dw-gib 8` with
`--dw-sectors 15523840` on the same board command. The switches are
mutually exclusive. Use a fresh output and the full ID block profile.
The count is in 512-byte sectors. QEMU 10.2.1 accepts these SD lengths
in multiples of 512 KiB. The example uses a synthetic capacity.

Only this option compiles the decimal sector count into the ARM
ramdisk. After confirming media type SD, PID 1 reads
`/sys/block/mmcblk0/size` on read-only sysfs. It requires an exact
match before checking all four extents, names and partition UUIDs.
The Linux display string rounds capacity to three significant digits
and cannot serve as this check. Earlier images and the existing
`--dw-gib` profiles retain their original partition checks. Copying an
old image with fit_sd_image.py does not add a new PID 1 check.
Rebuild with the desired count to change a bound image.

The builder also boots a control with the same partition entries,
boot UUID and payloads but a different disk length and corrected GPT.
It adds 1024 sectors, subtracting them at the 32 GiB upper limit. The
test requires enumeration of all four partitions and PID 1 in pause
before Android exec or ext4 mounts. The matching disk must reach
Android second-stage init via the normal guard. No real card is used.

The 15,523,840 and 67,108,864 sector images both reached second-stage
init with PL330 DMA, writable metadata and read-only system. Both
controls stopped before mounting the partitions. Linux reported
32.0 GiB for both 67,107,840 and 67,108,864 sectors. The former is
SDHC and the latter SDXC because the Linux MMC driver sets extended
capacity at C_SIZE 0xffff. The log check requires the corresponding
card type even when the displayed capacities match.

The exact-size board test also changes a single bit of partition 3's
UUID in a separate private copy. It verifies both GPT copies and checks
the remaining partition fields. On the 15,523,840-sector image with
4 GiB userdata, Linux enumerated all four partitions. PID 1 paused
before ext4 mounts or Android exec. The original image reached second
stage with an unchanged backing file. This detects a mixed partition
table but cannot detect payload replacement under identical UUIDs.

With a synthetic 31,116,288-sector SDHC card and 4 GiB userdata, both
the capacity and data UUID controls stopped before mounts. The matching
image reached second-stage init over PL330 with writable metadata and
read-only system. All sectors of the backing file remained unchanged.
The size was an example, independent of the physical tablet and reader.

#### More space for Android apps on a private SD image

For a fresh build, add `--dw-data-mib 4096 --dw-sectors 15523840`
to the same board command in place of `--dw-gib`. This creates an
empty 4 GiB ext4 userdata partition. Its usable space is smaller due
to filesystem overhead and Android files. Boot and system offsets
stay fixed. Metadata moves to sector 13,328,384. The builder binds
the new extents and exact card size into the ramdisk together.

The staging file ends 1 MiB after metadata. The final sector count
must exceed 13,461,504 in steps of 1,024 sectors, up to 67,108,864.
The default remains 1,536 MiB of data. Existing images are unchanged.
This option cannot migrate user files or grow an existing filesystem.
Use only private regular files. Do not copy these diagnostics to media.

The 15,523,840-sector image reached second-stage init over DW-MMC
and PL330. Both ext4 volumes extracted from the finished image passed
`e2fsck -fn`. Before first use, data had 1,011,372 free 4 KiB blocks
including 52,428 reserved blocks. The adjacent-size control stopped
before block mounts. A separate disposable VM with the jitter and
software keystore options mounted mmcblk0p3 and started servicemanager
and logd. Software KeyMint, Gatekeeper, keystore2 and earlyBootEnded
passed in that VM. Neither run tested app installation or physical storage.

#### Private normal-mode SD boot block

Add `--sd-idblock "$RKDEV_SRC" "$MINI_LOADER"` alongside
`--selector-record --store-uboot "$RKBIN_INPUTS"` to the board command.
Use the pinned comparison package and public inputs described above.
Set `RKDEV_SRC` to the extracted source directory from the
[Debian Pine64 source archive](https://deb.debian.org/debian/pool/main/r/rkdeveloptool/rkdeveloptool_1.32+pine64git20240226.17823e9.orig.tar.xz).
The helper verifies three source files and uses g++ to compile only
the vendor block formatter and its support routines. No USB utility
is linked or invoked. The normal SD mode is set before calculating
the sector checksums. No eMMC identity or device metadata is copied.

The 69632-byte fixture occupies LBA 64–199. It replaces the synthetic
record in a newly created file after confirming the remainder up to
PARM is empty. The first sector and both payloads match all five eMMC
copies. The other three header sectors differ. A whole-block digest
check covers both the DDR and MiniLoader payloads even when U-Boot
requests only the first four sectors. This is a single SD block.
The four redundant U-Boot copies are a separate region.

To check the finished file, export `RKDEV_SRC`, `MINI_LOADER`,
`RKBIN_INPUTS`, `SD_SELECTOR`, `EMMC_BACKUP` and `RK_SD_DIAGNOSTIC`
(the new private output). Run
`python3 -B -m unittest discover -v -s polaroid -p test_sd_idblock.py`
with Unicorn installed. Check for skipped tests. The final file passed
both simulated eMMC initialization states. Six mutations including
the last byte of FlashBoot were rejected. The normal SD path passed
the board pre-IRQ test. The emulator starts with the separate pinned
MiniLoader executable already loaded in DRAM. ROM media choice, DDR
training and hardware handoff are untested. Keep the image private and
off physical media.

For a combined replay also export SD_DTB and run
`python3 -B -m unittest discover -v -s polaroid -p test_sd_chain.py`.
The vendor host merger links the original DDR 2.03 and MiniLoader 2.25
inputs to the packaged ID block. The test compares the full block at
LBA 64, then passes the emulated DDR bank record to the MiniLoader
model at 0x62000000. After an eMMC response timeout and three failed
U-Boot copies, the fourth reached the reset vector with that record
intact. The separate U-Boot relocation replay used the captured code
and bank record to produce one 1 GiB bank at 0x60000000. It rejected a
one-bit change in the size. Loading each binary into RAM is simulated.
This does not test physical ROM selection or real DDR training.

With the stored record the factory code selected SD mode 1 without
trying the eMMC media driver, including when its simulated probe
was configured to fail. The SD path still checks the eMMC FIFO. The blank control selected eMMC or
returned no active driver on eMMC failure. Both profiles passed the
Linux checks below. These observations begin with U-Boot already in RAM.
They do not establish how the BootROM handles this marker or whether
an earlier stage can start without eMMC.

With `--selector-record`, the relocated preboot code uses the driver
pointer, mode and partition descriptors from that same ARM selection.
It reads a simulated zero PMU reboot word, checks for SD update mode,
samples the three keys and looks up `misc` in the legacy PARM table.
There is no GPT partition named `misc`. The loader requested three
sectors at physical LBA 24608, 32 sectors after the legacy start.
The diagnostic requires the entire 1536-byte command area to be zero.
Both VBUS states passed with 30 simulated idle ADC readings of 1023.

The regression cases stop at alternate branches for a recovery reboot
word, volume up, the fastboot ADC range with VBUS, and the commands
`boot-recovery`, `boot-factory`, `bootloader` and `loader`. An unknown
nonempty command fails the blank-area check. No command handler or
write is needed. To repeat these tests, export `RKRAM_WORK`,
`SD_SELECTOR` and `STOCK_PARM` and run
`python3 -B -m unittest discover -s polaroid -p test_stock_slot_reads.py`.

For the separate recovery test also export `STOCK_RECOVERY` and
`STOCK_DTB` pointing to the private matching images. The fixture
places the recovery capture in a temporary sparse file and writes a
synthetic `boot-recovery` command only in that file. Never put this
fixture on a device. The default card test still requires blank misc.

The relocated ARM code called `bootrk recovery` directly from preboot.
The test continues with the original argument pointers and nested stack.
It checks the header at LBA 114688, kernel at 114720 (14014 sectors),
ramdisk at 128736 (5596 sectors), second header read, RSCE header and
index at 134336 and 134337, then the 79866-byte tree at 134339.
It compares the kernel, ramdisk and tree in emulated RAM to the private
inputs. Blank, unknown and factory commands fail this recovery-specific
check, as do separate one-byte changes to each payload. The test stops
before kernel entry. It does not show that the ROM selects SD, that
recovery starts on hardware or that restoration from failed eMMC works.

The separate `test_recovery_kernel_handoff` continues the single-bank
recovery fixture through selected ARM routines. It preserves the nested
bootrk stack and original board stack ceiling. The recovery name comparison
uses the partition pointer from the command. The argument builder wrote
0xc3524203 once at 0x100a0038 on a temporary emulated PMU page. It added
`0x00002000@0x00000000(parameter)` before the existing partition list,
removed the legacy initrd argument and set `storagemedia=sd`.

The test checks the final 1 GiB memory bank, both initrd bounds starting
at 0x65bf0000 and the unmodified kernel and ramdisk bytes. It observed
R0 = 0, R1 = 3066 and R2 = 0x65600000 at the jump to 0x62000000.
It stops before executing the recovery kernel. This is a replay with the
diagnostic PARM, virtual monitor, modeled board callbacks and selected
bootrk routines. It does not test a physical reboot or restoration.

With QEMU TCG and lzop available, replay the next step from polaroid
using the same private inputs and Unicorn environment:

```sh
python3 -B -m unittest test_stock_slot_reads.SlotReadTest.test_recovery_arm_decompression
```

This checks the entire stock zImage digest before executing its ARM
decompressor in a fresh Cortex-A7 VM. The test transfers the observed
registers, zImage, fixed tree and ramdisk to QEMU. There is no attached
storage or network. A breakpoint stops execution at 0x60008000 before
the first instruction of the uncompressed kernel. All 14278840 bytes
matched the host lzop result, R0 through R2 were preserved and the
82048-byte DTB and 2864840-byte ramdisk remained intact. The VM does
not inherit physical DDR, caches or controller state from U-Boot.

With the same inputs, `test_recovery_start_kernel` continues through
the stock ARM 3.10 assembly entry. Breakpoints derived from the stock
kernel symbols hit the physical MMU switch at 0x608b95e8, then virtual
`__mmap_switched` at 0xc0c252bc and `start_kernel` at 0xc0c257e8.
Before executing that C function, the kernel globals contained machine
ID 3066, DTB pointer 0x65600000 and the Cortex-A7 processor ID. No
drivers or recovery userspace have been exercised by this check.

Run `test_recovery_machine_selection` to continue into setup_arch. The
stock kernel called setup_machine_fdt with 0x65600000, scanned chosen
and memory, and selected `__mach_desc_RK3126_DT`. At arm_memblock_init
the DTB mapped at 0xc5600000 matched the complete relocated tree. All
557 bytes of boot arguments and the terminating NUL matched, as did
the physical initrd bounds. The kernel split the single 1 GiB DT bank
into 512 MiB of low memory starting at 0x60000000 and 512 MiB of high
memory starting at 0x80000000. These are Linux 3.10 mappings before
reservations. They do not measure free memory or physical DRAM health.

At paging_init the kernel passed the RK3126 descriptor again. The
test checks the 32-bit memblock header, both tables and the virtual
initrd bounds. Physical RAM is one continuous range at this point.
The six early reservations in this single-bank simulation are:

| Start | End (exclusive) | Contents |
| --- | --- | --- |
| 0x60004000 | 0x60008000 | Early page tables |
| 0x60008280 | 0x60ecb9fc | Kernel from _stext |
| 0x65600000 | 0x65614080 | Relocated device tree |
| 0x65bf0000 | 0x65eab6c8 | Recovery initrd |
| 0x7f000000 | 0x80000000 | 16 MiB reservation |
| 0x9d400000 | 0x9fc00000 | 40 MiB reservation |

None covers the virtual monitor experiment's 16 MiB at 0x68400000.
Do not assume that this stock layout protects an OP-TEE payload there.
The test does not determine hardware access protection or validate a
monitor load on the physical board.

With the same private inputs and the board QEMU binary, compare the
interrupt controller mappings from polaroid:

```sh
RECOVERY_IRQ_QEMU="$IRQ_QEMU" python3 -B -m unittest test_stock_slot_reads.SlotReadTest.test_recovery_irq_mapping
```

Both diagnostic runs use two Cortex-A7 CPUs, no attached drive and
the same unmodified guest kernel. They reach unflatten_device_tree,
init_IRQ and gic_init_bases. Without the board aliases, a physical
read of GICD_TYPER returns 0xffffffff from the empty PCI window.
With the aliases, the GIC distributor and CPU
interface initialization routines run and handle_arch_irq points to
gic_handle_irq at time_init. This does not verify interrupt delivery.
The guest warns about the missing boot CPU MPIDR in the DT and uses its
fallback map. Continuing separately into clock registration exposed a
NULL pointer during __clk_init. This profile alone cannot reach PID 1.

Run `test_recovery_clock_registration` with the same environment to
compare two diskless board profiles. With GIC aliases alone the ARM
fault context shows a NULL second argument to strcmp inside __clk_init
while registering clk_nandc. With the existing board register models
enabled, including the clock controller at 0x20000000, the stock kernel
reaches console_init, calibrate_delay, rest_init and kernel_init_freeable.
The monitor reports a 24 MHz architected timer. This switches a group
of device models together. It does not isolate a single clock register
or demonstrate a working physical LCD, NAND or eMMC.

For the next stage rebuild the board QEMU with the current
`qemu-10.2.1-gic.patch`. Run `test_recovery_frame_and_rootfs` with
RECOVERY_IRQ_QEMU pointing at that binary. The recovery tests now
back the entire physical range 0x60000000 to 0xa0000000 with QEMU RAM.
This requires 1536 MiB starting at 0x40000000 on virt. The DT still
exposes only the board's 1024 MiB. A shorter mapping produced an
external abort during memcpy after kernel_init_freeable.

In the control, the stock LCDC polls bit 2 at offset 0x10 with zero
timing registers. The diskless timing profile seeds the 1024x600 panel's
1152x616 totals, sync lengths 10 and 2, and active intervals from the
stock tree. It assumes bootloader display setup. At line zero each
frame it latches bit 2, acknowledged with bit 10. This is a limited
model of line zero, not arbitrary line interrupts. Only the diagnostic
test requests this profile. Ordinary Android guests ignore any inherited
MID4X10_STOCK_TIMING environment variable.
The stock kernel entered populate_rootfs and returned zero to
do_one_initcall. Without OS SRAM the next fault was in the DDR
frequency initialization path, executing 0xffffffff at 0xe0914e34.
The timing profile now also backs the aligned 8 KiB SRAM bank at
0x10080000. The stock DT assigns the last 0x1c00 bytes to Linux for
executable SRAM. The separate MiniLoader vectors profile stays off.

The same test follows run_init_process("/init") into the diagnostic.
It checks syscall arguments using QEMU's private GDB socket. The
program checks its own PID before the first write. It mounted proc
with flags 15 (read-only, nosuid, nodev, noexec), reported 3.10.0 and
a positive MemTotal, emitted the waiting marker and entered sys_pause.
The checks observe buffers on entry to sys_write. They do not prove
that a physical console received output. No storage was attached to
Linux. The original factory recovery application never ran. This does
not establish a hardware rollback path or a boot of Android 17.

#### Stock Linux SD partition discovery

Build the patched ARM QEMU with CONFIG_PL330=y as shown above. From
polaroid, with the same private recovery inputs, run

```sh
RECOVERY_SD_QEMU="$IRQ_QEMU" python3 -B -m unittest -v test_stock_slot_reads.SlotReadTest.test_recovery_sd_partition
```

Check that the test ran. This attaches a separate sparse 4 GiB file
under snapshot mode only to the Linux phase. It contains a synthetic
MBR and a test sector at LBA 9024. U-Boot's earlier SD reads use the original
fixture. The test stops at pl330_probe, dw_mci_edmac_init, mmc_blk_probe
and msdos_partition. At add_partition the guest passed partition 1,
start 9024 and length 17835 in 512-byte sectors.

The optional recovery_sd build of the diagnostic PID 1 first mounted
sysfs read-only with flags 15. It required exactly `SD\n` from
/sys/block/mmcblk0/device/type before mounting devtmpfs. The diagnostic
opened /dev/mmcblk0 read-only, sought to byte 4620288 and
read 512 bytes. The debugger checked those syscall arguments. PID 1
compared the marker and all trailing bytes with a known pattern. A
second run with the final bit flipped reported failure. Both entered
sys_pause without mounting a partition. The MBR and sector matched
their initial values after each run. In a third run the debugger
substituted `MMC\n` and the matching return count at the sys_read
return boundary. Breakpoints on sys_mount and sys_open remained armed
through failure and sys_pause. This simulates the type reported by
the tablet, without attaching an eMMC. The check is not protection
against hotplug or a malicious device. This diagnostic assumes that the
synthetic card is the only disk. Never run it on a tablet where the
same device name can refer to internal eMMC.

The stock driver chose external DMA even with the PIO host configuration.
Without a channel it dereferenced NULL at dw_mci_edmac_init+0x68.
The 4 KiB PL330 model also needs its PrimeCell IDs at the end of the
16 KiB DT window. Without DMA flow control, the controller read the
empty FIFO before ACMD13. The model now holds request 10 while DMA
is disabled or no transfer is pending. Only event 0 and the abort IRQ
are routed for this isolated client. The Android SD guest defaults to PIO unless --dw-dma is selected.

The result covers discovery and one payload sector. It does not test SD writes, a
filesystem, physical signals, the Android 17 kernel's DMA support or
the BootROM's choice of boot medium.

#### Stored boot record continuation

The test stubs fastboot setup, delays, logging and display/power checks.
After preboot returns, the stored-record test calls the relocated
`bootrk` handler with the compiled default command as its only argument.
It models absent overrides for `bootm_low` and `bootm_size`. The handler
selected `boot` and initialized a 128 MiB logical memory block (LMB)
window. It reserved the first 56 MiB and kept two overlapping ranges
from SP minus 64 KiB and SP minus 4 KiB to the top of the window.
The FDT and Linux handoff tests use all three entries. With the board
image the kernel reached the pre-IRQ checkpoint. Separate negative
tests changed the command, partition name and memory bank size in
emulated RAM. All three stopped before a slot read.

The diagnostic invokes the handler directly, skipping the shell parser.
It does not prove which command a live U-Boot environment would run,
whether the battery allows startup, or behavior after a failed boot.

The builder checks ext4 read-only, verifies SDK 37 and the tablet fstab,
and compares all 2 GiB of system after writing the private file. The
4 GiB GPT has a 12 MiB boot slot, 1536 MiB of fresh data and 64 MiB of
metadata in addition to system. The first-stage guard binds the boot
UUID and all four partition extents. Only CPU0 is listed. The board
SD pins and console are checked again after the ARM loader fixups.

In the recorded test, relocated bootrk read the 29681-byte DTB from
the boot slot. A separate QEMU process took the registers and the
resulting tree without PCI, interrupt controller or timer substitutions.
At Image entry the 1589248-byte ramdisk and 32896-byte final tree
matched. Linux parsed the boot configuration, reserved CMA and excluded
the simulated 16 MiB trust range. At `init_IRQ` its command line matched
the loader output byte for byte. Only then did the builder retain the
file with mode 0400. This test ends before interrupt setup, card probing,
PID 1 or KeyMint. It provides no evidence of real BootROM selection.

### SD discovery with firmware-supplied boot arguments

The Rockchip reference U-Boot implementation in
`common/cmd_bootrk.c` sets bootargs after board-specific processing.
The physical firmware's final command line for a custom kernel remains
unknown. Rebuild the SD profile with `polaroid/kernel/build-sd.sh` and
add `--bootconfig` to `sd_boot.py` or `image_boot.py` to test losing the
two Android arguments. Leave the option out for older test kernels.

The SD kernel processes XBC without requiring a bootconfig argument.
The packer places zero padding after gzip and the Linux bootconfig
footer at the end of the last 16 KiB ramdisk page. Both hardware and
the generated boot partition UUID are in XBC. The board DT still has
both, while the QEMU kernel command line omits them. Other kernel
options are retained. The Linux host bootconfig tool read both fields.

With this option the diagnostic harness first supplies a different
UUID in a valid XBC alongside the correct command line UUID. Android
17 init timed out looking for the boot partition before mounting system,
as expected from GetBootPartUuid in system/fs/fs_mgr/libfstab/fstab.cpp.
Using the actual packed ramdisk then passed two consecutive virtual boots
with `--full-ram --stock-layout PARM --data-mib 4096 --reboot` and the
private selector test. The complete diagnostic image used 10,354,688
of 12,582,912 bytes. This tests early Android services on virtual SDHCI.
It does not test the physical controller or the full framework.

### Recovering two stock apps on the host

The original candidate has 308 marked sectors across 75 filesystem
blocks. The ext4 bitmap identifies 53 of those blocks as free. The other
22 contain 96 marked sectors across 11 files. Other partition captures did not resolve them. A search for matching data at
**different** offsets identified two redundant APK extents in free space.

Use the original, unchanged 2 GiB candidate, a new private directory
outside this checkout, e2fsprogs, Java and the local AOSP apksigner.
Allow over 2 GiB for one attempt. The command performs no device I/O.

```sh
python3 -B polaroid/recover_stock_apps.py /private/candidate.img \
    /private/new-recovery "$AOSP/prebuilts/sdk/tools/linux/lib/apksigner.jar"
```

The script verifies the two file extents, checks the duplicate blocks
against the free-space bitmap and rejects any inconsistent unmarked
sectors. Only damaged sectors get replaced. Each resulting APK must
match the previously recovered SHA-256, pass ZIP CRC checks and verify
with apksigner for API 22. These signatures check internal consistency.
They do not establish the provenance of an entire ROM. The tool reads
both files back through ext4 and compares the full copy against the
source plus the expected changes. Keep all output private, including
any partial output left after a failed check.

| Stock app | First block | Duplicate block | Recovered sectors |
| --- | ---: | ---: | ---: |
| FotaUpdateReboot | 13354 | 177401 | 8 |
| Gmail2 | 14761 | 178808 | 28 |

Two runs produced byte-identical copies. Both apps passed APK v1
signature verification. A separate disposable copy passed e2fsck -fn
after correcting the resize inode (7) with e2fsck. Only blocks 0 and
51 changed in that experiment. The script leaves filesystem metadata
unchanged.

### Complementary GmsCore capture

The two-app recovery leaves 272 marked sectors, including 60 in 14
allocated blocks. An earlier isolated GmsCore read contained valid data
for four sectors starting at APK sector 21612. Use the same command with
an additional `--gms-capture /private/gms3.img` and a fresh destination.
The capture must be the stock APK, optionally padded to a sector boundary.
The tool rejects mismatched unmarked sectors. It checks the fragment
digest, ZIP CRC, reconstructed classes3.dex digest, DEX header and APK
manifest entry before applying the four sectors. This only repairs that
DEX entry. The APK still fails a full integrity check.

The optional ARM helper in `ram/stock_cache.c` surveys only the 14
originally affected pages of the nine remaining system files. It checks
file lengths and uses mincore without reading file contents by default.
Each flag follows the file/page order in the source. R means resident,
a dash means absent and E means unavailable. A separate build with
COPY_RESIDENT emits P and 4096 private bytes for each resident page.
Keep the capture outside the checkout. Eviction after mincore could
still cause I/O, and opening files may require metadata access.

On stock Android 5.1.1 the helper ran from a temporary /dev tmpfs directory.
Eight resident pages still contained markers in all 36 affected sectors
they covered. The six other pages were skipped. No page was used for
repair. The temporary directory was removed and the ADB shell returned
to UID 2000. Avoid repeating block scans on the failing device.

### Reconstructing the stock resource tables

Use the original candidate with a fresh private destination. The optional
`--resources` repair runs independently of the DEX capture. Leave out
`--gms-capture` if that file is unavailable. The original two-app
operation and the DEX-only option still work without `--resources`.

```sh
python3 -B polaroid/recover_stock_apps.py /private/candidate.img \
    /private/new-recovery "$AOSP/prebuilts/sdk/tools/linux/lib/apksigner.jar" \
    --resources --gms-capture /private/gms3.img
```

This applies only to the exact stock files checked by the tool.

* LatinIME has four marked sectors in a run of consecutive string
  references. Reconstructing the 128 records across that gap restored
  the APK. ZIP CRC, the full file digest and API 22 v1 signature passed.
  Runs with and without the separate DEX capture produced the same APK.
* In GmsCore, the affected range of the Catalan index holds absent
  entries. The Norwegian table shares its index and keys with the Polish
  table. The repair preserves 23 surviving Norwegian string IDs and
  corrects four references using the global pool. The entire reconstructed
  resources.arsc passed CRC, SHA-256 and the APK manifest digest check.
  This checks one entry and does not authenticate the damaged APK.
  Android 17 aapt2 parsed both restored resource tables.

| Recovery options | Marked sectors in allocated blocks | Affected allocated blocks |
| --- | ---: | ---: |
| Original image | 96 | 22 |
| Two apps | 60 | 14 |
| Two apps and DEX capture | 56 | 13 |
| Two apps and resource tables | 48 | 11 |
| Two apps, DEX capture and resource tables | 44 | 10 |

**Do not flash system.incomplete.** With both options, 256 markers remain,
including 212 in free space. Eight files are affected. GmsCore still has
one bad ZIP entry (classes.dex) out of 4368. The others are Music2,
Velvet, libwebviewchromium.so, libmdnssd.so, libpac.so,
libstagefright_soft_aacenc.so and the en-US rescoring model.

### Optional stock ELF reconstruction

Keep the previous copy. Adding `--libraries` to the resource and DEX
command above creates a new experimental copy with three library repairs.
Use the unchanged original image and another new private output directory.
This option has no effect on the tablet.

| Library | Primary block | Free-space block | Evidence for the four replacement sectors |
| --- | ---: | ---: | --- |
| libmdnssd | 111698 | 267035 | Matching code and surviving constants. Section metadata differs because the alternate has no debug link. |
| libpac | 112293 | 267760 | Identical comparable bytes apart from the debug link CRC outside both loadable segments. The alternate has 12 bad sectors elsewhere, all excluded. |
| libstagefright_soft_aacenc | 116720 | 271508 | Matching relocations and an independently derived GOT. Other differences are debug metadata and compiler timestamps. |

The tool verifies the file extents, unallocated donor blocks, donor
hashes, damaged ranges and reconstructed file hashes. It compares all
remaining data after accounting for the listed differences. It keeps
stock metadata and timestamps. These hashes identify repeatable results
on this tablet. No independent factory checksums were available.

The provisional mDNS repair replaces a version string in a marked sector.
The original system copy and a separate Loader sample contain an October
2015 timestamp there. The donor says September 2015. The following
read-only check reproduces the provisional result, compares the four
damaged sectors and evaluates a second candidate in memory. Only nine
timestamp bytes change. Repeated damaged reads cannot establish the
original file contents. Neither candidate is approved for flashing.

```sh
python3 -B polaroid/check_mdns_stamp.py "$STOCK_SYSTEM" "$LOADER_SAMPLES/sample-1499816"
```

The AAC library has 88 global-data relocations, three reserved words
and 493 jump slots. The intact metadata predicts the whole table,
including the 2048 damaged bytes. With the GOT masked in each of the
other 18 software codecs, the same method reproduced all 16 compatible
tables exactly and rejected the two other layouts. To repeat that test
and the library comparisons, set STOCK_SYSTEM to the original private
image before any library repair.

```sh
STOCK_SYSTEM=/private/candidate.img python3 -B -m unittest discover -s polaroid -p test_stock_elf.py
```

Two runs with all options produced identical 2 GiB files. GNU readelf
and LLVM readelf parsed all three restored libraries. Runtime checks follow below.
Of 132 APK and JAR archives under app, priv-app and framework,
129 passed ZIP integrity checks. GmsCore, Music2 and Velvet failed.

**Do not flash this copy.** It still has 244 markers, including 32 in
seven allocated blocks across the three APKs, libwebviewchromium.so
and the en-US rescoring model. The remaining 212 are in free space.
A verified restore source and a consistent userdata backup are still
required before destructive work.

### Recovering the final five marked files

Use the output of the preceding full recovery, including the GmsCore
capture, resource repairs and library candidates. This optional step reads
five **private reference files**. No external package is installed or run.
The files are identified by their SHA-256 values in recover_references.py.
Use only copies you may legally use for this device. Keep them outside
the fork. These are comparison sources, not factory restore images.

| Reference filename | Source revision and path |
| --- | --- |
| Music2.apk | [Slim GApps 16a59a2](https://github.com/dankoman30/slim_gapps/tree/16a59a25b79fedf626f4dbfa73389be3e7138bfa) `structure/system/app/Music2/Music2.apk` |
| Velvet.apk | Same revision, `structure/system/priv-app/Velvet/Velvet.apk` |
| rescoring_lm | Same revision, `structure/system/usr/srec/en-US/rescoring_lm` |
| GmsCore.apk | [Slim GApps 2fe28eb](https://github.com/dankoman30/slim_gapps/tree/2fe28eb6d10c2e44fc1134aa47a6ece980a324c5) `structure/dynamic/PrebuiltGmsCore/arm/priv-app/PrebuiltGmsCore/PrebuiltGmsCore.apk` |
| libwebviewchromium.so | [WebView 43.0.2357.121](https://github.com/Fusion-Rom/android_frameworks_webview/commit/3bd8c2d47faf5e261d0463dc36075afb79b8d283) `chromium/prebuilt/armeabi-v7a/libwebviewchromium.so` |

```sh
export REFERENCE_INPUT=/private/prior-recovery/system.incomplete
export REFERENCE_DIR=/private/references
python3 -B -m unittest discover -s polaroid -p test_recover_references.py
python3 -B polaroid/recover_references.py "$REFERENCE_INPUT" "$REFERENCE_DIR" \
    /private/new-reference-recovery "$AOSP/prebuilts/sdk/tools/linux/lib/apksigner.jar"
```

Only the 32 marked sectors in the seven remaining allocated blocks change.
Both 2 KiB flanks must match before copying a range. Music2 and the speech
model match their references in full after repair. GmsCore uses one range
of compressed classes.dex. Velvet uses two image ranges. WebView uses a
single range of shader strings. The donor WebView library differs elsewhere,
so replacing it wholesale would invalidate the original signature.

The repaired Music2 and GmsCore APKs passed apksigner for API 22. Velvet
and WebViewGoogle list native libraries in their signed manifests that
the OEM stored separately. Verification passed on disposable APK copies
with these entries reattached. The output preserves the OEM layout.
The speech model has no independent signature. Two runs produced identical
images. All 132 APKs and JARs in app, priv-app and framework passed ZIP
checks. The remaining 212 markers are in unallocated blocks.

**Do not flash this copy.** Read-only e2fsck still reports the original
resize inode 7 size mismatch. On a separate disposable copy, e2fsck
corrected the size and a subsequent e2fsck -fn passed. The recovery script
leaves filesystem metadata as found. File checks cannot certify the three
provisional library repairs, the complete factory image, the bootloader
restore path or a consistent userdata backup.

### Exercising the three repaired ARM libraries

Use a separate output directory for the Android 5.1.1 test kernel.
The old V8 runtime accesses the ARM vector page and faults without
KUSER_HELPERS. The compatibility switch applies only to this probe.
Keep the Android 17 kernel configuration unchanged.

~~~sh
polaroid/kernel/build-probe.sh --stock-compat "$LINUX" "$STOCK_OUT"
python3 -B polaroid/ram/stock_smoke.py "$AOSP" \
    "$STOCK_OUT/arch/arm/boot/zImage" /private/final/system.incomplete
~~~

With Linux 7.3.9, the script checked the three candidate hashes and
loaded the private Android 5.1.1 linker and 38 libraries in a diskless
512 MiB Cortex-A7 QEMU guest with no network adapter. A copy from before
the ELF repairs failed the libmdnssd hash check before guest startup.
The old linker warns about DT_FLAGS_1=0x8000001 from the modern PIE
toolchain. The test requires all of the following and a clean exit.

- DNS-SD escapes a dot inside a service instance name.
- V8 executes a local proxy script returning DIRECT and PROXY for two
  different host names. Neither route is contacted.
- The AAC LC encoder consumes stereo PCM at 44.1 kHz and produces at
  least three ADTS frames with matching lengths and channel declarations.

These checks exercise selected code paths only. They cannot establish
byte identity with the original firmware or verify restoration on hardware.

### Rehearsing stock partition recovery in QEMU

Use a fresh virtual kernel directory and private copies of the final
reconstructed system, boot-region captures, references and DTB from
the preceding checks. Allow at least 5 GiB free next to the system file
on a filesystem supporting sparse files. The temporary disk has a
logical size of 30,777,344 sectors. There is no device or output argument.

~~~sh
polaroid/kernel/build-virt.sh --stock-compat "$LINUX" "$VIRT_STOCK"
python3 -B polaroid/ram/stock_smoke.py "$AOSP" \
    "$VIRT_STOCK/arch/arm/boot/zImage" /private/final/system.incomplete \
    --rehearse "$CAPTURES" "$REFERENCES" "$STOCK_DTB"
~~~

The virtual kernel enables the legacy ARM helper page and command-line
partitions for this test. The Android 17 product does not inherit these
settings. The rehearsal rechecks the ID blocks, Rockchip parameters,
U-Boot replicas and active payloads. It stages a temporary system copy
and adjusts only the resize inode's low size field at byte 210436 from
197189632 to 201396224. It checks inode placement, requires all 212
remaining marked sectors to be in free blocks and runs read-only
`e2fsck -fn`. No automatic repairs run on the input.

The rehearsal writes and reads back the active RSCE, standalone kernel,
boot, recovery and 2 GiB system in a disposable file at the physical
offsets from the active parameter record. The loader, stale backup,
userdata and other untested areas are absent. The guest sees a read-only
virtio disk. Linux receives the validated partition map through
`blkdevparts`. PID 1 starts a child which checks the virtual disk size,
read-only flag, system geometry and userdata start. It mounts vda11
at /system without journal replay and checks that opening build.prop
for writing fails with EROFS. Only the test executable and PID 1 enter
the ramdisk. The stock linker and libraries must load directly from ext4.

On Linux 7.3.9 the read-only mount, DNS-SD, V8 proxy script, AAC encoder
and guest reboot passed. A comparison with the second reconstruction
confirmed the original input remained unchanged. This tests partition
placement and selected Android 5.1.1 libraries. It does not exercise the
Rockchip loader, boot the factory OS or establish a safe hardware restore.
The logical userdata checks below are separate. A verified hardware recovery route is still missing.
Do not flash the rehearsal disk or the provisional system copy.

### Factory init mount rehearsal

Run only in an isolated Linux test environment with trusted local inputs.
The legacy kernel is for this QEMU experiment only. Keep the Android 17
build and the physical device separate. Use a fresh Linux 4.9.337 source
tree, an empty build directory outside the repository, GCC 12 for ARM,
GNU cpio, e2fsprogs, unshare and QEMU with seccomp support. In this
experiment binutils 2.46 needed the equivalent GNU assembler section
flags in three ARM files. Apply that syntax adjustment only to a private
copy of the legacy sources.

```sh
export ARCH=arm CROSS_COMPILE=arm-linux-gnueabihf-
sed -i '/[.]section/s/#alloc, #execinstr/"ax"/; /[.]section/s/#alloc/"a"/' \
  "$LINUX49/arch/arm/mm/proc-v7.S" "$LINUX49/arch/arm/boot/compressed/head.S" \
  "$LINUX49/arch/arm/boot/compressed/piggy.S"
make -C "$LINUX49" O="$GUEST_OUT" HOSTCFLAGS="-O2 -fcommon" \
  KCONFIG_ALLCONFIG="$PWD/polaroid/kernel/stock-guest.config" allnoconfig
make -C "$LINUX49" O="$GUEST_OUT" HOSTCFLAGS="-O2 -fcommon" zImage
python3 -B polaroid/stock_guest.py "$EXPECTED" "$BOOT_CPIO" \
  "$GUEST_OUT/arch/arm/boot/zImage" "$RECOVERED_SYSTEM"
```

Supply absolute paths with no symlink or parent traversal. EXPECTED
is a private file with three independently trusted lowercase SHA-256
digests, one per line in ramdisk, kernel and system order. Verify the
provenance of each input before recording it. The system input is the
2 GiB reconstruction, not a device. Only regular files are accepted.
The runner pins read-only descriptors, uses a network namespace without
a guest NIC and appends a temporary virtio fstab to the uncompressed
factory boot CPIO. It attaches the system read-only, creates fresh ext4
cache, metadata and data images without huge_file, and discards all
guest files at the end of a bounded 35-second trial.

Linux 7.3.9 with the old policy denied file mappings and factory init
could not find the block nodes. On 4.9.337 with the same factory policy
enforcing, fs_mgr mounted all four volumes in repeated trials. The trace
also showed healthd and installd. A later data remount used an unsupported
background_gc option and healthd lacked wake alarm permission and battery
devices. The check covers initial mounts and the enforced healthd event.
It cannot validate a full boot, shutdown, real userdata or eMMC recovery.

For a second, explicitly modified guest run, add the following flag.

```sh
python3 -B polaroid/stock_guest.py --ext4-remount "$EXPECTED" "$BOOT_CPIO" \
  "$GUEST_OUT/arch/arm/boot/zImage" "$RECOVERED_SYSTEM"
```

The stock fstab and the running tablet identify /data as ext4.
The original post-fs-data command in init.rockchip.rc also passes
`background_gc=on`, which the test kernel rejected. This mode checks
the entire remount line and removes only that option from a temporary
ramdisk overlay. It keeps nosuid, nodev, seclabel and errors=panic.
In the modified guest, vdd remounted with user_xattr, acl and errors=panic.
This does not explain the physical eMMC errors and is not a repair for them.

### Factory graphics diagnostics in QEMU

For these optional tests, rebuild the Linux 4.9.337 guest above in a
separate output directory with CONFIG_FB, CONFIG_FB_VIRTUAL and
CONFIG_FB_MODE_HELPERS enabled. Prepare a separate digest list for
the new kernel and the same two stock inputs. Use this kernel for
both controls. Each command diagnoses a **repeated failure**. A zero
exit code means the expected crash was reproduced.

```sh
for mode in stock vfb; do
  python3 -B polaroid/stock_guest.py --ext4-remount --graphics "$mode" \
    "$FB_EXPECTED" "$BOOT_CPIO" "$FB_OUT/arch/arm/boot/zImage" "$RECOVERED_SYSTEM" || exit 1
done
```

Both modes replace the temporary shell console command with filtered
logcat under its original shell identity. The stock control reproduced
the framebuffer open failure. The vfb control adds a virtual framebuffer
and selects gralloc.default in the disposable ramdisk. SurfaceFlinger
recognized 1024×600 with a 1024×1200 virtual surface at 32 bits per
pixel. Mali EGL initialization still returned EGL_BAD_ALLOC. The process
aborted without a suitable EGL configuration. Neither result tests
physical display hardware or establishes a usable recovery image.

### Private logical userdata backup

Two file-level passes over live /data produced identical byte streams.
Each pass had matching metadata inventories before, during and after the
copy, including inode numbers, ownership, permissions, modification and
change times, link targets and extended attributes. No raw eMMC reads
were requested. The second pass added no sectors to the userdata read
counter. ADB was returned to the ordinary shell identity. The Android 17
static toybox build failed during startup on Linux 3.10 due to missing
MADV_WIPEONFORK. The successful reader used a static ARM musl build in
temporary RAM storage. Keep all captures and local tooling private.

The private PAX pair omits regenerable dalvik-cache and one runtime
socket. It preserves 384 regular files, 352 directories and 97 symlinks.
SELinux labels and other extended attributes use both SCHILY and
LIBARCHIVE headers. GNU tar may warn about the extra LIBARCHIVE and
hdrcharset keys. Listing an archive does not prove metadata restoration.

Run this check only on the trusted private pair and the earlier shared
media checksum list. It requires Python 3.11 or newer. It checks matching
archives and the recorded inventory, rejects aligned read-error markers,
compares both encodings of the attributes and checks all seven media
hashes. It never follows archive symlinks. SQLite gets private temporary
copies with their matching WAL or rollback journals and regenerates
shared memory. All 40 integrity checks passed. Android collation names
are registered with callbacks that fail if an actual comparison is
needed. The four APK checks cover ZIP integrity only.

~~~sh
python3 -B polaroid/check_userdata.py "$CAPTURES/logical/userdata-a.tar" \
    "$CAPTURES/logical/userdata-b.tar" "$CAPTURES/MEDIA.SHA256"
~~~

The copies are on one host. This is a repeatable live logical backup,
without an atomic filesystem snapshot or a proven restore on the tablet.
Do not erase userdata.

### Rehearsing logical userdata restoration

Use the trusted pair above, the Android 17 checkout and the virtual ARM
kernel from the stock system rehearsal. The tool accepts no destination.
Use a private temporary directory with about 512 MiB of free space.
The guest ramdisk contains personal data and is discarded after the test.

~~~sh
python3 -B polaroid/rehearse_userdata.py "$AOSP" \
    "$VIRT_STOCK/arch/arm/boot/zImage" "$CAPTURES"
~~~

When the original collector files are available, append
`--check-captures` to the rehearsal command. This requires
`logical/checksums.private` and six separate files under `logical/`
(`first` and `second`, each with `.before`, `.copy` and `.after`).
The checklist covers the collector files, not the derived tar archives.
The tool checks all six SHA-256 digests, requires identical passes and
compares the two matching archives against the source contents and
metadata in collector order. One runtime socket is omitted. No paths
from the checksum file are used as restore destinations. Keep these
files private. The checklist detects accidental changes but does not
authenticate the backup.

Both source passes and all four inventories matched in the local trial.
The two ARM boots then restored and verified 833 entries with clean
filesystem checks. This snapshot predates the journal failure and
cannot recover later changes. To include the collector check in tests,
set `USERDATA_COLLECTOR="$CAPTURES/logical"` for `test_capture.py`.

On this host, direct tar import with mke2fs 1.47.2 left the data directory
without its SELinux label. Instead the tool builds an ARM musl PID 1 and
creates a fresh 256 MiB ext4 file. The first QEMU boot writes the contents
of the first archive directly to the root of that filesystem, mounted at
/data. The second boot uses a read-only virtio device with journal replay
disabled. It compares all entries against the second archive. Both guests
use a 512 MiB Cortex-A7 machine without networking. The mount forbids
execution, setuid and device nodes. No restored code runs.

The checks cover the contents of all 384 files, 352 directories, 97
symbolic link targets, numeric owners and groups, modes, nanosecond
modification times, SELinux labels and the binary restorecon attribute.
The guests check stored labels before loading any Android policy. This
tests preservation of metadata, not app access under a running framework.
Creation and inode change times are not restored. Both unmounts and
read-only e2fsck checks must succeed. The image is a filesystem test
fixture with no physical partition map. Keep the two original archives.

To include the full rehearsal and an intentionally incorrect label on
the second boot in the test suite, use the following environment.

~~~sh
USERDATA_PRIVATE="$CAPTURES" RESTORE_AOSP="$AOSP" \
    RESTORE_KERNEL="$VIRT_STOCK/arch/arm/boot/zImage" \
    python3 -B -m unittest discover -s polaroid -p test_restore_data.py
~~~

## External storage boot experiment

The [microSD kernel](kernel/README.md) omits the eMMC controller and
disables the conflicting UART2 pins. The [Android 17 SD tests](android/README.md#test-android-17-init-from-a-virtual-microsd-card)
exercise partition selection, read-only mount, second-stage init and
RAM swap on a virtual card. The physical tablet remains on stock 5.1.1.
No standalone boot from removable media has been demonstrated.

### ARMv7 color conversion on the physical RK3126

Use the completed Android 17 product output, including the static libyuv,
Bionic and toybox Rust dependencies. The build writes to a new external
directory. The test rebuilds in a temporary directory and runs both programs
in separate diskless Cortex-A7 guests. Neither command connects to a tablet.

```sh
export YUV_AOSP="$AOSP" YUV_OUT="$AOSP/out-mid4x10" YUV_KERNEL="$VIRT_ZIMAGE"
polaroid/ram/build-stock-yuv.sh "$YUV_AOSP" "$YUV_OUT" "$NEW_PRIVATE_DIRECTORY"
python3 -B -m unittest discover -s polaroid -p test_stock_yuv.py -v
```

Both variants passed on Linux 7.3.9 in QEMU. The physical test used the
stock Android 5.1.1 shell at UID 2000, with a unique temporary directory
on /dev tmpfs. The host compared each executable with its readback before
execution and removed the executable and directory afterwards. No reboot,
flash, root shell, camera access or display output was needed.

* The static Android 17 Bionic probe aborted before conversion on Linux
  3.10 with `arc4random data MADV_WIPEONFORK failed: Invalid argument`
  (exit 134). See bionic/libc/upstream-openbsd/android/include/arc4random.h.
  Keep the newer kernel and Bionic's fork protection. Do not retry this
  variant on the stock kernel.
* The freestanding standalone_yuv binary uses the same product libyuv
  archive without starting Bionic. It checked the kernel's NEON capability
  and 4096-byte pages, converted 600 synthetic I422 rows of 1024 pixels
  each to ARGB using BT.601, compared all four bytes per pixel with the C
  routine and checked opaque alpha. The physical run exited 0. This covers
  CPU pixel conversion only. Video decoding, GPU composition, panel scanout
  and Android 17 startup still need independent device tests.

### Firmware memory banks in the ARM SD experiment

Rockchip reference U-Boot 1ab854d uses a
[DRAM base of 0x60000000](https://github.com/rockchip-linux/u-boot/blob/1ab854d6bb36a46c10ef93f36a8040145faceb25/include/configs/rk30plat.h#L18)
and a [default TrustOS load offset of 132 MiB](https://github.com/rockchip-linux/u-boot/blob/1ab854d6bb36a46c10ef93f36a8040145faceb25/tools/loaderimage.c#L52-L59).
The [reference DDR code](https://github.com/rockchip-linux/u-boot/blob/1ab854d6bb36a46c10ef93f36a8040145faceb25/arch/arm/cpu/armv7/rk32xx/ddr.c#L183-L194)
can split a bank using metadata from an earlier stage. The tablet has a
different U-Boot build and no named trust partition among the 13 PARM
entries. The stock kernel reports one bank from 0x60000000 to 0xa0000000
(exclusive) and no memblock reservation overlapping the test range.

For an offline experiment, add `--trust-gap` to the Android PARM test.

```sh
python3 -B polaroid/qemu_early.py "$ANDROID_BUILD" --full-stock "$STOCK_DTB" \
    --rockchip-fixups --loader-fdt "$SD_SELECTOR" --trust-gap \
    --product "$PRODUCT" --tablet-system "$TABLET_RAW" --qemu-dual \
    --stock-slot "$BOOT" "$RECOVERY" "$PARM" --loader-args android
```

The replay feeds a synthetic DDR handoff to the pinned stock ARM routine
at payload offset 0x1a60. At 0x62000000 it reads the bank count, then
separate arrays of 64-bit bases and sizes starting at offset 8. The
routine fills the board descriptor, terminates the bank list and sets
a separate 128 MiB boot workspace. The test checks all three results
and removes the temporary handoff mapping before ramdisk relocation.
The simulated address for the reference TrustOS parameters at 0x62200000
remains unmapped. This path requires the earlier firmware to supply any
split in the DDR table. It cannot establish how the original first stage
constructs that table.

The two-bank test passes the resulting descriptor to the ARM FDT fixup.
The gap starts at 0x68400000 and its **assumed** size is 16 MiB. The
original fixup propagated both banks. With the existing `mem=1024M`
argument Linux 7.3.9 recreated the contiguous range. Only the new test
mode omits that argument from the temporary tree. It checks both bank
extents, the 32 MiB logo window, CMA and the managed page count. All
4096 excluded pages stayed outside Linux memory after bootconfig parsing
and at IRQ initialization. The two-core run reported 940136 KiB managed.
Android init mounted metadata, system and data and started servicemanager
and logd. The RNG timeout and repeated keystore2 aborts remained.

No firmware was loaded into the gap. This does not establish hardware
isolation, DMA protection, firmware entry or a usable physical load address.
Keep the test confined to the emulator.

### Android slot with a virtual OP-TEE monitor

Use the [SD kernel with the OP-TEE client](kernel/README.md#android-sd-kernel-with-the-op-tee-client-built-in)
and its matching single-core `--virt-rkram` monitor. Use private copies
of the stock boot, recovery, parameter and selector inputs above. Supply
the Android 17 product directory including system.img and the matching
registry test library. This run needs the same build tools as
`tee_image.py`, Unicorn 2.1.4 and the ARM cross binutils.

```sh
python3 -B polaroid/qemu_early.py "$TEE_SD_OUT" --full-stock "$STOCK_DTB" \
    --rockchip-fixups --loader-fdt "$SD_SELECTOR" --trust-gap \
    --product "$PRODUCT" --qemu-monitor "$RKRAM_WORK" "$AOSP" "$NEW_HAL/libhal_check.so" \
    --stock-slot "$BOOT" "$RECOVERY" "$PARM" --loader-args android
```

The test stages a diagnostic KeyMint HAL in a disposable system copy,
packs and checks the legacy boot slot and executes the original ARM
selector, argument builder and FDT fixups under emulation. The temporary
tree uses CPU ID 0, the virtual GIC, the architectural timer, PCI SDHCI,
PL011 and the SMC interface. The temporary tree disables the absent RK
SD and I2C controllers. The packed board DTB remains unchanged. QEMU
loads the verified kernel at the Android header address, the relocated
tree at 0x65600000 and the read-back ramdisk at 0x65bf0000. The virtual
monitor starts separately from the emulated bootloader routines.

Add `--loader-entry` to the command above to model an already initialized
OP-TEE when bootrk enters Linux. With a modular virtual RNG also add
`--qemu-rng "$VIRT_RNG"`. The virtual firmware sets LR to 0x63000000
before OP-TEE. After the nonsecure stub verifies UID, capabilities and
shared memory, it restores the Linux arguments and the bootrk return
address. The zImage now starts at the loader override 0x62000000. Its
12 MiB limit keeps it below the stub. The live ramdisk is at 0x65bf0000.

A private GDB socket observes r0-r2, LR and PC at zImage entry and
r0-r2 and PC at 0x60008000, then detaches to resume the same guest.
The debugger never writes the registers. This tests the interface between
two separately simulated stages. It does not show that the tablet firmware
initializes OP-TEE or that returning to the simulated LR would work.

On one Cortex-A7 the 11059200-byte test slot passed both breakpoints,
the command-line comparison and the virtual RNG check. The same guest
reached KeyMint, keystore2, Zygote and SurfaceFlinger. UprobeStats
reported a BPF load failure for DisruptiveApp.o. This check stops at
early services and does not verify tracing or boot completion.

For the single-core test use `--relocated-entry` in place of
`--loader-entry` to run with the relocated U-Boot copy. This adds the
[reset and relocation test](#checking-stock-u-boot-relocation) before
the SD argument builder. The harness keeps the Unicorn state at the
relocated board entry for ROM word 0x33313043. It disables execution
at the original linked addresses and reuses the actual global data,
stack ceiling and two-bank descriptor. The relocated selector uses
a synthetic SD marker at LBA 64, reads 128 sectors of PARM data from
the private card image at LBA 8192 and checks the partition table
against the separate linked parser. By default the marker exists only in RAM.

Both the linked and relocated PARM tests now enter the board storage
callback at offset 0x13970. They check both nested return values and
the ARM pin writes before allowing the partition read. Both modeled
controller FIFOs start nonempty and complete a reset by default.
The SD tag is taken from the actual simulated transfer buffer. The
storage register hooks and controller pages are released before
preboot. Interrupt setup, card responses and sector transfers remain
simulated. The model assumes register accesses complete.

With `RKRAM_WORK`, `SD_SELECTOR` and `STOCK_PARM` set, run
`PYTHONPATH=polaroid python3 -B -m unittest test_stock_slot_reads test_sd_selector`
with Unicorn. Separate relocated trials held each FIFO reset bit high
through timeout and still reached the normal preboot decision with
successful simulated SD responses. A control redirected GPIO1_C2/C3
to UART2 in the relocated RAM copy. The harness rejected this after
the four identification sectors and before reading PARM.

The relocated bootrk code looks up `boot`, checks Android magic,
overrides both load addresses, rounds transfer sizes to sectors and
aligns the ramdisk to a 16 KiB page. The stock SD routine adds the
8192-sector firmware offset. A host callback serves only the expected
controller requests from the regular image file. The 11059200-byte
test image produced these requests with 512-byte sectors.

| Component | Physical LBA in image | Sectors | Destination |
| --- | ---: | ---: | --- |
| Header | 90112 | 4 | 0x60300000 (simulated allocation) |
| Kernel | 90144 | 17146 | 0x62000000 (replaces DDR record) |
| Ramdisk | 107296 | 3136 | 0x65bf0000 |

The relocated resource reader then rereads the four header sectors.
It derives the second component from the page-aligned kernel and
ramdisk sizes and searches the two-entry RSCE index for `rk-kernel.dtb`.
For this slot the header was at LBA 110432, the two index sectors
started at 110433 and the tree occupied 60 sectors from 110435.
The reader returned 30221 bytes at the simulated allocation address
0x60108000. Its logical sector, byte length, buffer pointer and all
tree bytes must match the packed board tree. No host tree is preloaded
there. The stock FDT allocator consumes this buffer before the harness
applies virtual device edits to the relocated tree.

The argument builder reuses the selected driver, mode and parsed
command line. The final Linux call uses the header modified by bootrk.
Both payloads must still match the checked slot after the call.
Controller initialization, sector transfers and heap allocations are
simulated. The replay stops at the embedded tree lookup and resumes
at argument construction. It does not test the separate resource
partition fallback or intermediate firmware policy decisions.

Run `python3 -B -m unittest discover -s polaroid -p test_stock_slot_reads.py`
with `RKRAM_WORK`, `SD_SELECTOR`, `STOCK_PARM` and `SD_DTB` exported.
A sparse fixture with a 16385-byte kernel requires 33 sectors but
advances 64 sectors to the ramdisk. The stock reader recovered from
one error or two short reads with simulated successful controller
resets. Three short reads reached the bootrk error branch. Bad magic
and altered ramdisk bytes also failed the test. The RSCE checks reject
a short resource extent, damaged magic, a renamed entry, a shifted
sector, a wrong byte length within the same sector count and a change
to the final DTB byte. The complete fixture produced the same final
tree as the linked replay.

By default the Android guest starts in a separate QEMU process with the resulting
tree and registers including LR 0x6594eb34. The original linked mode
still expects 0x60005b34. Only the single-core virtual monitor supports
the relocated experiment. It does not execute the full board init loop,
load sectors through a real controller or preserve the first VM's secure
state across the simulator boundary. With a 1605632-byte ramdisk,
the one-core guest passed both breakpoints, the kernel command line
comparison, virtual RNG and KeyMint checks, and reached Zygote and
SurfaceFlinger. This run ended before boot completion.

To keep one OP-TEE instance, add both `--relocated-entry --same-monitor`
to the single-core command above. Include `--qemu-rng "$VIRT_RNG"` for
a modular virtual RNG. The separate reset test remains useful for the
instruction trace, simulated PLL timeouts and alternate ROM word.

1. Start the SD guest with the stock payload at 0x60000000. Observe
   five reset breakpoints and pause at 0x60000f08. Pass the registers
   and 224 stack bytes to Unicorn for board setup and SD replay.
2. Write the checked kernel, initrd, final FDT, relocated loader and
   two stack fields into the paused guest through a private Unix GDB
   socket. Read every block back. Restore r4-r6 and SP from the replay
   and redirect PC to the virtual SMC checks at 0x63000000.
3. After the checks, resume stock code at 0x6594eb08. It loads the FDT
   address from the image descriptor and the machine ID from the stack.
   Check r0-r2 and r6 at BLX, then verify the resulting LR 0x6594eb34
   at zImage and the Linux arguments after decompression. Detach and
   check that the secure console contains exactly one normal-world start.

Two runs with the relocated argument loads reached the diagnostic
KeyMint, keystore2, Zygote and SurfaceFlinger with a positive virtio RNG
transfer. The test stops there. Board setup still runs outside QEMU.
No physical controller state or cache state is transferred. This
does not establish OP-TEE availability on the tablet or autonomous boot.

For two CPUs, substitute the separate
[dual monitor build](kernel/README.md#android-sd-kernel-with-the-op-tee-client-built-in)
directory for `$RKRAM_WORK` and append `--qemu-dual`. The test uses
CPU IDs 0 and 1, maxcpus=2 and PSCI over SMC. The earlier nonsecure
`--tablet-system --qemu-dual` path still uses HVC. The monitor build
and guest CPU count must match. Replay saved normal.log and secure.log
with `DUAL_SD_LOGS` pointing to their private directory and
`PYTHONPATH=polaroid python3 -B -m unittest test_monitor_slot.SlotTest.test_dual_guest`.

In a run with the virtual RNG and radio fixture, OP-TEE logged CPU1
initialization and handoff, Linux brought up two CPUs, and the guest
passed KeyMint, vdc and APEX checks. Zygote and SurfaceFlinger started
at 108.15 and 113.82 guest seconds. UprobeStats still failed to load
the DisruptiveApp BPF program as in the one-core test. This run ended
at early service startup. It does not measure desktop stability or
prove that the board can bring up secondary CPUs with its firmware.

For four virtual CPUs use the separate `--virt-rkram-quad` monitor
build and replace `--qemu-dual` with `--qemu-quad`. The loader keeps
`maxcpus=4` and the temporary DT uses PSCI over SMC for IDs 0–3.
The secure log showed individual handoffs for CPUs 1, 2 and 3.
Linux brought all four CPUs online, retained the split banks and
initialized OP-TEE. The SD guard rejected the wrong medium, bootconfig
UUID and on-card UUID in three separate trials. The valid card passed
and init switched to /system. At 68.5 guest seconds CPU1 reported
an RCU stall in the idle path. The guest subsequently mounted /data.
Another VM and host tests ran concurrently and host CPU affinity
changed during startup. This trial cannot isolate the effect of CPU
count on storage latency. To repeat the handoff check, point
`QUAD_SD_LOGS` at a private directory containing normal.log and secure.log
and run `PYTHONPATH=polaroid python3 -B -m unittest test_monitor_slot.SlotTest.test_quad_guest`.
This does not exercise the physical reset lines or the RK3126 power controller.

The four-core run later finished BOOT_COMPLETED and showed the focused
Launcher3 and drawn status bar after wake. We separately checked the
secure handoffs, SD guard, compact heap, broadcast queue, simulated
Health, USB, Bluetooth ON with zero crashes, audio continuity and one
MediaProvider process through boot. To replay just those checks set
`QUAD_DESKTOP_LOGS` to the private log directory and run
`PYTHONPATH=polaroid python3 -B -m unittest test_monitor_slot.SlotTest.test_quad_sd_desktop`.
This diagnostic run included manual serial reads. It failed the storage
session check and the raw trace ordering check, as detailed below.
Two subsequent dual-CPU experiments with single-threaded TCG, with and
without instruction counting, missed the 60 s negative SD guard deadline
before either reached the Android desktop test. They produced no usable
MediaProvider comparison.

The SD replay passes the driver word and SD mode from the ARM partition
probe to the argument builder. Before launching the VM the harness rejects
a missing, repeated or conflicting storage field in the relocated tree.
After the run it compares the complete ordered argument list from Linux
with `/chosen/bootargs`. This is a host diagnostic, not a device-side mount
guard. With the radio and RNG options the two lists matched, including a
single `storagemedia=sd`. The test still supplies the SD marker in memory
and starts the guest with simulated storage.

For a separate check inside PID 1, append `--qemu-sd-guard` to the
Android monitor command. The [CPU0-only SD test](kernel/README.md#checking-the-card-before-mounting-data)
also supports this check with the board CPU description and no virtual monitor. This requires clang and lld. It adds a static
ARM program at /init only in this test ramdisk and preserves the AOSP
binary as /init.android. After GPT creation the packer compiles all four
distinct, nonzero partition UUIDs into the program. It mounts proc read-only, checks
the kernel arguments and the two fields in /proc/bootconfig, unmounts
proc and mounts sysfs read-only. This profile expects the only storage
card at mmcblk0. The guard allows 100 retries at 100 ms intervals for
Linux to discover the SD card. It checks the kernel card type (SD),
the four partition names in order (boot, system, mid4x10-data,
mid4x10-meta) and the matching PARTUUID in each partition uevent.
For guarded card images the packer also embeds the four start sectors
and lengths from the generated, checked GPT. PID 1 compares the kernel's
decimal sysfs start and size attributes in 512-byte sectors. Rebuild
the guarded ramdisk after resizing, moving or regenerating any GPT
partition identity. Existing images retain their previous checks. The CPU0-only test shortens data
by one sector on a disposable disk, confirms that all other partition
fields match, then checks that PID 1 pauses before mounting anything
from that disk. The layout check cannot identify a bit-for-bit clone,
verify filesystem contents or prevent card replacement after the check.

It unmounts sysfs before passing control to Android with the original
arguments and environment. The ordinary ramdisk is unchanged.

The guard accepts exactly one `storagemedia=sd` and requires the
mid4x10 hardware name and the matching nonzero UUID in XBC. On rejection
it waits without opening block devices, starting Android or requesting
a restart. The harness tested three separate failures in QEMU.

- The loader reported eMMC.
- A bootconfig UUID bit changed with a valid XBC checksum.
- The boot partition UUID changed by one bit on a private copy of
  the GPT disk image. The loader arguments, ramdisk and XBC remained
  identical. The harness read both UUIDs back with sfdisk.

Only the third rejection reached the sysfs check. All three stopped
before Android first stage or an ext4 mount. With the original card
Android mounted system read-only and switched root. To check saved
traces set `SD_GUARD_LOGS` to a directory with wrong-medium.log,
wrong-uuid.log, wrong-card.log and normal.log and run
`python3 -B -m unittest discover -s polaroid -p test_sd_guard.py`.
Older logs without the live probe marker cover only the first two
negative controls.

To exercise a stored SD selector through Android init, add these flags
to the single-core virtual OP-TEE command above. Include the RNG flag
for a modular virtual RNG.

```sh
    --relocated-entry --same-monitor --qemu-sd-guard \
    --boot-cpu-only --selector-record --qemu-rng "$VIRT_RNG"
```

This packs the selector into the disposable card at sector 64. Both
the linked and relocated readers use that card. The relocated path
also checks the simulated reboot reason, keys, blank misc command
and default bootrk partition and memory reservations. The packed tree
contains only CPU 0xf00. QEMU maps it to CPU 0, retains `maxcpus=0`
and `nr_cpus=1` and adds no secondary cores or PSCI. The guest still
uses virtual storage, a test KeyMint HAL and a simulated secure monitor.
The four negative controls below passed. The matching image reached
Zygote at 79 s and SurfaceFlinger at 82 s of guest uptime after one
OP-TEE startup. UprobeStats failed to load a BPF object. Observation
ended before boot completion.

For the stored U-Boot variant, also pass `--store-uboot "$RKBIN_INPUTS"`
with `--loader-args android` and the stock slot inputs. Use
`--check-generic-uprobes` with the updated UprobeStats APEX. This
builds a separate disposable VM card. It has virtual devices and a
test KeyMint service. The MiniLoader storage replay reads the first
U-Boot payload from the same file that supplies the Android partitions.
The harness checks that payload against the verified factory input
before starting QEMU. There is no physical MiniLoader handoff.

All four guard rejections passed. With the correct card, one OP-TEE
instance served stock reset and Android. The guest started Zygote at
46.72 s and SurfaceFlinger at 51.17 s. It pinned two generic maps and
seven programs. Observation ended before boot completion. This test
cannot validate cold boot or an independent recovery route on the tablet.

To match the contiguous 1 GiB firmware bank, replace `--trust-gap` in
the stored U-Boot test with `--single-bank`. Keep `--selector-record`,
`--relocated-entry --same-monitor --qemu-sd-guard --boot-cpu-only` and
`--store-uboot "$RKBIN_INPUTS"`. Add `--sd-idblock "$RKDEV_SRC" "$MINI_LOADER"`
to include the 136-sector normal SD block. The test still starts with
MiniLoader in RAM. It does not exercise BootROM selection or DDR training.

Linux reported 937052 KiB available out of 1048576 KiB. It excluded
16 MiB at 0x68400000 for OP-TEE and 32 MiB at 0x9dc00000 for the boot logo
from its linear mapping in all five boots. This does not establish hardware
isolation. Four invalid cards failed the mount checks. On the valid card
the test KeyMint and keystore2 reached earlyBootEnded (exit 0 at 17.91 s).
Zygote started at 52.42 s and SurfaceFlinger at 55.82 s of guest time.
This run stopped there. To replay the log checks, set `SINGLE_BANK_LOGS`
and `SD_GUARD_LOGS` to the private directory with normal.log, secure.log,
wrong-card.log, wrong-medium.log, wrong-uuid.log and short-data.log and run
`python3 -m unittest test_shared_monitor test_sd_guard` from polaroid/.

For the relocated single-core path with an in-memory marker use
`--relocated-entry --same-monitor --qemu-sd-guard`. The positive guest
stays paused while four separate QEMU guests test rejection. These
controls use the relocated Linux inputs, including the zImage address
and return address, but skip the stock reset and board setup. In the
fourth control, sfdisk shortens partition 3 by one 512-byte sector on a
disposable copy. The harness compares every partition field except
the host file path and requires exactly that one size change.

All four controls stopped before Android init or an ext4 mount. Only
the two GPT changes reached the live partition probe. The unmodified
guest accepted the original card before mounting metadata and system.
Include `short-data.log` in the same private directory to replay the
additional rejection. The fixture test also checks the original GPT
after modifying the copy.

A read-only check on the running stock tablet returned MMC for
/sys/block/mmcblk0/device/type. The host build of the same type check
rejected that value and accepted SD. This is a parser test using a
physical observation. The guard has not run on the tablet.

This checks the card Linux reports. It cannot identify which
medium the BootROM used, authenticate the loader, prevent earlier
firmware writes or replace the SD-only device tree and Android's own
boot partition lookup. A physical rejection could leave a blank screen.
Keep this diagnostic in QEMU until independent recovery is verified.

The test checks the Linux banks above, including the 32 MiB no-map
logo region. The SD address in the partition UUID lookup must match
the card seen by Linux. Android mounted metadata, system and data.
The test HAL and keystore2 stayed up through the first SurfaceFlinger
process start. The vdc earlyBootEnded call succeeded and the TA
acknowledged the module hash. The test stopped after APEX activation
and the Zygote and SurfaceFlinger process checks. The earlier SD kernel reported a prng_seeder timeout.
With the virtual RNG and live card check, prng_seeder passed through
SurfaceFlinger startup. The guarded guest mounted data at 33.56 s,
started Zygote at 108.84 s and SurfaceFlinger at 117.97 s of guest time.
These times measure emulation. This run did not test a framebuffer,
boot completion, a physical card, BootROM selection or secure memory
protection. The temporary SD image has no first-stage loader.

### Simulated Bluetooth UART on the Android SD guest

Build this optional controller against the same configured ARM kernel
output as the SD guest. Use a new private module output directory outside
the checkout. Keep the kernel's toolchain and environment.

```sh
make -C "$TEE_SD_OUT" ARCH=arm LLVM=1 M="$PWD/polaroid/kernel/h5-test" MO="$H5_OUT" modules
```

When the H5 guest includes DWARF, the monitor packer strips debug
information from in-memory copies using the same routine as board_sd.py.
The original modules stay intact. To compare all six board modules
between the two payloads, run

```sh
RADIO_KERNEL="$TEE_SD_OUT" RADIO_PRIVATE="$RADIO_PRIVATE" \
    H5_TEST_MODULE="$H5_OUT/mid4x10_h5_test.ko" PYTHONPATH=polaroid \
    python3 -B -m unittest test_monitor_slot.SlotTest.test_h5_matches_board_drivers
```

Append `--qemu-radio "$RADIO_PRIVATE" --qemu-h5 "$H5_OUT/mid4x10_h5_test.ko"`
to the monitor command. Only the temporary virtual tree receives a
serdev controller with one RTL8723BS child and no power GPIOs.
The module requires the QEMU machine identifier. Never include it in
a physical boot image. UART1 and the real radio stay disabled.

Linux 7.3.9 hci_uart opened the simulated port at 115200 baud with
even parity and flow control off. The peer checked the exact SYNC frame,
returned a SYNC response and checked the escaped CONFIG request with
a four-frame window and CRC requested. It withholds the CONFIG response
so this test does not activate the link or download firmware. It does
not measure physical timing, voltage, pairing or radio operation.

For the extended test, add `--qemu-vq0` to that same H5 invocation.
Rebuild the test module with `h5_vq0.h` before using this option. The
temporary controller negotiates one outstanding frame without CRC and
reports ROM 0 by default. Repeat with `--qemu-vq0 --qemu-rom 1` for ROM 1.
Rebuild the module before selecting ROM 1. An older module reports ROM 0
and fails the new ROM 1 check. The Linux Realtek driver reads the two private files,
requests the vendor baud change and switches to 1,500,000 baud with
flow control. The simulated peer checks SLIP framing, sequence and ACK
numbers, the selected ROM patch with version substitution, and the
appended configuration. It never executes the transferred payload.

Two guests with the same module verified 88 fragments (22,071 bytes) for
ROM 0 and 96 fragments (24,087 bytes) for ROM 1. Both observed HCI Reset.
The checker requires agreement between the selected revision, the Linux
driver's ROM and size logs, and the peer's fragment and byte counts.
Both the controller identity and the responses to HCI commands are synthetic.
The tablet's ROM revision, actual UART rate and firmware execution are
still unknown. This is separate from the VHCI tests of both ROM variants.
To retest saved private serial evidence, set `H5_SLOT_LOG` to the basic
guest log, `H5_VQ0_LOG` to ROM 0 and `H5_ROM1_LOG` to ROM 1 when running
`test_monitor_slot.py`. Do not publish these logs or the firmware.

#### Android HCI client over H5

Build the probe from the ARMv7 AOSP product with generated AIDL headers.
Build the instrumented display module against the same kernel as the H5
module. Choose fresh private output directories. Use the raw virtual
graphics build for `VM_RAW`, as for `tee_image.py --vm-graphics`.

```sh
python3 -B polaroid/android/build_hci_vm.py --h5 "$AOSP" "$PRODUCT" "$HCI_OUT"
polaroid/kernel/build-qemu-vkms.sh "$TEE_SD_OUT" "$VKMS_OUT"
```

Append both arguments to the VQ0 command above, including the virtual
RNG option. Repeat with the other ROM selector.

```sh
    --qemu-monitor-graphics "$VKMS_OUT/vkms.ko" "$VM_RAW" \
    --qemu-h5-client "$HCI_OUT/mid4x10-vm-hci"
```

The client opens the original Bluetooth HAL through Binder without
creating a VHCI controller. Android init recompiles the split policy
on the private copy using the 202604 client rules in `ram/hci_vm/h5.cil`.
The guest compiler starts before linkerconfig exists. The check allows
its specific missing-configuration warning once in this mode. It rejects
Bluetooth denials, disabled enforcement and other uppercase warnings.

After firmware setup, the simulated UART peer requires another HCI Reset
followed by the client's exact ACL packet. The client must receive both
callbacks and close the HAL before exiting successfully. The console
check correlates the kernel exchange with the two processes, their UID,
SELinux domains, VINTF queries and the client exit. To replay both saved
runs set `H5_CLIENT_LOGS` to the two private directories separated by a
colon in ROM order. Each contains normal.log, secure.log and rng.trace.

The short Binder exchange did not cover subsequent framework startup.
At 469 s in a longer ROM 1 run the simulated H5 peer rejected
SET_EVENT_MASK after the ACL echo. The Bluetooth process aborted on the
HCI timeout and subsequent attempts timed out on RESET. This concerns
the virtual peer, not the tablet's radio.

Rebuild the H5 module from the repository layout above. Keep
`polaroid/ram/hci_vm/controller.h` at its relative path. The exact
firmware and Binder probes still run first. After the ACL echo only,
the virtual peer uses the same controller command responses as the VHCI
tests, converting between H5 frames and H4 command and event packets.
A command error receives an HCI status instead of disabling the peer.
Malformed H5 frames still fail the test. The desktop observation collects
Bluetooth state and crash count after BOOT_COMPLETED. Check these along
with the H5 event mask marker before attributing success to the stack.

Run `python3 -B polaroid/check_hci_vm.py --h5-on "$CONSOLE"` on the
private normal-world console from this combined run. The check matches
the adapter process to its VINTF lookup, requires the event mask after
binding and accepts only ON with zero crashes after boot. Set
`H5_ANDROID_CONSOLE` to the same file to include it in test_hci_vm.
The earlier failed run and a partial log both fail this check.

Without virtual graphics, the allocator exited with status 1 and init
restarted SurfaceFlinger and Zygote during the longer test. The client
exchange alone is insufficient. The test now requires VKMS and checks
all three processes through client exit. It does not check pairing or
the physical display and UART.

To continue beyond the client exit, append `--qemu-monitor-framework`
with `--qemu-monitor-graphics`. The serial shell gathers Android events
in the disposable guest. The verifier matches the init Zygote PID to
its preload events, the child PID to the SystemServer entry and
boot_progress_system_run, and requires at least two distinct nonuniform
1024×600 frame checksums after SurfaceFlinger starts. A changing boot
animation by itself cannot establish framework startup or a working home
screen.

The rebuilt Android product in the single-core RK3126 layout with virtual
OP-TEE, RNG, VKMS and H5 ROM 1 passed the framework check. Zygote
preloaded 18,596 classes. The preload events were 193,828 ms apart.
Its child reported system_run at 629,270 ms of guest uptime. The log
contained 19 distinct nonuniform frame checksums. The test stopped
before ActivityManager readiness. The separate dual-core virt run
reached ActivityManager at 517,312 ms but later lost audioserver to
a setParameters timeout after the screen went off, even with nohlt.
These are different emulated machines and neither time predicts tablet
startup latency.

#### BatteryService in the SD guest

Build the [AXP192 test modules](kernel/README.md#axp192-battery-and-input-monitor)
against the guest kernel. Use the Android monitor command with
`--qemu-radio`, `--qemu-rng`, `--qemu-monitor-graphics`,
`--qemu-monitor-framework` and the matching complete ARM product output.
Append `--qemu-monitor-health "$INPUT_BUILD/axp192/mid4x10_power_test.ko"`.
The radio fixture adds the QEMU machine identifier required by the
simulated PMIC. The physical PMIC node stays disabled. The option uses
the VM runtime adjustments and stages preoptimized APEX applications
on a temporary system copy. The tablet product remains unchanged.

Scenario 0 models an attached battery charging with AC and USB online.
After ActivityManager readiness the serial shell runs `dumpsys battery`
without overrides. The verifier checks the kernel module load, Health
process, Binder lookups from Health and system_server, the periodic
healthd readings and the framework report. Reproduce the parser tests
with `python3 -B -m unittest discover -s polaroid -p test_sd_health.py`.
Set `SD_HEALTH_LOG` to a saved serial log to include the full guest check.

#### Board monitor on the LVDS desktop

The DW guest can also run the
Linux AXP192 MFD and board monitor against simulated registers instead
of the older direct supply fixture. Build the two modules together
against the desktop kernel. In the extended LVDS brightness command,
replace the original `--dw-desktop` argument as follows.

```sh
pmic_out=$(mktemp -d "$PRIVATE/desktop-pmic.XXXXXX")
make -C "$OUT" ARCH=arm LLVM=1 M="$PWD/polaroid/kernel/axp192" \
    MO="$pmic_out" MID4X10_TEST=1 modules
# Arguments for polaroid/qemu_early.py
# --dw-desktop "$pmic_out/mid4x10_bus_test.ko" --dw-pmic-state charge
```

Repeat with `--dw-pmic-state discharge`. The two modules are loaded in
bus-first order. The test redirects only the guest power monitor to the
virtual I²C bus. The battery check requires the AXP192 probe, both ADC
current channels, the voltage channel, the Health service, the framework
IHealth lookup and the Java battery report. It rejects a stopped battery
simulation, a substituted supply fixture and any unexpected PMIC write.
The older `--dw-desktop mid4x10_power_test.ko` profile retains its original
checks when `--dw-pmic-state` is absent.

The wake probe checks PowerManager's effective `mStayOn` value. On battery
it expects false even with `stay_on_while_plugged_in=7`. The same screen,
credential and Launcher3 checks still apply. In the first unplugged
capture the screen timed out during the OFF to LOCKSCREEN transition.
Even a successful start of Settings left the lock screen in front.

In disposable discharge guests the console now holds a
`SCREEN_BRIGHT_WAKE_LOCK` for the display test. It releases it after
the focus probe, including when that probe reports failure. The check
requires exactly one hold, wake, successful focus result and release
in order. The capture replay used the console commands after enabling
the percentage display instead of running the brightness sweep. It
finished OFF to LOCKSCREEN, verified a credential-free test profile,
reached Launcher3 and returned the wake lock count to zero before
the first window dump. This test deliberately prevents a display
timeout. It measures neither idle power nor physical suspend.

Two quad ARMv7, 1 GiB LVDS guests booted from private SD snapshots with
the board modules. The capture runs used custom console commands in
place of the full brightness and home checks. We compared the packaged
modules and their options against the active ramdisks and checked the
virtual PMIC reference in each boot tree. The first Java report showed
97% at 4127 mV with AC and USB online, the second 56% at 3850 mV with
both offline. Health logged +434000 and -251000 µA respectively.

For offline replay use a private directory containing
`online/dummy/normal.log` and `offline/dummy/normal.log`. Set
`DW_PMIC_FRAMEWORK` to that directory. Set `DW_PMIC_BUILD` to the guest
kernel output and `DW_PMIC_BUS` to the bus module above to include the
module packaging tests. From `polaroid/`, run
`python3 -B -m unittest test_monitor_slot.SlotTest.test_pmic_desktop_modules test_sd_health`
with Unicorn installed.

The SD guest passed with the guard, virtual OP-TEE, H5 ROM 1 and VKMS.
ActivityManager reported readiness at 508,492 ms. Health logged 4,127 mV
and +434,000 µA. Java BatteryService reported AC and USB online, charging,
4,127 mV and 97%. Temperature zero and health UNKNOWN are placeholders.
The stock system reported 88% at the same voltage and current.
This scenario cannot establish charge safety or calibrate the stock cell.

Add `--qemu-wakeup-stats` to check the Android 17 kernel wakelock timers
reported by `dumpsys -t 90 batterystats -c`. On older test images the tool
stages the three missing wakeup labels in the temporary vendor CIL.
It rejects unexpected or partial label sets. The console check requires
one current timer each for battery, ac and usb, and rejects logged
system_suspend denials against either supply or wakeup labels.
Zero counts are valid. This verifies timer discovery, not the values
of individual kernel fields or physical suspend and resume.
The separate host policy test checks read access and rejects write
access for all ten WakeLockEntryList fields on each supply.

With `--dw-desktop POWER_TEST_KO`, add `--qemu-wakeup-stats` to require
the fourth timer, `gpio-keys`. The board tree marks KEY_POWER as a wake
source. Only its wakeup subtree receives the extra sysfs_wakeup label.
The host can replay this check with `DW_WAKEUP_LOG=/private/normal.log
PYTHONPATH=polaroid python3 -B -m unittest test_sd_health.SdHealthTest.test_dw_wakeup_log`.

In a single-core DesignWare SD guest with LVDS and dummy_hcd the three
supply labels left ten denied fields on one source per sampling pass.
After adding the GPIO key label, Android 17 reported all four timers at
zero with no system_suspend denials through the BatteryService report.
No physical wake event was generated.

For an **already staged** userdebug desktop with dummy USB and split
policy, repair an older private system copy before starting a fresh
guest. For a fresh build keep the existing --qemu-wakeup-stats path.

~~~sh
python3 -B polaroid/prepare_vm_copy.py "$OLD_DESKTOP" "$NEW_DESKTOP" --vm-wakeup-labels
PYTHONPATH=polaroid python3 -B - "$NEW_DESKTOP" "$OUT" "$PRIVATE" <<'PY'
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from audit_image import Ext4
from vm_codec_policy import compile_policy, inputs
disk, out, private = map(Path, sys.argv[1:])
with TemporaryDirectory(dir=private) as tmp:
    policy = compile_policy(Path(tmp), out / "host/linux-x86/bin", inputs(Ext4(disk)), "policy")
with (private / "wakeup.policy").open("xb") as target:
    target.write(policy)
PY
"$PRIVATE/check-wakeup" "$PRIVATE/wakeup.policy" --power-key
~~~

Build check-wakeup as described in the kernel README. On the old quad
desktop, the host checker failed at battery/wakeup0/name. The new copy
changed only vendor_sepolicy.cil, adding four genfs labels without
adding allow rules. The rebuilt policy passed read and denied write
for ten fields per source. Reapplying the option failed before publication.
The option rejects precompiled images. Android init still compiles the
split policy at boot.

Two quad desktop logs before the upgrade had 40 system_suspend denials
each through the end of the battery report, 30 on sysfs_batteryinfo and
10 on sysfs. The upgraded quad guest had zero over the same interval.
BatteryStats listed gpio-keys, ac, usb and battery once each with zero
counts. BatteryService still reported 97 percent and 4127 mV. All 12
health tests passed including the older three-source SD log. This
covers access to kernel statistics. No physical wake event was tested.

The dual Cortex-A7 SD guest reached AMS readiness at 357,152 ms.
The staged CIL lines matched the compiled policy additions byte for
byte. All three kernel timers appeared with zero counts. No matching
read denials appeared through the BatteryService and USB checks.
Set `SD_WAKEUP_LOG` to replay the serial log with test_sd_health.py.

#### USB and Launcher3 in the same SD guest

Extend the BatteryService command above with either or both flags.

- `--qemu-monitor-usb` adds the matching kernel build's
  `drivers/usb/gadget/udc/dummy_hcd.ko` to the disposable ramdisk only.
  The check requires a single ADB FunctionFS descriptor setup, bind
  and High Speed discovery. After the battery report, the serial shell
  queries Android's USB service for applied functions, connection and
  configuration. It checks ADB mode, a running daemon and
  `ro.adb.secure=1`. No ADB authentication exchange is attempted.
  Set `SD_USB_LOG` to replay the serial check in `test_monitor_slot.py`.
- `--qemu-monitor-desktop` continues beyond the battery report.
  The previous guest entered s2idle before BOOT_COMPLETED and had no
  wake key. At ActivityManager readiness the test now requests that
  the plugged-in guest stay awake before querying BatteryService. After
  user 0 receives BOOT_COMPLETED the guest wakes its virtual display
  and checks the focused Launcher3 window and drawn status bar. The
  verifier also checks first-user setup and launcher process continuity.
  These wake and window commands are restricted to the disposable VM.
  With the H5 client the combined test also requires Bluetooth ON
  with zero crashes after the callback. Short H5 trials still stop at
  the Binder probe.
- Add `--qemu-compact-heap` to that desktop run to request ART free
  targets of 512 KiB and 8 MiB with utilization 0.75. This uses the
  same property change as `tee_image.py --vm-compact-heap`. Only the
  expanded VM copy changes. The test reads all three values back
  from the guest. The log includes lowmemorykiller events in both
  desktop configurations.
- To compare broadcast scheduling, add `--qemu-single-queue` with
  `--qemu-monitor-desktop`. The expanded guest alone sets
  `persist.sys.activity_manager_native_boot.bcast_max_running_process_queues=1`.
  AOSP BroadcastConstants defaults to two normal process queues on low-RAM
  devices. The extra urgent queue and ART finalizer deadline stay unchanged.
  The test checks both foreground and background limits in ActivityManager's
  broadcast dump. This setting applies throughout the guest session.
- Add `--qemu-media-speed` to the SD desktop to compile MediaProvider for
  Cortex-A7 before boot. This affects the scratch system only. The ART
  check expects the MediaProvider ODEX to be current with filter speed,
  the other 20 APEX packages with verify and no on-device recompilation.
  It also checks for a single MediaProvider process through the user 0
  callback and rejects observed ANRs or storage session failures. This
  does not verify reads or writes to shared storage.

For a prepared DW guest with a local MediaProvider APEX, use the
following alternative to the full preopt build. The input must already
have the matching verify ODEX and VDEX. Use a fresh private destination.

~~~sh
python3 -B polaroid/prepare_vm_copy.py "$DW_MEDIA_BASE" "$PRIVATE/media-speed.raw" \
    --vm-media-speed "$DW_MEDIA_OUT"
DW_MEDIA_BASE="$DW_MEDIA_BASE" DW_MEDIA_OUT="$DW_MEDIA_OUT" PYTHONPATH=polaroid \
    python3 -B -m unittest test_prepare_vm_copy.PrivateCopyTest.test_media_speed_copy
~~~

`DW_MEDIA_OUT` is the matching Soong OUT directory. This option takes
the APK from the guest APEX and checks the boot images, reference
ODEX and class loader dependencies against OUT. It changes only the
MediaProvider ODEX, requires identical VDEX bytes, preserves the SELinux
label and checks the final ext4 image. It cannot be combined with
`--preopt-out`. Reverting means selecting the original VM image.
The experiment does not change framework timeouts or the board build.

On a pair of disposable 4 GiB cards with the same camera fixture, the
ARM ODEX was 82468 bytes with verify and 15776024 with speed. The
difference is storage cost. Check ART selection, first service connection,
mount retries, volume notification and recovery database setup separately
before attributing any change in boot time to compilation.

<a id="media-boot-comparison"></a>

For two DW boots with verify Launcher3 and a first-boot compile of
MidWebProbe, check both 98-package batches before comparing timing.

~~~sh
python3 -B polaroid/check_preopt.py --media-speed --before "$VERIFY_LOG" --after "$SPEED_LOG"
for log in "$VERIFY_LOG" "$SPEED_LOG"; do
    python3 -B polaroid/storage_trace.py --summary "$log"
done
~~~

The ART comparison ends at the same system server's AMS ready event
so a later Camera2 APK install stays outside the boot batch. It requires
the same package paths, a current MediaProvider ODEX with the requested
filter in each log and no recompilation of that package. ART can report
`actualCompilerFilter=verify` for the skipped job in both boots. Check
the ODEX filter in `GetBestInfo`. This does not prove execution of native
instructions or successful storage access.

The storage summary lists all observed times relative to the first
request. A missing milestone produces an empty list. Timeout counts
are a subset of failures. A recovery duration can accompany a failure.
A partial live log cannot establish that the boot finished without errors.

One pair of quad ARM boots with the same Camera2 fixture passed
the 98-package comparison. MidWebProbe was the only APK compiled
during each batch. Elapsed times below are from the first user 0
storage request, except the duration of recovery setup.

| Event | verify | speed |
| --- | ---: | ---: |
| First connection | 155.476 s | 86.131 s |
| First FUSE thread | 160.987 s | 86.932 s |
| Mount timeouts | 3 | 2 |
| Volume notification timeout | 172.997 s | 112.873 s |
| Recovery setup duration | 12.728 s | 13.113 s |
| Primary recovery ready | 175.434 s | 115.786 s |

With speed, the second mount timed out 80 ms after the first FUSE
thread started. A third request started another thread at 98.513 s.
Both profiles exceeded the notification deadline before recovery
was ready. These overlapping runs varied in host contention and
retry intervals. Keep speed experimental. Recheck storage access
and the recovery path independently of ART selection.

For timing diagnostics add `--qemu-storage-trace` to the SD desktop
command. It requests a second filtered logcat stream on the disposable
serial console. To inspect a private capture while the guest is running,
use `python3 -B polaroid/storage_trace.py /private/normal.log`. The output
contains only event names and elapsed milliseconds since the first
recorded user 0 session request. Keep the raw console outside Git.

For a one-shot replay send `secure_guest.STORAGE_SNAPSHOT` once to an
idle disposable guest shell. Wait for the return of the prompt before
sending other commands. Use `python3 -B polaroid/storage_trace.py --snapshot
/private/normal.log` to read the last delimited block separately from
live messages. A missing end marker rejects that block. As with the live
trace, logcat rotation or lost console bytes can still omit events.
The filter removes Java stack frames before transmission. Replaying three
saved traces with Android 17 ARM Toybox reduced 58,838 bytes to 30,315
including markers and preserved all 111 parsed events.

A matching timeout cause adds `mount-timeout` or `notify-timeout` to
the existing failure event. The cause must match the PID, thread and
millisecond. A daemon start exception is reported separately as
`fuse-start-failed`. Notification failures lack a volume ID in the
summary line. Check the surrounding session before attributing one.

For the shared LVDS desktop harness use `storage_trace=True` with
`secure_guest.boot` and the existing desktop, brightness and Health options.
The trace distinguishes `work-init` on MediaProvider's main thread from
`work-init-worker` on another thread in the same bound process. Compare
the scheduler marker with `connected` to see which completed first.
The three `leveldb-*` markers track publication of database connections. They
do not confirm backup completion. A recorded process death drops that
process association. The trace reports only known database names.

The trace separates the Java setup duration from the outcome. The duration
comes from a finally block shared with public volumes and failures. Only
explicit external_primary messages in the bound provider produce
`recovery-primary-ready` or `recovery-primary-failed`. Readiness with
the original JNI bridge can hide a missing store. See the [failure
reporting patch](android/leveldb/README.md#report-partial-setup-to-java).

A successful bind request does not establish a connection. Compare
`bound` with `connected`, then compare the latter with the provider's
`start` and the FUSE thread's `fuse`. The last marker precedes native
startup and cannot prove that mounting finished. Each retry has its own
request time. StorageUserConnection uses a 20-second startSession wait
and a 10-second notification wait. Time spent before entering the wait
and after it expires may appear in these intervals. Missing or reordered
events cannot establish a cause. The normal storage checks still apply.

#### MediaProvider on the four-core LVDS guest

Two parallel cold boots used the same virtual OP-TEE, DW, 1 GiB RAM,
four ARMv7 CPUs and 4 GiB SD layout. Of 2,711 regular files under
/system only the MediaProvider APEX and its ODEX and VDEX differed.
Both included the directory ownership fix. The trial added the
[picker patch](android/README.md#optional-picker-startup-experiment-for-android-17).
ART reported the verify filter and skipped recompilation. Times in
seconds below are relative to each first storage request. The live
console interleaved two logcat streams. A single filtered dump from
each guest supplied the ordered event series.

| Event | Control | Deferred picker |
| --- | ---: | ---: |
| First mount failure | 20.274 | 21.037 |
| Provider attached | 57.127 | 24.002 |
| Picker selected local mode | 60.962 | 89.881 |
| WorkManager initialization | 61.886 main | 91.216 worker |
| Job scheduler created | 64.238 main | 96.901 worker |
| Service connected | 70.382 | 98.927 |
| FUSE thread started | 70.512 | 104.586 |
| Volume notification failed | 83.351 | 122.031 |
| First LevelDB open completed | 86.708 | 122.604 |
| Ownership database opened | 90.089 | 137.800 |

The control failed twice at mount and the trial once. The second
request started at 38.646 and 91.329 seconds respectively. The count
alone hides the longer delay. Both missed the first mount before the
provider attached. The trial had a long gap before picker configuration
and both missed the notification deadline during database setup.
The runs shared a host and do not establish a performance benefit.
Both guests finished processing BOOT_COMPLETED for user 0 and returned
Launcher3 as the focused window after wake.

A separate guarded 31,116,288-sector image used the tablet system
without VM preopt, the updated Silead module and the netd kernel.
Only the APEX changed among 2,656 regular files under /system.
The read-only QEMU check reached Android second stage. The two
loopback probes, 24 radio replays and both simulated SD bus widths
passed. This image did not run the desktop comparison.

#### Parallel database opens on ARMv7

A third cold boot used deferred picker initialization and concurrent
database opens, before the JNI failure reporting and scanner changes.
All times below are from one ordered logcat dump, relative to the first
storage request. Host load varied between experiments.

| Event | Seconds |
| --- | ---: |
| First mount failed | 20.472 |
| Second request | 41.280 |
| Service connected | 47.635 |
| FUSE thread started | 47.907 |
| Second mount failed during FUSE start | 54.520 |
| Third request | 71.611 |
| FUSE thread started on third request | 72.991 |
| Last volume notification before failure | 76.939 |
| Notification failed | 86.978 |
| Three database handles published | 96.301–96.302 |
| Java reported primary setup success | 96.303 |

The 19,356 ms Java measurement covers the entire recovery setup.
The publish timestamps do not measure each open separately. Neither
timeout was eliminated. The trace matches the FUSE exception to the
same mount failure by timestamp, process and thread. The [FUSE start
experiment](android/fuse-start/README.md) changes the wait inside
MediaProvider only. The new ARMv7 APK and APEX passed v3 verification,
the ext4 image passed e2fsck and the copied system partition matched.
A subsequent cold run is needed to evaluate the effect.

#### Earlier dual-core storage measurements

In the instrumented dual SD desktop run, a second read of the same
guest event buffer supplied process timestamps. The trace now includes
those events directly. They can precede the request on a warm start.
The times below use the guest monotonic clock relative to the first
session request. They measure this emulator run only.

| Elapsed | Evidence |
| ---: | --- |
| 599 ms | Android accepted the binding request |
| 1,077 ms | ActivityManager reported the MediaProvider process start |
| 17,083 ms | End of a 15,587 ms wait in onProcessMapped for the window manager lock |
| 20,968 ms | ActivityManager logged am_proc_bound |
| 21,340 / 56,965 / 89,226 ms | Three failed mounts, each with a TimeoutException |
| 102,154 ms | Fourth session request |
| 109,199 ms | First observed service connection |
| 110,424 / 110,839 ms | Provider start marker and FUSE thread start |
| 128,169 ms | Volume notification failure after a separate timeout |

A second events-buffer query in this guest identified the lock owner.
The process start and the ART lock sample shared the system_server PID
and the ActivityManager:procStart thread ID. The owner was android.ui
in WindowManagerService.updateRotationUnchecked. This is a lock wait,
not a measurement of physical rotation or proof that the screen changed
orientation. The trace now matches these samples directly, discarding
a pending match on a new launch on that thread or MediaProvider binding.
Missing samples do not imply zero contention.

In a repeat, the process started at +11881 ms and bound at +15541 ms.
The first two mounts failed at +31881 and +66024 ms. The third request
connected at +78939 ms. FUSE started at +79499 ms and notification failed
at +94617 ms. No matching rotation lock sample was recorded. Faster
process binding alone did not eliminate the failures. The console appended
an apexd kernel line directly after the first complete failure message.
The parser accepts an appended kernel record after a complete storage
error or a complete user 0 session request. A later quad boot appended
an init message about apexd directly after the first request. Recovering
its original logcat timestamp preserved the 6 ms interval to binding
and a 23,092 ms ART rotation lock wait on the process launch thread.
The parser still rejects truncated requests and ambiguous successes.

The trace also accepts five optional provider initialization markers.
They must come from the main thread of the user 0 MediaProvider PID
reported by am_proc_bound. A fresh launch invalidates that correlation.
These markers may be absent on warm starts or with less verbose logging.

In the first quad Cortex-A7 run we separately queried the guest log
buffers by PID over the serial console. The table combines those readings
with the live stream by monotonic timestamp. The manual queries replayed
events, so the raw mixed console fails the strict ordering check. Keep
that check enabled for uninterrupted runs.

| Elapsed | Quad guest observation |
| ---: | --- |
| 18,130 ms | MediaProvider process bound |
| 38,247 ms | First mount failed |
| 42,173 ms | Provider attach message before super.attachInfo |
| 63,909 ms | PickerSyncController reported cloud support disabled |
| 67,154 / 69,551 ms | WorkManager initialization and executor selection |
| 75,713 ms | Second mount failed |
| 81,134 ms | MediaProvider requested the internal volume during onCreate |
| 94,578 / 94,959 ms | Service connection and FUSE thread start |
| 113,682 ms | Volume notification failed |

The first timeout preceded provider attachment. The second occurred
during initialization. The timestamps do not measure CPU time or prove
that a particular picker or database operation caused a timeout. At
974 s the guest also logged an RCU stall and a virtual SDHCI interrupt
timeout. These occurred after both mount failures.

The first three failures in the earlier dual run precede the first observed FUSE thread. The
process binding event cannot establish readiness of the storage service.
The gap includes retries and scheduling delays. Do not assign the whole
interval to a single provider operation. The notification failed after
the FUSE thread started and requires separate investigation.

In the dual Cortex-A7 SD guest with the RK3126 RAM layout, virtual OP-TEE,
VQ0 ROM 1, simulated battery and USB, we combined the desktop, compact
heap, single queue, low-rate animation and MediaProvider speed options.
The screen enable event occurred at 504495 ms of guest uptime. After
user 0 finished BOOT_COMPLETED the Bluetooth adapter reported ON and
zero crashes. The original Launcher3 process gained focus after wake.
The status bar was drawn and all three audio services stayed up.

The combined run **failed** storage validation. The media module process
remained bound, but two emulated volume mounts and one state notification
timed out. The process and storage checks now report separate errors.
The full media-speed check still requires both. To replay the desktop
observations, set SD_DESKTOP_LOGS to the private directory containing
normal.log and secure.log and run
`PYTHONPATH=polaroid python3 -B -m unittest test_monitor_slot.SlotTest.test_dual_sd_desktop`.
This replay checks process continuity independently of storage setup.

In the single-queue run with all 21 APEX packages set to verify, the
DocumentsUI process reported an unresponsive provider. ActivityManager
recorded a MediaProvider ANR with exit subreason 36 and restarted it.
StorageManagerService reported a timeout starting the emulated user 0
session. A later `dumpsys mount` showed MOUNTED and the guest mount table
listed FUSE at /storage/emulated. The separate `sm list-volumes` diagnostic
aborted because the serial shell lacked BOOTCLASSPATH. The ANR trace
showed the main thread polling when sampled. This does not isolate a
cause. Among the 42 generated ARM files in the comparison build only
MediaProvider.odex changed, from 82468 to 15808312 bytes. The timeouts
and all APK inputs remain unchanged.

On the comparison boot, artd reported an up-to-date MediaProvider ODEX
with filter speed and executable false. ArtService reported verify and
SKIPPED. All 97 results passed the audit with 21 prebuilt APEX packages
and no dex2oat calls in that batch. This confirms artifact selection only.
The SD guest still logged three mount timeouts. A shell snapshot
showed FUSE mounted at /storage/emulated while the framework reported
CHECKING. After a later MOUNTED result, the guest shell (UID 2000)
created a temporary file with mktemp under /storage/emulated/0/Download,
wrote a test string, checked its contents, removed it and checked absence.
MediaProvider retained one PID up to this point. This does not establish
continuity through boot completion or data persistence.

MediaProvider also logged an IOException on /storage/emulated/0 during
an asynchronous insert callback. Its main log showed EPERM setting
the project ID. The Android StorageManager JNI code reached
FS_IOC_FSSETXATTR after opening the directory and reading attributes.
In the guest, MediaProvider ran as UID 10075 without effective capabilities.
The shell saw UID 1023 on the directory. Linux fs/file_attr.c checks
inode_owner_or_capable before changing attributes. Check the directory
in the provider's own mount namespace and verify file-level accounting
before attributing the failure to ownership. No capability or SELinux
changes were made.

#### Media project IDs on the disposable SD desktop

In a fresh user 0 Download subdirectory, the Android shell created
test.txt, test.mp3, test.mp4 and test.jpg, each containing the 12 bytes
produced by echoing mid4x10- followed by the extension and a newline.
The shell read all four strings back. These are extension probes only.
The numeric long listing with inode numbers (`ls -lin`) showed all four
owned by the MediaProvider UID with group 1023. SELinux denied lsattr
in the shell domain. We kept policy intact and checked a private copy
of the guest overlay made after sync, before deleting the four temporary
files and their directory in the guest.

Use a saved listing of just those four entries and a private copy of
the uncompressed VM overlay (up to 512 MiB) or an aligned metadata
excerpt. Supply the checksum seed from dumpe2fs -h on a copy of the
matching ext4 data partition. The test needs Python and libext2fs.so.2.

~~~sh
python3 -B polaroid/check_media_projects.py "$CAPTURE" "$LISTING" "$SEED"
~~~

The checker matches the 256-byte record, inode number, generation,
owner, mode, size and ext4 CRC32C. Valid copies including journal
records agreed on 1000 for txt, 1001 for mp3, 1002 for mp4 and 1003
for jpg, as in Android 17 StorageManager for user 0. Missing records
or conflicting project IDs fail the check. This scan does not resolve
the live filesystem tree. A separate attempt to replay a running
guest snapshot reported inconsistent quota metadata. The copy is not
a restore image. This evidence does not establish charged byte counts,
persistence across restart or resolution of the directory EPERM.

#### Settings boot notification on ARMv7

In a DW boot, Settings was started for SettingsInitialize and then started
again for Enable16KBootReceiver. In this build the receiver returns early
because the 16 KiB developer option is false. To test skipping just that
receiver on a private MID4X10 userdebug guest, use a fresh destination.

~~~sh
python3 -B polaroid/prepare_vm_copy.py --vm-skip-16k-receiver "$PRIVATE/source.raw" "$PRIVATE/trial.raw"
~~~

The copy requires the ARMv7 ABI list and an explicit false vendor property.
An Android sysconfig override applies to this component for both boot and
locale broadcasts. It leaves the Settings APK and all other receivers intact.
Use fresh data. Compare the user 0 BOOT_COMPLETED receiver list for
com.android.settings with and without query flag 512 (MATCH_DISABLED_COMPONENTS).
Confirm that the component only appears with that flag, Settings still
resolves and the user finishes boot. Compare actual launch counts against
the original before drawing performance conclusions. No product default
changes. Discard the VM copy to revert.

In the ARMv7 trial nine Settings receivers remained enabled. The query
with flag 512 returned those same nine plus Enable16KBootReceiver.
SettingsHomepageActivity resolved and user 0 completed boot. SELinux
denied the shell read of the developer property. The false value was
checked in the vendor build properties before staging, not by getprop.
There were still three Settings process starts. In place of the 16 KiB
receiver, the third launch handled the battery usage BootBroadcastReceiver.
Keep the override out of the product. It did not eliminate a process start.

#### Dynamic System notification on a single-system DW snapshot

Four ARMv7 boots each started two processes for the Dynamic System Updates
(DSU) notification. The AOSP BootCompletedReceiver starts a separate
DynamicSystemInstallationService process with ACTION_NOTIFY_IF_IN_USE.
In one run lmkd later reported 23,752 and 23,628 KiB of anonymous RSS
when killing these cached processes. These are separate observations,
not a measurement of peak memory saved.

For a fresh, fixed-partition DW QEMU snapshot without a GSI, compare
against an otherwise identical boot using this optional copy.

~~~sh
python3 -B polaroid/prepare_vm_copy.py "$PRIVATE/source.raw" "$PRIVATE/single.raw" --vm-skip-dsu-notification
~~~

The copy disables only com.android.dynsystem/.BootCompletedReceiver.
The APK and service remain installed. The host checks static properties
but cannot check boot arguments or persistent state. Never use this
override with an installed or running GSI, reused data, or on a device.
After user 0 finishes boot, check ro.gsid.image_running, gsid.image_installed
and ro.boot.dynamic_partitions are all absent or false. Query BOOT_COMPLETED
receivers for com.android.dynsystem with and without MATCH_DISABLED_COMPONENTS
(512). Expect the receiver only with the flag and neither dynsystem process
in am_proc_start. Compare boot completion and lmkd events before considering
a performance change. Discard the private copy after the test.

In the fixed-partition trial Android finished BOOT_COMPLETED for user 0.
The normal query found no receiver. The query with flag 512 returned
BootCompletedReceiver. Neither DSU process appeared in the process start
log. SettingsHomepageActivity still resolved. SELinux denied two shell
reads of gsid_prop, so the two false defaults do not prove the actual GSI
state. No memory savings or timing gain are inferred. A [separate receiver
experiment](android/dsu/) keeps the notification path available.

#### Ahead-of-time compilation of Settings for ARMv7

Settings can start several times during a low-memory boot. To measure the
cost of those launches separately, use the same userdebug image and the
matching AOSP output tree. Keep the receiver configuration identical.

~~~sh
export DW_SETTINGS_BASE="$PRIVATE/source.raw" DW_SETTINGS_TRIAL="$PRIVATE/settings.raw"
python3 -B polaroid/prepare_vm_copy.py "$DW_SETTINGS_BASE" "$DW_SETTINGS_TRIAL" --vm-settings-speed "$OUT"
(cd polaroid && python3 -B -m unittest test_prepare_vm_copy.PrivateCopyTest.test_settings_speed_copy)
~~~

The compiler uses the installed APK and checks the guest ODEX against
the boot class path and HTTP and Window libraries. A stale host Settings
ODEX is ignored. The APK and VDEX must match the build and stay unchanged.
Only the private copy gets a speed ODEX. Compare the live storage trace
for each Settings process start and bind by PID, along with boot time
and ODEX size. Compilation alone does not establish a speedup. Remove
the trial image after the guest exits and retain the original for reuse.

Replay the two live logcat streams with
`python3 -B polaroid/settings_launch.py "$PRIVATE/normal.log"`.
For the stricter check run the commands below in the guest after the
boot callback, then add `--art-dump` to the replay. Older traces without
timestamped Settings bind events cannot measure these intervals.

~~~sh
echo MID-art-start
cmd package art dump com.android.settings && echo MID-art-ok || echo MID-art-error
echo MID-art-end
~~~

The trial ODEX grew from 262,752 to 51,191,100 bytes. Both artd and the
post-boot ARM dump identified the prebuilt speed artifact. The skipped
dexopt request with filter verify did not replace it. The first three
process start-to-bind intervals were 1,865 ms for FallbackHome, 1,620 ms
for SettingsInitialize and 1,646 ms for Enable16KBootReceiver. FallbackHome
launch took 95,271 ms. Nine earlier verify boots ranged from 39,626 to
102,346 ms with different workloads. The speed trial completed user boot
but did not establish a speedup. Keep verify as the default.

#### Public volume on a disposable Android 17 guest

Use only a fresh DW QEMU snapshot with no device passthrough. Never flash
this copy. The test resets Android storage and partitions a new 512 MiB
loop image created by vold. Leave room in both guest /data and the host
snapshot directory. Check the per-user quota when running guests in parallel.

~~~sh
python3 -B polaroid/prepare_vm_copy.py --vm-public-probe "$PRIVATE/source.raw" "$PRIVATE/public.raw"
~~~

Use public.raw as the system partition. Append `loop.max_part=7 androidboot.mid4x10_lab=public-loop`
to the disposable guest command line only. With the shared LVDS monitor set
`storage_trace=True, classpath_console=True` in `secure_guest.boot`. In one
cold run init started the console at 39 s and derived the classpath at 61 s.
The first sm command aborted before creating a disk. The optional helper now
checks both classpaths once SurfaceFlinger starts, before starting logcat.
If needed, it exits that early VM shell, waits for init to start a new one
and checks again. It never prints either classpath. For a manual run use a
fresh QEMU shell with both classpaths. Wait for user 0 to finish boot.
Run `sh /system/etc/public_probe.bin` without arguments in the QEMU serial
shell. The script requires enforcing userdebug, an initially empty disk
list and one new adoptable loop disk with the expected size, label and
sysfs path. A pass requires successful exit and both `MID4X10-public-readback`
and `MID4X10-public-detached`. It checks bytes across an unmount and remount,
then checks that the disk and public volume disappear. Discard the whole
snapshot on any error. Keep logs private. This does not exercise the physical
slot or prove that MediaProvider enabled its optional recovery database.

The ARM guest with refreshed classpaths reached the guest marker but exited
before confirming disk creation. The original trace cannot distinguish an
ART startup timeout from an inventory check failure. Each `sm` invocation
now has a 180 second budget (240 for partitioning) and emits `MID-sm-start`
and either `MID-sm-ok` or `MID-sm-failed` with the operation and failure
status only. A failed disk query stops partitioning even if it printed a
matching ID first. These limits apply only to the VM probe.

Replay the private serial console on the host. The second command also
requires the timestamped storage trace from the same boot.

~~~sh
python3 -B polaroid/check_public_volume.py "$PRIVATE/normal.log"
python3 -B polaroid/check_public_volume.py --recovery "$PRIVATE/normal.log"
~~~

The stricter replay requires a mounted public volume attach, native LevelDB
open and Java success in order on one provider thread for each mount.
The volume must match across mounts. Primary storage events cannot satisfy
this check. A missing record leaves database setup unconfirmed even when
the shell read back the file. Neither test injects a database failure.

In a subsequent enforcing Android 17 ARMv7 guest, both checks passed.
The guest created a blank 512 MiB loop disk, verified its identity,
partitioned it and mounted the public volume. It wrote a 15-byte marker,
synced, unmounted, remounted the same volume, compared the bytes, deleted
the file and confirmed both inventories were empty after detach.
MediaProvider opened the public recovery database and Java confirmed
setup on both mounts. There were two sgdisk scan warnings before
partitioning and two warnings reading user.publicvolumerecoveryflag.
This does not show restoration after corruption or physical hotplug.

#### Android storage accounting and scoped Downloads

Use a fresh disposable MID4X10 API 37 userdebug SD guest. Keep the system
partition, APK, framework JAR, logs and captured frames outside the checkout.
Do not install this diagnostic image on hardware. The OP-TEE VM uses the
tablet product. Use the matching Android 17 OUT directory containing the
combined framework-minus-apex framework.jar and host D8. The two optional
flags can be used independently.

~~~sh
PRODUCT="$OUT/target/product/mid4x10"
python3 -B polaroid/prepare_vm_copy.py --vm-media-quota "$AOSP" "$OUT" \
    --vm-download-probe "$AOSP" "$PRODUCT" "$PRIVATE/source.raw" "$PRIVATE/storage.raw"
~~~

Boot with storage.raw as the system partition in a temporary SD snapshot
with a new ext4 data partition prepared with quotas. Wait for user 0 to
finish BOOT_COMPLETED and for emulated storage to mount. In the **QEMU
serial shell** run these commands individually, waiting for each to finish.
If the early console lacks BOOTCLASSPATH or DEX2OATBOOTCLASSPATH, use a
new console after init loads the classpath. In this VM, exiting the early
console restarted it with both variables and stopped its background
logcat. Finish desktop observations before restarting the console.
Stop on any failure. Do not mix multiple attempts into one evidence log.

~~~sh
sh /system/etc/media_quota.bin && echo MID4X10-media-pass || echo MID4X10-media-fail
sh /system/etc/download_probe.bin publish && echo MID4X10-download-ok || echo MID4X10-download-error
sh /system/etc/download_probe.bin remove && echo MID4X10-download-ok || echo MID4X10-download-error
~~~

The first probe queries StorageStatsService as com.android.shell. It checks
quota availability and the framework quota flag. It creates a private test
subdirectory under Download. The txt, mp3, mp4 and jpg files contain zeros,
with logical sizes of 64, 128, 256 and 512 KiB. These are extension tests
only. Compare Android totals with the actual allocated 512-byte block
counts, including the directory itself. After removing the media files,
only the text file and directory should remain above baseline. Remove
each in turn and check the totals again.
A concurrent writer can invalidate this test. Framework totals alone do
not identify an inode, prove a specific quotactl call or diagnose EPERM.

The second probe uses a fresh signed test app with no requested permissions.
Only callers with DUMP can start its activity. It publishes MID4X10.png
through MediaStore.Downloads, validates the owner, display name, path and
pending flag, then decodes and checks all 320×180 pixels. Leave the app
open for a screenshot before the remove step. To see the published
file in DocumentsUI, issue
`cmd activity start -W --user 0 -a android.intent.action.VIEW_DOWNLOADS`
and wait for the file list. The script stops the app
and starts a new process. It must reopen the saved URI and repeat the
checks before deleting its own row. The shell checks the actual file
before and after removal. Discard the snapshot when finished.

On the host, verify the private serial log from the same boot.

~~~sh
python3 -B polaroid/check_media_quota.py "$PRIVATE/normal.log"
python3 -B polaroid/check_download_probe.py "$PRIVATE/normal.log"
~~~


On the four-core OP-TEE VM, the initial console lacked both classpath
variables and the first app_process aborted. Another trial assumed
logical lengths matched allocated bytes. A third missed the 8 KiB charge
for the test directory even after waiting before writing. The final
probe measures before creating the directory and after removing it.
StorageStats reported 106,496 bytes initially, 1,114,112 with all files,
184,320 with text only, 114,688 with the empty directory and 106,496
after cleanup. The media counters were 135,168, 266,240 and 528,384
bytes and returned to zero. Each file used one extra 4 KiB block.

Two subsequent Android 17 ARMv7 boots captured the project ID on the
same descriptor that MediaProvider used for each update. Both logs
identified the provider by its process start, binding, PID and UID.

| Directory under /storage/emulated | Owner | Control project | Patched project |
| --- | --- | --- | --- |
| 0 | media_rw (1023) | 0, EPERM | 1000 |
| 0/Android | media_rw (1023) | 0, EPERM | 1000 |
| 0/Android/media | media_rw (1023) | 0, EPERM | 1000 |
| 0/Download | provider | 0 | 0 |

All four requests were for project 1000 with inheritance off. The
values above precede the JNI write. Download still needs the ordinary
provider update. With vold preparing the first three directories and
JNI skipping redundant writes, all three permission errors disappeared.
Both builds still warned about /storage/emulated itself. That parent
lacks the user component needed to identify a user volume. StorageManager
returns before the project ioctl and the shared parent remains untouched.

The control capture ended after the directory checks. The patched guest
reached BOOT_COMPLETED and Launcher3, but missed the separate early-home
observation window. Its StorageStats totals in bytes were 131,072 initially,
1,138,688 with all four files, 208,896 with text only, 139,264 with the
empty directory and 131,072 after cleanup. These measurements cover the
disposable VM only.

~~~sh
python3 polaroid/check_storage_projects.py control.log patched.log
python3 polaroid/check_media_quota.py patched.log
~~~

Two Downloads runs in the same VM passed the pixel comparison in both
the publishing process and a different process after force-stop. The
first install command with an explicit trailing dash failed parsing.
Passing the APK on stdin with -S and no dash succeeded. DocumentsUI
displayed a thumbnail after the Images filter was selected. This checks
a local PNG, without network access or persistence across a reboot.

After FUSE rmdir, four deleted test directories still appeared in
DocumentsUI and MediaStore. A volume scan removed the stale rows while
preserving the new PNG. A separate single-directory trial reproduced
the stale entry and removed it by calling scan_file on just that missing
path. The quota script uses this targeted cleanup and checks for an
empty query result. This addresses test cleanup only.

#### Downloads directory removal in the Android 17 VM

In MediaProvider `773ea53100eeb1e97c223826ca59054a58cd74ff`, the native
`pf_rmdir` marks its FUSE node deleted after a successful syscall. It
does not report that success to the database. Root and shell bypass the
preflight Java access check, so a change there would miss the shell test.

For an isolated build of this product, apply the following change before
building the system and preparing ART files. Run from the fork root.

~~~sh
module="$AOSP/packages/providers/MediaProvider"
patch="$PWD/polaroid/android/mid4x10-mediaprovider-rmdir.patch"
git -C "$module" apply --check "$patch" && git -C "$module" apply "$patch"
~~~

Build `com.android.mediaprovider` with the product. Keep the Java class and
the ARMv7 JNI library together in the same signed APK and APEX. JNI caches
the new method at startup. Mixing the old class with the new library would
fail that lookup. Regenerate the APK's ODEX and VDEX against the guest boot
images. No change to public app interfaces or the database schema is needed.

After a successful removal a background task checks the primary Downloads
path inside a database transaction. A replacement visible to lstat or any
error except ENOENT stops the deletion. The SQL predicate limits it to the
exact unowned directory with no indexed children. Pending and trashed rows
are excluded. A successful deletion clears the parent ID cache. This does
not reconcile an entire subtree, fix pre-existing rows or guarantee atomic
ordering with concurrent filesystem changes.

The optional `--vm-media-quota` staging step above also copies an independent
test. Run it in the same kind of fresh disposable QEMU shell after boot.

~~~sh
sh /system/etc/media_rmdir.bin
~~~

Require `MID4X10-rmdir-nonempty` then `MID4X10-rmdir-removed` for rounds
1 and 2, followed by `MID4X10-rmdir-pass`. The test recreates the same
directory, checks a sibling's contents and row ID and requires its own
cleanup to succeed. It polls up to five times at two-second intervals
without requesting a rescan. Discard the snapshot on any failure.

The rebuilt MediaProvider APEX passed this test on a fresh four-core
ARMv7 OP-TEE QEMU snapshot. Both failed removals left the same file
contents and directory ID. Both successful removals returned an empty
query at the first poll. Recreating the directory produced a new ID.
The sibling retained its original ID and contents through both rounds,
then disappeared after its own successful removal. No scan was requested.

The Downloads app then published its own PNG. The shell listing, a
MediaStore query for the test names and unfiltered DocumentsUI all showed
only that image. A second process read all 57,600 pixels and removed it.
The final listing and query were empty. These checks cover a primary
emulated volume, shell directory operations and a separate app-owned file.
They do not cover a physical card or concurrent directory replacement.

#### SD desktop boot observations

In the single-core comparison with MediaProvider compiled for speed,
Launcher3 restarted after another 10-second ApkAssets.finalize timeout.
The sampled finalizer thread was waiting on ReferenceQueue.remove by
the time of the report. That stack does not locate the original delay.

The single-queue baseline with verify artifacts sent BOOT_COMPLETED
but did not log the final user 0 callback within 2700 host seconds.
The saved trace passed the SD slot, USB, power, animation and H5 client
checks. The desktop, audio continuity and Bluetooth framework checks
could not pass without the callback and subsequent observations.

Two compact-heap runs on one vCPU read back all three ART targets and
passed battery, USB and animation checks. The original SystemUI produced
two bluetooth_lea_prop denials before system_server failed. With the
SettingsLib patch, the H5 client passed and the console showed no such
denials. Other SELinux denials remained. ActivityManager reported ready
at 353322 ms. Launcher3 exited and restarted during BOOT_COMPLETED.
The log contains 23 lowmemorykiller kills across the patched run.
Neither run passed the desktop or post-boot Bluetooth checks. Both
failures involved a ten-second ApkAssets.finalize timeout in nativeDestroy.
These logs do not establish that memory pressure caused the timeout.

In the single-vCPU run with default heap settings, H5 accepted the
framework event mask at 499 s. A serial diagnostic after the boot
property reached 1 showed ON and zero Bluetooth crashes. UserController
had posted BOOT_COMPLETED but had not finished dispatching it. SystemUI
was denied two reads of bluetooth_lea_prop. Launcher3 reported a 10 s
ApkAssets.finalize timeout, exited and bound under a different PID.
The run was stopped after this failure. Neither the strict Bluetooth
audit nor desktop continuity passed. The memory sample after the exit
cannot identify the cause of the timeout.

In the earlier single-vCPU run without a virtual controller, the kernel
logged 193 descriptor setups through system_run. With dummy_hcd the
first short trial saw one setup and a High Speed device. SELinux denied
the shell direct access to the UDC state. This trial did not establish
a configured link. Keep SELinux enforcing and use the framework report.
Never include the virtual controller in a physical boot image.

On the first combined run, ActivityManager was ready at 344824 ms and
the battery check passed. The USB report failed with `Can't find service:
usb`. Before readiness, SELinux denied system_server a read of a generic
sysfs file named state. The staged policy included the physical UDC state
label only. The framework gate checks that the controller state is readable.
With `--qemu-monitor-usb`, staging now adds just the dummy UDC state label
from the VM profile before init compiles the split policy. The generated
rule matched the VM build. No new allow rule was needed.

On replay of the next guest log, the USB service confirmed applied
functions, connection and configuration. One ADB descriptor setup
preceded High Speed discovery at 123.186 s. The two later descriptor
sets at 331.440 and 331.442 s match UsbDeviceManager opening MTP and
PTP control endpoints via nativeOpenControl before ActivityManager
readiness at 341.621 s. They caused the original one-setup check to
fail. The updated check distinguishes that pair by boot phase, order
and the single bcdVersion warning per set in this build. ADB emits
two warnings per set. The compatibility warnings remain. These
control opens do not demonstrate file transfers. The full boot command
was not rerun to completion for this result.

For the DesignWare SD profile, append `--qemu-monitor-usb` to the
[LVDS desktop test](#android-framework-brightness-test-on-lvds) with
`--dw-desktop "$POWER_TEST_KO"`. Leave the VKMS Health and graphics
options unset. The guest uses dummy_hcd from the same kernel build and
loads it before the simulated AXP192 supplies. The VM-only sysfs label
is applied to the temporary copy. Android compiles the split policy
during startup. No host USB device is passed through. The ordinary
DW run without the flag still omits the dummy controller.

To reproduce the ramdisk check, set DW_USB_BUILD to the kernel output
directory and DW_USB_POWER to POWER_TEST_KO. Run the following in the
polaroid directory with Unicorn installed.

```sh
python3 -B -m unittest test_monitor_slot.SlotTest.test_dw_usb_modules \
  test_monitor_slot.SlotTest.test_dw_desktop_commands test_usb_manager
```

The DW control without a host logged over 900 FunctionFS descriptor
reads while processing boot broadcasts. In the combined trial the
loader verified a 11223040-byte boot image against a 12582912-byte
slot. Init loaded both modules before switching root. The four SD
rejection cases remained active. In the first 290 seconds of guest
time the three trials without a virtual host logged 158, 139 and 120
descriptor/string pairs. With the virtual host and the RK GIC alias
monitor, the same interval contained one pair and one High Speed
enumeration at 287.53 s. The cold bind check passed. The two bcdVersion
compatibility warnings remained. The trials differed in timing and
monitor configuration. This is a count of setup attempts, not a speed
comparison.

In the same DW guest after AMS readiness, UsbDeviceManager reported
current_functions_applied, connected and configured as true. The active
function was adb, adbd was running and ro.adb.secure was 1. Three setup
pairs matched ADB followed by MTP and PTP control opens. Replay with
`SD_USB_LOG=/private/normal.log python3 -B -m unittest test_monitor_slot.SlotTest.test_usb_trace`
from polaroid. The independent brightness test failed. The final
setting read back as 0.5 while the ON display still reported 0.75.
PWM0 reached 924 ticks only after the end marker.
This setup cannot qualify the tablet's
DWC2 PHY, connector, authentication exchange or file transfers.

#### Lower boot animation load in QEMU

Append `--qemu-low-rate` to a graphics and framework run. Only the
disposable system copy receives a silent 192×32 indicator. The animation
has three frames at 10 fps and pauses for 29 frame intervals per cycle.
The guest must report playback of this archive under the bootanim PID.
For a timing comparison keep the product, VM options, virtual CPU count
and host affinity fixed. Compare Zygote preload and system_run in guest
time and check the number of loaded classes. This option is experimental.

Two successful runs used the same single-vCPU monitor command and host
CPU affinity, changing only the animation flag. Both loaded 18,596 classes.

| Guest measurement | Standard | Low rate |
| --- | ---: | ---: |
| Distinct nonuniform VKMS frame checksums | 19 | 3 |
| Zygote class load (ms) | 181368 | 69515 |
| Entire preload interval (ms) | 193828 | 81805 |
| Time from boot to system_run (ms) | 629270 | 327740 |

Concurrent workloads differed. An earlier low-rate attempt on another
CPU pair failed the Zygote stability check during preload. The retained
partial log does not establish its cause. Keep the option experimental.
Neither timing predicts the tablet's boot speed.

### Radio firmware in the SD guest

For a radio check, append `--qemu-radio "$RADIO_PRIVATE"` to the
monitor command above. Use the private inputs described in
[the Android build notes](android/README.md) and build the radio test
module against the same kernel. Strip debug sections from private copies
of the ARM modules before packing them. Leave the kernel release and the
module metadata intact. The check requires the r8723bs alias matching the
tablet's live SDIO function `sdio:c07v024CdB723`.

Only this temporary tree appends `linux,dummy-virt` after the board
compatibles. Without it the test module refused to run with ENODEV.
The physical DTB and the module's QEMU guard remain unchanged. The
read-back boot image occupied 11,321,344 of 12,582,912 bytes. Before
switching root, Android loaded the radio modules and the test verified
both NIC and VQ0 firmware and queried the signed regulatory database.
This exercises file loading and module dependencies. It cannot verify
SDIO transfers, Bluetooth UART wiring or radio reception.

For the virtual entropy test, build the private modules with
`polaroid/kernel/build-virt-rng.sh "$PRIVATE_KERNEL_BUILD"` as above
and add `--qemu-rng "$PRIVATE_KERNEL_BUILD/virt-rng"` to the monitor
command. This can run together with `--qemu-radio`. Only the temporary
guest gets the virtio transport. The host trace records transfer sizes
without entropy contents. The combined run requires a positive transfer,
all required modules before switch-root and one prng_seeder PID with no observed
failure through the first SurfaceFlinger start.

For the SD monitor with CONFIG_HW_RANDOM=y, leave HW_RANDOM_VIRTIO
unset. The same build script selects only virtio-rng.ko and the
ramdisk generator rejects an extra rng-core.ko. Kernels without the
built-in core still require the original pair. Replay the two-core
test using the private directory with normal.log, secure.log and
rng.trace.

```sh
BUILTIN_RNG_LOGS="$PRIVATE_LOGS" PYTHONPATH=polaroid python3 -B -m unittest \
    test_qemu_early.InitTest.test_builtin_rng_guest
```

The two-core SD run used the HW_RANDOM and HW_RANDOM_OPTEE kernel
and only the private virtio-rng.ko transport from the earlier 7.3.9
VM build. It did not load rng-core.ko. The host trace contained 15
transfers, and prng_seeder stayed up from 30.11 guest seconds through
SurfaceFlinger startup at 143.48 s. The test image occupied 11,059,200
bytes in the boot slot. This run omitted the simulated radio. Build a
fresh transport against the matching kernel for subsequent tests.
The four UprobeStats load errors and missing fuseMedia type persisted.

With debug information stripped from private module copies, the combined
image occupied 11,337,728 of 12,582,912 bytes. The earlier timeout opening
/dev/hw_random did not recur in this test. The transfer comes from the
host. It does not qualify a hardware source on RK3126 or prove that any
particular userspace consumer received the bytes. Keep these test modules
out of physical images.

### Cross-app Android 17 photo picker check

Use only a fresh, disposable API 37 userdebug QEMU snapshot. Stage the two
apps in a private copy. If the source already has the Downloads fixture,
omit only the first option.

~~~sh
python3 -B polaroid/prepare_vm_copy.py --vm-download-probe "$AOSP" "$PRODUCT" \
    --vm-picker-probe "$AOSP" "$PRODUCT" "$PRIVATE/source.raw" "$PRIVATE/picker.raw"
~~~

After BOOT_COMPLETED and storage mount, run individually in the guest
serial shell. Stop on failure. Select the sunset image in the Android
picker after the second command and wait for the pixel count in the reader.

~~~sh
sh /system/etc/download_probe.bin publish
sh /system/etc/picker_probe.bin start
sh /system/etc/picker_probe.bin verify
sh /system/etc/download_probe.bin remove
~~~

Both apps compile the same pixel pattern under the same Java namespace.
Their application IDs and temporary signers differ. Neither manifest asks
for storage access. The reader requests one PNG, checks a read grant and
absence of a write grant on the returned Android picker URI, then decodes
the stream and compares all 57,600 pixels. It never logs the URI.
The shell checks the installed APK, process and focused window. Only
`MID4X10-picker-verified` after selection establishes success. A visible
picker, a successful activity launch or a thumbnail alone is insufficient.

The host verified both signatures, distinct package identities, target
API 37, staging and ext4 integrity. In a userdebug ARMv7 guest the publisher
verified all 57,600 pixels. The second APK installed and launched the
system picker. Android confirmed focus on PhotoPickerActivity. The Recent
section showed an unfilled thumbnail before the VM process ended. No
selection or grant was confirmed in that run.

A subsequent ARMv7 boot with 1 GiB RAM and enforcing SELinux showed the
[thumbnail](gallery/photo-picker-grid.png) under Recent. After checking
focus, the guest tapped the tile at (63, 278) on the 1024×600 display.
The [reader](gallery/photo-grant.png) reported read-only access and
57,600 matching pixels. The shell confirmed the process, window and
`MID4X10-picker-verified`. This was a generated PNG, independent of the
camera capture tests. The publisher then removed its file and the guest
reported `MID4X10-download-deleted`.

For a disposable 1024×600 guest containing only this test image, pass
`picker=True` to `ram.secure_guest.boot` with the shared LVDS desktop and
`early_home=True`. The picker owns the stop condition. Omit other touch
or video probes. The command runs after the final desktop observation,
waits 85 seconds for the grid and requires exact user 0 picker focus
before one tap. It retries only the reader check up to twelve times at
five-second intervals, with a 55-second limit per attempt and a 540-second
limit for the session. Removal requires successful reader verification.
Failure ends the observation without a second tap. Discard the snapshot.

For the automated combined run, use
`python3 -B polaroid/check_download_probe.py --picker "$PRIVATE/normal.log"`.
The harness prints `MID-grant-start` before publishing, `MID-picker-launch`
after starting the reader, and the focused PhotoPickerActivity window
before `MID-picker-ready`. It prints `MID-picker-tapped` after input and
`MID-picker-end` after removal. Keep the two guest scripts' own output.
The combined check requires the read-only result between the tap and
removal, and distinct publisher process IDs. The standalone Downloads
test still requires both of its own success markers.

A further ARMv7 run with the public recovery error patch passed the
combined replay after the first mount timed out. This checks primary
emulated storage only. It does not exercise a removable card.

The automated single-tap flow passed on a quad ARMv7 guest after two
mount timeouts and one notification timeout. Primary recovery completed
152,092 ms after the first request. The reader verified all 57,600 pixels
with read-only access and the publisher reopened and deleted the file in
a new process. The host validated the full transcript before reporting
success. This run does not establish first-attempt mount reliability.
