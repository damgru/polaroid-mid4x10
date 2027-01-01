# Single-core RK3126 RAM probe

This is an isolated diagnostic build for MIDB147PCE51.112. It has no
block layer, MMC driver, Android framework, radio firmware or display
driver. Keep it separate from installed boot and recovery. The USB gadget
is a serial console only. It cannot provide an Android debug connection.

## Physical clock and reset controller

The previous minimal configurations enabled ARCH_ROCKCHIP but omitted
COMMON_CLK_ROCKCHIP. QEMU virt could still boot because it does not depend
on the tablet clock controller. Rebuild older probe, display, radio and
physical SD kernels before board testing. These profiles now include
rk312x.config. The build checks the three built-in options before compiling
and verifies both RK312x clock initializers, soft resets and the restart
notifier in the linked System.map. The VM-only profiles keep their prior
configuration. The board still uses the RK3128-compatible clock layout.

```sh
polaroid/kernel/check-rk312x.sh config "$KERNEL_OUT"
polaroid/kernel/check-rk312x.sh linked "$KERNEL_OUT"
```

All six configuration checks (probe, display, radio, SD, SD input and
Android SD) passed on Linux 7.3.9. The original Android kernel output
failed the first check. The rebuilt storage-free probe linked all four
required symbols. Its 2,610,440-byte zImage booted in QEMU with both ARM
and Thumb init, three Binder devices on protocol 8 and guest restart.
The rebuilt Android SD kernel (7,806,888-byte zImage) linked the same
four symbols. Its 29,503-byte DTB omits eMMC, disables SDIO and enables
the microSD host. In QEMU the kernel ran Bionic, Binder protocol 8,
NetworkStats synchronizeKernelRCU (result 0), BPF maps, dual-stack TCP
and isolated DHCP. Four separate decompressor tests preserved the
18,965,744-byte Image, board DTB and synthetic ramdisk.
These tests do not exercise physical clocks,
bootloader behavior or power sequencing.

With the original private DTB and the build output still linked to its
Linux source tree, run the board-specific checks as well.

```sh
PROBE_BUILD="$KERNEL_OUT" STOCK_DTB="$PRIVATE_DTB" python3 -B -m unittest discover -s polaroid -p test_rk312x.py
```

These check built-in UART2, timer, pinctrl, USB gadget and PHY drivers,
storage exclusion, oscillator frequency, clock references and selected
register and interrupt mappings. The first PHY interrupt matches stock
BVALID SPI 35. The additional PHY interrupts 51 and 52 and the reset
state inherited from firmware remain unverified. Both board trees enable only
timer0 and timer1. Linux 7.3.9 assigns them to clock events and the
clocksource in discovery order. The other four inherited nodes caused
four extra calls returning `-EINVAL` in a host test of `rk_timer_init`
with simulated register setup. Only timer0 is confirmed in the stock DT.
The storage exclusions apply to Linux only and give no guarantee about earlier firmware access to eMMC.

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

Before packaging, the RAM probe check reads IKCONFIG from the selected
ARM gzip zImage and requires BLOCK, MMC and SMP to be explicitly disabled.
Use the probe build above. A board SD kernel, an unsupported compression
format or missing configuration stops packaging. This catches accidental
kernel substitutions and does not authenticate the kernel or guarantee
that the loader and stock system will leave eMMC untouched.

