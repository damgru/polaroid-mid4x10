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

The U-Boot backup contains fastboot messages. This does not establish
whether this loader accepts a temporary boot or uses the embedded DTB.
Verify the supported command and recovery path before trying it. A USB
console failure may leave no output. Keep the stock firmware and a
verified rollback route available. The private image is not an installer.
