# Single-core RK3126 RAM probe

This is an isolated diagnostic build for MIDB147PCE51.112. It has no
block layer, MMC driver, Android framework, radio firmware or display
driver. Keep it separate from installed boot and recovery. The USB gadget
is a serial console only. It cannot provide an Android debug connection.

## Rebuild on Linux

Run from the fork root with git, clang/LLVM (tested with 21), lld, make,
bc, bison, flex, OpenSSL development headers, dtc/fdtget, Python 3 and
qemu-system-arm. Choose an external directory with no existing kernel
configuration. The build regenerates .config there.

```sh
lab=$(mktemp -d)
git clone --branch v7.3.9 --depth 1 https://github.com/gregkh/linux.git "$lab/linux"
test "$(git -C "$lab/linux" rev-parse HEAD)" = d88db0afbbce4f1e9d73fcd16ec4ed872b6a5bc5 || exit 1
polaroid/kernel/build-probe.sh "$lab/linux" "$lab/out"
python3 -B -m unittest discover -s polaroid
```

The device tree uses the RK3128 SoC include, UART2 from the vendor FIQ
debugger and peripheral-only DWC2 USB. It declares the lower 512 MiB of
the stock 1 GiB RAM range for initial testing. Check any bootloader fixups
before relying on the limit. No Denver PSCI, RK816, display power or
storage settings are inherited. The actual console baud rate, USB gadget
enumeration and memory reservations remain unverified on hardware.

The build checks the three disabled MMC nodes in the compiled DTB, then
boots the same zImage with QEMU's **virt** hardware description. Its init
mounts binderfs as in Android 17 system/core/rootdir/init.rc and queries
BINDER_VERSION on binder, hwbinder and vndbinder. Protocol 8 is the
default in the AOSP 17 Binder UAPI. This tests ioctl interoperability,
not a framework service transaction or the RK3126 hardware.

## Private container rehearsal

Use the original extracted binary DTB, stock boot and repaired recovery
copies from the same tablet. Keep the output private because it contains
the original vendor logo.

```sh
python3 -B polaroid/pack_probe.py /private/MIDB147PCE51.dtb \
  /private/boot.img /private/recovery.fixed "$lab/out" "$lab/probe.img"
```

The packer re-creates both originals in memory, including the legacy
[Rockchip header ID](https://github.com/neo-technologies/rockchip-mkbootimg/blob/2348690523faee6ce3cea9eb9ff47e8b8d5e1df6/mkbootimg.c#L232-L243),
and checks exact equality including zero partition padding. It replaces
the kernel, initramfs and embedded tree, retaining the logo. The result
uses the 12 MiB boot partition as a maximum, without trailing partition
padding. Before saving, the packer boots the embedded kernel and ramdisk
in QEMU virt with 512 MiB and requires all three Binder checks. This
does not execute U-Boot or the physical DTB. No device write is performed.

## Before hardware tests

On the physical tablet, the fastboot reboot argument selected USB
2207:0006 with the Android Fastboot interface. The loader reported
`unlocked: no` and `secure: yes`. A normal Fastboot reboot returned to
2207:0011 and the original Android 5.1.1 build with sys.boot_completed=1.
No probe was sent. The related loader code requires an unlocked device
for temporary boot. The installed loader's handling of a replacement
DTB is still unknown. A USB
console failure may leave no output. Keep the stock firmware and a
verified rollback route available. The private image is not an installer.

## Observing a future temporary boot

A related [Rockchip fastboot handler](https://github.com/rockchip-linux/u-boot/blob/1ab854d6bb36a46c10ef93f36a8040145faceb25/common/cmd_fastboot.c#L1322-L1362)
checks the unlocked state and dispatches a downloaded Android boot image
to bootrk. Its [RAM loader](https://github.com/rockchip-linux/u-boot/blob/1ab854d6bb36a46c10ef93f36a8040145faceb25/common/cmd_bootrk.c)
looks for the FDT in the second section. This source is newer than the
tablet's December 2015 U-Boot. Only mode selection, lock queries and reboot have
been verified on hardware. Do not unlock, erase or flash to test this.

Before a RAM boot, use the physical Linux USB port path of the stock
2207:0011 device, for example:

```sh
python3 -B polaroid/watch_probe.py 1-2.3 --timeout 180
```

This observer issues no boot commands. It watches only the specified
port for the Linux serial gadget (0525:a4a7), opens its ttyACM node
read-only and looks for the PID1 and Binder result. Missing tty read
permission or enumeration alone cannot produce a pass. It also requires
the stock USB identity to reappear. Check the original build fingerprint
and sys.boot_completed separately once ADB returns.

The probe attempts to report once per second for 20 seconds, then
requests a normal restart. QEMU verifies the restart with -no-reboot.
A kernel panic gets a 10 second restart delay. Neither mechanism can
recover a hang before init or a broken reset controller. The RAM probe
must not be installed as a persistent boot image.

### Mode selection evidence

The [vendor RK312x restart handler](https://github.com/rockchip-linux/kernel/blob/6c04d006ae881944d32c19e68b992d0bd5ab4fde/arch/arm/mach-rockchip/rk312x.c#L419-L428)
uses [distinct reboot flags](https://github.com/rockchip-linux/kernel/blob/6c04d006ae881944d32c19e68b992d0bd5ab4fde/arch/arm/mach-rockchip/common.c#L252-L264).
In that tree the bootloader and loader arguments mean RockUSB. The
fastboot argument selects a separate mode if the matching code is enabled
in [U-Boot](https://github.com/rockchip-linux/u-boot/blob/1ab854d6bb36a46c10ef93f36a8040145faceb25/board/rockchip/common/rkboot/fastboot.c#L125-L144).
The fastboot argument was verified on the running stock tablet.
The private resource partition, boot and recovery all contain the same
vendor DTB. Falling back to the resource partition would select the wrong
tree for mainline. Keep block support compiled out during this check.