The packer re-creates both originals in memory, including the legacy
[Rockchip header ID](https://github.com/neo-technologies/rockchip-mkbootimg/blob/2348690523faee6ce3cea9eb9ff47e8b8d5e1df6/mkbootimg.c#L232-L243),
and checks exact equality including zero partition padding. It replaces
the kernel, initramfs and embedded tree, retaining the logo. The result
uses the 12 MiB boot partition as a maximum, without trailing partition
padding. Before saving, the packer boots the embedded kernel and ramdisk
in QEMU virt with 512 MiB and requires all three Binder checks. This
does not execute U-Boot or the physical DTB. No device write is performed.

### Diskless probe for removable media

A card left in place can be selected again after the default probe's
automatic reboot. For a removable-media rehearsal build a separate
kernel and use the matching packer option. The result is a boot
partition payload only.

```sh
polaroid/kernel/build-probe.sh --sd-wait "$lab/linux" "$lab/wait"
python3 -B polaroid/pack_probe.py --sd-wait "$STOCK_DTB" \
  "$STOCK_BOOT" "$STOCK_RECOVERY" "$lab/wait" "$lab/wait.img"
```

Rebuild both USB and panel SD WAIT kernels and regenerate their boot
payloads and card files. Earlier builds inherited a 10-second panic
restart even though PID 1 never requested a reboot. The SD WAIT packer
now requires CONFIG_PANIC_TIMEOUT=0 in the embedded kernel configuration.
The card replay rejects a panic argument and checks the live timeout
after argument parsing. An older packer cannot enforce these controls.
The ordinary RAM probe and its intended restart behavior are unchanged.
This precaution cannot prevent a watchdog or power reset. The original
DT has the watchdog at 0x2004c000 disabled. That does not prove that
earlier firmware left the hardware inactive.

Run the fault tests only with the separate diskless VM kernels.

```sh
WAIT_USB_BUILD="$lab/wait" WAIT_PANEL_BUILD="$lab/panel" \
  python3 -B -m unittest discover -s polaroid -p test_probe_panic.py
```

With a broken temporary ramdisk, both ARM guests reported a missing
init panic and were still running when the host stopped them after
16 seconds. An explicit one-second panic reboot in the control guest
terminated QEMU for both kernels. The older USB kernel restarted after
its default 10-second countdown. Both normal SD replays also reported
a zero live timeout at interrupt initialization. For the board tests
set PROBE_BUILD to the same directory as WAIT_USB_BUILD and set
SD_WAIT_IMAGE to the new USB-only boot payload.

This variant checks the built-in clock, USB and Binder drivers and rejects
older probe trees with timers 2–5 enabled. In a private copy it disables
UART2, removes the serial stdout path, keeps ttyGS0 and reserves 16 MiB
at 0x68400000 for firmware. UART2 shares GPIO1_C2/C3 with SD data.
The kernel still has no block layer or MMC driver. The diagnostic sends
its result once per second while the USB port is available. It issues
no reboot request, even on failure. Plan an independent way to power
down and return to stock before using removable media.

With Linux 7.3.9, the 3,309,568-byte payload passed the QEMU virt test.
PID 1 verified protocol 8 on three Binder devices and remained alive through
the 30-second observation. The default probe still requested a restart.
This test uses the virtual PL011 console and does not check physical USB.

### Rehearse the diskless SD boot chain

Keep the output of `pack_probe.py --sd-wait` and the matching build
directory together. Use the same private loader inputs as the Android
SD build, Python with Unicorn, and the timer1-capable board emulator.
This example creates a new sparse file in a private directory. Use
the exact 512-byte sector count for other simulated capacities.

```sh
python3 -B polaroid/probe_sd.py --sectors 31116288 --alias-qemu "$BOARD_QEMU" \
  "$lab/wait" "$lab/wait.img" "$STOCK_PARM" "$SD_SELECTOR" "$RKBIN_INPUTS" \
  "$RKDEV_SRC" "$MINI_LOADER" "$lab/wait.raw"
```

This separate file has a normal-mode SD ID block, eight adjusted PARM
records, four U-Boot copies and only a boot payload. There is no GPT,
system, userdata or recovery payload. Writing this file over another
medium would destroy existing data. The builder never opens a device
for output. It publishes the private read-only file only after validation.
Do not flash it or use it to restore eMMC.

The 31,116,288-sector test exercised both normal selection and an eMMC
response timeout with three failed SD copies. Simulated ARM code used
boot at LBA 90112 in both cases. U-Boot supplied identical registers,
ramdisk location and device tree. QEMU decompressed the 5,839,552-byte
Image and preserved all 28,800 tree bytes and 1,324 initramfs bytes.
With the loader's tree Linux limited RAM to 512 MiB and excluded the
16 MiB trust window. The debugger observed PID 1 issuing console writes
for Binder protocol 8 on all three devices followed by three one-second
sleep calls. This is a staged replay with modeled hardware and debugger
handoff. It omits BootROM selection, physical DDR initialization, USB
transport, power cycling and recovery on the tablet.

### Read-only comparison after reinserting a microSD

Before using a diskless diagnostic, check the private reference without
a reader. Use the same build tools, Python with Unicorn, and input paths
as for `probe_sd.py`. For the LVDS variant add `--panel` and substitute
the matching panel build directory, packed image and raw card file.

```sh
python3 -B polaroid/check_sd_readback.py --reference-only --zero-gaps \
  --probe "$lab/wait" "$lab/wait.img" "$STOCK_PARM" "$lab/wait.raw"
```

This checks the SD ID block, loader metadata at sector 8064, four matching
U-Boot slots with the pinned payload, eight parameter copies and the full
boot slot including padding. The kernel must match the build and have
`CONFIG_PANIC_TIMEOUT=0`. The packed ramdisk must reproduce the current
diskless PID 1. The optional `--zero-gaps` scan reads the rest of the
reference and requires zeros outside the SD ID block, U-Boot partition,
parameter records and boot slot. Use it only with `--probe`. Omitting it
preserves the original partial check. Neither mode simulates BootROM
selection. Keep the original assembly and handoff tests.

The USB and LVDS references each passed across 31,116,288 sectors.
Changing the final byte of a private copy triggered rejection at LBA
31,116,287. This exercise used files only. It did not test a reader.

For a separately prepared card, remove and reinsert it before reading
so cached writes cannot stand in for readback. Identify the whole reader
disk independently, leave all partitions unmounted and use its Linux
name without `/dev/`. The private reference must be the exact validated
image for that capacity, mode 0400. Use the same command for panel.raw.

```sh
python3 -B polaroid/check_sd_readback.py --zero-gaps \
  --probe "$lab/wait" "$lab/wait.img" "$STOCK_PARM" "$lab/wait.raw" "$READER_NAME"
```

With `--probe`, reference checks run before looking up the reader.
The original two positional arguments alone still perform generic
readback without checking the diagnostic kernel or ramdisk.

The check requires 512-byte logical sectors, a normal SD ID block in
the reference, matching geometry and a stable Linux disk sequence.
It opens the reader read-only and exclusively. An unavailable or busy
reader, short read, extra bytes or a mismatch fails the check. It compares
the entire disk, including all sparse gaps and the last sector, and
reports the first differing LBA without showing data. The stock Android
geometry check retains its larger userdata requirement. A match cannot
establish card identity, BootROM selection or recovery readiness.

### Stock PMIC fallback before the kernel

Add `--pmic-fallback` to either diskless `probe_sd.py` command for an
additional ARM replay. The default profile and card contents stay
unchanged. Use a new private output path. With SD_SELECTOR, STOCK_DTB
and NETWORK_DTB set, run the stock comparison separately with Unicorn.

```sh
PYTHONPATH=polaroid python3 -B -m unittest test_probe_sd.WaitCardTest.test_power_selection
```

This separate execution starts at the relocated power callbacks with
the specified DTB in global data. The stock tree led to an I2C probe
at 0x1c for RK818. With a simulated negative response, the selector
reported no PMIC. With the network and both diagnostic trees it made
no I2C probe. The seven PMIC lookups omit AXP192, even with its node
present in the factory tree. Other boot stages and the actual early
tree selection remain unverified. Keep the GPIO mode check in place.

After the initial 300 MHz APLL setup, the no-PMIC path requests
600 MHz (24 MHz × 75 / 3 / 1). The replay models PLL lock and forwards
nine clock writes to the QEMU CRU before Linux entry. Both diagnostic
profiles passed register readback and booted to the wait loop. QEMU
does not reproduce clock settling, CPU speed or supply voltage.

### Optional diskless LVDS indicator

Use a separate kernel built from the same MMU_SRC as the VOP IOMMU
instructions below. Keep the USB-only build as the first diagnostic.
This second profile enables panel power, backlight, the LVDS PHY and
the display controller. It needs no storage driver or user input.
Keep the tablet disconnected from this procedure.

```sh
polaroid/kernel/build-wait-panel.sh "$MMU_SRC" "$lab/panel"
python3 -B polaroid/pack_probe.py --sd-wait --panel "$STOCK_DTB" \
  "$STOCK_BOOT" "$STOCK_RECOVERY" "$lab/panel" "$lab/panel.img"
python3 -B polaroid/probe_sd.py --panel --sectors 31116288 --alias-qemu "$BOARD_QEMU" \
  "$lab/panel" "$lab/panel.img" "$STOCK_PARM" "$SD_SELECTOR" "$RKBIN_INPUTS" \
  "$RKDEV_SRC" "$MINI_LOADER" "$lab/panel.raw"
```

The two panel switches select a different tree and ramdisk. A mismatch
fails validation. The USB report keeps its original meaning. PID 1
attempts the display separately up to five times. It accepts a 1024×600
XRGB8888 fbdev view starting at zero with a 4096-byte stride. It writes
and reads back 600 rows, without using a firmware framebuffer address.

The top bars run red, green, blue and white from left to right. A green
check means the PID 1 and three Binder checks passed. A red cross means
they failed. A blank display is inconclusive. The symbol stays static
and does not prove that the system remains responsive.

The board rehearsal checked both loader paths and reached the display
readback marker in Linux 7.3.9. The host then walked the emulated VOP
page tables, checked 600 distinct RAM pages and verified 614,400 pixels
against the success pattern. GPIO0_D3 was configured as an output
and driven low in the model. PWM0 reported period 1856, duty 931 and
control 11.

At that same checkpoint the VOP had 1152 clocks per line and 616
lines per frame. The horizontal and vertical sync widths were 10 and 2.
The active intervals were [110, 1134) and [10, 610) with line flag 610.
The observer also checks LVDS routing, clock polarity, blanking and
six-bit dithering before comparing pixels. The tree check rejects
shifted porches even if resolution and refresh rate stay constant.
In host tests, changing any of 20 selected register bits invalidated
a complete image. Changing the live IRQ status did not. The red
failure pattern and corrupted reads were tested on the host. Physical panel timing, color order and backlight are untested.
For replay set WAIT_PANEL_BUILD and WAIT_PANEL_IMAGE to the panel build
and boot payload, with SD_WAIT_QEMU and the loader inputs for test_probe_sd.

### Receive the SD WAIT reports over virtual USB

Use a separate, new kernel output directory. With the Linux source path
and probe build from above, run these commands from the repository root.

```sh
acm=$(mktemp -d)
cp "$lab/out/.config" "$acm/.config"
"$lab/linux/scripts/config" --file "$acm/.config" -e USB -e USB_ACM -e USB_DUMMY_HCD
make -s -C "$lab/linux" O="$acm" ARCH=arm LLVM=1 olddefconfig
make -s -C "$lab/linux" O="$acm" ARCH=arm LLVM=1 -j4 zImage
SD_ACM_KERNEL="$acm/arch/arm/boot/zImage" python3 -B -m unittest discover -s polaroid -p test_probe_acm.py
```

The test-only initramfs starts a reader and executes the original
SD WAIT binary as PID 1. Linux 7.3.9 connected g_serial to cdc_acm via
dummy_hcd. Within the 15-second QEMU test the reader on ttyACM0 saw
two full reports from ttyGS0, deauthorized the emulated USB device
for two seconds, then authorized it and reopened ttyACM0. Before the
fix, the second connection delivered no reports. The SD WAIT loop now
closes the hung-up ttyGS0 descriptor on EIO and retries the open on
the next tick. The test requires two further reports on the second
connection. Console output alone fails the test. This exercises USB
reconfiguration.

To test a full software disconnect, use a second Linux 7.3.9 export.
Keep this patch confined to the virtual USB test kernel. It changes
the UDC core's soft connect operation and is not required by the
physical DWC2 build.

```sh
loop=$(mktemp -d)
mkdir "$loop/linux" "$loop/out"
git -C "$lab/linux" archive HEAD | tar -x -C "$loop/linux"
git -C "$loop/linux" apply --unidiff-zero "$PWD/polaroid/kernel/mid4x10-acm-loop.patch"
cp "$acm/.config" "$loop/out/.config"
make -s -C "$loop/linux" O="$loop/out" ARCH=arm LLVM=1 olddefconfig
make -s -C "$loop/linux" O="$loop/out" ARCH=arm LLVM=1 -j4 zImage
SD_ACM_KERNEL="$acm/arch/arm/boot/zImage" \
SD_ACM_REPLUG_KERNEL="$loop/out/arch/arm/boot/zImage" \
    python3 -B -m unittest discover -s polaroid -p test_probe_acm.py
```

On unmodified Linux, stopping dummy_udc cleared ints_enabled. The
soft connect path restarted the controller without enabling callbacks,
so find_endpoint rejected even endpoint zero and the host got -71.
The test patch enables callbacks after a successful restart, as at
initial bind. With identical kernel configurations, the patched guest
enumerated USB device 2, disconnected it, then enumerated device 3.
Two complete SD WAIT reports arrived on each connection in both runs.
This does not test a physical cable or tablet power transitions.

Rebuild both SD WAIT images before packing cards. Archive verification
expects the current PID 1 binary. The report format and host observer
are unchanged. The ordinary timed reboot archive remained byte-identical.
The SD WAIT packer rejects the virtual host kernel. Keep this
separate from the board replay, which checks the real DTB but has no
emulated USB cable. Neither test confirms the board PHY or stock return.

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

### Stock Linux RAM handoff

The factory Linux 3.10 kernel cannot load a second kernel through
standard ARM kexec. The offline check uses the matched boot and recovery
kernel from this board. It validates all 324 markers for 82,836 symbols,
checks six known ARM syscall table entries and verifies that syscall 347
and both kexec_load aliases point to sys_ni_syscall (ENOSYS). The symbol
table contains neither machine_kexec nor kexec_file_load. This rules out
this route even for a signed image. It says nothing about the bootloader
or the availability of a separate SD boot path.

```sh
python3 -B polaroid/check_stock_kexec.py "$PRIVATE_DTB" "$PRIVATE_BOOT" "$PRIVATE_RECOVERY"
```

### Stock unlock risk assessment

A read-only check after the host restart confirmed an authorized ADB
shell on the stock OS. The properties ro.oem_unlock_supported,
ro.boot.flash.locked, ro.boot.verifiedbootstate and ro.frp.pst returned
empty values. These provide no evidence of unlock eligibility on 5.1.1.
Use the earlier Fastboot lock query as the observed state. In the
[reference implementation](https://github.com/rockchip-linux/u-boot/blob/1ab854d6bb36a46c10ef93f36a8040145faceb25/common/cmd_fastboot.c#L834-L843)
secure is simply the inverse of unlocked. These flags alone cannot
establish hardware fuse state or SD image acceptance.

The verified private U-Boot payload contains messages for pending OEM
unlock confirmation, failed userdata erasure and recovery wipe. Strings
alone cannot confirm which paths are reachable. The related Rockchip
[confirmation handler](https://github.com/rockchip-linux/u-boot/blob/1ab854d6bb36a46c10ef93f36a8040145faceb25/common/cmd_fastboot.c#L1237-L1267)
attempts to erase userdata before changing the lock flag, then requests
a [second wipe in recovery](https://github.com/rockchip-linux/u-boot/blob/1ab854d6bb36a46c10ef93f36a8040145faceb25/board/rockchip/common/rkboot/fastboot.c#L342-L360).
The [Android unlock specification](https://source.android.com/docs/core/architecture/bootloader/locking_unlocking)
also calls for a reset. Exact OEM behavior on this 2015 build remains
unconfirmed. Treat the operation as destructive even if it reports failure.

With known eMMC write faults, partial erasure could leave the device
locked and unable to start. Preserve the current boot path. Reassess
before attempting an unlock only with a verified restore route, matching
firmware, a reliable writable medium and evidence that the planned boot
path requires it. The offline SD selection test stops before image
authorization and cannot settle that question. No unlock request was sent.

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

For the matching diskless SD variant add `--sd-wait` to the observer.
It requires two complete SD WAIT reports on the same connection. It
announces that milestone while continuing to wait for stock USB.
An automatic return is not expected. Neither mode accepts the other
mode's success line. A mix of RAM, SD WAIT or AXP192 reports on a
single connection invalidates the result even after the expected lines
arrive. Each PID 1 build emits only one profile. Use the separate stock
baseline check in both cases.

This observer issues no boot commands. It watches only the specified
port for the Linux serial gadget (0525:a4a7), opens its ttyACM node
read-only and disables terminal echo while listening. Only a complete
PID1 and Binder success line (LF or CRLF) counts. A failure marker or
read error invalidates that connection. A new probe connection must
supply its own report. The observer restores the terminal settings
on close if the interface is still present. Missing tty read
permission or enumeration alone cannot produce a pass. It also requires
the stock USB identity to reappear. Validate the factory build separately. With one authorized USB tablet
on the same port and no recovery work running, take a private baseline
just before a separately approved trial. Keep the same shell open.

```sh
umask 077
check=polaroid/check_stock_return.py
query=$(python3 -B "$check" --shell)
baseline=$(mktemp /tmp/mid4x10-before.XXXXXXXX)
adb -d shell "$query" > "$baseline" && python3 -B "$check" --baseline < "$baseline"
```

Stop on failure. After the probe and the return of authorized ADB, run

```sh
adb -d shell "$query" | python3 -B "$check" --before "$baseline"
```

Keep the baseline private. The comparison requires the same build
fingerprint, a different Linux boot ID and sys.boot_completed=1. It
rejects an unchanged ADB session and an incomplete boot. It cannot
identify a unique tablet, validate eMMC integrity, or prove that the
probe ran. Keep the serial report and this check separate.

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

### Android SD restart requests

The SD build now includes CONFIG_SYSCON_REBOOT_MODE. Its PMU child
uses offset 0x38 under syscon@100a0000. Keep the SD tree and kernel
together. An old kernel ignores this node, and an older DTB does not
instantiate the driver. This change does not affect the RAM probe.

| Kernel request | Factory U-Boot interpretation |
| --- | --- |
| normal or null | Ordinary startup, still subject to media and key selection |
| loader, bootloader | RockUSB without the key-entry timeout flag |
| recovery | Recovery request |
| fastboot | Fastboot request |

These are kernel inputs. AOSP 17 init in system/core/init/reboot.cpp
maps fastboot to bootloader when dynamic partitions are off and
attempts a bootloader message write for bootloader. The kernel test
does not exercise those writes. Do not equate an Android shell command
with a direct kernel request or assume that Fastboot is unlocked.

Set STOCK_DTB, STOCK_BOOT, STOCK_RECOVERY and SD_SELECTOR to the
private matched files, then use the Unicorn test after build-sd.sh.

```sh
export SD_REBOOT_BUILD="$SD_BUILD"
export SD_REBOOT_DTB="$SD_BUILD/rk3126-midb147pce51-sd.dtb"
python3 -B -m unittest discover -s polaroid -p test_reboot_mode.py -v
```

The first replay runs the 3.10 restart callback in simulated memory
and feeds its mode word to the factory ARM loader, stopping USB work
at the handler boundary. The second runs the Linux 7.3.9 notifier and
syscon callback from the built ARM Image. With a synthetic ARM32 mode
list built from the DT, the regmap calls matched the stock mode words
for the five named requests. Null selected normal and an unknown name
produced no write. Probe, physical PMU retention, reset, USB and recovery
startup remain untested. This is not a recovery path for failed eMMC.

## ARM and Thumb-2 compatibility

The builder runs the ARM and Thumb-2 PID 1 probes independently. With
the previous configuration, a Thumb-2 entry point failed with Linux
ENOEXEC (-8). The probe now requires CONFIG_ARM_THUMB and legacy 32-bit
time syscall support. The default archive remains ARM. Neither variant
enables MMC or the block layer.

To exercise dynamic linking, install debugfs (e2fsprogs) and use the
local Android 17 checkout and the kernel from the build above.

```sh
python3 -B polaroid/ram/bionic_smoke.py "$AOSP" "$lab/out/arch/arm/boot/zImage"
```

This QEMU-only test uses the ARM runtime APEX in prebuilts/runtime from
the android-17.0.0_r1 checkout. It extracts the linker, libc and libdl
to a temporary directory, builds a Thumb-2 PIE for API 37 with AOSP
Clang, and starts it from PID 1 in an isolated linker namespace.
The child uses Bionic to check its parent, NEON and 4 KiB pages. The
test requires its success message and exit status, Binder protocol 8
on three nodes, no linker warnings and a guest-initiated reboot.
No APEX binaries are included in the repository or the normal probe.

This passed on QEMU virt with a Cortex-A7 and 512 MiB RAM. The APEX is
a compatibility prebuilt. Success does not establish that the board's
own Android 17 runtime has compiled or that the tablet has booted it.

## Early Android mounts

Run the optional first-stage prerequisites with the same dependencies.

```sh
python3 -B polaroid/ram/bionic_smoke.py --first-stage "$AOSP" "$lab/out/arch/arm/boot/zImage"
```

The test PID 1 follows the early mount sequence in Android 17
system/core/init/first_stage_init.cpp. It builds /dev on tmpfs, mounts
devpts, restricts proc with hidepid and AID_READPROC, and checks sysfs,
selinuxfs and the temporary mount points. It additionally requires the
CPU and memory controllers on cgroup v2. The earlier kernel failed at
/sys/fs/selinux. Linux 7.3.9 with this configuration reported policy
format 35 and both controllers in QEMU, then passed the Binder and
Bionic checks. The probe loads no SELinux policy, mounts no partitions
and does not run Android init. Networking support is a dependency of
SELinux. The QEMU command supplies no network adapter.

## Internal display reference

The stock MID4X10 boot log reports an LCDC clock setup failure followed
by 39,600,000 Hz and 56 fps. The live dclk_lcdc0 rate in clk_summary
agrees. The native timing requests 42 MHz. Use the observed clock as the
initial target. With 1152 × 616 total pixels this gives 55.804 Hz, consistent
with fb0/screen_info reporting 55 and fb0/fps reporting 56. Clock gates
were off at sampling time. This is a driver report, not a scope measurement.

The passive mid4x10-panel-timing.dtsi fragment retains the stock sync,
porch and polarity values. Verify against the original private DTB with

```sh
STOCK_DTB=/path/to/MIDB147PCE51.dtb python3 -B -m unittest discover -s polaroid -p test_panel.py
```

fb0 exposes 1024 × 1800 virtual pixels at 32 bpp and a 4096-byte stride.
Three visible frames occupy 7,372,800 bytes. The vendor LCDC reports IOMMU
enabled and the reported fb0 address is outside physical DRAM. Never use
that address for simple-framebuffer or a RAM reservation.

### Isolated Polaroid display build

The physical MID4X10 running its original 5.1.1 system was sampled before,
during and after a wake cycle. The GPIO, PWM and clock states are from
debugfs. Brightness is the driver's reported value, not measured luminance.

| Stock state | GPIO0_D3 lcd_en | PWM0 | dclk_lcdc0 enable count | Actual brightness |
| --- | --- | --- | --- | --- |
| Off | high | disabled | 0 | 0 |
| On | low | enabled | 1 | 200 |
| Off again | high | disabled | 0 | 0 |

A second read-only check on Android 5.1.1 found the LCDC clock under
`/sys/kernel/debug/clk/xin24m/clk_gpll/dclk_lcdc0`. The two clk_rate
files reported 594 MHz and 39.6 MHz, with the LCDC enable count at zero.
Run the optional test with an ARM SD build and Unicorn installed.

```sh
PANEL_BUILD="$RNG_SD_OUT" STOCK_DTB="$STOCK_DTB" PYTHONPATH=polaroid \
  python3 -B -m unittest test_panel.PanelTest.test_pixel_clock
```

The test compares the stock mux and divider at CRU offset 0xb0 with
the linked Linux 7.3.9 branch table and the SD device tree. It runs the
ARM clock callbacks on synthetic registers. Both TEE profiles selected
GPLL at index 1 and divided by 15. All 256 sampled initial words
preserved bits 2–7. The test supplies the parent explicitly and models
the CRU write mask. It does not check automatic selection by the clock
framework, electrical output or LVDS lock.

The stock 5.1.1 clock summary on the tablet reports clk_gpll at
594 MHz, aclk_peri at 297 MHz and pclk_peri_pre and g_pclk_pwm at
74.25 MHz. The bootloader sets CLKSEL_CON10 to 0x1103 using mask
0xf31f. Its /4 and /2 peripheral dividers give the same PWM clock as
the stock kernel's /2 and /4 combination.

In the private LVDS guest the QEMU patch seeds the GPLL and peripheral
divider state separately from the loader replay in Unicorn. The CPU
and codec PLLs have valid loader ratios but start bypassed. DDR uses
a bypassed unity ratio because there is no DRAM timing simulation.
Linux queries even the bypassed PLLs. Leaving their divisors zero
triggered division faults at clock registration. The panel checker
rejects that boot. The register model covers the first 256 bytes of
the CRU and does not simulate PLL settling.

The earlier guest had a zero PWM period. A 25 µs period now gives
1856 ticks after integer truncation. QEMU logs the period, duty and
control word on each PWM0 control write. Ctrl 11 means enabled,
continuous and active high. Zero duty with ctrl 11 keeps the line
inactive. The PWM model records register settings, without generating
an electrical signal. Check the clock inputs against the loader with
`PYTHONPATH=polaroid python3 -B -m unittest test_qemu_stock_reset.ResetTest.test_pwm_clock_handoff`.

The active clock was 39.6 MHz. The stock DT specifies a 10 ms GPIO delay,
PWM0 at 25,000 ns and a linear 0–255 brightness table with default 128.
The separate display DT represents the active-low switch as a fixed
regulator with startup delay. It leaves the entire display graph disabled.
The display and graphics-enabled SD trees use nominal bounds of
163 × 95 mm. The stock Android 5.1.1 SurfaceFlinger reported 1024 × 600
at 55.804001 Hz, xdpi 159.568100 and ydpi 160.421051. DisplayManager
reported the same mode and logical density 160. Computing pixels ×
25.4 / dpi per axis recovers these integer bounds. The vendor DT
does not specify millimetres. These are compatibility values, which
may themselves derive from a 160 dpi default. The physical active
area has not been measured. TARGET_SCREEN_DENSITY stays at 160.

Linux panel-lvds copies these fields into the DRM connector. In the
Android 17 drm_hwcomposer checkout, HwcDisplay::GetDisplayBoundsMm
uses connector width when EDID bounds are absent. ComposerClient
only supplies DPI for positive width and uses horizontal DPI on
both axes if height is unavailable. The previous zero width provided
no DPI through that path. Exact Android 17 reporting on hardware is
still unverified.

Run the linked driver check on a graphics-enabled ARM SD build
with Unicorn, dtc and fdtget available.

```sh
PANEL_BUILD="$RNG_SD_OUT" DISPLAY_DTB="$DISPLAY_WORK/rk3126-midb147pce51-display.dtb" \
  STOCK_DTB="$STOCK_DTB" PYTHONPATH=polaroid python3 -B -m unittest test_panel
```

The test executes of_get_drm_panel_display_mode and panel_lvds_get_modes
from Linux 7.3.9 on synthetic ARM32 structures. It substitutes DT
lookups using compiled SD data, name formatting, allocation and
registration callbacks. It checks clock, sync positions, totals,
preferred mode and both connector dimensions. Replaying the previous
SD DTB produced 0 × 0 mm. The new trees change only the two size
cells. The test does not enable the panel or exercise scanout.

The build exports Linux v7.3.9 into a fresh directory, applies only the
RK312x display and PHY patches from kernel/mainline and adds a machine
check for the Polaroid. It keeps the original Linux checkout, Denver
target and RAM probe unchanged. The VOP connects through one LVDS
transmitter to one shared D-PHY at 0x20038000.

The stock DT selects format 2 and output face 0x21. Rockchip's
[bit assignment table](https://github.com/rockchip-linux/kernel/blob/6c04d006ae881944d32c19e68b992d0bd5ab4fde/include/dt-bindings/rkfb/rk_fb.h)
puts the upper six bits of each channel on the first three lanes and
grounds the fourth lane. The [transmitter](https://github.com/rockchip-linux/kernel/blob/6c04d006ae881944d32c19e68b992d0bd5ab4fde/drivers/video/rockchip/transmitter/rk31xx_lvds.c#L222-L234)
passes the format directly to GRF. The [LCDC](https://github.com/rockchip-linux/kernel/blob/6c04d006ae881944d32c19e68b992d0bd5ab4fde/drivers/video/rockchip/lcdc/rk312x_lcdc.c#L1375-L1384)
uses P888 with RGB666 dithering and selector 1. The Polaroid patch
therefore translates the three-lane jeida-18 mapping to GRF format 2
and selects FRC dithering. These sources document the vendor convention.
The optional test_lvds_output feeds the compiled SD properties into
the linked ARM32 encoder and the converted DRM mode into the VOP.
It substitutes device discovery, DRM registration, runtime power and
PHY calls, checks GRF requests and runs the VOP output block with
memory-backed registers. Power and DMA initialization are skipped.
The probe and encoder requested MSB selection and format 2 at GRF
0x150. The VOP enabled and inverted the LVDS clock at AXI_BUS_CTRL
bits 26 and 27 while retaining the seeded MMU bit. DSP_CTRL0 bits
27, 11 and 10 were set. The test also checks the active ranges
[110, 1134) and [10, 610), line flag 610 and 39.6 MHz clock request.
With the machine match forced false, format 3 remained selected and
the six-bit dither path stayed off. This control is not a Denver boot.
The test assumes the Linux 7.3.9 ARM layout and checks instruction
offsets before skipping setup. Confirm colors with ramps on hardware.

The [RK312x field definitions](https://github.com/rockchip-linux/kernel/blob/6c04d006ae881944d32c19e68b992d0bd5ab4fde/drivers/video/rockchip/transmitter/rk31xx_lvds.h)
and vendor transmitter above select the LCDC source (bit 0 clear),
disable TTL (bit 7 clear) and enable lane 0 (bit 8 set). The original
encoder inherited all three fields. For example, replaying its GRF
requests from 0x0081 left 0x02cd. On Polaroid the power-on path now
programs those fields every time. The test models the GRF upper-half
write mask at the regmap boundary. Starting from 0, 0xffff, 0x0081
and 0xa53a, the rebuilt encoder produced 0x034c under mask 0x03cf,
preserving unrelated bits. The nonmatching control retained the
original writes. This checks register requests, not electrical state.

The same incremental ARM build passed the separate QEMU SD test with
virtual OP-TEE and KeyMint, including 257 jitter client exchanges,
Zygote and SurfaceFlinger startup. The physical panel was disabled.
The test stopped before boot completion.

The Innosilicon PHY has a second MSB control. The GRF write at 0x150
does not program PHY offset 0x380. Rockchip U-Boot revision
`1ab854d6bb36a46c10ef93f36a8040145faceb25` defines MSB_SEL at bit 0
and DIG_INTER_RST at bit 2 in drivers/video/rockchip_lvds.h.
Its rk3126_output_lvds routine writes both bits, as does the
[vendor kernel transmitter](https://github.com/rockchip-linux/kernel/blob/6c04d006ae881944d32c19e68b992d0bd5ab4fde/drivers/video/rockchip/transmitter/rk31xx_lvds.c#L238-L248).
These sources describe the expected configuration. They do not prove
which bootloader initialized this particular unit.

The previous PHY sequence toggled only bit 2 after APB reset. Starting
with zero in the simulated register produced 0x04 at reset release.
The Polaroid LVDS branch now sets bit 0 while the digital block is
held in reset and leaves it set on release. The other machine branch
retains its original sequence. This does not change the Denver patches.
For a private display export with only the original mid4x10-lvds.patch,
apply the three additional patches below before rebuilding the SD profile
in a new directory. Skip any previously applied patch. Fresh exports
from build-display.sh already include all three.

```sh
git -C "$DISPLAY_WORK/linux" apply --unidiff-zero "$PWD/polaroid/kernel/mid4x10-lvds-grf.patch"
git -C "$DISPLAY_WORK/linux" apply --unidiff-zero "$PWD/polaroid/kernel/mid4x10-lvds-phy.patch"
git -C "$DISPLAY_WORK/linux" apply --unidiff-zero "$PWD/polaroid/kernel/mid4x10-phy-power.patch"
```

The stock LVDS node names three bus gates. Its pclk_lvds_ctl resolves
to g_pclk_mipi at CRU 0xf4 bit 6. The SD tree names that gate pclk_host
(ID 325). The earlier probe left its handle NULL, so clk_prepare_enable
could succeed without requesting this gate. This does not establish
whether anything else enabled it. The Polaroid probe now requires both
pclk_host and h2p. The original optional h2p lookup remains for other
machines. Only the Polaroid kernel export applies the power patch.

test_phy_resources executes the linked probe, power_on and power_off
with simulated resource providers. A deferred lookup of each clock
returns -EPROBE_DEFER. The test injects -EIO at all eight clock prepare
and enable calls, runtime resume and both APB reset operations. In all
11 cases the driver returned the error without PHY MMIO, balanced PM
and unwound acquired clocks in reverse order. A separate encoder test
injects both errors at phy_power_on and checks phy_exit and propagation.
The tests also resolve the linked CRU table and run ARM gate helpers
against memory for the reference clock and three bus gates.

| SD clock | ID | CRU offset | Disable bit |
| --- | ---: | ---: | ---: |
| ref | 148 | 0xd8 | 15 |
| pclk | 370 | 0xe4 | 0 |
| pclk_host | 325 | 0xf4 | 6 |
| h2p | 469 | 0xf4 | 5 |

The power patch passed the same QEMU early service checks above with
the PHY disabled. Actual clock signals and panel output remain untested.

With PANEL_BUILD set as above, test_lvds_phy runs the linked ARM
set_mode and power_on functions on memory-backed registers. It checks
four initial words per machine branch, the APB reset call order, the
PLL divisors, the digital reset sequence and the lane enables. External
clocks, delays, reset hardware and runtime PM are simulated. No claim
about physical reset defaults, PLL lock or visible output follows.

All eight ARM cases passed with the rebuilt 7.3.9 kernel. With a zero
initial word the Polaroid path released reset at 0x05 and the control
at 0x04. The build retained the same 13 resolve_btfids warnings. The
private DW-MMC SD snapshot reached Android init second_stage with the
panel disabled and the entire 4 GiB backing image unchanged.

Use a Linux Git clone containing v7.3.9, the probe tools and a built
Android product. Set DISPLAY_WORK to a new path outside both checkouts.

```sh
polaroid/kernel/build-display.sh "$LINUX" "$DISPLAY_WORK"
export DISPLAY_DTB="$DISPLAY_WORK/rk3126-midb147pce51-display.dtb"
STOCK_DTB=/path/to/MIDB147PCE51.dtb python3 -B -m unittest discover -s polaroid -p test_panel.py
python3 -B polaroid/ram/bionic_smoke.py "$AOSP" "$DISPLAY_WORK/build/arch/arm/boot/zImage" \
    --product "$PROD" --first-stage --display "$DISPLAY_WORK"
```

QEMU uses its own virt tree. The test reads the Polaroid DTB on the host
and passes its timings to an ARMv7 client linked to Android 17 Bionic.
It loads VKMS only in the guest, maps two 32 bpp buffers with 4096-byte
pitch, sets the mode, waits for a page flip event and reads back the
active buffer, clock, sync edges, totals and flags. Linux 7.3.9 VKMS
reports missing blend mode configuration for alpha formats at registration.
This test uses opaque XRGB8888. It does not exercise blending, SurfaceFlinger,
the physical VOP, PHY, PWM or panel. Before a hardware trial, verify the
bootloader scanout reservation and IOMMU handoff, the regulator sequence,
and a recovery path. Never flash this test kernel or use VKMS as the
tablet's display.

## QEMU system disk kernel

Use the same Linux and LLVM versions as for the probe, with a new output
directory outside both source trees.

```sh
JOBS=3 polaroid/kernel/build-virt.sh "$LINUX" "$lab/virt"
export VIRT_KERNEL="$lab/virt/arch/arm/boot/zImage"
```

This separate configuration targets QEMU virt with four Cortex-A7 CPUs,
PSI, Android process groups, device mapper, virtio-blk and ext4 security
labels. The separate zram.config fragment selects LZ4 and disables
writeback to storage. The build rejects Rockchip, MMC, USB gadget and
zram writeback support. Never package
this kernel for the tablet. The RAM probe remains single-core and still
rejects CONFIG_BLOCK. See the [Android test](../android/README.md) for
the read-only virtual disk.

## Polaroid SDIO and Bluetooth

The live stock SDIO function reported 024c:b723, class 07 and
rtl8723bs-vq0 under 10218000.rksdmmc. The stock DT sets four data lines,
37.5 MHz, in-band SDIO interrupts and keep-power-in-suspend. The vendor tree contains
`sdio_vref = <1800>`. The RK3126 WLAN parser skips this property.
Measure the actual rail before switching it.

The live 8723bs_vq0 module reported v4.3.16_13854.20150410_BTCOEX20150119-5844.
Read-only module parameters included rtw_btcoex_enable=1, rtw_ant_num=-1,
rtw_antdiv_cfg=2, rtw_power_mgnt=2, rtw_ips_mode=1 and rtw_smart_ps=2.
Linux 7.3.9 staging rtl8723bs defaults to rtw_antdiv_cfg=1 and
rtw_power_mgnt=1. Its wiphy allocates only the 2.4 GHz band. Do not copy
numeric vendor options without confirming how the new driver uses them.
These readings do not establish antenna count or coexistence performance.

The stock Realtek vendor library refers to ttyS1 and both generic and
VQ0 firmware paths. The Bluetooth RTS phandle selects UART1 GPIO1_B3,
matching the kernel's report of GPIO 43. The VQ0 config UART field
requests 1,500,000 baud with hardware flow control after initial setup.
The name ap6335 in the rfkill log alone cannot identify the chip.

Build in a fresh directory with the probe toolchain and kmod (modinfo).
Use the Android product from the [userspace build](../android/README.md)
and pass the local vendor DTB and BT config from a private backup.

```sh
export RADIO="$lab/radio"
polaroid/kernel/build-radio.sh "$LINUX" "$RADIO"
export RADIO_DTB="$RADIO/rk3126-midb147pce51-radio.dtb"
python3 -B polaroid/check_radio.py "$STOCK_DTB" "$RADIO_DTB" "$BT_CONFIG"
python3 -B polaroid/ram/bionic_smoke.py "$AOSP" "$RADIO/arch/arm/boot/zImage" \
    --product "$PROD" --first-stage --radio "$RADIO"
```

The radio build enables the MMC host and SDIO but rejects block storage.
Its DTB leaves all three MMC controllers, UART1 and Bluetooth disabled.
The pin check compares bank, line, mux, group references and SDIO limits.
It cannot verify electrical pulls. Do not boot this as a storage kernel.
The RAM probe and Denver build do not include this configuration.

### Isolated AXP192 measurement

The radio build also emits a separate snapshot DTB and module. The
running factory kernel identifies 0-0034 as axp192. The pinmux assigns
GPIO0_A0 (SCL) and GPIO0_A1 (SDA) to 20072000.i2c. Both inputs read high
at idle. The reported g_pclk_i2c0 rate was 74.25 MHz with enable count
zero. This is the peripheral clock, not the bus speed. The snapshot
requests 100 kHz on I2C0 with internal bias disabled. The stock pin
order in the DT is SDA then SCL. Linux lists SCL first.

~~~sh
export SNAPSHOT_DTB="$RADIO/rk3126-midb147pce51-snapshot.dtb"
PYTHONPATH=polaroid python3 -B -m unittest test_snapshot test_watch_probe
python3 -B polaroid/ram/build.py "$RADIO/snapshot.cpio.gz" \
    --snapshot-module "$RADIO/axp192/mid4x10_snapshot.ko"
~~~

The diagnostic DT excludes other I2C0 clients, the regular MFD, PMIC
interrupts and all MMC hosts. Its archive loads only the matching
snapshot module. PID 1 reads its cached pair through read-only sysfs,
unmounts sysfs and repeats the result over ttyGS0. No automatic reboot
is requested. Use `watch_probe.py PORT --snapshot` on the host for this
profile only. It prints two matching reports as one sample, rejects
conflicting values or an unavailable reading and waits for stock USB
to return. Existing probes and their receiver modes are unchanged.

The optional camera profile uses the same isolated DT and a new archive.

~~~sh
python3 -B polaroid/ram/build.py "$RADIO/camera-snapshot.cpio.gz" \
    --snapshot-module "$RADIO/axp192/mid4x10_snapshot.ko" --camera-snapshot
~~~

Use `watch_probe.py PORT --camera-snapshot` only with this profile.
The module parameter `camera=1` selects three sequential byte reads
of REG92H, REG93H and REG94H before any MFD setup. A read failure
suppresses the entire sample. USB reconnects replay the cached values.
For the [camera driver](#camera-powerdown-lines) to accept the initial
state, the low three bits of each mode must be zero and both latch
bits (REG94H mask 0x06) must be set. The monitor reports raw bytes
even for unsuitable modes. Repeated reports verify transport only.
They cannot confirm the wiring, pull-ups or stability of the rails.

Update the receiver and rebuild the module and archive for camera mode.
The builder rejects a radio-only module for this option. An older
receiver cannot accept the new report in radio mode, and the new
camera receiver rejects radio reports. Without the new option, old
and new modules still provide the original REG95H/REG96H format.

### Diskless SDIO and UART1 pin check

For a passive check with Linux I2C controllers disabled, build with
`--sd-snapshot` as below and use `mode=iomux` in the same three
commands (pack, rehearse and check the sparse file). Rebuild QEMU
with the current `polaroid/qemu-10.2.1-gic.patch` first. The diskless
board VM models four masked registers for each pin profile. The DW card
emulator keeps its own SD pin model.

This profile uses the original probe tree with all I2C and MMC
controllers and UART1 disabled. Only `mid4x10_iomux.ko` is packed.
The module reads four GRF words once via syscon after the kernel
has started. It never requests pins. PID 1 repeats the cached fields.
A matching host uses `watch_probe.py PORT --iomux-snapshot` for two
identical reports on one connection. Older receivers cannot validate
this new report. The existing camera and radio reports are unchanged.

| Field | GRF offset | Selected bits | Meaning |
| --- | --- | --- | --- |
| CMD | 0xa8 | 7:6 | GPIO0_A3, SDIO command |
| SPK | 0xb4 | 13:12 | GPIO0_D6, speaker control or conflicting PWREN |
| SD | 0xb8 | 0x0f3f | GPIO1_A0 clock and A1/A2/A4/A5 data |
| BT | 0xbc | 0x00ff | GPIO1_B0 through B3, UART1 flow control and data |

In the diskless ARM VM the normal test seeds unrelated bits high and
expects `CMD=2 SPK=0 SD=0a2a BT=00aa`. With `--pmic-fallback` the
test deliberately seeds a different pattern and expects
`CMD=1 SPK=2 SD=0515 BT=0055`. Both reports passed. These inputs
are artificial and independent of the PMIC outcome. The generic
virt smoke test requires an unavailable report. Use
`SD_IOMUX_IMAGE="$lab/iomux.img"` alongside the variables below to
test profile mismatches. Neither a mux sample nor an AXP192 latch
establishes pad voltage, initial BootROM state or external wiring.
Keep SDIO and UART1 disabled until those checks are complete.

### Diskless RTC and PMIC interrupt pin check

For the interrupt lines, use `mode=irq` in the three commands below
with a new `--sd-snapshot` build and the current board QEMU patch.
The archive passes `irq_pins=1` to the GRF module. All I2C and MMC
controllers stay disabled. The module reads four GRF words once
without requesting either pin, registering interrupts, clearing alarm
flags or changing bias. The two numbers for each input are the mux
value and the pull-disable bit.

| Input | GPIO | Mux register and bits | Bias register and bit |
| --- | --- | --- | --- |
| AXP192 | GPIO2_B1 | 0xcc, 3–2 | 0x128, 9 |
| HYM8563 | GPIO3_B3 | 0xdc, 7–6 | 0x130, 11 |

These fields follow the RK3128 layout in Linux 7.3.9
`drivers/pinctrl/pinctrl-rockchip.c`. Mux zero selects GPIO.
A clear bias bit selects the pin default. A set bit disables the
internal pull. Neither reports the external pull direction or voltage.

The ARM rehearsal returned `PMIC=0,0 RTC=0,1` normally and
`PMIC=1,1 RTC=2,0` with `--pmic-fallback`. Both are deliberately
seeded values. Both sparse reference files passed the region and
empty gap checks across 31,116,288 sectors. This cannot verify
physical interrupt routing, wake events or the state before Linux.

Use `watch_probe.py PORT --irq-snapshot` with a matching image for a
future authorized hardware check. The receiver requires two identical
reports on one connection and a return to stock USB. A nonzero mux is
a finding to investigate before enabling a driver. The new host still
verifies the previous `iomux` image against its original build. Old
modules cannot supply IRQ data and old receivers reject the new mode.
To exercise profile isolation, set `SD_IRQ_IMAGE` and `SD_IOMUX_IMAGE`
alongside the variables below and run `test_probe_sd.WaitCardTest.test_irq_profile_isolated`.

### Diskless SD rehearsal for the AXP192 samples

The radio development kernel above includes storage support and cannot
be packed as a diskless probe. Build the dedicated kernel once in a
fresh directory. Use the private inputs and board emulator from the SD
wait rehearsal. Keep all outputs outside the repository.

~~~sh
polaroid/kernel/build-probe.sh --sd-snapshot "$LINUX_SOURCE" "$lab/snapshot"
for mode in radio camera; do
  python3 -B polaroid/pack_probe.py --sd-wait --snapshot "$mode" "$STOCK_DTB" \
    "$STOCK_BOOT" "$STOCK_RECOVERY" "$lab/snapshot" "$lab/$mode.img" || exit 1
  python3 -B polaroid/probe_sd.py --snapshot "$mode" --sectors 31116288 \
    --alias-qemu "$BOARD_QEMU" "$lab/snapshot" "$lab/$mode.img" "$STOCK_PARM" \
    "$SD_SELECTOR" "$RKBIN_INPUTS" "$RKDEV_SRC" "$MINI_LOADER" "$lab/$mode.raw" || exit 1
  python3 -B polaroid/check_sd_readback.py --reference-only --zero-gaps \
    --snapshot "$mode" --probe "$lab/snapshot" "$lab/$mode.img" "$STOCK_PARM" \
    "$lab/$mode.raw" || exit 1
done
SD_SNAPSHOT_BUILD="$lab/snapshot" SD_RADIO_IMAGE="$lab/radio.img" \
  SD_CAMERA_IMAGE="$lab/camera.img" STOCK_PARM="$STOCK_PARM" PYTHONPATH=polaroid \
  python3 -B -m unittest test_probe_sd.WaitCardTest.test_snapshot_profiles
~~~

Both modes exclude the panel, block layer, MMC, regular AXP192 driver
and userspace I2C access. Use a trusted build directory. Validation
rebuilds the selected archive with its local module and checks the DT
again after loader changes. A swapped profile fails validation.
The emulator must load the module and report an unavailable sample
before entering the wait loop. Only the separate USB loopback test
below supplies simulated register values. Neither test establishes
BootROM selection, physical recovery or the pull-up supply at cold
boot. Verify those before attempting a hardware diagnostic.

To run the same snapshot PID 1 with a virtual AXP192 and both ends of
the USB connection in a single ARM guest, reuse the patched Linux export
and loopback configuration from the full software disconnect test above.
Keep the combined build separate from all board kernels.

~~~sh
combined=$(mktemp -d)
cp "$loop/out/.config" "$combined/.config"
"$loop/linux/scripts/config" --file "$combined/.config" -e MODULES -e I2C -e POWER_SUPPLY
make -s -C "$loop/linux" O="$combined" ARCH=arm LLVM=1 olddefconfig
make -s -C "$loop/linux" O="$combined" ARCH=arm LLVM=1 -j4 zImage modules
make -s -C "$loop/linux" O="$combined" ARCH=arm LLVM=1 \
    M="$PWD/polaroid/kernel/axp192" MO="$combined/axp192" MID4X10_TEST=1 modules
SD_ACM_SNAPSHOT_BUILD="$combined" PYTHONPATH=polaroid \
    python3 -B -m unittest -v test_probe_acm.ACMTest.test_snapshot_replug
SD_ACM_CAMERA_BUILD="$combined" PYTHONPATH=polaroid \
    python3 -B -m unittest -v test_probe_acm.ACMTest.test_camera_snapshot_replug
~~~

Both ARM suites passed three USB disconnect/reconnect runs each.
Camera cases covered open-drain outputs, GPIO2 in input mode and a
failed REG94H read. Each boot made exactly three single-byte reads
and zero register writes. The radio cases retained their two reads.

The virtual adapter is loaded by the test wrapper before it executes
the diagnostic init. The test checks the two single-byte reads, rejects
register writes and requires at least two matching ttyACM0 reports on
each side of a full dummy_udc disconnect with distinct USB device
numbers. The inputs are REG95H 85 and 00 with REG96H 0d, then a failed
second read. In the last case both connections must report unavailable.
This tests the cached report path independently of RK3126 electrical
timing, the physical USB controller and boot media.

### SDIO and speaker pin ownership

The factory pinmux lists GPIO0_D6 (GPIO 30) under the SDIO PWREN
group, while debugfs GPIO reports the same line as spk_ctl, low
at idle. The vendor codec requests it as an active-high output and
the matched mute callbacks toggle it. The stock SDIO function was
enumerated at the time of the idle reading. This does not establish
the electrical state of the mux or prove which rail powers the radio.

Keep GPIO0_D6 out of SDIO. Both new radio and network DTBs select
only CMD, CLK and DAT0–3. The AXP192 GPIO3 reset path stays disabled.
The checker can still read older disabled four-group profiles after
checking the vendor conflict. The SD packer removes the leading
PWREN reference only in its working copy. It checks all six bus
pins and rejects unexpected mappings. Rebuild both DTBs before
testing the new source profiles with WLAN_TIMING=1. Older packers
lack the migration, so rebuild the DTBs or update the packer before
reusing legacy inputs. Neither version enables the disabled host.

On Linux 7.3.9, the module aliases matched the SDIO ID and the Realtek
H5 DT binding. In QEMU, the product Bionic child loaded libarc4, crc-ccitt,
btrtl, hci_uart and r8723bs into the guest kernel. It resolved nl80211
through generic netlink and opened an HCI socket. No module is loaded on
the host. The guest has no radio. Firmware upload, association, pairing,
Android HALs and coexistence are untested.

The kernel drivers request rtlwifi/rtl8723bs_nic.bin and the two
rtl_bt/rtl8723bs_{fw,config}.bin files. Verify board compatibility
before deploying any firmware. Matching UART settings do not establish
that generic calibration or firmware is suitable for the VQ0 variant.

Stock enables Wi-Fi with AXP192 GPIO3 and Bluetooth with GPIO4. Linux
7.3.9 drivers/mfd/axp20x.c has no GPIO child in axp192_cells. The
[AXP192 datasheet, pages 45–46](https://datasheet4u.com/pdf/966243/AXP192.pdf#page=45)
describes shared function control, open-drain outputs and alternate
charger functions. The board-specific GPIO module below handles only the two radio lines.
No PMIC settings were written during these tests.

### Passive stock radio check

On the idle MID4X10 running the matched factory 5.1.1 build, two
observations over four minutes apart matched. The SDIO function reported
`sdio:c07v024CdB723`. The SDIO clock and HCLK were enabled at 74.25
and 148.5 MHz. Both UART1 clocks had zero enable and prepare counts.
The UART1 serial driver owned CTS and both transfer pins. The Bluetooth
node owned RTS on GPIO1_B3. GPIO debugfs reported RTS high and the
speaker line low. The legacy ap6335_rts consumer label does not identify
the radio silicon. These observations cannot establish the RTS pulse,
I/O voltage, actual bus rate or state during BootROM. The shell lacked
permission to read mmc2/ios.

With no ongoing recovery, a single verified USB tablet and a private
output outside the repository, collect only these fields. This is an
idle-state regression check for that build. Do not toggle a radio to
make the check pass.

```sh
test "$(adb -d shell getprop ro.product.model | tr -d '\r')" = MID4X10 || exit 1
adb -d shell '
cat /sys/bus/mmc/devices/mmc2:*/type /sys/bus/sdio/devices/mmc2:*/modalias
cat /sys/kernel/debug/clk/clk_summary | grep -E " (clk_sdio|g_hclk_sdio|clk_uart1|g_pclk_uart1) "
cat /sys/kernel/debug/pinctrl/*/pinmux-pins | grep -E "^pin (3|30|32|33|34|36|37|40|41|42|43) "
cat /sys/kernel/debug/gpio | grep -E "gpio-(30|43) "
' > "$STOCK_RADIO_IDLE"
python3 -B polaroid/check_radio.py "$STOCK_DTB" "$RADIO_DTB" "$BT_CONFIG" --stock-idle "$STOCK_RADIO_IDLE"
```

Export STOCK_RADIO_IDLE to include the replay and its negative controls
in the following suite.

### Stock WLAN and Bluetooth power timing

Use the matched private kernel images, Unicorn, fdtget and newly built
radio and network SD trees. The replay performs no hardware I/O.

```sh
STOCK_DTB="$STOCK_DTB" STOCK_BOOT="$BOOT" STOCK_RECOVERY="$RECOVERY" \
  RADIO_DTB="$RADIO_DTB" PMIC_DTB="$RADIO_DTB" NETWORK_DTB="$NETWORK_DTB" \
  WLAN_TIMING=1 PYTHONPATH=polaroid python3 -B -m unittest test_stock_radio test_radio
```

The matched ARM GPIO request routine asks for output mode on AXP192
GPIO3 and GPIO4. Applying the captured masked updates to all 256 initial
mode bytes in either order gives REG95H masked by 0x8f equal to 0x85.
The three unrelated bits survive. This is the state expected by the
new provider. It does not show that the bootloader configures it.

The replay now executes rfkill_wlan_probe on a synthetic platform device.
OF lookups use the matched WLAN node. Bluetooth starts with a synthetic
post-probe structure. With rockchip_soc_id set to 0x31260000, the parser
reads the chip type, GPIO3 and its polarity. The probe clears GPIO3 and
calls rockchip_wifi_voltage_select with a zero reference field. Neither
the probe nor eight radio transitions write the simulated GRF page.
As a positive control the same parser with the RK3288 ID reads 1800 mV
and the selector writes 0x00100010 at simulated GRF offset 0x380.
This isolates the WLAN path. Other code or hardware may set the rail.
The radio checker and SD packer reject sdio_vref, vqmmc and vqmmc2
supplies, voltage-ranges and SD UHS modes on the disabled SDIO host.

The Wi-Fi power routine calls rockchip_wifi_ref_voltage before raising
GPIO3 and after the 100 ms shutdown delay. With vref_ctrl_enable absent
the replay completes without invoking regulator helpers. Both GPIO3
transitions retain the 100 ms wait. The disabled mmc-pwrseq-simple node now
requests 100 ms after reset release and 100000 µs after assertion.
Linux uses a sleep range on power-off. No SDIO voltage is selected here.

The stock Bluetooth path holds GPIO4 low for 20 ms, releases it, switches
GPIO1_B3 to GPIO mode, drives RTS low for 100 ms, drives it high and
restores the UART mux. Shutdown clears GPIO4 and waits 20 ms.
The Linux 7.3.9 H5 Realtek open path waits 100 ms low and 500 ms high.
The need for the separate RTS pulse on the board is still unverified.
The replay models delays and GPIO calls, not measured voltage or timing.

### Combined Wi-Fi and Bluetooth SD build

For the Android board kernel, use the `--radio` prefix in place of
`--wifi` to include the Realtek H5 power and UART fixes alongside the
thirteen Wi-Fi patches. Use a fresh VDPU source export with the other board
fixes already present and neither radio driver patched. Choose a new
private output and leave `$RNG_SD_OUT.radio-linux` free for its source
copy. All three prefixes check the Wi-Fi inputs. Both radio variants check the
original hci_h5.c against mid4x10-h5-source.sha256 and apply the H5
patches. The original source tree and previous profiles remain usable.

```sh
JOBS=4 polaroid/kernel/build-sd.sh --radio --android-vdpu-tee-rng-btf \
    "$VDPU_SRC" "$RNG_SD_OUT"
polaroid/kernel/check-rk312x.sh android "$RNG_SD_OUT"
# After the exact-capacity board_sd.py --dw-radio diagnostic
python3 -B polaroid/check_wifi_sd.py --wifi-worker --h5 "$PRIVATE/lvds-test.raw" \
    "$RNG_SD_OUT" "$PRODUCT" "$RADIO_PRIVATE"
```

The optional `--h5` check replays the Bluetooth callbacks on the same
debug-stripped hci_uart.ko used to reproduce the boot ramdisk. An older
Wi-Fi-only kernel passed all 13 Wi-Fi tests but failed 50 Bluetooth
subtests with this option. Without it, the checker retains its Wi-Fi-only
behavior. Keep the synthetic H5 controller out of the card. Neither
profile enables the physical radio pins.

### Combined radio and Silead SD build

Use a fresh output and source export as above, also leaving the stock
Linux Silead driver unmodified. The `--radio-touch` prefix checks its
source against `mid4x10-silead-source.sha256`, then applies the resume,
frame, power-word and read-word patches in `$RNG_SD_OUT.radio-touch-linux`.
The DT gains the local firmware name and resume quirk. The controller
stays disabled with no compatible string or power GPIO.

For Android 17 prepare the two pinned ACK files as described under
[Android global transfer alert](#android-global-transfer-alert). Stop
after downloading them. Keep the ARM JIT and SLUB changes in VDPU_SRC,
but leave IDLETIMER and quota2 untouched. The optional `--netd "$ACK"`
after a radio prefix applies both changes inside the build's own source
copy. It targets the Android 17 QLOG layout. To reproduce earlier images
omit both netd options below and use the original `android` check.

```sh
JOBS=4 polaroid/kernel/build-sd.sh --radio-touch --netd "$ACK" --android-vdpu-tee-rng-btf \
    "$VDPU_SRC" "$RNG_SD_OUT"
polaroid/kernel/check-rk312x.sh android-network "$RNG_SD_OUT"
touch_dir=$(mktemp -d "$PRIVATE/touch.XXXXXX")
python3 -B polaroid/extract_touch.py "$STOCK_DTB" "$BOOT" "$RECOVERY" "$touch_dir"
# Append --dw-silead "$touch_dir/midb147pce51.fw" to the exact-capacity
# board_sd.py --dw-radio diagnostic before verifying its private output.
python3 -B polaroid/check_wifi_sd.py --netd "$AOSP" --wifi-worker --h5 --silead "$touch_dir/midb147pce51.fw" \
    "$PRIVATE/lvds-test.raw" "$RNG_SD_OUT" "$PRODUCT" "$RADIO_PRIVATE"
```

The network check requires the linked ARM JIT, idle event handler,
quota2 match and QLOG parameter. After matching the boot slot byte for
byte, the readback command boots this zImage twice with disposable
initramfs images and Android userspace tools. One guest tests idle
events and the other tests the global alert. Both run without a NIC.
When the SD diagnostic also uses `--dw-power`, add `--power` on readback.

On Linux 7.3.9 the combined power, radio, touch and PL330 diagnostic
reached Android second-stage init in QEMU. The snapshot left all
31,116,288 sectors unchanged. Readback matched the kernel and ramdisk,
then passed both loopback probes and 24 radio tests. The older image
also matched its inputs, but failed the new QLOG check. Separate boots
of that kernel rejected idle notifications and lacked NETLINK_NFLOG.
These checks do not exercise physical radio links or the BootROM.

The check rebuilds the complete ramdisk including Silead before running
the Wi-Fi and Bluetooth tests. Use the separate disposable I2C test in
the parent README to exercise Silead callbacks. Keep both firmware and
card images private.

The combined build passed all 18 ARM tests on the reproduced ramdisk.
The guarded DW image used 11,321,344 of 12,582,912 boot bytes and
reached second-stage init in QEMU. Separate monitor guests used the
same six board modules plus two simulation modules. Both reached Zygote
and SurfaceFlinger and verified H5 SYNC, CONFIG, VQ0 transfer and HCI
reset for their selected ROM. The simulated peer acknowledged 88
fragments for ROM 0 and 96 for ROM 1 without executing the payload.
No physical UART exchange, pairing or full Android boot was tested here.

### Integrated Android SD Wi-Fi build

Use a private Linux 7.3.9 export prepared for the selected board profile.
For example, use the VDPU source with the Android display and ARMv7
fixes, before any manual Wi-Fi patches. Choose a new output path
outside the repository and source tree. Leave the sibling path
`$RNG_SD_OUT.wifi-linux` free for the build's private source copy.

```sh
JOBS=4 polaroid/kernel/build-sd.sh --wifi --android-vdpu-tee-rng-btf \
    "$VDPU_SRC" "$RNG_SD_OUT"
polaroid/kernel/check-rk312x.sh android "$RNG_SD_OUT"
```

The optional `--wifi` prefix works with non-VM Android SD profiles.
It checks the seven original driver files against
`mid4x10-wifi-source.sha256`, copies the export and applies the resume,
address, probe, scan, join, association, disconnect, rejoin, mode and opmode patches
in order. Keep the copy for subsequent Kbuild operations. A Git checkout, changed
driver inputs or an existing output are rejected. The build uses
the in-tree module and does not change SDIO power or pin settings.
Without the prefix, build-sd.sh continues to use the supplied tree
directly. The individual patch commands below remain useful for
isolating changes. Do not combine them with the prefix.

For the private exact-capacity DW radio diagnostic, use this output
directly as the kernel directory in board_sd.py. After packing, run
the following with LLVM, Unicorn and the original build tools installed.

```sh
python3 -B polaroid/check_wifi_sd.py --wifi-worker "$PRIVATE/lvds-test.raw" \
    "$RNG_SD_OUT" "$PRODUCT" "$RADIO_PRIVATE"
```

This checks the zImage and complete first-stage ramdisk in the GPT boot
partition. It regenerates the SD guard from the image geometry and
partition UUIDs, including the exact sector count. The check requires
the same init, private firmware and toolchain used for packing. It
runs the ARM tests on the matching debug-stripped module with the
Ethernet object from that build. Use a radio-only peripheral payload
without the disposable touch fixture. This checks neither the remaining
partitions nor the physical radio.

The integrated VDPU/TEE/RNG build retained the previous .config and
board DTB byte for byte. Its 8,777,816-byte zImage left 1,510,736 bytes
of decompression margin before the assumed ramdisk. The BTF resolver
reported the same unresolved BPF symbols as the baseline. In QEMU the
card reached second-stage init. The readback passed 13 ARM tests and
rejected a comparison build differing only in r8723bs.ko.

### RTL8723BS SDIO resume errors

Apply the Wi-Fi patch to a private Linux 7.3.9 source export before
building the Android SD kernel. It is independent of the H5 patches.
The original tree still builds the old driver. Use a fresh output
directory, then repack the first-stage ramdisk with the module from
that same kernel build. No firmware or Android service changes are needed.

```sh
patch="$PWD/polaroid/kernel/mid4x10-wifi-resume.patch"
git -C "$MMU_SRC" apply --check --unidiff-zero "$patch"
git -C "$MMU_SRC" apply --unidiff-zero "$patch"
# After build-sd.sh --android with Clang 21
export WIFI_ARM_MODULE="$ANDROID_SD_BUILD/drivers/staging/rtl8723bs/r8723bs.ko"
PYTHONPATH=polaroid python3 -B -m unittest -v test_wifi_resume
```

The ARM test uses LLVM and Unicorn. Keep the module unstripped.
It runs the SDIO PM callbacks, interface setup and worker startup
code. It simulates host transactions, timer operations, HAL, network
queues, thread scheduling and completion. The offsets match the
ARMv7 SD configuration. Recheck them when changing the kernel ABI.

The original module returned zero on all eight injected failures
and returned an error for an idle interface that had skipped suspend.
The patched module propagated both SDIO timeouts. IRQ allocation,
mutex acquisition, HAL initialization and three worker creation
failures returned EIO. After each failure the harness observed
no active IRQ or enabled function, EBUSY on an intervening open
and a successful second suspend/resume cycle after clearing the fault.
The driver keeps the suspended state until resume succeeds. It does
not schedule an automatic retry. A normal active resume and an idle
cycle also passed. The test does not exercise real worker concurrency,
power sequencing, firmware execution or reconnection to an access point.
Keep SDIO disabled until the electrical checks above pass.

### RTL8723BS station address before first open

Apply the address patch after the resume patch above, before starting
the kernel build. Both changes ship in the same r8723bs.ko. Only the
test uses the matching Ethernet object from the kernel build.

```sh
patch="$PWD/polaroid/kernel/mid4x10-wifi-address.patch"
git -C "$MMU_SRC" apply --check --unidiff-zero "$patch"
git -C "$MMU_SRC" apply --unidiff-zero "$patch"
# After building the Android SD profile
export WIFI_ARM_MODULE="$ANDROID_SD_BUILD/drivers/staging/rtl8723bs/r8723bs.ko"
export WIFI_ARM_ETH="$ANDROID_SD_BUILD/net/ethernet/eth.o"
PYTHONPATH=polaroid python3 -B -m unittest -v test_wifi_address test_wifi_resume
```

The previous setter updated only the in-memory EEPROM copy before
open and returned success without applying changes after bring-up.
The new setter calls eth_mac_addr and updates the driver's copy only
on success. A running, initialized or suspended interface returns
EBUSY. In particular, closing the netdev alone can leave bup set.
The patch does not write nonvolatile memory.

The ARM test links eth.o to the unstripped module. It observes the
dev_addr_mod call and the six byte writes requested by hal_init_macaddr
at REG_MACID through REG_MACID+5. A synthetic unicast address matched
at both boundaries. Zero, multicast and broadcast addresses and the
three busy states preserved the original bytes. All seven cases failed
on the resume-only module. This checks neither physical register writes
nor Android MAC randomization. The station profile still lacks IWifi.

### RTL8723BS SDIO probe rollback

Apply the third patch after the resume and station address changes
in the same private Linux 7.3.9 tree, before building the SD profile.

```sh
patch="$PWD/polaroid/kernel/mid4x10-wifi-probe.patch"
git -C "$MMU_SRC" apply --check --unidiff-zero "$patch"
git -C "$MMU_SRC" apply --unidiff-zero "$patch"
# After rebuilding, with WIFI_ARM_MODULE and WIFI_ARM_ETH as above
PYTHONPATH=polaroid python3 -B -m unittest -v test_wifi_probe test_wifi_address test_wifi_resume
```

The driver previously ignored rtw_wdev_alloc errors and could register
a netdev without a wireless device. A failed register_netdev also freed
the adapter before the caller finished using it. The probe now owns
cleanup. It stops on missing 2.4 GHz band data, releases the band on
registration failure and unregisters a registered wiphy exactly once.

The Unicorn test enters rtw_drv_init in the compiled ARM module and
simulates kernel allocation, registration, hardware and IRQ callbacks.
It checks the order and addresses of releases, the return code and the
SDIO driver data pointer. The previous module failed six cases covering
PHY allocation, band allocation, PHY registration, wireless device
allocation, naming and netdev registration. The IRQ failure and success
controls passed on both versions. These checks do not exercise physical
SDIO enumeration or Android network discovery.

### RTL8723BS cfg80211 scans

Apply after the three Wi-Fi patches above in a private Linux 7.3.9 tree.

```sh
patch="$PWD/polaroid/kernel/mid4x10-wifi-scan.patch"
git -C "$MMU_SRC" apply --check --unidiff-zero "$patch"
git -C "$MMU_SRC" apply --unidiff-zero "$patch"
# After rebuilding, with WIFI_ARM_MODULE and WIFI_ARM_ETH as above
PYTHONPATH=polaroid python3 -B -m unittest -v test_wifi_scan test_wifi_probe test_wifi_address test_wifi_resume
```

The previous scan handler published the request before waking the radio.
Some refusals reported cached results as a fresh scan. Other errors
left the rejected request in the driver. The new handler returns an
error on refusal and publishes a request only after queue acceptance.
The MLME lock covers submission and publication. Submission takes the
scanned network queue lock, so it must run outside scan_req_lock.
BSS reporting takes the queue lock before reading the request under
scan_req_lock.

The ARM test runs the compiled scan, channel lookup and completion
handlers with simulated power, allocation and survey submission. It
checks eight refusal paths, four invalid lists, a directed SSID,
lists with one, two, four, five and
fourteen channels, and a mixed list with an aborted completion.
The command retains passive flags and excludes disabled or unsupported
channels. The existing six repeats for one channel and three repeats
for two to four channels are preserved. Larger lists previously
selected the default plan. Every accepted case also attempts a second
request and repeats completion to check ownership. This covers the
command boundary only. It does not measure RF behavior or discover
a real access point.

### RTL8723BS station join and retry

Apply the join patch after the four preceding Wi-Fi patches in the
private Linux 7.3.9 source tree, before building the Android SD profile.

```sh
patch="$PWD/polaroid/kernel/mid4x10-wifi-join.patch"
git -C "$MMU_SRC" apply --check --unidiff-zero "$patch"
git -C "$MMU_SRC" apply --unidiff-zero "$patch"
# After rebuilding, with WIFI_ARM_MODULE and WIFI_ARM_ETH as above
PYTHONPATH=polaroid python3 -B -m unittest -v test_wifi_join test_wifi_scan \
    test_wifi_probe test_wifi_address test_wifi_resume
```

The previous station callback could proceed after the authentication
mode command failed. It could also leave power saving inhibited and
disconnect reporting suppressed on a group cipher error. A blocked
request now exits before acquiring a power hold. A competing join
detected under the MLME lock no longer looks like a successful request.
Candidate selection compares all bytes of a nonempty SSID, including
an initial zero byte.

The ARM test enters cfg80211_rtw_connect with three synthetic scan
results. It runs the driver's candidate selection and checks the
selected entry at the join command boundary. Eight refusal cases each
retry on the same adapter. Four selection cases cover signal strength,
a specified BSSID, a binary SSID and WPA2-PSK with CCMP. The last case
checks the copied RSN element, both cipher fields and selection of the
weaker protected candidate over a stronger open one with the same SSID.
Eight cases failed on the scan-only baseline with the earlier fixes.
All twelve passed with the join patch. No keys are used. Command queue
and hardware calls are simulated. Association, key exchange and IP
connectivity on the tablet remain untested.

### RTL8723BS association notifications

Apply the sixth Wi-Fi patch after the join patch in the private
Linux 7.3.9 source tree, before building the Android SD profile.

```sh
patch="$PWD/polaroid/kernel/mid4x10-wifi-assoc.patch"
git -C "$MMU_SRC" apply --check --unidiff-zero "$patch"
git -C "$MMU_SRC" apply --unidiff-zero "$patch"
# After rebuilding, with WIFI_ARM_MODULE and WIFI_ARM_ETH as above
PYTHONPATH=polaroid python3 -B -m unittest -v test_wifi_assoc test_wifi_join \
    test_wifi_scan test_wifi_probe test_wifi_address test_wifi_resume
```

The driver now saves the association request before handing the frame
to TX. It uses the Linux management frame layout to locate information
elements for connect and roam events. The request starts its elements
at byte offset 28, after both capabilities and listen interval. A
reassociation request includes six additional bytes for the current AP.
Both response types use offset 30. A missing copy, short fixed header,
empty payload or unexpected subtype yields a null pointer and zero
length for that side of the exchange.

The ARM test runs issue_assocreq with a synthetic station and observes
the arguments passed to cfg80211_connect_done and cfg80211_roamed.
The previous module reported ten bytes for an eight-byte SSID and rates
payload and lost the request when TX immediately reused the buffer.
Nine cases per notification passed after the patch, including allocation
failure and a missing response. A separate control checked that losing
an established link reports a disconnect while a failed join reports
a connection failure. The observers replace kernel callbacks and RF
transmission. Delivery to Android and live roaming still need hardware.

### RTL8723BS disconnect under memory pressure

The seventh patch changes `core/rtw_cmd.c`. Apply it to the same
private export as the association patch before building the Android SD
profile. Set WIFI_ARM_MODULE to the resulting driver as above.

```sh
patch="$PWD/polaroid/kernel/mid4x10-wifi-disconnect.patch"
git -C "$MMU_SRC" apply --check --unidiff-zero "$patch"
git -C "$MMU_SRC" apply --unidiff-zero "$patch"
# After rebuilding
PYTHONPATH=polaroid python3 -B -m unittest test_wifi_disconnect
```

The synchronous path passes a four-byte timeout on the stack. Its handler
reads it before returning. Queued commands retain separate heap storage.
The driver frees both objects after a dropped command, once it has restored
the link flag and released the MLME lock. The enqueue filter already owns
cleanup when it rejects a command before dispatch.

The ARM replay uses the compiled queue, dequeue and callback code. It
substitutes kernel services and the radio handler. It covers both direct
timeouts (0 and 500 ms) with allocation disabled, handler failure, failure
at each queued allocation, a stopped worker, and successful and dropped
completions. This does not test RF behavior. To check a packed image,
pass `--disconnect` to `check_wifi_sd.py`. Omit this option to retain the
previous checks on older diagnostic cards.

For the comparison we rebuilt the module against the existing combined
radio and touch kernel and replaced only r8723bs.ko in a private copy
of its build output. The previous SD image passed 18 checks without
the new flag and failed four assertions with it. The new image passed
all 22 tests with `--disconnect --h5 --silead` and the private firmware.
The boot slot occupied 11,354,112 of 12,582,912 bytes. The guest loaded
the modules and reached second-stage init with the physical radio pins
disabled. All 31,116,288 sectors matched after the QEMU snapshot run.

### RTL8723BS retry after a refused disconnect

The eighth patch changes the already pinned ioctl and MLME sources.
The three radio build prefixes apply it automatically. For a manual
build apply it after the disconnect patch in the same private tree.

```sh
patch="$PWD/polaroid/kernel/mid4x10-wifi-rejoin.patch"
git -C "$MMU_SRC" apply --check --unidiff-zero "$patch"
git -C "$MMU_SRC" apply --unidiff-zero "$patch"
# After rebuilding, with WIFI_ARM_MODULE set as above
PYTHONPATH=polaroid python3 -B -m unittest test_wifi_rejoin
```

If the current station is still linked and the disconnect cannot be
queued, candidate selection returns an internal error distinct from
an empty scan. An immediate join reports failure and clears its pending
state. A deferred join completes the scan notification without reporting
a disconnect. Both paths leave the existing association resources in
place. The change concerns submission failures only. It cannot undo a
disconnect already accepted by the worker.

The ARM replay starts at `rtw_set_802_11_connect` and runs the survey
completion callback for the deferred path. It injects failure at each
allocation and at queue submission. It checks link flags, join result,
cleanup calls and a retry on the same adapter. Queue admission, driver
notifications and radio commands are simulated. The test does not
establish continued traffic, key retention or successful RF association.

For readback, `--rejoin` includes the checks from `--disconnect`.
Both private images passed the earlier 22 tests with H5 enabled.
All six refusal cases failed on the previous module. Rebuilding the
module against the same combined radio and touch kernel and packing a
fresh image passed all 24 tests. The QEMU guest reached Android
second-stage init and the snapshot left all 31,116,288 sectors unchanged.

### RTL8723BS interface changes

Use `--wifi-mode` to include the `--rejoin` checks and replay
`cfg80211_rtw_change_iface` in the ARMv7 module. For station to AP,
station to ad hoc and ad hoc to station, the test fails each allocation
and stops the command queue separately. Each refusal preserves the old
mode, link, association resources and public action tracking. Retrying
on the same adapter queues one disconnect before teardown. An unsupported
monitor request also leaves action tracking intact. All ten cases failed
before the ninth patch and passed afterwards.

The guarded SD simulation reached Android second stage with all 31,116,288
sectors unchanged. All 32 readback tests passed with `--wifi-mode --h5-ack
--h5-linked --power --silead`. This does not cover physical radio operation,
switching away from an already stopped AP or a later mode command failure
after disconnect submission. Older check options remain available.

### RTL8723BS operating mode at hardware initialization

The tenth patch uses a four-byte stack parameter for synchronous
`rtw_setopmode_cmd`. The handler consumes it before returning. Queued
requests still own heap storage because they outlive the caller. The
module still reports readiness based on chip initialization and cannot
confirm a physical register write through the void HAL callback.

Use `--wifi-opmode` for tenth-patch images. It includes `--wifi-mode`, which
remains available for images built before this patch. The ARM harness
executes the real `rtw_hal_init` and `setopmode_hdl` with chip initialization
and hardware access simulated. With allocation denied, the previous
module marked the adapter ready without selecting station, ad hoc or AP
mode. The updated module requests all three modes before marking ready.
The no-mode and failed-initialization cases issue no mode write. Twelve
queue cases cover dispatch, both allocation failures and a stopped worker
for each mode. They do not address rollback after an asynchronous failure.

The private SD boot reached Android second stage in QEMU and all
31,116,288 sectors compared equal afterwards. The zImage and complete
guarded ramdisk matched. All 34 tests passed with `--wifi-opmode --h5-ack
--h5-linked --power --silead`. This does not prove physical association
or Bluetooth coexistence.

### RTL8723BS mode reservation before disconnect

Use `--wifi-reserve` on eleventh-patch images. It includes `--wifi-opmode` and
requires the reservation helper in the ARM module. Older builds still
accept their previous checks without the new requirement.

On the previous module a station to AP transition reported success
when either allocation for the mode command failed or the worker stopped
after disconnect submission. The eleventh patch allocates the mode command
and checks the worker before changing the interface or leaving a linked
IBSS. It releases the reservation if disconnect fails. On success the
worker still receives disconnect before the new mode.

The ARM tests exercise station to AP, station to ad hoc, ad hoc to
station and leaving IBSS. For each path they deny each of four allocations
and stop the worker before submission, then retry on the same adapter.
If the worker stops **after** accepting disconnect, the driver now
reports EIO and releases the refused command. The public interface type
reverts, but the internal mode has already changed and the previous link
is lost. Recovery in this narrow interval remains unverified on hardware.

The simulated SD boot reached Android second stage with all 31,116,288
sectors unchanged. All 35 tests passed with `--wifi-reserve --h5-ack
--h5-linked --power --silead`. This does not verify physical SDIO.

### RTL8723BS command queue shutdown

Use `--wifi-drain` for images with the twelfth Wi-Fi patch. It includes `--wifi-reserve`.
The previous flags remain available for earlier modules. The twelfth
patch closes admission under the queue lock before waking a stopping
worker and again before its final drain, including signal exits. The
worker reopens admission at startup. The running indicator stays set
during cleanup. Commands accepted before shutdown can still be discarded.

The SDIO and workqueue callers transfer ownership of a C2H event to
rtw_c2h_wk_cmd even on failure. That helper now releases the event on
allocation or enqueue failure. The separate receive packet path retains
its caller-side release after rejection.

The ARM harness pauses the worker after its final empty dequeue while
cmdthd_running is still true and runs a producer on a second stack.
The previous module accepted the event with nobody left to process it.
The new module rejects it and frees the event and both command buffers.
All six shutdown and ownership tests failed before the change and passed
afterwards. The guarded SD boot reached Android second stage with all
31,116,288 sectors unchanged. All 41 readback tests passed with
`--wifi-drain --h5-ack --h5-linked --power --silead`. This checks
simulated interleavings. Physical suspend and reconnect are still pending.

### RTL8723BS command worker restart

Use `--wifi-worker` for current images. It includes `--wifi-drain`.
Startup and shutdown share a completion. After an unsolicited exit,
a leftover signal could acknowledge the next start before its worker ran.
The driver now records a stop request under the queue lock and only
acknowledges a requested stop after clearing the running flag. Resume
rolls back if the worker has exited or started draining at startup.

ARM replay reproduced four failures on the preceding module, covering
spontaneous exit, a concurrent stop and both resume failures. Both retry
paths succeeded on the same simulated adapter. All 44 checks passed with
`--wifi-worker --h5-ack --h5-linked --power --silead`. QEMU reached
second-stage init without changing any of the 31,116,288 SD sectors.
Physical power transitions still need testing.

### Realtek H5 reset errors

For the patched radio or network SD build, use a private Linux 7.3.9
source copy. Apply this once **before** running the build script.
The original radio builds remain available from an unmodified tree.

```sh
patch="$PWD/polaroid/kernel/mid4x10-h5-power.patch"
git -C "$MMU_SRC" apply --check --unidiff-zero "$patch"
git -C "$MMU_SRC" apply --unidiff-zero "$patch"
# Optional UART checks, on top of the power patch
patch="$PWD/polaroid/kernel/mid4x10-h5-uart.patch"
git -C "$MMU_SRC" apply --check --unidiff-zero "$patch"
git -C "$MMU_SRC" apply --unidiff-zero "$patch"
export H5_UART_CHECK=1
# After building the Android SD (--android) profile with Clang 21
for artifact in hci_h5.o hci_uart.ko; do
    H5_ARM_OBJECT="$ANDROID_SD_BUILD/drivers/bluetooth/$artifact" PYTHONPATH=polaroid \
        python3 -B -m unittest test_h5_power || exit 1
done
```

Run the second check on the unstripped module selected for the ramdisk.
An object from a different build cannot establish which callbacks are
in that module. With both patches the five ARM replay tests passed on
the object and on the module bytes from the private first-stage file
list. The unpatched 7.3.9 module failed 50 subtests. Existing builds
without the patches still load but can ignore GPIO errors. Rebuild and
stage hci_uart alongside the new GPIO provider for error propagation.

For a power-only build omit the optional block and unset `H5_UART_CHECK`.
With both patches, a parity error or zero baud result at 115200 aborts
before power-up and SYNC. A zero result at 1500000 after the controller
speed command releases the Realtek state and skips firmware download.
The ARM replay covers 12 open failures and both VQ0 speed codes with
failed and successful switches. A nonzero return cannot prove the
physical UART clock rate. QEMU verified the transfer and HCI reset
with simulated ROM 0 (88 fragments) and ROM 1 (96 fragments).

#### H5 baud readback

For an experimental SD build, insert `--h5-readback` immediately after
`--radio` or `--radio-touch`, before any `--netd` option. Use
`check_wifi_sd.py --h5-readback` in place of `--h5` with that same build
directory. This includes the existing H5 checks and also runs the ARM
code in `drivers/tty/serdev/serdev-ttyport.o`. The latter is a build
artifact, tested separately from the module extracted from the card.

Deploy the kernel and H5 module together. The old serdev backend returns
the requested speed even when the UART driver restores its previous
setting. The new backend reads the nominal output speed back under the
termios lock. An old H5 module still accepts any nonzero result. Both
mixed combinations retain the ordinary success path but neither reliably
detects silent fallback. The backend change affects all serdev TTY clients
in this opt-in kernel. The default profiles are unchanged.

ARM replay of the rebuilt module rejected 9600 instead of 115200 before
SYNC and 115200 instead of 1500000 before firmware transfer for both VQ0
codes. The backend replay simulates the TTY driver and checks two matching
rates, two fallbacks and zero. These tests cannot measure UART timing or
exclude later changes to the port.

For a full Linux 7.3.9 build use `check_wifi_sd.py --h5-linked` instead
of `--h5-readback`. It includes the object tests, verifies that the ARM
Image is the decompressed zImage checked against the SD slot, and runs
the five cases again at the linked function address from System.map.
Keep Image, System.map and compressed/vmlinux from the same build.
An older kernel paired with the corrected object passed the object
test but failed all five linked cases.

In a private copy of the 31,116,288-sector image we repacked just the
boot slot with the rebuilt kernel and first stage, retaining the existing
resource and partition layout. The slot used 11,354,112 of 12,582,912
bytes. All 27 checks with `--rejoin --h5-linked --power --silead` and
the private touch firmware passed. Separate QEMU boots of this zImage
passed IDLETIMER and QUOTA2 on loopback. The link still reports the
same 13 resolve_btfids warnings as the baseline. This run did not boot
the complete updated card or exercise a physical UART.

A subsequent fresh card build used the same kernel with the single-core
RK RAM monitor, stored U-Boot, LVDS, Silead, radio and AXP192 options,
`--dw-dma --dw-sectors 31116288 --dw-data-mib 4096`. The two negative
controls stopped before mounts for a capacity or data UUID mismatch.
The normal QEMU run loaded the radio modules, used PL330 DMA to mount
metadata and system and reached Android second-stage init. The backing
image remained unchanged. This fresh card also passed the 27 checks
above plus both `--netd` probes. Physical SDIO and UART remained disabled.

#### Bluetooth firmware fragment replies

The experimental `--h5-ack` switch checks the two-byte reply to Realtek
command 0xfc20. Use it after `--radio` or `--radio-touch` and optional
`--h5-readback`, before `--netd`. Pass `--h5-ack` to check_wifi_sd.py as
well. It adds the H5 replay and tests the btrtl module used for the
byte-matched ramdisk. Combine with `--h5-linked` for UART readback.

The baseline Linux 7.3.9 helper checks the length but then drops the
reply. The optional module requires zero status and the expected fragment
number. It accepts a final reply with or without the end bit. A premature
end bit, wrong number, nonzero status or bad length stops the transfer
with EIO before the next fragment or version request. HCI core may
already handle some command errors before they reach this helper.

The ARM harness uses synthetic bytes matching the lengths of both VQ0
payloads. For each it tests both forms of the final reply and injects
faults at the first, middle and last commands. The baseline module failed
16 of 26 cases. The new one passed all 26 and nine additional cases for
index wraparound and empty terminal fragments. Tests count command buffer
and response releases. They cannot establish what an actual controller
returns. Confirm the reply convention on hardware before adopting it.

This option changes the shared Realtek download helper for **all** chips
using it in that build. It introduces no external symbols, new firmware
format or H5 interface. The old module continues to work with the old
checker options. The new check deliberately rejects a module that ignores
invalid replies. To revert, rebuild the image without `--h5-ack`.
The physical SDIO and UART nodes remain disabled in the SD test profile.

The private 31,116,288-sector image with this module reached second-stage
Android init through DW DMA. Capacity and data UUID mismatches stopped
before block mounts. The snapshot left every backing sector unchanged.
All 30 checks passed with `--h5-ack --rejoin --h5-linked --power --silead`
and the private touch firmware. This includes the new fragment cases on
the stripped module corresponding to the verified boot slot.

#### H5 power replay

The test needs Unicorn and LLVM tools. Its ARM32 structure offsets are
specific to the tested SD kernel configuration. It runs the compiled H5
open and close code with simulated serdev, GPIO, timer and PM calls.
All three success controls retain even parity, 115200 baud, flow control
off and the 100/500 ms delays. The unmodified driver returned success in
20 injected failure cases. The patched driver returns the initial error,
skips H5 SYNC and releases protocol state before serdev closes the port.
It attempts both shutdown writes even if the first fails. A warning on a
failed rollback does not guarantee that the radio is off. Only enable
is wired on this board. Wake GPIO and runtime PM cases cover shared code.
The updated patch also propagates GPIO failures in the Realtek sleep
callbacks. Apply it once to fresh 7.3.9 sources, including when moving
from the older open-only patch. If lowering the wake line fails, the
driver leaves enable untouched. If either write fails it attempts to
restore the optional wake line and re-enables UART flow control when
negotiated. The first error survives a failed rollback. A failed enable
write leaves the actual controller state uncertain. No extra power pulse
is issued. On the shared runtime-resume path an unsuccessful wake write
now returns its error before UART flow control is enabled.

The ARM serdev callback replay covered 16 injected error cases and eight
successful GPIO sequences with flow control both on and off. The previous
patch returned success on all 16 errors. Only two fault cases correspond
to this board's enable-only wiring. The rest exercise shared driver code.
The separate RTL8723BS resume test checked that the driver queues a
reprobe and returns ENOMEM on allocation failure in both flow-control
configurations. It does not execute the worker or prove reconnection.
A diskless ARM guest loaded the rebuilt hci_uart module, opened an HCI
socket and passed the simulated AXP192 GPIO checks. In Linux 7.3.9
gpiod_set_value_cansleep returns an int. This patch needs that API.
For all 64 initial latch values with both radios enabled, the mock
regmap rejected the Bluetooth shutdown write and the GPIO consumer
received EIO. A subsequent successful write cleared only the Bluetooth
bit. This separate provider test explicitly retries the write. H5 does
not automatically retry it. Neither the board RTS sequence nor the
disabled DT nodes changed.

### AXP192 radio outputs

The radio build also compiles two external ARM modules into
`$RADIO/axp192`. The real mid4x10_gpio module uses the bound AXP192
MFD driver's regmap at I2C address 0x34. Its local DT binding uses
`compatible = "polaroid,mid4x10-radio-gpio"` and a `pmic` phandle.
The GPIO offsets are local to this two-line provider.

| Offset | Pin | Consumer | Logical assertion |
| --- | --- | --- | --- |
| 0 | GPIO3 | mmc-pwrseq-simple WLAN reset | Pull low to hold WLAN off |
| 1 | GPIO4 | Realtek H5 Bluetooth enable | Release to external pull-up |

The driver requires both outputs to be configured as open drain already
(REG95H masked with 0x8f equals 0x85). It reads the hardware mode on
probe and before each output update. It never sets the pin function.
Updates use the shared regmap lock and change one output bit in REG96H.
The get callback reports the latch. A released pin does not confirm
the actual rail voltage. The mode check and output update are separate
I2C operations and require exclusive ownership of the pin functions.

Linux 7.3.9 mmc-pwrseq-simple ignores the GPIO array setter's return
value. The board provider therefore retries a failed WLAN update once
after 1–2 ms for EIO, EREMOTEIO or ETIMEDOUT. The retry checks the
pin mode again and reads the volatile latch under the regmap lock.
It preserves intervening Bluetooth updates and avoids a second write
if the first succeeded despite a lost acknowledgement.

After a successful WLAN write, the provider reads volatile REG96H and
checks GPIO3 alone. A stale latch returns EIO through the same bounded
retry path. An update that already sees the requested bit needs no
extra read.

Bluetooth writes also check REG96H, comparing only GPIO4. A transient
I²C read error triggers one more read after 1–2 ms. Neither a mismatch
nor a failed read causes a second Bluetooth write. A mismatch returns
EIO to the GPIO consumer. A persistent read error leaves the output
unknown even though the write was acknowledged. H5 owns any rollback.
For all 256 initial register values, a diskless ARM guest exercised
three separate cases. It rejected an acknowledged but dropped change,
accepted a successful reread despite an intervening change to Wi-Fi,
and reported a persistent I/O failure. Each case issued one write.
The old provider failed the dropped-change test.
The readback does not establish a voltage or detect a missing pull-up.
Persistent failures are rate-limited in the kernel log and returned to the caller.
MMC can still attempt enumeration after a persistent failure. H5 keeps
its own Bluetooth error handling. The 100 ms board delays are unchanged.

The board DT keeps I2C0, PMIC, radio GPIOs, WLAN power sequence, SDIO,
UART1 and Bluetooth disabled. Before enabling any of them verify the
bootloader's pin setup, the interrupt line (stock GPIO2_B1), rail
voltages, external pull-ups and power-on delays. If the bootloader
leaves the PMIC in charger mode, the provider will refuse to bind.
The stock kernel's final state alone cannot establish bootloader state.

After building in a new directory, run the extended checks from the fork root.

```sh
python3 -B polaroid/check_radio.py "$STOCK_DTB" "$RADIO_DTB" "$BT_CONFIG" --power
PMIC_DTB="$RADIO_DTB" python3 -B -m unittest discover -s polaroid -p test_radio.py
python3 -B polaroid/ram/bionic_smoke.py "$AOSP" "$RADIO/arch/arm/boot/zImage" \
    --product "$PROD" --first-stage --radio "$RADIO" --radio-gpio
```

The test module mid4x10_gpio_test exercises the same GPIO callbacks
through Linux GPIO descriptors with an in-memory regmap. It tests both
polarities, preservation of adjacent bits across all 256 initial bytes,
unsafe modes including a stale cache, and simulated I/O failures.
With the old provider the ARM test failed when the simulated PMIC
acknowledged a write but retained the previous bit. For each reset
polarity the rebuilt module recovered from one dropped update while
preserving a concurrent Bluetooth change, returned EIO after two dropped
updates and avoided rewriting after a failed verification read. In four
additional emulated I²C boots the active mode still needed two radio
writes and the unsafe mode allowed none, with and without the PMIC IRQ.
Keep the test module out of deployable images. QEMU does not exercise the
physical PMIC binding, power rails or radio hardware.

### Silead touch input

On stock Android the gslX680 driver binds to I2C2 at 0x40. The matching
boot and recovery kernels resolve the ambiguity in the vendor DT. In
`gsl_ts_probe`, `of_get_named_gpio_flags` reads `irp-gpio` on GPIO0_A2.
The driver combines the returned flags (4) with `IRQF_ONESHOT` (0x2000)
and passes 0x2004 to `devm_request_threaded_irq`. This is a high-level
interrupt. The mainline DT specifies `IRQ_TYPE_LEVEL_HIGH` and the Silead
driver adds `IRQF_ONESHOT` itself. Do not copy GPIO flags into other
interrupt specifiers without checking how the vendor driver uses them.

On the running factory system, Linux IRQ 161 was assigned to gslX680.
Its counter increased from 725 to 731 across display wake with zero
unhandled interrupts. GPIO debug output showed `out lo` in both samples.
The counter alone does not establish trigger type or a real finger press.
The stock DT omits `wake-gpio`. The driver skips GPIO writes for the
unset wake pin and performs a software reset over I2C. This does not
identify a physical reset line. Both axis reversal flags are clear.

Five completed stock gsl_ts_resume calls in the kernel log took about
157–160 ms each. The I2C input device reports bus 0x18 and zero vendor,
product and version IDs. Neither the regulator supply map nor the I2C
device attributes identified its rails. The stock driver messages do
not confirm a successful touch after resume.

The input DT keeps `touchscreen@40` disabled without a compatible or
power GPIO. Verify the controller variant and supplies before binding.
The vendor name alone does not select a mainline Silead compatible.
The matched boot and recovery firmware table contains 0x3670 at page
0xa3 offset 0. Page 6 contains 480 at offset 0x24 and 800 at 0x28.
The running stock InputReader maps X 0–800 and Y 0–480 to display
ranges 0–1023 and 0–599. The table marker suggests testing GSL3670.
It does not replace a hardware ID read from register 0xfc. The emulated
ID response remains zero. No raw I2C access was performed on the tablet.
Run `test_input.py` with `STOCK_DTB` and a freshly built `INPUT_DTB`
to compare the wiring and verify the node remains disabled.

The optional [Silead resume patch and fault test](../ram/touch_probe/README.md#recovery-after-an-i2c-reset-error)
cover IRQ recovery on the next PM cycle after a failed I2C reset.
The patch also closes an empty multitouch frame after disabling the
IRQ so that INPUT_MT_DROP_UNUSED releases the active slots. Rebuild
the driver and test module together from a fresh patched source tree.
The physical board node remains disabled.

With STOCK_DTB, STOCK_BOOT and STOCK_RECOVERY exported, run
`PYTHONPATH=polaroid python3 -B -m unittest test_stock_touch` with
Unicorn, lzop and fdtget available. The matched stock ARM callbacks
requested releases for slots 1 through 10 on suspend and resume.
The suspend code then reported a synthetic contact at (1, 1). These
are calls before input filtering, without evidence of app delivery.
The port clears contacts without adding a synthetic press. In the
simulated ready case the factory resume callback issued reset, clock,
four zero bytes at register 0xbc and startup before checking 0xb0.
Linux 7.3.9 writes one zero byte at 0xbc. The physical controller's
requirements are still unknown.

For a virtual comparison, after the resume and frames patches below, run
`git -C "$LINUX" apply --unidiff-zero "$PWD/polaroid/kernel/mid4x10-silead-power-word.patch"`
from the project root and rebuild both modules. Load the test module on
QEMU virt with `qmp_once=1 resume_test=1 stock_resume=1` (omit raw axes).
Only the test software node requests `polaroid,resume-power-word`.
Probe and other clients keep the single-byte write.

Without the patch this test rejected the first short resume write.
With the patch the adapter counted three four-byte writes across the
retained and lost firmware cases, including the reload retry. Adding
`resume_fault=1` produced five attempts including a simulated I/O error
at 0xbc and a successful recovery. Omitting `stock_resume` still tests
failure at 0xe0. In all three patched runs two F12 triggers produced
one gesture with five synchronization events and three contact starts
and releases. These runs do not establish the physical reset sequence.

For the combined resume test, apply the read-word patch after power-word,
before rebuilding the driver and test module. The radio-touch SD build
already applies these patches.

```sh
git -C "$LINUX" apply --unidiff-zero "$PWD/polaroid/kernel/mid4x10-silead-read-word.patch"
```

On QEMU virt use `qmp_once=1 resume_test=1 stock_resume=1 resume_fault=1 status_fault=1`.
ID (0xfc) and status (0xb0) require four bytes. A failed resume read
gets one more read after the normal command delay. Only a complete
non-ready status triggers firmware reload. If the second read fails,
the driver returns the error with the IRQ masked until a later resume.
An I2C error on the older driver triggered a firmware write rejected
by the adapter. The patched driver passed seven extra cycles without
any new firmware writes. These cover a transient bus error, repeated
0 to 3 byte responses, a persistent bus error and a successful recovery.
The adapter counted twelve power writes including the earlier reset
test. The gesture produced three contact starts, three releases and
five sync events.

With status_fault omitted, each updated module worked with its older
counterpart. The new fault test requires both. Three separate QEMU
probe injections rejected a short ID and a short status with EIO and
preserved EREMOTEIO on an ID read failure. Short replies came from a
simulated native SMBus callback. These tests do not establish which
faults occur on the physical RK3126 adapter.

The IRQ test lets the stock driver size its buffer (24 bytes), then
simulates the work queue and reads of register 0x80. The ARM worker
and vendor tracking algorithm process five identical frames followed
by five empty frames. With zero header flags and no contact IDs,
(400, 240) maps to (611, 354). Two simultaneous points (832, 448)
and (512, 256) settle at (400, 240) and (557, 345).
Across 364 synthetic points spaced 64 units apart starting at (32, 32),
reversing both axes and scaling 1664 to 800 and 896 to 480 with
nearest rounding differs from stock by up to 6 X and 4 Y units.
These are candidate input spans. The virtual Silead gesture starts
with normalized coordinates. Verify raw ranges and orientation on
hardware before applying any inversion or scaling to the board.

The [Android MotionEvent probe](../ram/touch_probe/README.md) uses
an optional one-shot trigger. In a separate diskless ARMv7 QEMU test
with virtio-rng, the controller stayed idle for 1.5 seconds, then two
F12 requests produced only one gesture. The five evdev reports had
1, 2, 2, 1 and 0 active contacts. The initial tap was replaced by two
new tracking IDs. This verifies evdev delivery only.

The radio kernel includes evdev and builds the mainline Silead module.
For local tests install lzop and fdtget. Use matching private stock images
and a new directory outside the checkout. The extractor accepts only the
known compressed kernel stream and table digest. It verifies all 148 pages
and their register offsets before creating a mode 0600 file exclusively.
Keep this file private. The simulator is excluded from the board DT.

```sh
touch_dir=$(mktemp -d)
python3 -B polaroid/extract_touch.py "$STOCK_DTB" "$BOOT" "$RECOVERY" "$touch_dir"
python3 -B polaroid/ram/bionic_smoke.py "$AOSP" "$RADIO/arch/arm/boot/zImage" \
    --product "$PROD" --first-stage --radio "$RADIO" --radio-gpio \
    --touch "$touch_dir/midb147pce51.fw"
```

For the suspended-contact regression, add `--touch-cycle` to the
Bionic command above with the patched driver. The test holds the
same evdev file open and repeats three cycles. Each starts with two
contacts and runs the driver's suspend and resume callbacks. Both
fingers lift without an IRQ while the controller is asleep. The
client checks two tracking releases, BTN_TOUCH up, SYN_REPORT, all
ten slots inactive via EVIOCGMTSLOTS and two new IDs at the same
positions. The previous IRQ-only patch left two slots active and
produced no release frame. The updated driver passed all three cycles
and the original press/release test. The additional fixture commands
are unavailable during automatic replay or the one-shot QMP profile.

For candidate raw coordinates, rebuild the virtual touch module and
add `--touch-cycle --touch-raw` to the Bionic command. The unrelated
`--radio-gpio` check can be omitted if the GPIO fixture is unavailable.
The module accepts `raw_axes=1` only with manual input. It advertises
inclusive maxima 1664 and 896 and inverts both axes through standard
touchscreen properties. The test expects (400, 240) to reach evdev as
(1264, 656). It queries both active slots for (832, 448) and (1152, 640)
before and after each resume, using the same two synthetic inputs as
the stock IRQ test. The original profile remains the default. Neither
the Android display transform nor the vendor filter runs in this test.

For five contacts, start with a private Linux 7.3.9 export and apply
both patches in order from the project root (skip the first if already
applied). Rebuild Silead and the test module, then add `--touch-five`
to the command with `--touch-cycle --touch-raw`.

```sh
for change in resume frames; do
    git -C "$LINUX" apply --unidiff-zero \
        "$PWD/polaroid/kernel/mid4x10-silead-$change.patch" || exit 1
done
```

The stock IRQ handler reads a four-byte header and five four-byte
records. The mainline driver requests 44 bytes through an SMBus helper
limited to 32 bytes. The frames patch counts only complete records in
the returned length. For devices with `silead,max-fingers` from 1 to 5
it also sizes reads to the declared capacity and bounds coordinates
before inversion. The disabled board node and the raw fixture declare
five. This retains ten tracking slots and uses 24 bytes on the bus.
The previous raw pair test passed with either module updated alone.
The five-contact test needs both updated modules.

The ARM Bionic test checks four corners and the centre via evdev.
A one-unit overshoot produced X = -1 without bounding. With the patch
all five positions matched, including when the count indicated a sixth
contact without a corresponding record. Physical contact capacity,
axis ranges and controller identity still need measurement.

The test module requires QEMU's linux,dummy-virt machine. It creates a
virtual I2C adapter with a simulated gsl3670 client. The adapter verifies
all 148 page selectors, register order, both axis values and the final
page marker before returning a synthetic ready response after 4,884 writes.
The Linux 7.3.9 ARM32 one-shot evdev test passed with the new client and
the private firmware. Separate single-bit changes to the first non-linear
page selector, either axis value or the marker each caused a firmware
load error (-22) before input registration. These mutations were applied
only to temporary copies inside the diskless test setup. The original
Android MotionEvent test used a simulated gsl1680. In a separate
dual-core OP-TEE run, Android also delivered the eight checked events
from the gsl3670 simulation after the app gained stable focus.
On the physical tablet, getevent and dumpsys input report inclusive
X = 0..800 and Y = 0..480 with zero translation, orientation 0 and
InputReader scales of 1.278 and 1.247 for the 1024 × 600 surface.
The fixture therefore declares sizes 801 × 481. The driver receives an
interrupt for a raw press at (400, 240) and another for release. An ARMv7 client linked to the Android 17 product's Bionic
checks axis ranges, tracking ID, coordinates, BTN_TOUCH and frame boundaries via
evdev. This tests the kernel and userspace path. Firmware execution,
panel calibration, multitouch accuracy, suspend and Android InputReader
on the tablet remain untested.

## Isolated microSD kernel

The stock MID4X10 reports these physical controllers. Linux numbering
can change when a controller is omitted.

| Base address | Stock host | Role | SD experiment |
| --- | --- | --- | --- |
| 0x10214000 | mmc1 | removable microSD | four data lines, up to 37.5 MHz |
| 0x10218000 | mmc2 | RTL8723BS SDIO | disabled |
| 0x1021c000 | mmc0 | internal eMMC | node removed |

Both build-sd.sh and sd_boot.py check the actual host registers in the
Linux DTB. To repeat the check on a built tree, run
`python3 -B polaroid/check_sd_routing.py "$SD_DTB"` from the repository.
The test requires the SD and SDIO ranges above, rejects other direct
root register ranges overlapping any of the three controllers and
checks the SD clocks, reset, DMA, interrupt and removable SD flags.
Nine modified trees failed, including one with the SD node name
unchanged but its registers redirected to eMMC. This covers the flat
root map on this board. It does not evaluate arbitrary nested bus
translations or firmware access before Linux.

The packer also checks the four default pin groups. GPIO bank 1 uses
pin 16 for clock, 15 for command, 17 for detect and 18–21 for data,
all with function 1. The board console must be ttyGS0 with no UART
stdout override. Seven additional negative cases cover the UART2
group, a single mux change, bus width and four console conflicts.

With SD_SELECTOR, SD_DTB, STOCK_DTB and STOCK_PARM pointing to private
inputs, run the following with Unicorn and device-tree tools installed.

```sh
python3 -B -m unittest discover -s polaroid -p test_loader_cmdline.py -v
```

The full-board test runs the matched ARM loader's relocation and checks
the returned tree with the four-core Android arguments and reserved
trust region. It retains the physical SD host without adding a virtual
PCI host. The separate QEMU monitor intentionally disables that host.
The checks cover the selected pins in the resulting DTB. They cannot
establish actual pad voltages, BootROM selection or live card traffic.

With no card detected, the live factory pinctrl-handles entry for
10214000.rksdmmc reported udbg, one of the three states in the
stock DTB. The controller owned GPIO1-17 for detect and GPIO1-18/19
for uart2-xfer in pinmux-pins. Its default state lists all four SD
groups. This passive observation does not demonstrate a transition
on insertion or tell us how the BootROM sets the pins.

Two passive checks on the running factory system mapped mmc1 to
10214000.rksdmmc via /sys/class/mmc_host/mmc1/device. In both,
the debugfs clk/clk_summary reported enable_cnt and prepare_cnt of
1 for clk_sdmmc0 (74.25 MHz) and g_hclk_sdmmc0 (148.5 MHz).
Only mmcblk0 of type MMC was present. The shell could not read
mmc1/ios. Clock rates do not establish SD bus speed, slot voltage,
card detection with media inserted, or a BootROM boot source.

With no card detected, stock debugfs showed the microSD controller
holding GPIO1_C1 for native card detection and GPIO1_C2/C3 for UART2.
The latter are also SD data lines 0 and 1. This DT disables UART2,
removes its stdout-path and keeps the USB serial console. Do not attach
a UART adapter to those pins with this configuration.

The stock driver uses GPIO2_A3 for card detection. The running stock
kernel lists a GPIO interrupt named dw_mci_cd despite the lack of a
GPIO consumer in debugfs. In the matched ARM image the supports-sd
branch of dw_mci_init_slot looks up cd-gpios without requesting flags.
It passes the resulting line to __gpio_to_irq and registers dw_mci_cd.
dw_mci_get_cd samples the raw line twice 10 ms apart. Stable low means
present, stable high means absent. Replay the relevant initialization
and callback in Unicorn with simulated DT, IRQ, GPIO and register I/O.

```sh
STOCK_DTB=/private/board.dtb STOCK_BOOT=/private/boot.img \
  STOCK_RECOVERY=/private/recovery.fixed \
  python3 -B -m unittest discover -s polaroid -p test_stock_sd_detect.py -v
```

New SD builds keep the stock SD pin group and use a separate active-low
GPIO2_A3 input with a 200 ms debounce request. Linux 7.3.9 reads a
logical GPIO value. Copying the vendor flag 0 would invert the result,
and copying broken-cd would make dw_mci_get_cd always return present.
In a separate ARM replay of the built Linux callback with a synthetic
descriptor and raw GPIO input, high then low returned 0 then 1 even
with the opposite controller signal. Reversing polarity returned 1
then 0. Forcing polling returned 1 twice. This did not test GPIO probe
or physical insertion. The packer still accepts earlier native-detect
trees. The build script requires GPIO detection on newly compiled trees.

#### microSD slot power

Run the factory MMC core and DesignWare callback against simulated
registers using the same private inputs as the card detection test.

```sh
STOCK_DTB=/private/board.dtb STOCK_BOOT=/private/boot.img \
  STOCK_RECOVERY=/private/recovery.fixed \
  python3 -B -m unittest discover -s polaroid -p test_stock_sd_power.py -v
```

With a simulated card present and no board power callback, the factory
`mmc_power_up` called the stock `dw_mci_set_ios` through `dw_mci_ops`.
The driver set PWREN bit 0 at POWER_UP. The core requested signal mode 0,
a 10 ms sleep, POWER_ON at the configured 400 kHz and another 10 ms sleep.
Power-off cleared bit 0. Repeated calls at the same state caused no
further writes. Clock programming, voltage switching, delays and locking
were simulated. The separate U-Boot test stops at CMD8 with PWREN clear.

In four QEMU storage rejection runs (wrong medium, UUID, card and
short data), `memory_region_ops_write` showed Linux 7.3.9 writing 1 to
0x10214004 before three clock updates, CMD0 and CMD8 with 0x1aa.
The first multiblock read followed the switch to four-bit mode.
The old virtual machine routed GPIO1_B/C writes to gpex_mmio_window,
so the command trace alone cannot verify the pin selection.

The stock default pin group omits GPIO1_B6. The idle group lists it as
GPIO and the separate sdmmc0-pwren group specifies function 1. With no
card enumerated the running stock kernel reported both mux and GPIO
unclaimed for pin 46. This does not reveal the electrical level or
exclude an inherited bootloader mux. Keep the SD test pin group unchanged.

Stock RK818 probe failed and mmc1 ran without a vmmc regulator.
The test omits the unverified RK818 LDO9 supply, limits signaling to
non-UHS operation and leaves power configuration to firmware. Check
voltage and card detection on hardware before relying on this route.
Do not infer eMMC isolation unless the loader passes the replacement DTB.

Use the same Linux v7.3.9 clone and LLVM tools as the RAM probe, with
a separate directory. This kernel enables block devices and must stay
separate from the storage-free probe. Its config includes the Rockchip
DW MMC host, PL330, ext4, FAT, exFAT, GPT, MBR and RAM-only zram.
The additional PCI SDHCI host is for the QEMU virt guest.

```sh
export SD_BUILD="$lab/kernel-sd"
polaroid/kernel/build-sd.sh "$LINUX" "$SD_BUILD"
export SD_DTB="$SD_BUILD/rk3126-midb147pce51-sd.dtb"
STOCK_DTB=/path/to/MIDB147PCE51.dtb python3 -B -m unittest discover -s polaroid -p test_sd_card.py
```

## Combined SD, display and Mali-400 build

The running tablet's SurfaceFlinger reports Mali-400 MP and OpenGL ES
2.0. Linux 3.10 reports Mali GP on IRQ 35, shared MMUs on 36 and PP0
and PP1 on 37. These match the six vendor SPI entries and the Linux
RK3128 binding at 0x10090000. The vendor GPU uses the same vdd_logic
domain as DDR. Its three OPPs request 1.2 V at 200, 300 and 400 MHz.
The live driver lists 200, **297** and 400 MHz, with a 200 MHz clock
observed at idle. The optional profile uses those achievable rates,
removes the inherited 480 MHz entry and avoids the RK3128 undervoltage
assumptions. The GPU stays disabled until the rail, resets and clock
handoff are verified. No regulator is assigned by guesswork.

The stock offscreen control runs two GLES2 draws into a 1024×600
RGBA8 pbuffer with different shader uniforms. Each readback checks every
channel of every pixel against CPU expectations. The executable requires
the Mali-400 MP renderer and never creates a window or changes device
settings. Build against the API 22 stubs generated by Soong.

```sh
polaroid/ram/build-stock-gles.sh "$AOSP" "$AOSP/out-mid4x10" "$NEW_DIRECTORY"
AVC_AOSP="$AOSP" AVC_OUT="$AOSP/out-mid4x10" python3 -B -m unittest discover -s polaroid -p test_stock_gles.py
```

On the running stock tablet we used a unique temporary directory on
/dev tmpfs under the ordinary shell identity, compared the uploaded
executable byte for byte, sampled the Mali rows of /proc/interrupts
before and after execution and removed the executable and directory.
The first build linked against private stock libraries and the second
against API 22 stubs. Both verified 1,228,800 pixels per run and exited
zero. GP counts went 13419 → 13421 → 13423 and PP counts went
12719 → 12721 → 12723. The shared MMU count stayed at zero. These
are system-wide counters. The host Mesa control detected a stale second
frame. This does not test panel scanout, the new kernel or Lima.

Two passive factory readings identified the regulator named vdd_logic
under AXP192 at I2C0 address 0x34. It reported disabled and 1.8 V,
with advertised limits of 1.8 to 3.3 V. The vendor LDO4 node uses
that name. Its range excludes the 1.2 V requested by all three GPU
operating points. The name alone cannot identify the physical supply.
Do not connect this regulator to the GPU based on that name.

Use the patched source export from the display build above. The default
SD build continues to accept a clean Linux tree. Set GPU_BUILD to a fresh
directory outside the source trees. Set STOCK_DTB to the private stock
DTB and PRIVATE to the directory holding copies of boot and recovery.

```sh
polaroid/kernel/build-sd.sh --graphics "$DISPLAY_WORK/linux" "$GPU_BUILD"
export GPU_DTB="$GPU_BUILD/rk3126-midb147pce51-sd.dtb"
export SD_DTB="$GPU_DTB" STOCK_DTB
python3 -B -m unittest discover -s polaroid -p test_gpu.py
python3 -B -m unittest discover -s polaroid -p test_sd_card.py
cmp "$DISPLAY_WORK/linux/include/uapi/drm/lima_drm.h" \
    "$AOSP/external/mesa3d/include/drm-uapi/lima_drm.h"
python3 -B polaroid/ram/bionic_smoke.py "$AOSP" "$GPU_BUILD/arch/arm/boot/zImage" \
    --product "$PROD" --first-stage --display "$GPU_BUILD" --dma-heap
python3 -B polaroid/sd_boot.py "$GPU_BUILD" "$PROD" "$AOSP" "$POLICY_DIR" \
    "$STOCK_DTB" "$PRIVATE/boot.img" "$PRIVATE/recovery.fixed"
```

The --graphics VOP has no IOMMU reference. The Rockchip GEM import
path in rockchip_gem_dma_map_sg requires a contiguous DMA address range.
For that reason the QEMU Bionic test requests a 2,457,600-byte linear
buffer from default_cma_region, synchronizes CPU access, fills and checks
all 1024x600 pixels, imports via DRM PRIME and switches VKMS to that
framebuffer. The kernel builds the shmem helper into the image alongside
Lima. VKMS remains a test-only module. This test runs under the RAM
probe, outside Android's graphics service and permission model.

Android 17 r1 Mesa has the same Lima UAPI header as this kernel. Its
Meson sources implement Lima and the kmsro path for separate display
and render devices. The generated Android.bp files in external/mesa3d
lack a Lima target. See the [local Mesa build and ARM buffer tests](../android/README.md).
Composer startup, real render jobs and panel output remain unverified. The guest has no Mali hardware. Do not flash this build.

## Optional RK3126 display address translation

The vendor DT enables translation for its LCD controller and describes
the MMU at 0x1010e300, size 0x100, sharing SPI 9 with the controller.
Linux 7.3.9 already ends the VOP range at that boundary. The separate
`--graphics-iommu` profile adds the missing unit, sharing VOP bus clocks
and the VIO domain. The clock and power bindings are inferred from the
Linux VOP and similar Rockchip MMUs. This is separate from Lima's own
address translation.

The [vendor LCDC code](https://github.com/rockchip-linux/kernel/blob/6c04d006ae881944d32c19e68b992d0bd5ab4fde/drivers/video/rockchip/lcdc/rk312x_lcdc.c#L659-L683)
and [register definitions](https://github.com/rockchip-linux/kernel/blob/6c04d006ae881944d32c19e68b992d0bd5ab4fde/drivers/video/rockchip/lcdc/rk312x_lcdc.h#L455-L493)
identify bit 10 of AXI_BUS_CTRL at offset 0x2c. The patch sets this bit
according to the DRM domain after successful DMA attachment and register
restore, before committing the window state. It is gated on both the
RK3126 output register and the Polaroid machine. The vendor's independent
AXI outstanding transaction tuning is left untouched.

Start with the exact patched Linux export from build-display.sh. Use
new paths for MMU_SRC and MMU_BUILD outside all source trees. Keep the
original export available for the contiguous-memory build.

```sh
mkdir "$MMU_SRC" &&
cp -a --reflink=auto "$DISPLAY_WORK/linux/." "$MMU_SRC/" &&
git -C "$MMU_SRC" apply --unidiff-zero "$PWD/polaroid/kernel/mid4x10-vop-mmu.patch" &&
polaroid/kernel/build-sd.sh --graphics-iommu "$MMU_SRC" "$MMU_BUILD"
export IOMMU_DTB="$MMU_BUILD/rk3126-midb147pce51-sd.dtb"
GPU_DTB="$IOMMU_DTB" STOCK_DTB="$STOCK_DTB" \
    python3 -B -m unittest discover -s polaroid -p test_gpu.py
python3 -B polaroid/sd_boot.py "$MMU_BUILD" "$PROD" "$AOSP" "$POLICY_DIR" \
    "$STOCK_DTB" "$PRIVATE/boot.img" "$PRIVATE/recovery.fixed"
```

The VOP, its MMU, the codec and the codec MMU stay disabled. The packer
rejects premature activation or the wrong MMU reference in this profile.
This keeps enabling the Rockchip IOMMU driver from also starting the
codec MMU. The SD boot test runs the kernel on QEMU's own device tree.
It cannot validate RK3126 register writes, bootloader framebuffer
handoff, clocks, fault IRQ handling or actual translated scanout.
Before enabling scanout on hardware, verify the existing framebuffer
and mapping lifetime, then check domain attachment and faults through
a recoverable RAM boot. Keep the contiguous-memory path for comparison.

The compiled ARMv7 kernel and test ramdisk fit the private 12 MiB boot
slot (6,537,216 bytes including resources). With this kernel QEMU passed
the 512 MiB single-CPU SD mount, root switch, coldboot and zram checks.
The separate RAM test passed Binder V3 allocation, Mapper 5 imports and
fenced VKMS updates. Both previous SD DTBs remained byte-identical when
rebuilt from their respective Linux exports.

## Video codec build

Use the patched MMU_SRC above and a fresh VIDEO_BUILD. This profile
adds Hantro, the media controller and the memory-to-memory V4L2 API.
The virtual decoder is a test-only module loaded in QEMU. The physical
codec and its translation unit remain disabled. The board DTB is
byte-identical to the graphics IOMMU variant.

```sh
polaroid/kernel/build-sd.sh --video "$MMU_SRC" "$VIDEO_BUILD"
export VIDEO_DTB="$VIDEO_BUILD/rk3126-midb147pce51-sd.dtb"
STOCK_DTB="$STOCK_DTB" python3 -B -m unittest discover -s polaroid -p test_video.py
python3 -B polaroid/sd_boot.py "$VIDEO_BUILD" "$PROD" "$AOSP" "$POLICY_DIR" \
    "$STOCK_DTB" "$PRIVATE/boot.img" "$PRIVATE/recovery.fixed"
python3 -B polaroid/ram/bionic_smoke.py "$AOSP" "$VIDEO_BUILD/arch/arm/boot/zImage" \
    --product "$PROD" --first-stage --video "$VIDEO_BUILD"
```

The stock DT matches the inherited RK3128 VPU at 0x10106000 with
encoder/decoder SPIs 6/7 and the MMU at 0x10106800 with SPI 67.
Linux 7.3.9 uses the rk3066-vpu fallback in
drivers/media/platform/verisilicon/hantro_drv.c. The matching variant
in rockchip_vpu_hw.c advertises H.264, MPEG-2 and VP8 decoding to NV12
and JPEG encoding. The ARM image contains the Hantro G1 H.264 and VP8
entry points. The packed test boot image occupied 6,782,976 bytes of
12 MiB and passed the virtual SD boot and zram checks.

On the stock kernel the [physical OMX test](../android/README.md#stock-rockchip-hardware-decode-on-the-physical-tablet)
produced four decoder interrupts on IRQ 39 for four AVC pictures, with
no encoder or MMU interrupts. Linux IRQ numbers can change across kernels.
Use the hardware SPI mapping when validating the new driver.

Before hardware enablement, verify the video power domain, MMU handoff,
and clock limits. The fallback driver requests 300 MHz bus clocks. Stock
selects between VPU mode 0 and a separate HEVC unit in mode 1 using
bit 15 at offset 0x144. Do not assume the bootloader leaves it in VPU
mode or that this driver supports that HEVC block. The test guest has
no physical VPU. See the [Android video tests](../android/README.md#h264-on-armv7).

### RK3126 decoder lab profile

A second stock MediaCodec run changed decoder IRQ 39 from 4 to 8. The
encoder and MMU counts remained zero. Sampling the factory clock summary
around the same four frames showed these enable counts and rates. A later
read confirmed that the video domain and all five child clocks returned
to idle. These are framework-reported rates for a short clip.

| Stock clock | Idle | Active | Rate (Hz) |
| --- | ---: | ---: | ---: |
| clk_gpll | 7 | 9 | 594000000 |
| clk_vdpu | 0 | 2 | 297000000 |
| hclk_vdpu | 0 | 1 | 74250000 |
| clk_vepu | 0 | 0 | 297000000 |
| hclk_vepu | 0 | 0 | 74250000 |
| clk_hevc_core | 0 | 1 | 198000000 |
| pd_video | 0 | 1 | n/a |

Use a separate copy of the hardware Android BTF source export, with
the same prerequisites as `--android-btf`. Keep the stock DTB private.
Run from the fork root with a new output directory.

```sh
git -C "$VDPU_SRC" apply --unidiff-zero "$PWD/polaroid/kernel/mid4x10-vdpu.patch"
polaroid/kernel/build-sd.sh --android-vdpu-btf "$VDPU_SRC" "$VDPU_OUT"
export VIDEO_DTB="$VDPU_OUT/rk3126-midb147pce51-sd.dtb"
export VDPU_DTB="$VDPU_OUT/rk3126-midb147pce51-vdpu-lab.dtb"
STOCK_DTB="$STOCK_DTB" python3 -B -m unittest discover -s polaroid -p test_video.py -v
python3 -B -m unittest discover -s polaroid -p test_vdpu.py -v
```

The standard SD tree keeps the video codec and its MMU disabled.
The separate lab tree selects only the board-specific G1 decoder
on SPI 7. It inherits the codec MMU, VIDEO power domain and QoS wiring.
The clock plan selects GPLL divided by two for the bus parents and by
three for the shared core. HCLK is one quarter of ACLK. Although stock
kept the encoder clocks off, the lab driver retains both bus pairs as
required by the upstream RK3066 driver and the MMU's ACLK_VEPU input.
The HEVC core clock was active during AVC. No HEVC decoder is registered.

Before requesting an interrupt, the Hantro driver requires the board
compatible, a paging IOMMU domain and the VPU position of the shared mux
(GRF 0x144 bit 15 clear). It reads the selector without changing it.
The clock assignments live in a child node so only the checked driver
applies them. Probe and runtime resume verify all five rates. An identity
domain, an occupied mux or an unexpected rate stops the driver.
The host test exercises the guard with simulated register and clock
operations. It cannot verify the MMU's own earlier power-up or the state
left by the bootloader.

The ARM 7.3.9 BTF build linked the decoder variant. The decompressor
left 1,549,488 bytes before the assumed ramdisk. The 13 resolve_btfids
warnings matched the previous board build. The standard DTB remained
byte-identical. With that tree and the Rockchip reservation model, QEMU
reached Android 17 first-stage mounts on synthetic SD and rejected an
incorrect boot UUID. This test ran with the codec disabled.

Keep the lab tree out of boot media. The SD packer rejects it. A physical
test still needs a recovery path independent of eMMC and confirmation of
the MMU clocks and mux state before DMA. After that, verify G1 identity,
decoder IRQ delivery, fault counters and decoded NV12 bytes on the board.

## QEMU ALSA underrun control

Use a completed Linux 7.3.9 VM build with modular snd-aloop for
`VM_OUT`. Run from the fork root. The optional module below is an
experiment for a virtual stereo device. Keep it out of board builds.
The test writes a numbered ring exactly once, checks that ALSA actually
reports XRUN and requires every frame once followed by silence. It
runs entirely in RAM without Android's audio HAL or the board codec.

```sh
set -eu
lab=$(mktemp -d)
mkdir -p "$lab/sound/drivers" "$lab/sound/core"
cp "$VM_OUT/source/sound/drivers/aloop.c" "$lab/sound/drivers/"
cp "$VM_OUT/sound/core/snd-timer.ko" "$lab/sound/core/"
(cd "$lab" && echo 'd0131dcac9fcc83938449ea3627d3eef341883e7ab543b5e6e5c5f06aa4ceff7  sound/drivers/aloop.c' | sha256sum -c -)
git -C "$lab" apply --unidiff-zero "$PWD/polaroid/kernel/mid4x10-vm-aloop.patch"
printf '%s\n' 'obj-m := snd-aloop.o' 'snd-aloop-y := aloop.o' > "$lab/sound/drivers/Makefile"
make -C "$VM_OUT" ARCH=arm LLVM=1 M="$lab/sound/drivers" modules
python3 -B polaroid/ram/bionic_smoke.py "$AOSP" "$VM_OUT/arch/arm/boot/zImage" \
    --product "$PROD" --first-stage --audio "$lab" --audio-xrun
```

For the baseline substitute `--audio "$VM_OUT"` in the last command.
The baseline failed with 755 and 815 repeated frames for 4096 and
16384 frames respectively. Counts depend on scheduling. The patched
module preserved the XRUN and yielded zero repeats at both sizes.
It limits the 44100 Hz interleaved stereo copy to frames committed by
the writer and fills the remaining capture time with silence. Loading
an external module sets the kernel's out-of-tree taint flag. Retest
AudioTrack independently, where silence inside the signal is a failure.

In a full Android run with the patched module, the indexed test still
failed. It found 99 unique packets of 100, with six repeats separated
by 3394 frames, none at 4096. The console reported ten XRUNs. A partial
3080-frame write plus 314 frames of silence matches the repeat distance.
Check the PCM proxy's retry offset before attributing these repeats to
the loopback ring. All observations here use virtual ALSA devices.

### Optional ALSA capture positions in QEMU

For a separate full Android run, apply this second patch in the same
private lab after the underrun patch and before building the module.
Compile a new indexed player with monotonic timestamps around the stop
request. Stage the resulting module, two probes and init service only in
the disposable VM. Supply console and logcat files from one boot, oldest
logcat first.

```sh
git -C "$lab" apply --unidiff-zero "$PWD/polaroid/kernel/mid4x10-vm-positions.patch"
make -C "$VM_OUT" ARCH=arm LLVM=1 M="$lab/sound/drivers" modules
python3 -B polaroid/android/build_audio_loopback.py --positions "$AOSP" "$PROD" "$lab/probes"
python3 -B polaroid/check_audio_boot.py stereo --positions "$CONSOLE" "$LOGCAT"
python3 -B polaroid/check_audio_boot.py stereo --positions --reject-xruns "$CONSOLE" "$LOGCAT"
```

The position check implies `--indexed`. Packet positions start at one.
The kernel reports half-open intervals starting at zero on the capture
timeline. Its counter advances during capture-only silence, including
the time before playback and between restarts. A RUN is data copied
from playback, which may itself include zeros. Missing coverage of even
one of the 44,100 signal frames fails. The check requires the final END
report even when the kernel logged no underruns. It rejects suppressed
events, more than 64 runs and ambiguous drain tails. A rate-limited log
can therefore yield an inconclusive trace.

Each XRUN offset is relative to the first indexed frame. Its silent
length covers only the first affected transfer. Subsequent capture-only
silence appears in gaps between runs. The separate monotonic timestamps
locate kernel detection relative to the stop call, which can differ from
the time of data loss. Use `--reject-xruns` as well for a clean run across
the entire probe. Older probes and modules still support their original
checks without `--positions`.

## Internal RK3126 audio

The `--audio` profile extends `--video` with ALSA, simple-card, Rockchip I²S
and test modules. Use a fresh output directory and the same patched Linux
source as for video. Put the two original files
[`rk312x_codec.c`](https://github.com/rockchip-linux/kernel/blob/77168c8d5ab82399f65a80e9f807b50ba37cf483/sound/soc/codecs/rk312x_codec.c)
and [`rk312x_codec.h`](https://github.com/rockchip-linux/kernel/blob/77168c8d5ab82399f65a80e9f807b50ba37cf483/sound/soc/codecs/rk312x_codec.h)
in an external directory. The build verifies their hashes, applies the
Linux 7.3.9 adaptation to a private copy and builds an external ARM module.

```sh
polaroid/kernel/build-sd.sh --audio "$MMU_SRC" "$AUDIO_BUILD"
polaroid/kernel/build-codec.sh "$ROCKCHIP_CODECS_DIR" "$AUDIO_BUILD"
export AUDIO_DTB="$AUDIO_BUILD/rk3126-midb147pce51-sd.dtb"
# Optional local /system/etc/mixer_paths.xml for media route checks
AUDIO_BUILD="$AUDIO_BUILD" STOCK_MIXER="${STOCK_MIXER:-}" STOCK_DTB="$STOCK_DTB" \
    python3 -B -m unittest discover -s polaroid -p test_audio.py
python3 -B polaroid/ram/bionic_smoke.py "$AOSP" "$AUDIO_BUILD/arch/arm/boot/zImage" \
    --product "$PROD" --first-stage --audio "$AUDIO_BUILD"
python3 -B polaroid/sd_boot.py "$AUDIO_BUILD" "$PROD" "$AOSP" "$POLICY_DIR" \
    "$STOCK_DTB" "$PRIVATE/boot.img" "$PRIVATE/recovery.fixed"
```

The stock audio DAI references point to 0x10200000. On this tablet the
running stock driver binds 0x10220000, the two-channel clock runs at
11.2896 MHz and the eight-channel gate is idle. Use the internal stereo
controller with SPI 19, PL330 requests 0/1 and no external pin mux.
Card RK_RK312X exposes HiFi PCM 0 and voice PCM 1 in both directions.
The experimental simple-card describes only HiFi with MCLK at 256 × Fs.

### Stock playback clock and speaker control

Build the two standalone ARM clients against the AOSP API 22 sysroot.
The build script never contacts a device.

```sh
polaroid/android/build_stock_audio.sh "$AOSP" "$AOSP/out-mid4x10" "$NEW_PRIVATE_DIR"
```

The test is specific to stock Android 5.1.1 on this board. Use only
during idle playback with no recovery in progress or recent storage
errors. System services may read from eMMC. The clients enqueue silence
but opening the analog output can still cause a click. Neither changes
volume, records input, nor writes to any GPIO or mixer control.

Run pcm44100 and pcm48000 separately as UID 2000 from a fresh private
directory on verified executable tmpfs. Compare each uploaded executable
byte for byte before running, then remove it and its private directory.
Sample clk_i2s_2ch and clk_i2s_8ch in /sys/kernel/debug/clk/clk_summary
during the first second of playback. The client checks idle state,
OpenSL ES position advancement, running PCM geometry with speaker control
high and a return to idle. It samples status and GPIO separately, at
roughly 100 ms intervals. A zero exit code alone cannot establish MCLK.

| Client rate | HiFi playback | First high sample | First running sample | Back to closed and low |
| --- | --- | --- | --- | --- |
| 44100 Hz | 44100 Hz | 121 ms | 325 ms | 4920 ms |
| 48000 Hz | 44100 Hz | 121 ms | 324 ms | 4917 ms |

Times are relative to the initial idle sample, including player setup.
Both runs reported stereo S16_LE, 1024 frames per period and 4096 per
buffer on card 0 PCM 0. The stereo clock stayed at 11289600 Hz, or
256 times the physical rate. The eight-channel gate stayed idle. This
supports the 44100 Hz primary output profile in the port. It does not
test the codec at a native 48000 Hz, establish a GPIO delay requirement
or verify audible output, headphone switching or capture. GPIO 30 alone does
not identify the active analog output.

To observe the power rail as well, prefix the build command with
`OBSERVE_LDO2=1`. The client checks that regulator.5 is named LDO2
before opening the player. It samples the regulator state separately
from PCM and GPIO. A zero exit still requires inspection of the rail
samples. A stock idle read reported 3300000 µV configured and disabled.
This is a software setting, not a voltage measurement.

On the tablet both rates produced 45 running samples each with GPIO 30
high and LDO2 enabled. Each run also had 27 closed samples with GPIO low
and LDO2 disabled. The two intermediate samples per run showed both
controls active. First active samples occurred at 121 ms, first running
samples at 326 ms. First subsequent closed samples were at 4966 and
4971 ms respectively. The two serial clients were removed from tmpfs.
The sampling interval cannot resolve the order of the two transitions.

Replay the matched 3.10 kernel callbacks offline using lzop, fdtget
and Python with Unicorn installed.

```sh
STOCK_DTB="$DTB" STOCK_BOOT="$BOOT" STOCK_RECOVERY="$RECOVERY" \
  python3 -B -m unittest discover -s polaroid -p test_stock_amp.py -v
```

The test seeds the private codec state from the matched DT and the
factory probe layout. It assumes zero-initialized flags for the absent
HP GPIO. Only the mute and GPIO callbacks execute. PMIC, logging, GPIO
and sleep calls are simulated. Across 11 routes and both mute states,
the SPK and HP_NO_MIC unmute paths both set AXP192 output control bit 2
(LDO2), raise GPIO 30, request a 200 ms delay and set the same bit again.
Mute clears it, lowers GPIO 30, requests the delay and clears the bit
again. The second PMIC operation occurs even without a headphone GPIO.
This explains the shared control sequence. It does not establish jack
wiring, analog muting, rail exclusivity or a safe power-down sequence.
Keep the physical controls disabled until those are verified.

The local stock mixer maps media speaker and headphones to Playback Path
SPK and HP_NO_MIC. Both main and headset microphone media routes refer
to Capture MIC Path Main Mic. This does not establish a separate headset
microphone. Set STOCK_MIXER to a private copy of that XML to compare these
routes with the compiled module. The AUDIO_BUILD host test runs the patched
probe, suspend, remove and shutdown callbacks with simulated I/O. It checks
failure cleanup and cancellation of pending mute, jack detection and
capture work before power changes. The MID module now waits three seconds
after clock setup before registering the component. This delays platform
probe but avoids sleeping for three seconds inside ASoC card registration.
Component probe completes reset and both SELECT_CURRENT writes before it
returns. No delayed reset can overwrite DAI or mixer settings later.
The host test injected failure at each of those four writes, checked the
two recovery writes and verified that no component pointer was published.
A successful probe clears stale route and capture fault state. The ARM
guest loaded this module and passed 44.1 and 48 kHz loopback. The guest
has no physical codec, so settling time, analog startup and restoration
of live streams on resume still require hardware tests. Both probe stages
reject debug GPIO, RK3128, hardware jack detection and non-MID profiles.
The test cannot validate real interrupt timing or analog signals.

The MID Playback Path control now applies both channel gains on direct
speaker/headphone switches. Analog power-up or gain failures trigger the
complete shutdown sequence. A failed shutdown blocks reads and activation
until a successful OFF retry. Existing control names and enumeration values
are unchanged. Rebuild the external module against its matching kernel.
Older HAL builds receive real ALSA errors with this module. With the old
module, even a new client can still see false success.

The host playback test injects errors at 22 startup and 13 shutdown writes,
13 combined failures and four gain changes. The ARM module also loaded in
the separate QEMU audio guest with stereo loopback at 44.1 and 48 kHz.
The loopback device bypasses the analog circuit.

The MID capture control now commits its enum after the register sequence.
The original put callback changed the enum before attempting power-up.
A failed ADC or gain write could therefore appear successful to the HAL.
After a failure the driver attempts all 16 shutdown writes. A shutdown
error makes reads and further activation fail until a successful MIC OFF
retry. The first activation error is returned even if rollback also fails.
The control name, enum values and ALSA interface are unchanged. Rebuild
the module with the matching kernel. Older HAL clients can use it, but a
new HAL with the older module cannot distinguish the old false success.

With AUDIO_BUILD set, test_audio.py compiles the patched capture callbacks
and register lists with simulated component writes. The test injects a
failure at each of 22 activation and 16 shutdown positions, plus a failed
rollback at each shutdown position. It rejects writes outside capture
registers. This checks error propagation, not electrical state. A separate
ARM guest loaded the rebuilt module and ran stereo ALSA loopback at
44.1 and 48 kHz. The virtual machine has no matching physical codec.

On the running stock build, a shell check of `dumpsys media.audio_policy`
found wired headphone and headset output profiles and a wired headset
input profile. The four input devices visible under `/sys/class/input`
all reported zero switch capability masks. The shell saw three USB audio
switches, no `/sys/class/switch/h2w` and no `/sys/class/extcon`. This was a
single idle observation without an insertion event. It cannot distinguish
a mechanical jack from a vendor-specific detection path. Compare actual
output, speaker muting and the selected microphone with and without a plug
before enabling automatic routing.

MID suspend attempts playback shutdown, capture shutdown when needed
and reset, even after an earlier error. It clears cached paths. The
first failure stays visible to PCM startup and mixer operations until
a successful suspend/reset or reprobe. Resume leaves both paths off.
Register tests cover 33 single faults and two combined failures.
The rebuilt ARM module loaded in QEMU and stereo loopback passed at
44.1 and 48 kHz. Physical suspend and amplifier behavior remain untested.

Keep both I²S blocks, sound card and codec disabled. The SD packer checks
all four. The QEMU module load checks symbol resolution only. Before
hardware use, check GRF 0x140 bit 10, sample clocks at both rates, driver
suspend and workqueue cleanup. Stock has GPIO 30 low for speaker control,
spk_use_axp=1, boot depop and a 1000 ms PA delay. Confirm PMIC wiring,
muting order and headphone detection before assigning any amplifier GPIO.
The new tree deliberately omits amplifier control. No codec module is
installed in the SD boot image. See the [PCM test](../android/README.md#stereo-pcm).

## Android networking

Use the same patched Linux source as for audio and a new output directory.
This profile adds radio modules, packet filtering, routing, cgroup BPF,
IPv6, TUN and virtio-net. The SD device tree still omits eMMC and disables
the SDIO and Bluetooth controllers. The probe loads modules in QEMU only.

Android 17 NetworkStats uses a PF_KEY v2 socket close to wait for an
RCU grace period after swapping BPF statistics maps. The network profile
enables CONFIG_NET_KEY. On ARM, the Connectivity header's actual
synchronizeKernelRCU() returned -97 without this option and 0 with it.
Use the following additional probe on a kernel built with --android-vm.

```sh
python3 polaroid/ram/bionic_smoke.py "$AOSP" "$VM_BUILD/arch/arm/boot/zImage" \
    --product "$PROD" --first-stage --network --network-rcu --wifi-hwsim "$VM_BUILD"
```

Only the VM kernel builds mac80211_hwsim. The probe loads two virtual
radios and requires distinct phy80211 targets and IFF_UP on both wlan0
and wlan1. The isolated DHCP transaction still uses eth0. It proves
neither Wi-Fi association nor operation of the tablet's SDIO chip.
Omit --wifi-hwsim and its path for the board kernel.

For a separate diskless link test, point OUT at the Soong output root
containing soong/ and target/. Use the same Android 17 ARMv7 product
and VM kernel as above. The test needs GNU make, GNU sed and the AOSP
Clang toolchain. Build paths must be free of whitespace.

```sh
python3 polaroid/ram/wifi_link.py "$AOSP" "$OUT" "$PROD" "$VM_BUILD"
```

This compiles a standalone nl80211 version of AOSP wpa_supplicant
in a temporary source copy, without the Android vendor proxy, roaming
or TLS. It runs two instances on Bionic in a guest without a host NIC.
wlan0 serves an open test network at 2412 MHz and wlan1 associates.
The probe checks the peer MAC, receiving interface and matching payload
in each direction using experimental EtherType 0x88b5. The host checks
both supplicant events and a matching request and reply across distinct
interfaces. The station PHY moves into a second network namespace
before association. Each namespace must see only its own WLAN interface.
This prevents local delivery between two addresses on the same host.
The AP runs the product's unmodified /system/bin/dnsmasq on 192.0.2.1
with DNS off. The station must start without an IPv4 address. A diagnostic
C client shared with the eth0 test checks the server, OFFER, ACK, /24
mask and one-hour lease before applying 192.0.2.2. The host checks all
four DHCP events. A negative run offering 90 minutes failed before REQUEST.
Finally the probe binds UDP sockets to the interfaces and checks both
payloads, source addresses and port 3126. The test configuration stays
outside the product. It does not cover Android NetworkStack, the AIDL
supplicant, encryption or Internet access.

```sh
polaroid/kernel/build-sd.sh --network "$MMU_SRC" "$NET_BUILD"
python3 -B polaroid/ram/bionic_smoke.py "$AOSP" "$NET_BUILD/arch/arm/boot/zImage" \
    --product "$PROD" --first-stage --network --radio "$NET_BUILD"
```

For the Android 17 Tethering APEX, apply the counter patch once to the
separate Linux 7.3.9 source export before building either kernel. Stock
ARM32 JIT rejects the non-fetching BPF_ADD used by offload.o. The patch
uses Linux atomic_add and atomic64_add for little-endian ARMv7 EABI,
preserves caller registers and leaves other atomic operations unsupported.
Keep CONFIG_BPF_JIT_ALWAYS_ON enabled. The following test uses a new
network kernel with devtmpfs and a disposable guest. The full Android
kernel uses the same patch without the test module.

```sh
echo "db6a06715406e2277966729b0d65503763ac6ffc4b218dda621ac5046685c42b  $MMU_SRC/arch/arm/net/bpf_jit_32.c" | sha256sum -c - &&
    git -C "$MMU_SRC" apply --unidiff-zero --check "$PWD/polaroid/kernel/mid4x10-bpf-add.patch" &&
    git -C "$MMU_SRC" apply --unidiff-zero "$PWD/polaroid/kernel/mid4x10-bpf-add.patch"
polaroid/kernel/build-sd.sh --network "$MMU_SRC" "$COUNTER_BUILD"
polaroid/kernel/build-counter-test.sh "$COUNTER_BUILD"
python3 -B polaroid/ram/bionic_smoke.py "$AOSP" "$COUNTER_BUILD/arch/arm/boot/zImage" \
    --product "$PROD" --first-stage --network \
    --counter-test "$COUNTER_BUILD/counter-test/counter_test.ko"
```

The test module selects two disjoint groups in Linux lib/test_bpf.c by
name. All eight upstream non-fetching word and doubleword addition cases
passed with JIT in the ARMv7 VM. The module stays outside the product.

Before testing a complete Android SD image, run
`polaroid/kernel/check-rk312x.sh android "$RNG_SD_OUT"` against the
finished build. This includes the existing linked check, requires the
ARMv7 SLUB and aligned-page settings and checks all five ARM JIT helper
symbols from the counter and wakelock patches. The older config and
linked modes remain available for reproducing early diagnostics.

A local 7.3.9 build without the two JIT patches passed the linked check
and started KeyMint. NetBpfLoad then failed to load the required
`schedcls_tether_downstream6_ether` program from offload.o and the guest
restarted. A successful seeder read alone cannot establish Android
network readiness. The static check does not exercise BPF programs.

### Wakelock accounting on ARMv7

For Android 17 apply the additional patch after the counter patch
on the private export. Use the existing SLUB patch below as well.
Only the ARM JIT file changes in the wakelock patch. The SHA below
identifies the exact input after the original ADD change.

```sh
echo "4b347cda373b8c55658efda6322287f01a098d042759610ab344122f17e44c37  $MMU_SRC/arch/arm/net/bpf_jit_32.c" | sha256sum -c - &&
    git -C "$MMU_SRC" apply --unidiff-zero --check "$PWD/polaroid/kernel/mid4x10-bpf-wakelock.patch" &&
    git -C "$MMU_SRC" apply --unidiff-zero "$PWD/polaroid/kernel/mid4x10-bpf-wakelock.patch"
```

After building the kernel, create a test module outside the product
and exercise it only on a disposable QEMU guest. Use a new directory
for ATOMIC_TEST. The original eight-case command remains available.

```sh
python3 -B polaroid/kernel/build-wakelock-test.py "$ANDROID_SD_BUILD" "$ATOMIC_TEST"
python3 -B polaroid/ram/bionic_smoke.py "$AOSP" "$ANDROID_SD_BUILD/arch/arm/boot/zImage" \
    --product "$PROD" --first-stage --network --wakelock-test "$ATOMIC_TEST/counter_test.ko"
python3 -B polaroid/check_wakelock.py "$PRIVATE_DEBUGGABLE_BOOT_LOGCAT"
```

The ARM32 JIT now handles 64-bit fetch-add, exchange and compare-exchange
using Linux atomic64 operations. Compare-exchange returns the prior value
in BPF R0. Fetch-add and exchange return it in the source register.
Other unsupported operations still fail. JIT_ALWAYS_ON remains enabled.

An ADD-only guest passed eight cases and rejected all 19 new cases.
Both a relinked VM kernel and a separate clean build of the board kernel
passed all 27 upstream tests in QEMU, including register pairs and operand
magnitudes. Bionic, BPF maps, dual-stack TCP and isolated DHCP also passed.
The module selects upstream tests by name and checks that every selected
test ran with the JIT. Never install this module on the tablet.

The Android guest previously logged error 524 for both wakelock objects.
With the updated VM kernel, logcat confirmed both power tracepoints attached
and pinned, then KernelWakelockDuration initialized in the suspend service.
Two separate starts passed this test. The four-host-CPU run later
reported RCU stalls. The single-host-CPU run also passed the USB
enumeration check. Both used four emulated CPUs and a synthetic GPT
with an empty boot slot. These short probes do not establish boot
completion, duration accuracy or real sleep.

A diagnostic board build enabled DWARF5 and DEBUG_INFO_BTF with
pahole 1.31. The compressed kernel grew from 7,807,832 to 9,301,816
bytes. Its diskless ARM test still passed 27 cases. The build issued
13 resolve_btfids warnings, including missing functions for kernel
BPF objects. Keep this configuration experimental. Recheck the
combined kernel, ramdisk and resources against the boot slot before
any boot-image test.

### Experimental Android BTF builds

Use the same patched source trees as for `--android` and `--android-vm`
respectively, with pahole 1.31 available on PATH. Use new output paths.

```sh
polaroid/kernel/build-sd.sh --android-btf "$BOARD_SRC" "$BOARD_OUT"
polaroid/kernel/build-sd.sh --android-vm-btf "$VM_SRC" "$VM_OUT"
python3 -B polaroid/check_boot_memory.py "$BOARD_OUT" "$BOARD_OUT/rk3126-midb147pce51-sd.dtb"
```

With DWARF5 and BTF alone the heap crossed 0x62000000 by 60,304 bytes.
Both new profiles also select CC_OPTIMIZE_FOR_SIZE and run the
decompressor bounds check after linking. On Linux 7.3.9 with LLVM 21
the board zImage measured 8,739,056 bytes and left 1,551,032 bytes
before the assumed ramdisk. The VM build measured 8,750,768 bytes and
left 1,533,688 bytes in the same model. Both passed 27/27 atomic tests
and isolated Bionic TCP and DHCP checks under QEMU. Both still emitted
13 resolve_btfids warnings. The original profiles remain unchanged.

Expect the final command to exit 1 for this board build. The inflated
Image spans [0x60008000, 0x6161e450), covering both candidate DTB
locations. The bounds check alone does not establish a safe handoff.

In the separate `qemu_external.py` test with the board build and
entry at 0x62000000, all four relocated layouts preserved the full
23,159,888-byte Image, 29,673-byte DTB and 1,414,144-byte synthetic
ramdisk at Image entry. This includes both modeled r2 values 0x65600000
and 0x65400000. No physical loader address was measured.

With the VM profile and the Android 17 ARM32 BPF patch, the guest passed
`check_wakelock.py --accounting`. Both wakeup programs attached, the
suspend service opened the map, the DMA-BUF iterator attached and no
timeInState load error was reported. This does not verify counter values.
The fuseMedia load still failed. The dummy USB host enumerated once.

### Rockchip FDT reservations in early boot

Run the SD kernel on one emulated Cortex-A7 with a synthetic ramdisk.
The second command uses the verified stock DTB to check the 1 GiB map.

```sh
python3 -B polaroid/qemu_early.py "$BOARD_OUT" --rockchip-fixups
python3 -B polaroid/qemu_early.py "$BOARD_OUT" --rockchip-fixups --full-stock "$STOCK_DTB"
```

The optional flag models the reservation steps in Rockchip U-Boot
(`common/fdt_support.c` and `common/image-fdt.c`) on a temporary packed
v17 tree with an empty reserve map. Before adding the initrd properties,
U-Boot allows 80 bytes for entries and rounds the DTB reservation up to
a page. It then adds 128 bytes to `totalsize` and reserves the ramdisk.
The test rejects overlap with the expanded tree and checks both
reservations in Linux memblock before CMA allocation.

With the BTF board build above, both modeled placements preserved all
32,896 DTB bytes, including a 32,768-byte self-reservation. Both reached
`init_IRQ` with 470,692 KiB managed at 512 MiB or 956,756 KiB at 1 GiB.
The stale initrd argument control found zero bootconfig nodes.

Adding `--product "$PRODUCT_OUT" --synthetic-sd` to the 1 GiB command
tested the in-place ramdisk with Android 17 first-stage init and a
virtual GIC. It mounted synthetic /metadata read-write and /system
read-only, and rejected the wrong boot UUID on the same virtual card.
The physical loader's final r2, fixups and additional reservations
remain unknown.

### Factory CPU clock coverage

On the running stock tablet, take only the CPU0 policy counters using
an authorized USB shell. The redirect below writes to the host.

```sh
adb -d shell cat /sys/devices/system/cpu/cpu0/cpufreq/stats/time_in_state > "$PRIVATE_STATS"
python3 -B polaroid/check_cpufreq.py "$STOCK_DTB" "$PRIVATE_STATS" "$MMU_SRC"
```

All seven rows had positive residency on Android 5.1.1. The shared
policy listed CPUs 0 through 3. At one asleep sample the interactive
governor had a ceiling of 816 MHz. The driver limit was 1200 MHz.
The check compares 216, 408, 600, 696, 816, 1008 and 1200 MHz with
the private DTB and recomputes Linux PLL rates from the 24 MHz input
and integer dividers. This confirms table coverage only. Neither
CPU frequency scaling nor safe voltage transitions are established
for Linux 7.3.9 on this board. Factory sysfs reported enabled vdd_arm
at 1.3 V between two 816 MHz readings. This matches the nominal entry
but does not measure the physical rail. Keep the regulator and thermal limits
under review before enabling DVFS. The Android BPF timeInState object
is a separate per-UID accounting mechanism.

### Socket storage for Android 17

Use a separate Linux 7.3.9 source export. Apply both ARM JIT patches in
order, `mid4x10-bpf-add.patch` followed by the
[wakelock patch](#wakelock-accounting-on-armv7). Check the sources even
when reusing a known VM .config. With neither patch the IDLETIMER test
passed but Android rebooted at offload.o. The later SIGTERM to prng_seeder
was part of shutdown. With both patches bpfloader exited with status 0.
Apply the following patches before the full Android build.

```sh
git -C "$MMU_SRC" apply --check "$PWD/polaroid/kernel/mid4x10-slub.patch" &&
    git -C "$MMU_SRC" apply "$PWD/polaroid/kernel/mid4x10-slub.patch"
# For Android netd activity events, use the exact Linux 7.3.9 input.
idle="$PWD/polaroid/kernel/mid4x10-idletimer.patch"
test "$(sha256sum < "$MMU_SRC/net/netfilter/xt_IDLETIMER.c" | cut -d' ' -f1)" = \
    61b6b1d5bcafadbcaccb08dd054d808b221a26c1514aa22786ac55f4fb953fb9 &&
    git -C "$MMU_SRC" apply --check --unidiff-zero "$idle" &&
    git -C "$MMU_SRC" apply --unidiff-zero "$idle" || exit 1
polaroid/kernel/build-sd.sh --android "$MMU_SRC" "$ANDROID_SD_BUILD"
```

The opt-in ARM configuration requires little-endian ARMv7-A SMP with
AEABI and native 64-bit atomics. It advertises the existing LDREXD/STREXD
implementation to SLUB and selects double-word alignment for struct page.
Rebuild all modules against this exact kernel. The script selects the
option only for --android. An older source export still builds with a
warning for reproducing the earlier failure.

On the earlier kernel, the compiled _kmalloc_nolock_noprof returned NULL
for every nonzero allocation. Linux mm/slub.c requires double-word atomic
updates or a debug cache for this path. Android 17 uses BPF socket-local
storage in its socket creation hook. In a private instrumented VM, its
first storage update returned -ENOMEM and the subsequent eight-byte
SO_ANDROID_DROP_REASON query returned -EUNATCH. Android aborted in
getsockoptTest before netd could start. The patch keeps the original
socket test and kernel allocation checks.

The network profile also builds the u32 match and NFLOG target with
netfilter netlink logging. Android StrictController uses both extensions
to identify cleartext traffic and log penalties. Without them, the
IPv4 and IPv6 restore commands failed and netd exited with status 1.
With them, the first netd completed initialization in a fresh ARMv7
guest. See the [Android tests](../android/README.md) for limitations.

### Android network activity events

Android 17 netd requested a 15-second timer for wlan0 with label 100.
The original 7.3.9 kernel rejected revision 1 with `--send_nl_msg` at
iptables-restore COMMIT. The optional patch above supports numeric labels
and normal timers. IPv4 and IPv6 rules share state. Idle and active
uevents carry boot time in nanoseconds and, on activation with a full
socket, its UID. Reinstalling rules does not count as traffic. Pending
cycles can coalesce. Alarm mode with notifications remains unsupported.
Keep the original export for comparison. No userspace change is required.

From the project root, run as a regular user with qemu-system-arm on PATH,
an Android 17 ARM product and the VM kernel with network.config built in.

```sh
python3 -B polaroid/ram/idletimer.py "$AOSP" "$OUT_DIR/target/product/mid4x10" \
    "$ANDROID_VM_BUILD/arch/arm/boot/zImage"
```

The diskless Cortex-A7 test uses the product iptables binary on loopback
with two-second timers. Both builds passed the plain control. Only the
patched build reached `IDLETIMER PASS`. Three restore failures are
expected on that build for an invalid label, an alarm and a conflicting
plain rule. The test checks both IP families, UID 2000, rearming and
last-rule cleanup. It does not run netd or measure radio stability.

### Android global transfer alert

The AOSP 17 netd BandwidthController uses revision 3 of quota2. Linux
xt_quota alone cannot install its IPv4 and IPv6 rules. For this Android
product only, run the following before building the kernel in a **fresh
private export**. Use the same IDLETIMER, BPF and SLUB patches as above.
The optional installer checks the two Android Common Kernel inputs and
the Linux 7.3.9 Makefile before writing. Keep the downloaded sources
outside this repository.

```bash
set -eo pipefail
ACK=$(mktemp -d)
rev=e7bfa0cef142bfc8d0d7da32134301e3d6f80098
for file in net/netfilter/xt_quota2.c include/linux/netfilter/xt_quota2.h; do
    curl -fsSL "https://android.googlesource.com/kernel/common/+/$rev/$file?format=TEXT" |
        base64 -d > "$ACK/${file##*/}"
done
python3 -B polaroid/kernel/prepare-quota2.py "$MMU_SRC" "$ACK"
```

With network.config the new match builds into the kernel alongside the
original quota match. The installer adapts only the QLOG message layout.
The iptables ABI remains unchanged. This export targets Android 17
libsysutils, which expects a 192-byte payload even on ARM32. Do not mix it
with a listener expecting native ARM32 QLOG. Use an unmodified export for
older consumers. No change to the AOSP binaries is needed.

After building, use the test VM kernel and the matching Android 17 product.

```sh
python3 -B polaroid/ram/idletimer.py --quota2 "$AOSP" "$OUT_DIR/target/product/mid4x10" \
    "$ANDROID_VM_BUILD/arch/arm/boot/zImage"
```

On Cortex-A7 without quota2 the guest could not open NETLINK_NFLOG.
With the original Android match the product library rejected a 184-byte
datagram. With the adaptation the same library decoded both 208-byte
datagrams as globalAlert on lo. IPv4 and IPv6 shared a 2 MiB counter.
The guest checked exact and exceeded thresholds, no repeat while exhausted,
rearming through procfs and final rule removal. This test runs without
netd or external networking. In a separate full Android 17 VM boot
netd logged two successful bandwidthSetGlobalAlert(2097152) calls,
covering initial setup and a procfs update. The previous kernel returned
121 and then 2. Successful calls alone do not prove framework delivery
when the limit is reached.

### Network probe coverage

The ARMv7 probe mounts bpffs, exercises Android map access, checks JIT
compilation and attaches, queries and detaches a cgroup egress program.
It reads both iptables filter tables, tests TCP over IPv4 and IPv6 loopback
and negotiates an IPv4 lease on an isolated QEMU LAN. It checks the reply
against the offer and reads back the assigned address. Only --network adds
the virtual NIC. No TAP or host forwarding is needed. The radio checks
exercise nl80211 and HCI registration without physical hardware. See
[Android integration](../android/README.md#connectivity-and-wi-fi-station).

One known difference from system/netd/tests/kernel_test.cpp is
CONFIG_BPF_UNPRIV_DEFAULT_OFF=y. The kernel starts with unprivileged BPF
disabled. Android's root loader expects to change the sysctl at runtime.
The privileged probe confirms neither that transition nor VTS compliance.

With Linux 7.3.9 the network profile passed the combined virtual display,
audio, video and IP probe, and a separate radio plus IP run. The temporary
legacy slot used 9,289,728 of 12,582,912 bytes with the minimal first-stage
ramdisk. QEMU booted the extracted payload at 512 MiB with one online CPU,
switched root, completed coldboot and activated zram. This measurement
excludes the Android system partition and does not verify the tablet loader.

## Virtual Bluetooth controller

The network SD profile includes the same disabled radio connections as
the dedicated radio tree, with microSD active and eMMC absent. The
Bluetooth UART is UART1 at 0x20064000. UART2 at 0x20068000 stays off to
avoid the SD pin conflict. The packer rejects enabled radio nodes.
CONFIG_UHID and generic HID support Android's input path. hci_vhci.ko is
a QEMU-only test module. Do not install it in the Android product.

```sh
export NETWORK_DTB="$NET_BUILD/rk3126-midb147pce51-sd.dtb"
STOCK_DTB="$STOCK_DTB" RADIO_DTB="$RADIO_DTB" PMIC_DTB="$RADIO_DTB" \
    python3 -B -m unittest discover -s polaroid -p test_radio.py
python3 -B polaroid/ram/bionic_smoke.py "$AOSP" "$NET_BUILD/arch/arm/boot/zImage" \
    --product "$PROD" --first-stage --network --radio "$NET_BUILD" --bluetooth
```

The client runs as Android UID and GID 1002 with only CAP_NET_ADMIN.
A separate process answers the Linux controller setup commands and echoes
synthetic ACL packets. Twice in succession, the client discovers the virtual
controller, opens the user channel, checks rfkill release, receives the HCI
Reset completion and an exact ACL echo through the Android H4 parser, then
closes and checks the soft block. No physical UART, firmware, RF traffic,
pairing or Bluetooth audio is exercised. See [Bluetooth transport](../android/README.md#bluetooth-transport).

## RTL8723BS VQ0 firmware check

The stock /etc/firmware includes both generic and VQ0 Realtek files. Use
the VQ0 pair from this tablet's private backup. Keep both files and any
derived build private. The host checks sizes and SHA-256 against the local
stock reference. These checks identify the tested inputs, without proving
manufacturer authenticity or the physical controller's ROM revision.

Build the separate test module once per network kernel. It adapts the
Linux VHCI test controller to identify its transport as UART, allocates
the Realtek private data and calls the unmodified btrtl initialization,
UART configuration parser and firmware download functions. Keep the
resulting module out of the tablet image.

```sh
polaroid/kernel/build-vhci.sh "$NET_BUILD"
for rom in 0 1; do
    python3 -B polaroid/ram/bionic_smoke.py "$AOSP" "$NET_BUILD/arch/arm/boot/zImage" \
        --product "$PROD" --first-stage --network --radio "$NET_BUILD" \
        --bluetooth --vq0 "$VQ0_DIR" --rom "$rom" || exit 1
done
VQ0_DIR="$VQ0_DIR" python3 -B -m unittest discover -s polaroid -p test_vq0.py
```

QEMU checks every download fragment against the selected EPATCH payload,
its substituted firmware version and the appended configuration. Linux
7.3.9 selected 22,071 bytes in 88 fragments for simulated ROM 0 and
24,087 bytes in 96 fragments for ROM 1. Both runs verified 1.5 Mbaud
with flow control, then passed the Android HCI reset and ACL test twice.
The synthetic peer acknowledges bytes without executing firmware. It
does not exercise the physical H5 link, baud change or PMIC sequencing.

To test a controller that registers late, use the same commands with
`--bluetooth-delay` alongside `--bluetooth`. Start from unmodified AOSP
sources. The script applies the management wait patch in its temporary
directory. The Android client starts before the test opens /dev/vhci.
The first open must take at least 1.5 guest seconds while using less than
10% of one core. The guest checks both HCI resets, ACL echoes and rfkill
changes as in the immediate test.

| Single ARMv7 client | Wall time (ms) | Thread CPU (ms) | Result |
| --- | ---: | ---: | --- |
| Original management loop, delayed VHCI | 2031 | 1867 | CPU limit exceeded |
| Patched, delayed VHCI | 1928 | 27 | Passed |
| Patched, delayed VQ0 ROM 0 | 2023 | 27 | Passed, 88 fragments |
| Patched, delayed VQ0 ROM 1 | 2041 | 21 | Passed, 96 fragments |

The original control used the same delay with the unmodified management
source. The counters cover the first open until the user channel binds.
These are guest measurements, with no physical RF connection.

The SD packer supplies firmware_class.path=/vendor/firmware for the
network profile. This kernel has no firmware userspace helper. Load
the real radio modules only after vendor is mounted. See the
[private product setup](../android/README.md#local-realtek-inputs).

## Physical keys and motion sensor

The optional input profile extends the network SD profile. It enables
SARADC, gpio-keys, adc-keys, I2C2 and the IIO STK8312 driver. The existing
profiles and the Denver target keep their previous settings. This profile
is for bench testing. Its board tree allows the driver to reset and configure
the accelerometer at probe time. Keep it off the tablet until the recovery
prerequisites are satisfied.

Stock Android exposes rk29-keypad with volume up, volume down, back, power
and wakeup capabilities. GPIO debugfs shows GPIO 74 as the power input,
high at rest. The vendor DTB specifies active-low GPIO2_B2 and wakeup.
This pin also has an LCDC VSYNC function. Do not select the parallel RGB
pin group for the LVDS panel. A wakeup-source declaration alone cannot
verify suspend or wake on this SoC.

The other three keys share SARADC channel 2 with a 1.8 V reference.
The Linux 7.3.9 adc-keys driver picks the nearest millivolt value.
The reference is modelled as a fixed voltage without any control pin.

| Stock count | Nominal µV | Linux code | Android Generic.kl |
| ---: | ---: | ---: | --- |
| 1 | 1758 | 115 | VOLUME_UP |
| 512 | 900000 | 114 | VOLUME_DOWN |
| 768 | 1350000 | 158 | BACK |

#### ADC key windows

The Android 5.1.1 kernel's adc_key_poll tests each nonzero nominal count
with strict bounds at ±70 counts. This differs from the bootloader's
mode selection. With a 10-bit converter and 1.8 V reference the valid
ranges are 0–70 for volume up, 443–581 for volume down and 699–837 for
back. Intervening readings must not generate a key. The stock decision
here precedes the debounce timer.

On a private copy of the input kernel source, apply the following patch
once before building. It adds an optional local DT property and updates
the binding. Without the property the patched driver retains the original
nearest-key policy. Older kernels ignore the property and can still
report unintended presses. Use both the patch and the new DTB together.

~~~sh
patch="$PWD/polaroid/kernel/mid4x10-adc-window.patch"
git -C "$MMU_SRC" apply --check --unidiff-zero "$patch"
git -C "$MMU_SRC" apply --unidiff-zero "$patch"
polaroid/kernel/build-sd.sh --input "$MMU_SRC" "$INPUT_BUILD"
INPUT_DTB="$INPUT_BUILD/rk3126-midb147pce51-sd.dtb" \
  ADC_ARM_OBJECT="$INPUT_BUILD/drivers/input/keyboard/adc-keys.o" \
  STOCK_DTB="$STOCK_DTB" STOCK_BOOT="$BOOT" STOCK_RECOVERY="$RECOVERY" \
  PYTHONPATH=polaroid python3 -B -m unittest test_adc_window
python3 -B polaroid/ram/bionic_smoke.py "$AOSP" "$INPUT_BUILD/arch/arm/boot/zImage" \
  --product "$PROD" --first-stage --input "$INPUT_BUILD" --adc-window
~~~

The Unicorn comparison uses the Clang 21 ARM32 SD object layout and
LLVM tools. With simulated IIO values truncated to millivolts, the
nearest-key policy disagreed on 548 of 1024 possible inputs. An inclusive
122 mV tolerance matched all 349 pressed and 675 idle inputs. This is
specific to the table and reference above. It is not a measured error rate.
The test also checks direct transitions, error releases and SYN_REPORT.

The diskless QEMU test exercised both sides of all five edges with the
Android 17 Bionic client. For this trial the patched driver was a separate
module under a test platform name to coexist with the original built-in
driver. Omitting the tolerance prevented the first expected release.
The old input test without the new option still passed. No physical ADC
readings were injected and hardware debounce remains unverified.

#### Virtual power key

For the diskless input guest with GPIO keys built in and PL061 absent,
build the unmodified virtual GPIO controller as a module against the same
kernel. Use a fresh directory outside the checkout.

~~~sh
GPIO_BUILD=$(mktemp -d)
cp "$MMU_SRC/drivers/gpio/gpio-pl061.c" "$GPIO_BUILD/"
echo 'obj-m := gpio-pl061.o' > "$GPIO_BUILD/Makefile"
make -C "$MMU_SRC" O="$INPUT_BUILD" ARCH=arm LLVM=1 M="$GPIO_BUILD" modules
python3 -B polaroid/ram/bionic_smoke.py "$AOSP" "$INPUT_BUILD/arch/arm/boot/zImage" \
  --product "$PROD" --first-stage --input "$INPUT_BUILD" \
  --power-key "$GPIO_BUILD/gpio-pl061.ko"
~~~

The guest opens event1 after testing ADC on event0. Once the queue is
empty, the host sends one system_powerdown request over the disposable
VM's private QMP socket. The ARM Bionic client requires KEY_POWER down
and up, each followed by SYN_REPORT, then 100 ms of silence. This tests
Linux gpio-keys on QEMU virt. Physical wiring, Android key policy and
wake from suspend remain unverified.

#### Accelerometer and standard input checks

The stock DTB lists four alternative accelerometers. The bound sensor
on I2C2 at 0x3d, stk831x_attr input and gs_stk8312 name identify the
driver to test. Stock gsensor reported Z = 984375 and SensorService
reported approximately 9.7 m/s² while stationary. Neither reading proves
the X/Y mounting transform. The vendor layout number is 6. Confirm the
axis permutation and signs in six orientations before enabling rotation.

Use the same patched Linux source as for the network profile.

~~~sh
polaroid/kernel/build-sd.sh --input "$MMU_SRC" "$INPUT_BUILD"
INPUT_DTB="$INPUT_BUILD/rk3126-midb147pce51-sd.dtb" INPUT_PRODUCT="$PROD" \
    STOCK_DTB="$STOCK_DTB" python3 -B -m unittest discover -s polaroid -p test_input.py
python3 -B polaroid/ram/bionic_smoke.py "$AOSP" "$INPUT_BUILD/arch/arm/boot/zImage" \
    --product "$PROD" --first-stage --input "$INPUT_BUILD"
~~~

The QEMU-only module supplies analog readings and a virtual SMBus adapter.
It refuses to load on the board. The guest uses the compiled board key
table with the real adc-keys driver. The ARM32 Bionic client checks evdev
presses and releases, including release on a read error. The STK8312
driver receives no hardware IRQ. Direct sysfs reads cycle the chip through
standby and the next activation incurs a 150 ms delay. A 50 Hz IIO hrtimer
instead requests XYZ in one block while the buffer stays enabled.
The test checks ten signed samples and increasing boottime timestamps.
Device indices in the probe are specific to the isolated guest. The
Android Sensors HAL must discover the device and trigger by name.
Physical voltages, button presses, sensor calibration, wake and automatic
rotation under Android 17 remain untested.

### AXP192 battery and input monitor

The SD input profile also builds `axp192/mid4x10_power.ko`. Its disabled
`power-monitor` node points at the same AXP192 MFD as the radio outputs.
The monitor only reads the existing regmap. It never sets charge current,
voltage, ADC enables or power rails. The MFD has its own probe and IRQ
handling. Keep I2C0, the PMIC and monitor disabled until that sequence
has been reviewed on this board.

The [AXP192 register manual](https://datasheet4u.com/pdf/966243/AXP192.pdf)
defines presence and usable-input flags separately in REG00H, battery
presence and active charging in REG01H, and ADC enables in REG82H. Battery
voltage uses 12 bits at 0x78 and 1100 µV per count. Net current subtracts
the 13-bit discharge reading at 0x7c from the 13-bit charge reading at
0x7a and scales by 500 µA. Missing channels return ENODATA. An idle charger
alone cannot prove a full battery. The monitor polls connection and charge
state every five seconds while awake and sends power_supply changes.
No physical wake-on-insertion or charging control has been validated.

A stock Android 5.1.1 sample reported both AC and USB online, 4.127 V,
+434 mA and 88%. The board's 16-point open-circuit curve yields 97% at
that terminal voltage. Load, charging and cell age affect the estimate.
A later stock sample showed Full at 100%, 4.166–4.167 V and zero battery
current. AC and USB were both online with 0 and 92 mA respectively.
BatteryService reported 4166 mV and temperature zero. The battery supply
had no temp attribute. These connected samples cannot calibrate discharge.
Record relaxed and loaded readings across a cycle before relying on it.
Do not infer battery temperature from the PMIC die or convert the stock
zero temperature report into a working thermal sensor.

Build the simulation separately after the SD input build.

~~~sh
make -C "$MMU_SRC" O="$INPUT_BUILD" ARCH=arm LLVM=1 \
    M="$PWD/polaroid/kernel/axp192" MO="$INPUT_BUILD/axp192" MID4X10_TEST=1 modules
python3 -B polaroid/ram/bionic_smoke.py "$AOSP" "$INPUT_BUILD/arch/arm/boot/zImage" \
    --product "$PROD" --first-stage --input "$INPUT_BUILD" --power
~~~

To include the Linux 7.3.9 AXP192 MFD in the test, run the following
after the same module build. The diskless QEMU virt guest needs clang,
lld, fdtput and qemu-system-arm. Never ship the test modules.

~~~sh
python3 -B polaroid/ram/pmic_smoke.py "$INPUT_BUILD/arch/arm/boot/zImage" "$INPUT_BUILD/axp192"
~~~

The first three boots use a separate diagnostic DT with only
`polaroid,mid4x10-axp192-snapshot` at 0x34, without an interrupt or
an `x-powers,axp192` fallback. The test build of mid4x10_snapshot.ko
reads REG95H and REG96H once each through SMBus byte-data reads.
The I2C register address phase carries no register value. The simulated
bus records no register writes even at shutdown. A failed second
read must suppress the entire result. These two sequential samples
record mode and latch state, without measuring the physical voltages.

Keep this module out of normal images. It replaces the MFD for a
diagnostic boot and provides no charging, IRQ or shutdown services.
On hardware first verify the I2C pinmux and bus supply, confirm the
device address and establish a way to capture the kernel log. Do not
load the simulated adapter or the QEMU poweroff harness on the tablet.
The current SD probes leave the physical bus disabled.

In the next four boots the virtual adapter binds axp20x-i2c at 0x34 and the board monitor
through its PMIC phandle. All IRQ enables and pending bits start set.
The real regmap IRQ setup writes 01, 00, 04, 02 and 78 to registers
40–43 and 4a respectively, interleaved with acknowledgements fe, ff,
fb, fd and 87 to 44–47 and 4d (hex). The control without an IRQ makes
no probe writes. This control is for comparison only. Keep the interrupt
in the physical board description.

For each IRQ configuration the test also binds mid4x10_gpio.ko to
the same MFD and requests WLAN low followed by Bluetooth high via
test-only GPIO hogs. At REG95H = 00 the driver refuses the pins and
leaves REG96H untouched. At REG95H = 85 it reads the mode on probe
and before each update. REG96H changes from 0d to 0c to 0e. Neither
case writes REG95H. These are injected modes, not measurements of the
cold boot state. All four runs change 0x32 from 0x13 to 0x93 at poweroff.
No other writes were observed in this configuration
with the regulator and ADC child drivers disabled. Establish how to
retain required wake and charging events before enabling the PMIC.

The monitor reads 4127200 µV and 434000 µA before the emulated ADC
enable bits disappear. The MFD caches register 0x82. A normal regmap
read returned stale enables and the monitor kept reporting 4127200 µV.
Bypassing the cache for this one register makes the voltage read return
ENODATA in both boots. This test exercises the Linux control path,
without measuring a physical cell or testing the board IRQ polarity.

Only QEMU virt can start the simulated monitor. The ARM32 Bionic probe
reads Linux power_supply sysfs files during charge, discharge, inactive
charging, battery removal, disabled ADC, read failure and recovery.
The simulated regmap counts attempted writes. The AOSP Health AIDL V5
service is selected in the product and its sysfs paths are labelled for
SELinux. This probe does not run Health or BatteryService.

The ARM probe also walks the battery, ac and usb directories under
`/sys/devices/platform/power-monitor/power_supply`. Each contained a
wakeupN directory with a readable numeric wakeup_count. The numeric
suffix is assigned at runtime. In the full SD guest, system_suspend
received 30 read denials with the parent sysfs_batteryinfo label.
The three more specific genfs prefixes select sysfs_wakeup. No domain
permission was added. Check a rebuilt policy with the matching AOSP
host libsepol, as older host libraries can reject newer policy capabilities.

~~~sh
cc -Wall -Wextra -Werror -I"$AOSP/external/selinux/libsepol/include" \
  polaroid/android/check_wakeup_policy.c \
  "$OUT/soong/.intermediates/external/selinux/libsepol/libsepol/linux_glibc_x86_64_static/libsepol.a" \
  -o "$PRIVATE/check-wakeup"
"$PRIVATE/check-wakeup" "$PROD/system/vendor/etc/selinux/precompiled_sepolicy"
~~~

Append `--power-key` after the policy filename to test all ten fields on
`/devices/platform/gpio-keys/wakeupN` as well. This check failed on the
three-supply policy and passed with the additional label in the DW guest.

The old policy failed this check. The new genfs entries compiled with
checkpolicy and linked with the original product CIL via secilc. The
result granted system_suspend read access to all ten fields per supply, denied
writes and denied reads of capacity, online and a fourth supply's
counter. This test loads the policy into the host library only.
The SD guest with the same three CIL entries passed the BatteryStats
timer check. Repeat on the board through physical suspend and resume.

### Real-time clock and wake alarms

The running Android 5.1.1 kernel identifies rtc0 as hym8563 on I2C0 at
0x51. Its device wakeup attribute reads enabled. The stock interrupt
list includes rtc_hym8563. The stock tree's irq_gpio points at GPIO3_B3.
During read-only sampling the stock IRQ 162 count advanced from 1813 to
1814 with zero unhandled events reported. Pinctrl identified pin 107 as
gpio3-11 with both mux and GPIO unclaimed. The stock kernel exposed no
/sys/kernel/irq/162 trigger information. No alarm was programmed by the
test and the interrupt does not prove a wake from suspend.

Run `python3 polaroid/check_stock_rtc.py "$STOCK_DTB" "$STOCK_BOOT" "$STOCK_RECOVERY"`
with the two private images. The matched ARM probe reads `irq_gpio`
through of_get_named_gpio_flags, converts the GPIO to an IRQ and passes
the returned flags ORed with IRQF_ONESHOT as the fifth argument to
devm_request_threaded_irq. It requests wake on the success path. The
simple GPIO translator in this kernel copies the flags cell unchanged.
With this translator the stock value 2 requests a falling edge, as in
the SD tree. The check pins the reviewed instruction ranges and resolves
the call targets and handler from the kernel symbol table. It cannot
establish which translator ran or measure the interrupt line. Verify the
physical IRQ, pin mux and pull configuration before enabling the node. Linux 7.3.9
rtc-hym8563 writes control registers during probe and clears pending
alarms. The node stays disabled with its parent bus.

The input profile includes the RTC class, device and sysfs interfaces,
the HYM8563 driver and the PL031 driver for QEMU virt. Read the clock
on boot when available. Automatic system-to-RTC synchronization is off.
The physical driver advertises minute-resolution alarms. A five-second
PL031 test is specific to the virtual machine. Test a longer alarm on
the actual tablet after establishing a safe boot path.

### Parallel cameras

Stock Android 5.1.1 exposes **one** camera via media.camera, facing front,
orientation zero, device version 0x100. Linux binds gc0329 at I2C0 address
0x31 and reports rk312x-camera on video0. The boot log shows three failed
GC2145 reset writes (0xfe = 0x50) followed by a failed ID read (0xf0).
The second DT entry at 0x3c is a candidate. Check the physical module,
its supply and PWDN sequence before inferring a missing sensor.
No camera was opened to collect this evidence.

Use the same isolated Linux 7.3.9 source export as for `--input`. Fetch
the [sensor reference](https://github.com/rockchip-linux/kernel/blob/6c04d006ae881944d32c19e68b992d0bd5ab4fde/drivers/media/video/gc0329.c)
and [CIF reference](https://github.com/rockchip-linux/kernel/blob/6c04d006ae881944d32c19e68b992d0bd5ab4fde/drivers/media/video/rk30_camera_pingpong.c)
into a private directory. Keep both files, the extracted tuning table
and compiled modules outside the repository. Preserve original line endings.

```sh
base=https://raw.githubusercontent.com/rockchip-linux/kernel/6c04d006ae881944d32c19e68b992d0bd5ab4fde/drivers/media/video
curl -fsSL "$base/gc0329.c" -o "$PRIVATE/gc0329.c"
curl -fsSL "$base/rk30_camera_pingpong.c" -o "$PRIVATE/rk30_camera_pingpong.c"
polaroid/kernel/build-sd.sh --camera "$CAMERA_KERNEL" "$CAMERA_BUILD"
polaroid/kernel/build-camera.sh "$PRIVATE/gc0329.c" "$CAMERA_BUILD"
CAMERA_DTB="$CAMERA_BUILD/rk3126-midb147pce51-sd.dtb" \
    STOCK_DTB="$PRIVATE/MIDB147PCE51.dtb" CAMERA_KERNEL="$CAMERA_KERNEL" \
    LEGACY_CIF="$PRIVATE/rk30_camera_pingpong.c" \
    python3 -B -m unittest discover -s polaroid -p test_camera.py
python3 -B polaroid/ram/bionic_smoke.py "$AOSP" \
    "$CAMERA_BUILD/arch/arm/boot/zImage" --first-stage --product "$PROD" \
    --input "$CAMERA_BUILD" --camera
```

The build checks the sensor source SHA-256 before preprocessing the active
192-write VGA table. The sensor requires an active-high powerdown line
and a 24 MHz clock. Each stream start rechecks the ID before programming
the sensor. The QEMU-only test module creates an I2C adapter, a clock
and the camera GPIO provider backed by a simulated AXP192 regmap.
It checks V4L2 format negotiation to 640x480 YUYV, a wrong
ID, an ID read failure, a mid-table failure and two stream start/stop
cycles. All passed with the ARM Android 17 bootstrap runtime at 512 MiB.
The same kernel passed the stock-layout virtual SD boot test with a
9453568-byte legacy image in a 12582912-byte slot. The sensor modules
were loaded separately in the QEMU probe. The expected writes use the same reference table. This tests
transport and cleanup, not optical output or tuning quality.

**Recovery after a failed stop.** A lost powerdown write can leave the
front sensor selected even after its clock stops. The driver now retries
the idle level before enabling MCLK again. A persistent error fails the
new request. After a successful retry the driver waits 20 ms before
restarting. This delay is provisional pending electrical measurements.
The test refuses front sensor access while the rear latch is active.
It then injects a failed stop, keeps the fault through one reopen and
checks the entire register sequence after clearing the fault. The older
sensor module failed the reopen check. Both the standalone and CIF
graph ARM runs passed with the updated sensor, including paired YUV
and JPEG capture in the graph run. Look for
`GC0329 AXP192 peer exclusion and powerdown recovery verified` when
using newly built test modules. Older modules lack this check.

**Clock conflict.** The stock DT selects CIF output at CRU 0xb8 bit 7
(CLKSEL_CON29) with a divider in bits 6:2. In Linux 7.3.9 the CIF output
mux points at CLKSEL_CON13 bits 15:14, also used by uart12_src. UART1
carries Bluetooth. The PLL parent name also lacks its leading s.
`mid4x10-cif-clock.patch` corrects both in an isolated source export.
Apply with `git apply --unidiff-zero` before building a separate kernel.
The patched clock translation unit compiled for ARM. The default virtual
test uses a simulated clock and leaves the shared Linux source unchanged.

With `CAMERA_KERNEL` set, the host test uses `cc` to compile the Linux
clock branch definitions, parent selection and divider functions in
a temporary directory. It accepts the original source or a copy with
the clock patch applied. The stock DT links UART1's divider to the node
named `clk_uart2_pll_mux` at 0x78. With simulated high-word-mask registers,
selecting xin24m in the original code changed UART12 from parent 2 to 1.
After the patch, all 256 combinations of four UART parents, two CIF
parents and 32 divider settings preserved independent fields. This
exercises register writes. The sensor driver still requires an existing
24 MHz input. No clock is switched on the tablet by this test.

#### RK3126 pixel input and parallel capture

The optional patches below supplement the output clock fix. Use a fresh
private Linux 7.3.9 display export with the VOP MMU patch. Keep the existing
camera probe tree separate. Use a separate empty build directory for the graph test.
Apply all seven patches once to the fresh source.

~~~sh
for feature in clock pixel capture vga queue stop sink; do
    git -C "$CAMERA_KERNEL" apply --unidiff-zero --whitespace=error \
        "$PWD/polaroid/kernel/mid4x10-cif-$feature.patch" || exit 1
done
polaroid/kernel/build-sd.sh --camera "$CAMERA_KERNEL" "$CAMERA_BUILD"
CAMERA_DTB="$CAMERA_BUILD/rk3126-midb147pce51-sd.dtb" \
    STOCK_DTB="$PRIVATE/MIDB147PCE51.dtb" CAMERA_KERNEL="$CAMERA_KERNEL" \
    LEGACY_CIF="$PRIVATE/rk30_camera_pingpong.c" PYTHONPATH=polaroid \
    python3 -B -m unittest test_camera test_cif_capture
polaroid/kernel/build-camera.sh --cif-graph "$PRIVATE/gc0329.c" "$CAMERA_BUILD"
python3 -B polaroid/ram/bionic_smoke.py "$AOSP" \
    "$CAMERA_BUILD/arch/arm/boot/zImage" --first-stage --product "$PROD" \
    --input "$CAMERA_BUILD" --camera --camera-client
~~~

The private PCLK_CIF binding adds clock 371 without changing existing
numbers. Only the matching header adds the third clock to the disabled
CIF node. Keep the patched clock driver, CIF module and DTB together.
An older header still produces the original two-clock node. Neither tree
enables devices. The external parent `ext_cif` represents the sensor pin.
The rate is unknown. A register model cannot establish the input frequency.

The stock DT describes the pixel gate at 0xdc bit 3. Its direct mux input
references the external clock and its inverted input references the gate.
The experimental Linux chain models a gated input followed by the inverter,
as in RK3188, with the RK3126 phase bit at 0xbc bit 7. Check both the gate
and the actual sampling edge on the board. The host harness exercises the
Linux gate and inverter functions for all 65,536 initial low words, including
rejection of a 90 degree request. The RK3126 resume path requests phase
zero before enabling clocks and propagates an error if that fails.

The RK3126 match has its own 16-register table. PX30 shares 15 offsets
but omits CROP. The new path writes crop coordinates at 0x44, accepts the
front sensor's 8-bit YUYV rising-edge path and uses NV12M or NV16M so
both planes have DMA addresses even in the starvation buffer. Input-end
interrupts are acknowledged separately. A short frame, ambiguous ready
flags or a DMA error must not deliver a frame. A stale shared IRQ after
stop must not restart capture. The tests run extracted driver functions
against simulated registers and buffers. The clock object and capture
module compiled for ARM, and the module advertises rockchip,rk3126-cif.

The VGA patch limits the experimental RK3126 path to the single front
sensor mode. Unmodified rkcif starts with 3840×2160 YUYV on a 16-bit bus
and a 64×64 capture node. Both bridge pads now start at 640×480 YUYV
on an 8-bit bus. The video node defaults to NV12M. Replacing the active
route restores the full crop. A second stream is rejected.

The optional graph test copies the driver into the private module build,
applying missing capture, VGA, queue, stop and sink patches there. It uses software endpoints,
the Linux async notifier and the actual sensor, bridge and video callbacks.
The ARM guest checks both media links, NV12M plane sizes (307200 and
153600 bytes), NV16M format negotiation, crop and routing, pipeline
validation and sensor start and stop. Require `GC0329 CIF graph verified`.
The new `--camera-queue` option requires both the graph marker and
`GC0329 CIF vb2 queue verified`. For older graph modules use
`--camera-graph` with `--camera`. The sensor-only command is unchanged.

The ARM guest uses the Linux videobuf2 MMAP queue with contiguous DMA
allocations. For NV12M and NV16M it checks that both programmed slots
point to the selected planes. A failed I2C write during STREAMON leaves
three buffers queued for a retry. Input end alone, a short frame and
ambiguous ready bits deliver no buffer. Three completions drain the
queue. A requeued buffer returns with sequence 3 after two discarded
frames. A single-buffer restart resets the sequence and STREAMOFF returns
the in-flight buffer. These tests invoke the interrupt handler directly
against registers in RAM. They do not generate pixels, perform sensor DMA,
deliver a physical interrupt or verify hardware clock timing.

#### RK3126 drop buffer lifetime

The first combined Camera2 desktop run received two YUV frames. After
reopening for JPEG the kernel reported a failed 113-page CMA allocation
and the application received a failed request. The size matches the
460800-byte NV12M drop buffer rounded to pages. The CMA bitmap showed
5741 of 6144 pages free. The earlier HAL did not log the failing ioctl,
so the allocation is a likely explanation, still subject to a full
desktop rerun.

Apply `mid4x10-cif-sink.patch` after the queue and stop patches. Rebuild
the whole camera module, including the graph fixture. The private
rkcif structure changed. Do not mix objects built against different
headers. On the fixed VGA RK3126 path, registration now reserves one
600 KiB DMA allocation large enough for both NV12M and NV16M. It stays
allocated while the device is bound, including idle periods. STREAMOFF
clears the active pointer and device teardown releases the allocation.
Other controllers keep their original per-stream allocation lifetime.
The three capture buffers still need separate allocations.

The ARM queue test and the full guest's module initialization both
reported `GC0329 CIF VGA sink retained across formats and restarts`.
The combined ARM Binder test also passed two paired requests after
reopen. The new provider logs the V4L2 operation, producer fence or
JPEG output failure under MidCameraHAL without recording image data.

With `--camera-client` the graph module additionally keeps a simulated
platform device alive until the disposable ARM guest shuts down. Its
write-only frame parameter is available only in the graph test module.
The test refuses to load outside dummy-virt. The parameter accepts only
slots 0 and 1 while streaming into active MMAP buffers. The kernel checks
the programmed addresses against videobuf2 and fills a deterministic
two-plane pattern before invoking the interrupt handler.

An Android 17 Bionic process opens the virtual V4L2 node, requests buffers,
maps both planes, polls, dequeues and checks two 640×480 frames in each
format. For every frame a child closes the video descriptor, drops all
inherited mappings and verifies the exported DMA-BUF planes under CPU
read synchronization. The producer waits before requeueing. Both readers
checked all 2150400 payload bytes each. This exercises the ARM32 kernel
ABI and buffer sharing. It does not involve a camera app or a real sensor.
Use `--camera-queue` instead for the earlier kernel-only test.

To include the Android camera buffer conversion, rebuild the gralloc
probe from this revision in a new private directory. Use the same Mesa
build and package as in [the graphics test](../android/README.md#mesa-and-android-buffer-imports).

~~~sh
python3 -B polaroid/android/build_minigbm_probe.py "$AOSP" "$MESA_OUT" "$GRALLOC_OUT" \
    --gralloc-product "$PROD"
python3 -B polaroid/ram/bionic_smoke.py "$AOSP" \
    "$CAMERA_BUILD/arch/arm/boot/zImage" --first-stage --product "$PROD" \
    --input "$CAMERA_BUILD" --camera --camera-gralloc \
    --display "$CAMERA_BUILD" --dma-heap --mesa "$MESA_PACKAGE" \
    --minigbm "$GRALLOC_OUT" --gralloc
PYTHONPATH=polaroid python3 -B -m unittest test_camera_yuv
~~~

The combined test requires `CIF flexible gralloc import verified`. For
each dequeued frame it copies luma and converts chroma into a locked
YCbCr_420_888 allocation with camera write usage. NV12M already has
the correct sampling. NV16M uses a rounded vertical average of adjacent
chroma rows. The consumer imports a cloned handle after freeing the
producer handle. It checks Mesa's plane metadata and every active byte
of the resulting NV12 buffer. This is a CPU copy. The separate VKMS
page flip checks display operation with an RGBA pattern. The optional camera preview below uses a separate atomic commit. The host test also covers padded NV21 and I420
views and rejects overlapping chroma rows.

For still images, replace `--camera-client` with `--camera-jpeg` or add
`--camera-jpeg` to the combined gralloc command. Both runs require
`CIF JPEG four VGA blobs decoded`. The client feeds full-range simulated
VGA planes directly to Android 17 libjpeg at quality 95, retaining 4:2:0
for NV12M and 4:2:2 for NV16M. It splits eight rows of interleaved chroma
at a time. The 512 KiB allocation ends with the AIDL CameraBlob JPEG ID
(0xff) and payload length as two 32-bit integers. The decoder checks
sampling and requires a mean absolute error below four levels on each
of Y, Cb and Cr. This exercises the codec before integration with a
camera provider. It does not test EXIF, physical sensors or Camera2.

With both camera flags, rebuild the gralloc probe first. The encoder
writes directly to a locked single-row HAL_PIXEL_FORMAT_BLOB allocation
with camera write usage. The test clones the native handle and frees
the producer before registering the clone. The decoder uses a copy of
the payload and footer from the read lock on that clone. Look for
`CIF JPEG gralloc BLOB reimport verified` and the allocation sizes
reported by fstat. Producer and consumer run in the same process.

The original VKMS allocation rounded one 512 KiB row up to 64 rows
(32 MiB). The isolated minigbm builder now patches a temporary copy
of drv_helpers.c only for R8, height one and exactly camera write,
CPU read often and CPU write often. Width alignment stays unchanged.
The test requires exactly 524288 bytes from the first DMA-BUF fd.
Two ARM runs met that bound for all eight allocations. This measures
buffer size, not process RSS or tablet memory. Run
`PYTHONPATH=polaroid python3 -B -m unittest test_camera_blob` for the
negative cases, including additional usage flags and multi-row R8.

With a host C compiler and libjpeg development headers, run
`PYTHONPATH=polaroid python3 -B -m unittest test_camera_jpeg` to check
padded strides, exact fits, short allocations and quality limits.

#### Native Android camera metadata

Replace `--camera-jpeg` with `--camera-metadata` in the isolated ARM test.
For the combined test rebuild the gralloc probe, then add
`--camera-metadata` to the `--camera-gralloc` command above. Look for
`CIF Android request and result metadata verified`. Both variants link
the product's ARM libcamera_metadata. The probe packs and reads back
the front-facing, orientation-zero GC0329 profile and preview and still
templates. It rejects truncated packets, missing or duplicate quality,
invalid intent and out-of-range quality. Still requests select 95 or 92
for each pair of frames. Each result carries the JPEG payload length
checked against the CameraBlob footer, requested quality and the
monotonic V4L2 timestamp converted to nanoseconds. The driver timestamps
buffer completion, so this is not yet a measured exposure start.

The simulation advertises 640×480 YUV, implementation-defined preview
and BLOB to the probe only. Its minimum frame duration uses the reference
driver's 15 fps preview target. The two-frame JPEG stall is a test
assumption. Measure both on the board before registration. In the
combined test both preview formats resolve to NV12 and the client checks
every active byte after import. The isolated test uses minigbm directly.
A [separate Mapper5 test](../android/README.md#camera-nv12-on-the-vkms-render-node)
verified two-plane NV12 between processes using the VM graphics driver. The system image contains cameraserver but has no board camera
provider registered. These packets are a subset for bring-up and make
no Camera2 hardware level or backward compatibility claim.

#### Camera provider discovery over Binder

Build against a completed Android 17 product with Soong's generated
camera provider and device V4 NDK sources, common V1 and metadata V3.
Use a private output directory and the CIF graph kernel from above.
Build the static ARM vendor libjpeg archive once in the same Android 17
Soong output tree. The full VM vendor namespace could not load the
system libjpeg.so even though the isolated guest could. The service
links the archive privately, with no change to the namespace policy.

~~~sh
(
    cd "$AOSP" || exit 1
    prebuilts/build-tools/linux-x86/bin/ninja -j4 -f out-mid4x10/combined-polaroid_mid4x10.ninja \
        out-mid4x10/soong/.intermediates/external/libjpeg-turbo/libjpeg/android_vendor_arm_armv7-a-neon_cortex-a7_static/libjpeg.a
)
python3 -B polaroid/android/build_camera_provider.py "$AOSP" "$MESA_OUT" "$PROD" "$PROVIDER_OUT"
python3 -B polaroid/ram/bionic_smoke.py "$AOSP" \
    "$CAMERA_BUILD/arch/arm/boot/zImage" --first-stage --product "$PROD" \
    --input "$CAMERA_BUILD" --camera --camera-provider "$PROVIDER_OUT"
~~~

The guest first exercises V4L2 and releases the capture queue. An
isolated UID 1000 process checks the virtual CIF driver's identity,
streaming capability and NV12M VGA format before exposing
`device@1.4/internal/1`. A missing node yields an empty list. The
client uses kernel Binder with a private registry, verifies remote
provider and device version and hash, checks front camera properties
and reads both request templates. Unknown rear ID, manual exposure
template and torch requests must fail. Require
`GC0329 AIDL V4 remote provider and device verified`.

Opening a fresh capture file sets two-plane NV12M at 640×480 on the virtual
V4L2 node. A second open must report `CAMERA_IN_USE`. The client
maps independent 16 KiB request and result FMQs over Binder and
checks their data and counters locally. It verifies both templates,
rejects an empty configuration, flushes an idle session, closes and
reopens the device while retaining the stale session. The old session
must still reject flush. Require
`GC0329 AIDL V4 exclusive camera session verified`.

Both `configureStreams` and `configureStreamsV2` negotiate a single
640×480 output. YCbCr 420 888 and implementation-defined requests
resolve to flexible YUV with CPU write access. The first valid
configuration reserves three V4L2 MMAP buffers and queries both plane
capacities on each. Two slots are active while the third buffer lets
the IRQ handler replace a completed frame before userspace dequeues
it. This adds 460800 bytes of image payload to the capture pool.
The Android stream still advertises two output buffers. Reconfiguration
reuses the same capture pool.

An Android ARM run failed a 75-page allocation on the third session
even with the dedicated CIF drop buffer. The virtual fixed-format
provider now retains one stopped queue between clients. Three NV12M
images carry 1382400 bytes before page rounding. The queue stays
allocated while idle. The capture worker stops, mappings are removed
and Android output handles, callbacks and FMQs are released on close.
Capture errors or failed STREAMOFF invalidate reuse. The queue is
released when the last owner closes the file. This policy is limited
to the synthetic input. Revisit privacy and runtime power management
before adapting it to physical cameras.

The ARM Binder test checks that a second file gets EBUSY when trying
to release the queue between clients. Require
`GC0329 V4L2 queue held across Binder session reopen verified`.
The provider keeps the session marked busy until the previous worker
has stopped and returned or closed its file. A weak Binder reference
can already have expired when this cleanup starts. In an ARM guest
the client dropped its last session handle eight times without calling
close. Each time it reopened the camera, accepting only CAMERA_IN_USE
while release was pending. The new probe requires
`GC0329 Binder session release without close verified x8`.
The previous probe still runs its original checks. These trials exercise
asynchronous cleanup but cannot force every possible thread schedule.

The remote probe repeats configuration
after reopening and checks rejection of wrong dimensions, rotation,
duplicate stream IDs, two previews, two JPEGs, protected buffers,
malformed BLOB and input streams.
On the full Android 17 ARM desktop the app received both preview
images before Camera3 reported an unsupported configuration at close.
Android uses Camera3FakeStream when the last output disappears. The
isolated Binder test now checks the 320×240 composer placeholder after
a real output, rejects it on a fresh session or with a CPU consumer,
and configures VGA again. The placeholder cannot accept capture requests.
A [full desktop JPEG run](../android/camera2probe/#single-jpeg-test)
with the fix confirmed a clean disconnect in the ordered logcat replay.

Android 17's SessionConfigurationUtils asks about an output before it
assigns an ID or computes the JPEG buffer size. The Binder test sends
ID −1 and size zero for both VGA YUV and JPEG through both stream
combination queries. The same descriptors must fail configureStreams
and configureStreamsV2. The HAL still rejects protected outputs,
other negative IDs and an unassigned ID paired with a nonzero size.

The test also configures a single VGA JFIF output with a 512 KiB capacity,
then rejects an undersized buffer and an unknown dataspace. Require
`GC0329 AIDL VGA preview buffers verified`. For actual preview requests in the ARM guest,
add the following options to the provider command above using the
same private gralloc build as the conversion test.

~~~sh
    --camera-gralloc --display "$CAMERA_BUILD" --dma-heap \
    --mesa "$MESA_PACKAGE" --minigbm "$GRALLOC_OUT" --gralloc
~~~

The display and direct V4L2 checks run in a separate process first.
Forking after minigbm initialized its DRM file caused the client's
read lock to fail after the provider released the imported handle.
The two Binder peers now open DRM independently. The privileged
test client injects one simulated interrupt per accepted request.
The UID 1000 provider polls V4L2 and copies each dequeued frame into
a locked client allocation. It returns the source to the driver and
reports the shutter time, output buffer ID and sensor timestamp.

The client checks all Y, Cb and Cr samples across twelve frames. It
swaps the two destinations after every pair to expose stale reads.
The HAL retains its own file descriptors and gralloc registration for
each buffer ID. A request can reuse a known ID without resending the
handle. Eviction takes effect even on a failed request. Reconfiguring
the same stream preserves handles, replacing the stream drops them,
and both operations require fresh settings. The test exercises all
three transitions and checks strictly increasing shutter timestamps.

Settings travel inline, then via FMQ, then by reuse. The client fills
the result FMQ before frame five to force an inline result, checks
that all queued bytes survived and drains it. All other frames must
deliver metadata via FMQ. Require these guest markers.

~~~text
GC0329 Binder preview inline and FMQ pixels verified
GC0329 AIDL preview pixels and shutter verified
GC0329 AIDL twelve cached preview frames verified
GC0329 AIDL result FMQ and inline fallback verified
GC0329 AIDL asynchronous batch and flush verified
GC0329 AIDL close with two outstanding requests verified
~~~

The provider accepts up to two outstanding requests with one
minigbm NV12 output each. A worker owns the capture queue and returns
results in submission order. A session eventfd interrupts the V4L2
poll on flush or close. After the twelve individual frames the client
submits a pair without firing any interrupts. Flush must finish within
one second, report two request errors and return both buffers without
metadata. The next pair is accepted before either interrupt is fired.
The client verifies both images, submits two more requests in separate
transactions, tests duplicate buffer rejection and closes with both
outstanding. The JPEG path copies NV12 before returning
the CIF slot, encodes at the requested quality into a locked BLOB and
returns JPEG size, quality and sensor timestamp.

Add `--camera-jpeg` or `--camera-metadata` to the combined provider
and gralloc command to capture stills after reopening the session.
The second request reuses the buffer ID without sending the handle
again. The ARM Binder client checks each FMQ timestamp against the shutter,
compares the payload size with the CameraBlob footer and decodes all
480 rows of a 640×480 4:2:0 JPEG. It also checks the luma and chroma
quantization tables against the requested quality. Require
`GC0329 Binder JPEG cached BLOB and two qualities verified`.
The two virtual frames produced 35905 bytes at quality 90 and 20523
bytes at quality 70 in one run. Sizes can vary with source content.
The host test `PYTHONPATH=polaroid python3 -B -m unittest test_camera_jpeg`
rejects damaged headers, wrong capacity, footer or quality, and 4:2:2
input in this mode. This run uses the remote test client. Run the
separate Camera2 JPEG test below to exercise the application framework.

With a rebuilt provider, add `--camera-paired` to the combined provider
and gralloc command to require
`GC0329 Binder paired YUV and JPEG pixels and cache verified`.
The flag enables the JPEG checks and requires a probe with the paired
test. Earlier clients can still request just one output. After the two
JPEGs, the ARM client retains that stream and adds a VGA preview. Each
of two further requests uses one sensor interrupt, a single shutter
timestamp and two output buffers. JPEG encoding and NV12 copy share
the same input frame. Cached handles are keyed by stream and buffer ID.
Both streams use buffer number 101. The second request reverses their
order and omits both handles. Before each valid paired request the
client sends an unknown second buffer ID and then a duplicate stream.
Both return ILLEGAL_ARGUMENT. The first valid retry re-sends the new
preview handle, checking that the rejected requests left no partial
import. The second retry checks that the cached handles still work.

In QEMU the client checked both NV12 patterns and re-encoded each to
match the returned JPEG byte for byte at qualities 90 and 70. The
corresponding sizes were 35905 and 20523 bytes. This is a Binder test
with a simulated source. A client on the physical board still needs
working sensor power and capture.

For fence coverage, rebuild the live graph module with
`CONFIG_SYNC_FILE=y` and add `--camera-fences` to the combined
`--camera-gralloc --camera-provider "$PROVIDER_OUT"` test. Without
this option the client continues to send buffers without fences.
The QEMU-only control device creates independent kernel DMA fences
and exports sync files to the client. The HAL validates and duplicates
the incoming descriptor before returning from Binder. Its worker
waits up to two seconds before locking the buffer. Flush or close
can interrupt the wait. A completed CPU write needs no release fence.

Require `GC0329 AIDL fence wait and cancellation verified`. The client
rejects premature callbacks while the producer holds a buffer and
checks a second, already signaled fence. On cancellation it closes
its original descriptors, then independently signals both returned
release fences to verify their identity. A failed producer must
propagate its error fence without valid image metadata. A non-sync
file, multiple descriptors and extra integers must be rejected.
This exercises Linux synchronization in QEMU, without a physical GPU.

Rebuild the graph module with `mid4x10-cif-stop.patch`. The old
STREAMOFF path waited a full second for a final frame interrupt after
sensor shutdown. Both QEMU kernels failed the Android flush deadline.
For RK3126 DVP only, allow 75 ms (one nominal 15 fps frame plus margin)
before invoking the existing stop callback. Other receivers retain
1000 ms. Four ARM runs measured 95.980, 94.222, 93.558 and 100.565 ms
for flush. One run exceeded the 100 ms target. All met the 1000 ms limit.
These are guest times. Verify final IRQ timing, DMA quiescence and
restart on hardware before enabling capture on the board.

The test also runs alongside `--camera-metadata`. That path checks
frames separately, without sending capture requests over Binder. It does not publish
a VINTF instance, register with the system service manager or enable
application access through Camera2. Keep the provider out of device
images while capture is incomplete.

#### Camera provider in the platform registry

The same build produces a standalone ARM provider, client and two
guest fragments in `$PROVIDER_OUT`. The two executables link the
generated AIDL objects without the private registry.
Use the [SD guest prerequisites](../android/README.md) with an SD
kernel supporting ext4 quotas and QFMT_V2. From the fork root run

~~~sh
python3 -B polaroid/sd_boot.py "$CAMERA_BUILD" "$PROD" "$AOSP" "$POLICY_DIR" \
    "$PRIVATE/MIDB147PCE51.dtb" "$PRIVATE/boot.img" "$PRIVATE/recovery.fixed" \
    --stock-layout "$PRIVATE/param2.bin" --servicemanager "$PROD" \
    --camera-hal "$PROVIDER_OUT" --full-ram --reboot
~~~

This test uses temporary virtual SD storage. Android init starts
`vendor.camera-mid4x10` as UID 1047 in the hal_camera_default domain.
The platform servicemanager finds the device VINTF declaration for
`android.hardware.camera.provider.ICameraProvider/internal/0`. A UID
2000 diagnostic client checks remote Binder identity, version 4 and
interface hash. This guest has no CIF device. The client must see an
empty list and an error when requesting the absent front camera.

Removing the camera declaration from a disposable manifest caused
registration to fail and the client to exit with status 40.
The 1 GiB four-core guest passed both boots, including data readback.
A separate 512 MiB run combined camera discovery with
`--usb --sensor-hal "$SENSOR_OUT" --sensor-stream` on a kernel with
FunctionFS support and the sensor client policy. To exercise the front camera,
rebuild the modules with `build-camera.sh --cif-graph` as above. Enable
`policycap memfd_class` in the disposable ARM policy, as in
[the VM policy patch](../android/mid4x10-vm-memfd.patch). When building
from the SD test CIL, pass a second CIL file containing just
`(policycap memfd_class)` to secilc if the capability is absent. Leave
neverallow checks enabled. Without this capability the HAL could
discover the device but SELinux denied writes to the FMQ memfds.

Append `--camera-cif` to the SD command for the session test. The
client now runs as UID 1047 in the cameraserver domain. This is a
native test client, not the framework camera service. It checks V4
identity across provider, device and session, rejects the missing
rear camera, validates front-facing metadata and configures a VGA
preview stream through configureStreamsV2 before closing.

For actual buffer transfers in the guest, enable CONFIG_DMABUF_HEAPS_SYSTEM
and CONFIG_DRM_VKMS=m. Build the private VKMS render module and mapper
in fresh directories outside the checkouts.

~~~sh
polaroid/kernel/build-qemu-vkms.sh "$CAMERA_BUILD" "$VKMS_OUT"
python3 -B polaroid/android/build_minigbm_probe.py "$AOSP" "$MESA_OUT" "$RENDER_OUT" \
    --gralloc-product "$PROD" --camera-render
~~~

Append `--camera-capture "$RENDER_OUT" "$VKMS_OUT"` to the SD command.
This includes the CIF test. The virtual receiver generates alternating
frames using delayed work at a nominal 15 Hz. Manual frame injection
remains the default for other guests. The client allocates one system
DMA-BUF and describes it using the test mapper’s two-plane NV12 layout.
Both processes import it through renderD128 without access to card0.
The second request reuses the buffer ID and preview settings. Each
result requires a matching shutter timestamp in the FMQ and all 460800
active bytes in the expected pattern. The session must flush and close.

The 512 MiB guest passed. Both boots at 1 GiB with four virtual CPUs
passed with SELinux enforcing. Changing only the final luma byte of
the second synthetic frame in a private module made the client exit
with status 62. These tests bypass Camera2 and the platform allocator.
Keep the guest fragments and virtual device permissions out of the
tablet image. No physical sensor or display is exercised here.

#### Camera2 on the ARM desktop

The virtual SD guest loaded both CIF modules before switching root.
The normal Android 17 cameraserver connected to the remote provider
and enumerated device@1.4/internal/1. The camera dump listed one
device and zero API1 cameras. The prototype reports no validated
hardware capabilities. The framework reported missing capability
information while deriving JPEG/R and Ultra HDR tags. Do not infer
still capture or backward compatibility from enumeration.

The [Camera2 app and desktop setup](../android/camera2probe/) exercise
the next boundary. Run the independent Rockchip mapper check using
the same virtual render kernel and the new allocator.

~~~sh
python3 -B polaroid/rockchip_mapper.py --aosp "$AOSP" --product "$PROD" \
    --build "$CAMERA_BUILD" --panel-tree "$WAIT_PANEL_BUILD/rk3126-midb147pce51-wait.dtb" \
    --qemu "$IRQ_QEMU" --driver "$DRIVER/libminigbm_gralloc.so" \
    --mapper "$MAPPER/mapper.minigbm.so" --render-node --camera
~~~

On the simulated Rockchip display, Mapper5 imported and checked
640×480 and 638×480 NV12 with no metadata FD, a DMA heap FD and a
memfd. Each run also verified RGB readback on card0. The allocator
requires the standard dumb backend. Native Rockchip NV12 uses a
different layout and remains outside this VM profile.

#### Camera preview through VKMS writeback

Rebuild the gralloc probe and add `--camera-preview` to the combined
`--camera-gralloc` command above. This enables the atomic modeset test
and needs VKMS writeback in the disposable ARM guest. To capture the
fourth frame, add `--camera-preview-png "$PRIVATE/preview.png"` with
a new filename outside the checkout. The capture option enables preview.
It also works with `--camera-metadata`. Require
`CIF four VKMS preview writebacks verified`.

After each V4L2 dequeue, the consumer locks the reimported Android
implementation-defined buffer for reading. libyuv converts its NV12
planes with full-range BT.601 into alternating XRGB buffers. The client
centers the 640×480 pixels in the panel mode without scaling, waits for
both display and writeback fences and checks the active framebuffer ID.
The separate output buffer must match all 614400 RGB pixels, including
the margins. At least a quarter of the VGA area must change each time.
Only the final writeback is exported as lossless RGB over the VM serial
port. This is a CPU preview of synthetic input without SurfaceFlinger,
a camera app or physical LCD. It does not measure sustainable frame rate.

The RK3126 fallback uses 460800 bytes for NV12M and 614400 for
NV16M. Both share a 614400-byte DMA allocation retained across stream
restarts. Check the actual chroma row count and stride before enabling capture.

#### Camera powerdown lines

The stock tree selects active-high AXP lines 1 and 2 for front and rear.
The camera profile builds a separate two-output module. Its disabled
DT node maps offsets 0 and 1 to those candidate lines. Radio GPIOs 3
and 4 stay separate. See [AXP192 registers 92H–94H](https://datasheet4u.com/pdf/966243/AXP192.pdf#page=45).
The driver requires both pins already in open-drain output mode and
both latches released at probe. It never switches pin functions. It
checks the peer before pulling a line low and reads back the result.
A latch value cannot establish voltage or the presence of a pull-up.

Build the external axp192 modules with `MID4X10_CAMERA_GPIO=1 MID4X10_TEST=1`
in the QEMU kernel build. Place them in the input directory under
`axp192/` and add `--camera-gpio` to the Bionic `--input DIR --camera`
test. The ARM VM verified mutual exclusion, unrelated register bits,
mode changes and bus errors with a simulated regmap.

For a separate test of the actual Linux MFD and board platform drivers,
use the same test modules and a QEMU virt kernel with AXP192 support.

~~~sh
python3 -B polaroid/ram/pmic_smoke.py "$CAMERA_BUILD/arch/arm/boot/zImage" \
    "$CAMERA_BUILD/axp192" --camera
~~~

All ten diskless ARM boots passed. The optional three boots run with
the simulated I2C bus, PMIC interrupt, radio GPIOs and battery monitor.
Starting at REG94H = 0x77, a GPIO hog selected the front line (0x75)
or rear line (0x73) in separate boots. A third boot configured GPIO2
as input. The provider rejected the pair without writing REG94H.
In every case the radio writes to REG96H, ADC loss and shutdown matched
the original sequence. The seven default boots require no camera module.

Both sensors, the powerdown controller and CIF remain disabled. Verify
the routing and pull-ups, power rails, clock, pinctrl, reset and interrupts
before enabling capture. Verify isolation on the shared bus before adding
a rear link. Neither physical sensor has delivered a frame under the new kernel.

### USB peripheral and FunctionFS

Stock boot exposes 10180000.usb. The mainline DWC2 node uses the same
0x10180000 base, 256 KiB range and SPI 10. The optional `--usb` profile
extends `--camera` with ConfigFS, FunctionFS and native Linux AIO. It
keeps DWC2 in peripheral mode and removes the built-in g_serial gadget
so Android can claim the controller. Use the original probe kernel for
early ttyGS0 diagnostics. A USB console is unavailable while using the
Android functions. The host stack in this profile is used by a QEMU
loopback module. Keep dummy_hcd out of the tablet image.

```sh
polaroid/kernel/build-sd.sh --usb "$CAMERA_KERNEL" "$USB_BUILD"
python3 -B polaroid/ram/bionic_smoke.py "$AOSP" \
    "$USB_BUILD/arch/arm/boot/zImage" --first-stage --product "$PROD" --usb "$USB_BUILD"
python3 -B polaroid/sd_boot.py "$USB_BUILD" "$PROD" "$AOSP" "$POLICY_DIR" \
    "$PRIVATE/MIDB147PCE51.dtb" "$PRIVATE/boot.img" "$PRIVATE/recovery.fixed" \
    --stock-layout "$PRIVATE/param2.bin" --usb
```

The first probe compiles the descriptor initialization from the local
AOSP adbd and MtpDescriptors sources. It uses dummy_hcd on ARM, with
USB host and peripheral in the same VM. USBDEVFS reads the configuration
and claims each interface. Each bulk endpoint transfers a deterministic
8081-byte payload through an asynchronous device request. The test
checks every byte, then disconnects before changing the composition.
High-speed enumeration identifies the link mode, not measured throughput.
The second probe exercises the board's init script and control endpoint
mounts separately under SELinux. See the [product setup](../android/README.md#usb-device-mode).

### ARM32 APEX filesystems

Build a fresh SD kernel with the shared Android block configuration.
Use the product bootstrap binaries and install `mkfs.erofs` with LZ4 support
on the host. The helper uses the AOSP 17 checkout's avbtool and ARM runtime.

```sh
python3 -B polaroid/ram/bionic_smoke.py "$AOSP" \
    "$USB_BUILD/arch/arm/boot/zImage" --first-stage --product "$PROD" --apex
```

The host verifies the runtime payload with its embedded AVB key and reads
the SHA-256 hashtree parameters. The 512 MiB ARM guest uses LOOP_CONFIGURE
at the original ZIP offset, creates a read-only dm-verity target and reads
every data block through it. It mounts ext4 and checks the ARM32 linker
header. A separate compressed EROFS fixture checks 64 KiB of patterned
data through the same loop device after teardown. No host block device
is opened. The earlier kernel rejected the verity table with unknown
target type. This checks kernel prerequisites only. Android's trust policy,
apexd activation, CAPEX decompression and fs-verity use by apps still need
full-product tests.

## Four-core SD rehearsal with the stock logo allocation

Add `--full-ram` to the packed `polaroid/sd_boot.py` command for a
temporary 1 GiB, four-CPU profile. Without that flag the single-CPU
512 MiB profile is unchanged. The source DTB stays untouched.

Read-only observations on the booted stock MID4X10 confirmed RAM from
0x60000000 through 0x9fffffff, four possible CPUs, boot CPU 0xf00 and
three secondary MPIDRs ending in 0xf01, 0xf02 and 0xf03. The boot log
reported a 32 MiB U-Boot logo reservation at 0x9dc00000, released at
about 2 seconds, plus separate CMA allocations of 8 and 16 MiB.
The original DTB alone describes a zero-size memory placeholder.

The packer checks both trees' CPU IDs, the inherited rk3036-smp method
and the 16-byte SMP SRAM area at 0x10080000. It expands the temporary
board tree to 1 GiB and reserves 0x9dc00000 through 0x9fbfffff with
no-map. This keeps the logo allocation unavailable for the whole run
until the display handoff has been demonstrated. The kernel manages its
own CMA pool. The internal eMMC node remains absent.

QEMU virt uses PSCI and RAM starting at 0x40000000. A second DTB from
that machine reserves the corresponding 32 MiB at 0x7dc00000. Both
boots with the stock-aligned virtual SD, 4 GiB external data, quota,
FUSE, USB, firmware, touch, sensors and ART passed. Linux reported four
online CPUs, 1048576 KiB total, 204800 KiB HighMem and 24576 KiB CMA.
The test requires the reservation in the kernel log. Physical secondary
CPU startup, loader fixups, DDR stability and logo DMA remain untested.

### Comparing the RK3126 secondary CPU reset lines

With Unicorn 2, clang, dtc and fdtget available, use the matching private
images and a Linux 7.3.9 hardware SD build with SMP enabled. Keep the
uncompressed Image and System.map from that same build.

```sh
export STOCK_DTB STOCK_BOOT STOCK_RECOVERY SMP_BUILD SMP_SOURCE
# SMP_BUILD is the SMP Android SD output, SMP_SOURCE the Linux source.
# For the isolation check also supply the two separate SD WAIT builds.
export WAIT_USB_BUILD WAIT_PANEL_BUILD
PYTHONPATH=polaroid python3 -B -m unittest -v test_smp
```

The test executes the factory and new ARM code in Unicorn, with a chosen
RK312x factory PMU callback and a simulated Cortex-A7. It applies the
physical address fixups for RAM at 0x60000000 in memory only. For each of
CPUs 1–3 it checks reset assertion and startup in three configurations.
Both kernels write their own secondary entry to SRAM +8 before writing
0xdeadbeaf to +4. The factory path saves, ungates and restores eleven
clock registers and uses reset bits 1–3 at CRU +0x110. The inherited
RK3128 tree selects bits 5–7. The test compiles mid4x10-cpu-reset-lab.dtsi
separately to select SRST_CORE1_PO through SRST_CORE3_PO. No shipped
target includes this fragment.

The emulator runs the linked Rockchip controller setup with the RK3128
arguments (nine banks at CRU +0x110, no lookup table, high-word mask).
It substitutes zeroed RAM for allocation and stops at generic controller
registration. At the reset API it forwards the DT ID to the actual ARM
assert or deassert callback read from the registered operations table.
The simulated CRU records the writes. With each ID shifted by four in
a negative control, all twelve Linux cases failed. Generic reset handle
lookup, delay and heavy barriers remain simulated. Matching the bits leaves clock
handling, timing and the BootROM response unverified. Keep the initial
hardware probe single-core until a recoverable boot is available. The
factory OS reported CPUs 0–3 present and 0,2–3 online during sampling.

The two SD WAIT builds have SMP compiled out. Their embedded kernel
configuration and linked symbol tables were checked separately. Both
contain the reset driver but lack the four startup symbols checked in
the Android SD control. Do not use a WAIT build as SMP_BUILD.

### Reset errors in the isolated ARM SMP build

The factory clock tree and the linked Linux 7.3.9 ARM32 clock table
agree on the following CRU locations. The test reads the factory DTB
and the compiled common clock descriptors, including the high-word
write mask and set-to-disable flags.

| Factory name | Linux name | CRU offset | Bit |
| --- | --- | --- | --- |
| pclk_dbg | pclk_dbg | 0xd0 | 0 |
| clk_core | apll_core and gpll_div2_core | 0xd0 | 6 |
| aclk_core_pre | armcore | 0xd0 | 7 |
| g_aclk_intmem | aclk_initmem | 0xe0 | 12 |
| g_hclk_rom | hclk_rom | 0xe4 | 6 |

Linux marks these entries CLK_IGNORE_UNUSED. This does not guarantee
the loader enabled them. The optional patch below leaves clock gates,
the startup delay, the CRU reset IDs and the board DT unchanged. It
does not replicate the vendor's temporary enable of eleven clock banks.

Use a separate private Linux 7.3.9 tree prepared as for the Android
SD build. Keep the existing unpatched output as a control. The patch
changes the reset-only Rockchip path selected by rk3036-smp. No build
script applies it automatically. Keep it off hardware.

```sh
git -C "$LAB_LINUX" apply --unidiff-zero \
    "$PWD/polaroid/kernel/mid4x10-smp-reset-errors.patch"
polaroid/kernel/build-sd.sh --android-vdpu-tee-rng-btf "$LAB_LINUX" "$LAB_OUT"
export SMP_SOURCE="$LAB_LINUX" SMP_BUILD="$LAB_OUT" SMP_RESET_BUILD="$LAB_OUT"
# Set the three STOCK inputs and both WAIT builds as above.
PYTHONPATH=polaroid python3 -B -m unittest -v test_smp
```

For the negative control point only SMP_RESET_BUILD at the unmodified
kernel and run test_smp.SecondaryBootTest.test_reset_errors. The test
supplies a four-core L2CTLR value in emulator memory, substitutes the
DT lookup and injects errors at the generic reset API. Each successful
reset still goes through the compiled controller. The control failed
twelve cases across CPUs 1–3. With a failed release or a deliberately
absent handle it still published the shared SRAM entry. A failed
assertion during preparation left all four cores eligible for startup,
and the CPU kill callback reported success after an assertion error.
The explicit error-pointer control already stopped startup correctly.
These injected faults do not establish that the board has encountered
any of them. The reset driver itself cannot detect a write silently
ignored by the physical CRU.

With the patch, all five SMP tests passed, including the twelve
previously failing cases. A failed reset during preparation limits
the platform to CPU0. Later secondary requests then return ENXIO
without touching the mailbox. Failed release propagates EIO and a
missing handle returns ENODEV. A failed hotplug assertion now returns
zero from the kill callback. The successful four-core control still
published the entry and marker for CPUs 1–3. Neither this test nor the
separate CPU0-only boot runs code on a physical secondary core.

The rebuilt Android SD kernel retained the same config and DTB as
the unpatched control. The build reported the same unresolved BTF ID
warnings. In the 31,116,288-sector LVDS and PL330 simulation, wrong
capacity and wrong userdata UUID stopped before mounts. The accepted
card reached SELinux setup and second-stage init on CPU0, with all
backing sectors unchanged. The separate missing-init panic test stopped
for the full 16 seconds and the explicit panic=1 control rebooted.

### Rehearsing a CPU0-only SD boot

For the initial board experiment use the explicit isolation profile.
The existing 512 MiB and full-memory defaults remain unchanged. With
four possible CPUs, the ARM kernel still calls the Rockchip preparation
routine at both `maxcpus=1` and `maxcpus=4`. That routine asserts resets
for every secondary core detected through L2CTLR. The Unicorn test above
runs the linked maxcpus parser and smp_prepare_cpus with a four-core mask
and verifies that only zero bypasses the platform callback.

```sh
python3 -B polaroid/qemu_early.py "$SMP_BUILD" --boot-cpu-only \
    --full-stock "$STOCK_DTB" --rockchip-fixups --loader-fdt "$SD_SELECTOR" \
    --trust-gap --product "$PRODUCT" --tablet-system "$TABLET_RAW" \
    --stock-slot "$STOCK_BOOT" "$STOCK_RECOVERY" "$STOCK_PARM" --loader-args android
```

This temporary image keeps CPU0 at MPIDR 0xf00 and omits the other CPU
nodes, their performance monitor interrupt list and the SMP enable method.
The test requires exactly one `maxcpus=0` and one `nr_cpus=1` after ARM
loader relocation, then checks the argument to smp_prepare_cpus and the
CPU masks before executing init. The virtual monitor and dual mode use
different CPU descriptions and cannot be combined with this option.

With the 1 GiB layout, a simulated trust reservation and Android PARM,
the 11,042,816-byte slot reached Android second stage, mounted data and
started servicemanager and logd. The guest reported a prng_seeder timeout
without the virtual RNG. This check stops at early services. QEMU uses
different CPU IDs and a virtual storage controller. This leaves real SD
selection, boot CPU identity and recovery independent of eMMC unproven.

#### Checking the card before mounting data

Append `--qemu-sd-guard` to the CPU0-only command above. The harness
reuses the guarded ARM ramdisk from the virtual monitor test. With the
board DT there is no PL011 console, so it traces the ARM system calls
through QEMU's private debug socket. All five boots use disposable
overlays. The host exposes only a regular file as a virtual SD card.

| Input | Observed PID 1 behavior |
| --- | --- |
| Factory PARM and simulated normal eMMC driver state passed to the ARM loader | Unmounted proc and paused before sysfs |
| Valid XBC checksum with a one-bit change to the expected boot UUID | Unmounted proc and paused before sysfs |
| Unmodified ramdisk and a one-bit change to the GPT boot UUID | Unmounted proc and sysfs, then paused |
| Data partition shortened by one 512-byte sector, names, UUIDs and starts unchanged | Unmounted proc and sysfs, then paused |
| Original Android SD arguments, XBC and GPT | Unmounted both, executed /init.android with argv[0] set to /init, mounted metadata read-write and system read-only |

The trace checks read-only, nosuid, nodev and noexec flags and successful
unmounts. Rejected cases stop at the pause syscall while the debugger
watches for mount, execve and reboot. The eMMC case changes the entire
factory argument set, including the hardware name. The separate virtual
monitor test changes only the medium. Nothing in PID 1 protects against
writes by earlier firmware or supplies an independent recovery path.

### Measuring virtual display output during Android startup

Use a **separate disposable** Linux 7.3.9 export VM_SRC prepared like
MMU_SRC for the full Android kernel above, including the BPF and SLUB
changes. Keep the hardware export untouched. The test driver replaces
the default VKMS mode list with the panel's 39.6 MHz, 1152×616 total
timing and builds VKMS into the guest. The standard --android target
retains its loadable module and rejects this instrumented source.

```sh
set -e
(cd "$VM_SRC" && sha256sum -c - <<'SUMS'
b119750236b4df79027491676b77febac164a1faa1e03add7332f167921deacb  drivers/gpu/drm/vkms/vkms_crtc.c
3254b29d1bcb818943590d7d1bc3493c3b4eff1e2f30b78c9a0e851b23876913  drivers/gpu/drm/vkms/vkms_composer.c
eb59b02ca1b6cc1a083b058682cc2a9c68775f37124caa94ae6a1e65df657314  drivers/gpu/drm/vkms/vkms_connector.c
3f03f2d11a793ff4ef4d0b64262e69ce13a1d93bc365b7db33cc7761f07012a7  drivers/gpu/drm/vkms/vkms_drv.h
4ce37aecdea98794cdc5c855b59b6aa7764168b85d4e5f0ea9065db63e6d1007  drivers/gpu/drm/vkms/vkms_drv.c
SUMS
)
git -C "$VM_SRC" apply --unidiff-zero "$PWD/polaroid/kernel/mid4x10-vkms-test.patch"
polaroid/kernel/build-sd.sh --android-vm "$VM_SRC" "$VM_BUILD"
```

The VM patch also enables DRIVER_RENDER. Older instrumented exports lack
this change. Apply the full patch to a fresh VM_SRC. With a matching
AOSP ARM product, check the guest render node independently of scanout.

```sh
python3 -B polaroid/ram/bionic_smoke.py "$AOSP" "$VM_BUILD/arch/arm/boot/zImage" \
  --first-stage --product "$PRODUCT_OUT" --vkms-prime
```

The Bionic probe mirrors the kernel's sysfs registrations in its private
device directory. It creates a 1024×600 dumb buffer on card0, imports the
DMA-BUF on renderD128 and exports it again. It checks the shared inode and
all 2,457,600 bytes in both directions with synchronized mappings. This
exercises sharing on one virtual DRM device. Android service permissions,
hardware acceleration and physical GPU support require separate tests.

Use VM_BUILD with the disposable VM image in [image_boot.py](../image_boot.py).
Keep the console private. The diagnostic samples the first 16 active display
states, then up to 90 more at least 60 seconds apart per virtual display.
Each sample requires an active state that has not already been sampled.
A stationary display may therefore produce no late samples. Leave the kernel
CRC and writeback clients disabled. VKMS computes a CRC over all composed
rows and records whether the RGB values vary within the frame. Sampling
adds CPU work and affects timings. No pixel data is printed.

The separate ARM Bionic render test with the patched VKMS module produced
three nonuniform 1024×600 samples with two distinct CRCs. To check a full
Android observation run `python3 -B polaroid/check_graphics_boot.py "$CONSOLE" --frames`.
This requires two distinct nonuniform frame checksums after the graphics
HAL lookups and SurfaceFlinger's IComposer lookup. A static image, missing
samples or service restart cannot pass. Even a pass cannot establish
the content of the frames, a working launcher or physical LVDS output.
Use `--after-bootanim` to additionally require a single successful boot
animation exit and a nonuniform checksum not seen before that exit.
Do not infer a stopped display from the absence of later samples.

### RK3126 OP-TEE compile and link check only

Do not load or flash this ELF. The offline platform deliberately places
TZDRAM and shared memory **outside** the tablet's physical 1 GiB. One
LOAD segment has writable and executable flags. The test establishes
neither MMU permissions nor DDR isolation. There is no boot wrapper,
trusted loader handoff, client, KeyMint service or SMP implementation.

Use a trusted clean OP-TEE OS source tree at
`c2b0684fcd89929976a8726e6e3af922b48dd2c7`, GNU make, the OP-TEE host
build dependencies (including Python cryptography and pyelftools),
fdtget and ARM Linux GCC (tested with arm-linux-gnueabihf GCC 15.2).
Use a new private destination outside the checkout and source tree.
Keep both DTBs and the resulting files private.

```sh
bash polaroid/kernel/optee-link/build.sh "$OPTEE_OS" "$LINK_WORK"
python3 -B polaroid/kernel/optee-link/check.py "$LINK_WORK" "$BOARD_DTB" "$STOCK_DTB"
```

The build copies the upstream Rockchip interrupt and MPIDR sources into
a one-core Cortex-A7 platform with no UART, PSCI or secondary boot.
The checker compares the SD kernel DTB with the original MIDB147PCE51
DTB and checks the linked GIC constants, ARM entry point and segments.
CRU and GRF are reference addresses only. Both tested board DTBs agreed
on four CPU IDs, timer interrupts and controller addresses. The two
LOAD segments totalled 458900 bytes including BSS. Moving the GIC or
enabling UART2 on a scratch DTB failed the check. UART2 shares SD pins.
A physical port still needs a verified firmware entry contract, reserved
memory and protection against normal-world CPU and DMA access.

#### Compare the embedded KeyMint test application

Use the private output of the dual-core `build-virt-tee.sh --dual --boot-state`
build described in the Android notes. The optional third input to the
offline build is the stripped ARM32 test application from that directory.
It is diagnostic code with volatile keys. Keep the synthetic memory layout
and never load the resulting ELF on the tablet.

```sh
ta="$NEW_OUT/ta/46eee590-cc4b-4827-b273-64ca305b3ae2.stripped.elf"
bash polaroid/kernel/optee-link/build.sh "$OPTEE_OS" "$NEW_LINK_WORK" "$ta"
python3 -B polaroid/kernel/optee-link/check.py "$NEW_LINK_WORK" "$BOARD_DTB" "$STOCK_DTB" \
    --ta "$ta" --vm-core "$NEW_OUT/tee/core/tee.elf"
```

The check locates the UUID-specific compressed object within file-backed
LOAD bytes in each core. Both decompressed copies matched the 668908-byte
input. The board ELF now accounts for 819412 bytes including BSS versus
458900 without the application. An extra byte on the reference file, a
core without an early TA and a comparison against the same core all failed
as expected. This verifies linked contents only. It does not demonstrate
that the board can enter OP-TEE, launch the application or serve keystore2.

#### Single-core Rockchip monitor on a virtual interrupt controller

The separate `--virt-monitor` build uses the same Rockchip interrupt
and CPU index code and ARM32 monitor, with a QEMU virt GICv2 map and
an explicit nonsecure DDR range. Only run this variant in QEMU. The
default RK3126 ELF remains compile-only. Neither variant is flashable.

Use the same boot-state TA as above, ARM GNU binutils, QEMU system ARM,
fdtput and the Android [diskless client setup](../android/README.md)
including the virtual kernel and the earlyBootEnded HAL helper.
Use a fresh private directory for MONITOR_WORK.

```sh
bash polaroid/kernel/optee-link/build.sh --virt-monitor "$OPTEE_OS" "$MONITOR_WORK" "$ta"
python3 -B polaroid/ram/rockchip_monitor.py "$MONITOR_WORK" "$AOSP" "$PRODUCT" "$TEE_VIRT_KERNEL" "$TEE_EARLY_CLIENT"
python3 -B -m unittest discover -s polaroid -p test_rockchip_monitor.py
```

QEMU supplies 2 GiB to reach the synthetic firmware ranges. Linux sees
only 1 GiB at 0x40000000. No disks or network devices are attached.
The reset stub passes the nonsecure entry in LR. Before entering Linux,
the return stub checks the four OP-TEE API UID words, reserved memory
capability and cached 2 MiB shared area at 0xb1000000. Without DDR
registration these checks and driver initialization passed but the
Android client failed. Registering exactly the Linux range enabled
dynamic shared memory and the Bionic session succeeded.

Two fresh boots with the virtual build passed the Android 17 ARM32
device.pta session, four shared memory cases, KeyMint SOFTWARE response,
shared state after last close and Binder earlyBootEnded reconnect test.
The runner rejected the board build. Observation ends at the Linux
restart request. There is no PSCI reset implementation and a longer
run halted after the request. This does not test a whole Android image,
the physical GIC, monitor entry from stock firmware, memory protection,
persistent keys or reset on RK3126.

#### One GiB total with two Linux banks

Use a second fresh directory and the same inputs to exercise the virtual
monitor inside a single GiB of QEMU RAM. The runner reads the memory layout
from the build. The contiguous virtual build above remains supported.

```sh
bash polaroid/kernel/optee-link/build.sh --virt-split "$OPTEE_OS" "$SPLIT_WORK" "$ta"
python3 -B polaroid/ram/rockchip_monitor.py "$SPLIT_WORK" "$AOSP" "$PRODUCT" "$TEE_VIRT_KERNEL" "$TEE_EARLY_CLIENT"
```

This translates the [16 MiB gap experiment](../README.md) to virtual
RAM starting at 0x40000000. The first 132 MiB and last 876 MiB are
registered independently with OP-TEE and passed to Linux in the DT.
The runner omits mem=, moves the initrd to 0x4a000000 and checks both
Linux ranges and the 1032192 KiB total. The gap holds 14 MiB of
private firmware memory at 0x48400000 and 2 MiB of shared memory at
0x49200000. These addresses belong to QEMU only. A DT gap does not
enforce isolation.

Two virtual kernel builds passed the same Binder earlyBootEnded and
session checks with this layout. Negative tests reject a single bank,
duplicated banks, a one-page overlap at either end and the contiguous
1 GiB Linux total. This is a diskless client test. The RK3126 kernel
and loader still need a working secure firmware path.

#### RK3126 GIC addresses in the virtual secure monitor

The ordinary RK RAM monitor uses QEMU GIC addresses in secure code.
To use the board addresses in both worlds, build the single-core
variant with the same private diagnostic TA and a new output directory.

```sh
bash polaroid/kernel/optee-link/build.sh --virt-rkgic "$OPTEE_OS" "$GIC_WORK" "$ta"
arm-linux-gnueabihf-objdump -d --disassemble=boot_primary_init_intc "$GIC_WORK/out/core/tee.elf"
```

Use GIC_WORK in place of WORK in the
[DW shared monitor test](../README.md#designware-sd-with-test-keymint-and-jitter-reseeding)
with the patched QEMU, the LVDS render kernel and the
[LVDS options](../README.md#rockchip-drm-on-the-private-sd-image)
including `--dw-backlight`. The loader checks the virtual platform,
one core, secure PL011 and the address literals in the pager within
the bounds of boot_primary_init_intc from GNU nm. The GCC build loads
GICD 0x10139000 into r1 and GICC 0x1013a000 into r0. Each range is
4096 bytes in both the stock and SD trees. The aliases are active
for the four negative SD guests as well as the shared monitor.

Linux initialized OP-TEE 4.9 with dynamic shared memory. The diagnostic
TA confirmed earlyBootEnded and accepted MODULE_HASH. The vdc process
exited with status zero at 43.67 s of guest uptime. Zygote started at
97.18 s and SurfaceFlinger at 104.71 s. The composer associated the
PWM backlight with display 0 and SurfaceFlinger reported a 1024×600
LVDS panel. Observation stopped before the desktop. Both aliases still
point to the QEMU GIC. This does not establish physical interrupt
routing, secure RAM isolation, persistent keys or a tablet firmware
handoff. Never install this monitor or its test TA on hardware.

#### Android 17 keystore2 on the split virtual monitor

With the registry-enabled HAL helper, recovery policy directory and
matchpathcon on PATH as in the Android registry test, run:

```sh
python3 -B polaroid/ram/rockchip_monitor.py "$SPLIT_WORK" "$AOSP" "$PRODUCT" "$TEE_VIRT_KERNEL" "$NEW_HAL/libhal_check.so" --keystore-policy "$POLICY"
```

This mode builds a disposable GPT SD snapshot with a minimal system,
zRAM, Android init, servicemanager, the diagnostic KeyMint HAL, the
product keystore2 binary and a remote V6 probe. It checks the virtual
monitor handoff and Linux banks before checking service PIDs, SELinux
domains, VINTF lookups, client status and service lifetime through
shutdown. Both tested virtual kernels passed with 1 GiB total.
The UID 2000 client exited with status 0 and the original keystore2
process survived until init stopped it. This exercises the SOFTWARE
diagnostic with a fresh database. It does not activate the full APEX
stack, verify persistent keys or establish an RK3126 secure boot path.

#### Full Android product through the virtual Rockchip monitor

Rebuild with `--virt-split` in a fresh directory. This variant now routes
OP-TEE diagnostics to the QEMU secure PL011 at 0x09040000. The original
Rockchip GIC code remains in the build. The board ELF and contiguous
virtual variant do not enable this console. Neither uses the tablet UART.

Use the same boot-state application, registry-enabled HAL and product
as above. The full-image runner takes the split build directory instead
of a TF-A BIOS when `--split-monitor` is set. Use one Cortex-A7.

```sh
python3 -B polaroid/tee_image.py "$AOSP" "$PRODUCT" "$TEE_VIRT_KERNEL" "$SPLIT_WORK" "$NEW_HAL/libhal_check.so" --split-monitor --timeout 320
```

With a fresh SD snapshot the nonsecure stub verified the OP-TEE API,
Linux reported both banks and the secure console recorded SharedSecret,
earlyBootEnded and MODULE_HASH once each. The HAL, keystore2, Zygote
and SurfaceFlinger started once. The vdc process exited with status 0
and APEXd activated. This run ended at the SurfaceFlinger process launch,
before any display check. The guest still used a diagnostic HAL and a
virtual interrupt controller. There is no physical firmware entry test.

#### Android SD kernel with the OP-TEE client built in

The optional profile extends the VDPU lab build. Use the same Linux
export with the VDPU patch already applied and a new output directory.
There is no change to the default kernel or Denver.

```sh
polaroid/kernel/build-sd.sh --android-vdpu-tee-btf "$VDPU_SRC" "$TEE_SD_OUT"
export SD_DTB="$TEE_SD_OUT/rk3126-midb147pce51-sd.dtb" VIDEO_DTB="$TEE_SD_OUT/rk3126-midb147pce51-sd.dtb"
export VDPU_DTB="$TEE_SD_OUT/rk3126-midb147pce51-vdpu-lab.dtb"
STOCK_DTB="$STOCK_DTB" PYTHONPATH=polaroid python3 -B -m unittest test_sd_card test_video test_vdpu
python3 -B polaroid/ram/rockchip_monitor.py "$SPLIT_WORK" "$AOSP" "$PRODUCT" "$TEE_SD_OUT/arch/arm/boot/zImage" "$NEW_HAL/libhal_check.so" --keystore-policy "$POLICY"
```

The build checks the linked SMC driver and rejects an OP-TEE declaration
in either board DTB. Both DTBs matched the original VDPU build byte for
byte. The kernel configuration extracted from the new zImage matched
the build configuration. The compressed kernel grew from 8740600 to
8769888 bytes. The decompressor leaves 1519176 bytes before the assumed
initramfs. This does not check the actual DTB handoff.

With the virtual monitor DT, this same kernel passed the Android 17
keystore2 client test. The virtual machine supplies the monitor and
the OP-TEE node. Neither is supplied by the physical board profile.

The separate dual-core QEMU trial used the board DT, stock partition
offsets and the ARM bootloader argument builder with an Android-specific
scratch PARM record. With no monitor, 4096 pages stayed excluded at
0x68400000. Android mounted /data and started servicemanager and logd.
The run stopped there. prng_seeder timed out on /dev/hw_random.
This test does not demonstrate a working KeyMint or boot completion.

Separately, with the VM kernel and virtual monitor in 1 GiB, the full
scratch system with two regular BoringSSL init files passed all three
startup self-tests, odsign verification and the changing VKMS frame
check. system_server started at 369539 ms on one emulated core. This
timing is specific to the emulator.

#### Optional OP-TEE hardware random number client

[Rockchip's hardware RNG guide](https://nnewn2021.site1.hwcloudsite.cn/upload/Rockchip_Developer_Guide_Crypto_HWRNG_CN_2ie7.pdf#page=5)
lists RK3126 in the Crypto v1 group with TRNG support. In Rockchip's
4.4, 4.19, 5.10 and 6.1 device trees, the disabled direct-access
[RK3128 RNG node](https://github.com/rockchip-linux/kernel/blob/develop-6.1/arch/arm/boot/dts/rk3128.dtsi#L46-L56)
is absent from [RK3126](https://github.com/rockchip-linux/kernel/blob/develop-6.1/arch/arm/boot/dts/rk3126.dtsi#L41-L53)
and their common include. RK3126 enables OP-TEE. This is insufficient
evidence for mapping the RK3128 registers or assuming a secure RNG
provider on this tablet. The stock Android shell reported no
/dev/hw_random, /dev/tee0, /dev/teepriv0, /sys/bus/tee or
/proc/device-tree/firmware/optee.

Use a separate output directory for the Linux client experiment.

```sh
polaroid/kernel/build-sd.sh --android-vdpu-tee-rng-btf "$VDPU_SRC" "$RNG_SD_OUT"
polaroid/kernel/check-rk312x.sh linked "$RNG_SD_OUT"
PYTHONPATH=polaroid python3 -B -m unittest test_rk312x.Rk312xTest test_qemu_early.InitTest
```

The only newly enabled kernel options are HW_RANDOM and HW_RANDOM_OPTEE.
Both board DTBs were byte-identical to the ordinary TEE profile. The
ARM zImage measured 8778392 bytes, with 1510160 bytes of decompression
margin before the assumed ramdisk. The guarded SD boot image occupied
11042816 of 12582912 bytes in a private card simulation.

The driver needs the secure OS to enumerate the hardware RNG pseudo-TA
and provide its rate and quality. Linux registers the hwrng character
device even without a provider. Its presence does not establish a
successful read. The OP-TEE source requires a hardware implementation
for this TA. The virtual monitor's software generator is unsuitable.
Keep the board firmware node absent until a verified secure handoff
and real source are available. Confirm provider registration and
successful Android seeder initialization on hardware before relying on it.

In the negative trial with neither a secure monitor nor virtio-rng,
the same Android image progressed from an open timeout on the previous
kernel to a conditioner initialization timeout on the new one. The
service uses the default /dev/hw_random path. The guest completed eight
early mounts and reached servicemanager and logd. Repeated keystore2
SIGABRT still stopped the run. Both seeder timeout messages now fail
the virtual RNG check.

#### CPU jitter timing on the physical RK3126

This separate stock Android 5.1.1 diagnostic estimates startup cost for a
candidate supplementary source. It never writes to the RNG, passes data to
the seeder, or prints sample values. The Android 17 service remains unchanged.
Build against a clean [Jitterentropy 3.7.0 checkout](https://github.com/smuellerDD/jitterentropy-library/tree/e783cf1c450bce4d72f95c9f9c84546a6094976a)
outside the project, using the API 22 sysroot from the Android build.

```sh
git clone --branch v3.7.0 --depth 1 https://github.com/smuellerDD/jitterentropy-library.git "$lab/jent"
polaroid/ram/build-stock-jitter.sh "$AOSP" "$AOSP/out-mid4x10" "$lab/jent" "$lab/jent-probes"
PYTHONPATH=polaroid python3 -B -m unittest test_stock_jitter test_seeder
```

The build pins the revision and checks the AOSP conditioner input length.
Both ARMv7 PIEs use OSR 3, JENT_FORCE_FIPS, no internal timer thread,
mandatory memory locking and a 12 s process alarm. Each requests 192 bytes
twice and clears each buffer before continuing. This approximates the input
sizes of initial conditioning and a later reseed. It does not execute either
operation. The host test injects a short first read and a second read error.

The physical runs used UID 2000 and a unique directory on /dev tmpfs.
Both executables matched their host copies on readback and were removed.
The old linker warned about DT_FLAGS_1 and version tags. The default
stock_jitter failed at mlock(262144) with errno 12, library EMEM and
exit 2. The shell's locked-memory limit was 65536 bytes. No limits changed.
An earlier eight-read experiment hit the alarm. The final stock_jitter_small
uses JENT_MAX_MEMSIZE_32kB. Three fresh processes exited zero.

| Run | Initialization (ms) | First 192 bytes (ms) | Second 192 bytes (ms) |
| --- | ---: | ---: | ---: |
| 1 | 984 | 1488 | 1472 |
| 2 | 930 | 1482 | 1487 |
| 3 | 874 | 1510 | 1544 |

These timings are for a running stock OS. They do not measure entropy
quality, prove compliance, or establish startup behavior on the new kernel.
Keep the diagnostic out of the system image. Before considering integration,
evaluate the target timer and source under early boot conditions and verify
the actual memory budget and health checks on the target kernel.

#### Android 17 seeder input and reseed boundaries

Using the same clean library checkout as above, run a diskless guest
with the ARM product and the SD kernel. No tablet, SD file, hardware
RNG module, virtual Crypto device or virtio RNG is required.

```sh
python3 -B polaroid/ram/jitter_smoke.py "$AOSP" "$PROD" \
    "$RNG_SD_OUT/arch/arm/boot/zImage" "$lab/jent"
PYTHONPATH=polaroid python3 -B -m unittest test_stock_jitter test_seeder
```

The test launches the unchanged product prng_seeder with a temporary
FIFO passed via --source and the board retry arguments. Both the ARM
Bionic producer and service run as UID 1092 with a 64 KiB memory lock
limit. The guest uses one virtual Cortex-A7 and 1 GiB RAM. Its test
init provides the listening socket. The production init files and
/dev/hw_random are unchanged.

Two checked Linux 7.3.9 trials each served 512 connections. Each client
received 496 bytes followed by EOF. The probe cleared the buffers in
guest memory. At connections 1, 257 and 513 the FIFO drained 191 bytes
and the client remained pending for the 250 ms observation. Providing
byte 192 allowed the first two batches to proceed. Closing the FIFO
instead on the third batch caused an early EOF during reseeding.
The service exited with status 255 without serving client 513.

An open FIFO can block inside a read even with a configured open retry
timeout. This diagnostic bounds the guest run on the host. It does
not install a FIFO provider or test Android init recovery, SELinux
policy, entropy quality or target boot timing. Keep the hardware
provider requirement open.

#### Rockchip Crypto v1 error paths in guest RAM

The 3.10.104 [RK3126 include](https://github.com/rockchip-linux/kernel/blob/6c04d006ae881944d32c19e68b992d0bd5ab4fde/arch/arm/boot/dts/rk3126.dtsi#L1-L39)
inherits a [disabled RK312x Crypto engine](https://github.com/rockchip-linux/kernel/blob/6c04d006ae881944d32c19e68b992d0bd5ab4fde/arch/arm/boot/dts/rk312x.dtsi#L538-L546).
The vendor [driver match table](https://github.com/rockchip-linux/kernel/blob/6c04d006ae881944d32c19e68b992d0bd5ab4fde/drivers/crypto/rockchip/rk_crypto.c#L1616-L1621)
uses different names. The driver has no HWRNG registration. The stock
tablet DTB contains Crypto clock definitions and a QoS child called
crypto, but no matching engine node. Keep direct access disabled.

For an isolated test, use a complete 7.3.9 ARM build with runtime PM,
modules and VIRTIO_MMIO. Run build-virt-rng.sh once in that build.
The test supports HW_RANDOM built in with HW_RANDOM_VIRTIO unset,
or HW_RANDOM unset with an external rng-core. Keep the vendor source
and build directory outside the checkout.

```sh
rev=77168c8d5ab82399f65a80e9f807b50ba37cf483
curl -fsSL "https://raw.githubusercontent.com/rockchip-linux/kernel/$rev/drivers/char/hw_random/rockchip-rng.c" \
    -o "$PRIVATE_WORK/rockchip-rng.c"
python3 -B polaroid/ram/seeder_smoke.py "$AOSP" "$PROD" \
    "$VM_BUILD/arch/arm/boot/zImage" "$VM_BUILD/virt-rng/virtio-rng.ko" \
    --rockchip-faults "$VM_BUILD" "$PRIVATE_WORK/rockchip-rng.c"
```

The runner checks the source digest and builds the read callbacks
without a platform probe or provider registration. The guest uses a
RAM array and a temporary root device. Runtime PM refusal returned
-EACCES without changing any register. Three stalled starts each
returned -ETIMEDOUT with the stop mask written. All four calls left
the output buffer and PM reference count unchanged. A private control
omitting the PM reference release on failure was rejected. The guest
checked ENODEV both before and after the module ran. Only the later
virtio transport served the Android clients. These observations cover
driver errors, not physical clocks, secure ownership or entropy quality.

#### Android seeder through virtual Crypto v1

Append `--crypto-v1-qemu "$IRQ_QEMU"` to the preceding
`seeder_smoke.py --rockchip-faults` invocation. Rebuild QEMU using
the [private IRQ build](../README.md#check-irq-delivery-with-the-board-dtb).
The original virtio module argument still identifies the matching kernel
build. This variant omits the virtio RNG device and transport module.
For an external RNG core, retain its Module.symvers for modpost.

The fault probe still runs first without registering a provider.
A second, VM-only module uses the pinned read callbacks, a temporary
root device and an active runtime PM reference. It requires dummy-virt
and the virtual address in /chosen before mapping the test window.
It checks the model signature before registering an hwrng. An unpatched
QEMU returned ENODEV at module load without a guest fault. The model
accepts the oscillator setting, a masked start, eight ordered data reads
and a masked stop. QEMU supplies the bytes. The synthetic window at
0x0b000000 has no relationship to a physical Crypto engine address.

The ARM guest with an external RNG core rejected both missing-provider
trials. With the module loaded 1.2 s late and again with it already
present, the kernel recorded three 64-byte reads per prng_seeder
initialization under UID 1092. Each socket client received 496 bytes
and EOF. The probe checks counts and order without logging samples.
This covers the software read path only. Physical clocks, reset, secure
ownership and entropy quality remain unverified.

#### Virtual monitor at RK3126 RAM addresses

The optional single-core `--virt-rkram` profile combines the SD kernel
above with the address range from the board simulation. Build the
monitor in a separate private directory. Use the existing boot-state TA,
test HAL and SELinux policy from the split monitor test.

```sh
bash polaroid/kernel/optee-link/build.sh --virt-rkram "$OPTEE_OS" "$RKRAM_WORK" "$ta"
kernel="$TEE_SD_OUT/arch/arm/boot/zImage"
python3 -B polaroid/ram/rockchip_monitor.py "$RKRAM_WORK" "$AOSP" "$PRODUCT" "$kernel" "$NEW_HAL/libhal_check.so" --keystore-policy "$POLICY"
python3 -B polaroid/tee_image.py "$AOSP" "$PRODUCT" "$kernel" "$RKRAM_WORK" "$NEW_HAL/libhal_check.so" --split-monitor --timeout 520
```

For two or four Cortex-A7 CPUs in the relocated SD slot only, build
a matching monitor with the same TA and a fresh work directory per build.

```sh
bash polaroid/kernel/optee-link/build.sh --virt-rkram-dual "$OPTEE_OS" "$RKRAM_DUAL" "$ta"
bash polaroid/kernel/optee-link/build.sh --virt-rkram-quad "$OPTEE_OS" "$RKRAM_QUAD" "$ta"
```

Use the matching directory with `qemu_early.py --qemu-monitor` and
either `--qemu-dual` or `--qemu-quad`
as described in the [SD slot test](../README.md#android-slot-with-a-virtual-op-tee-monitor).
Each secondary waits at reset on its own word in QEMU secure RAM.
CPU1 retains offset zero at 0x0e000000. CPU2 and CPU3 use offsets 4
and 8. The quad profile needs the matching updated stub. OP-TEE receives the
Linux PSCI CPU_ON call via SMC, sets the secondary entry and context,
then releases just the requested CPU. This one-shot protocol supports neither hotplug nor
the physical Rockchip power controller. Never use this stub or build
on a tablet. The original single-core profile does not use this address.

QEMU virt starts RAM at 0x40000000. Of the 1536 MiB allocated, the
lower 512 MiB are absent from both Linux and OP-TEE memory maps. The
remaining 1 GiB is divided as follows.

| Range (inclusive) | Use |
| --- | --- |
| 0x60000000–0x683fffff | First Linux bank |
| 0x68400000–0x691fffff | Test OP-TEE private memory |
| 0x69200000–0x693fffff | Shared memory |
| 0x69400000–0x9fffffff | Second Linux bank |

The test requires the complete Linux build tree. Before launch it
checks decompression bounds for the header entry at 0x60408000. The
nonsecure stub is at 0x63000000, beyond the checked workspace. The
virtual DTB at 0x65600000 and initramfs at 0x65bf0000 use the addresses
observed after running the stock loader code in simulation. The monitor
returns directly to the stub. This run does not execute the stock loader.

Linux reported both expected banks and 1032192 KiB total. The SD
client successfully contacted Android 17 keystore2 under SELinux.
The full product snapshot with regular BoringSSL init files also
passed vdc earlyBootEnded, APEX activation and the Zygote and
SurfaceFlinger process checks. The SD kernel has no virtio RNG driver.
prng_seeder reported a timeout opening /dev/hw_random and hung. A
read-only check of the stock OS found neither /dev/hw_random nor
/sys/class/misc/hw_random. This does not establish whether the SoC
has a usable entropy source. The virtual GIC, console, SD controller
and diagnostic KeyMint remain test components. The reserved gap is
hypothetical. No physical isolation, firmware entry, panel output or
persistent key storage was tested.
