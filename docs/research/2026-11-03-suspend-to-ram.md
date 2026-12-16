# Suspend-to-RAM on the TAQ-102 under mainline 7.3.0-rc2

Research date: 2026-11-03. Host-side only: nothing here has been run on the
tablet. Upstream sources were read from `torvalds/linux` master on that date;
board facts come from this repository's DTS, config fragment and evidence.

## Conclusion

Read from the sources, mainline offers this board **suspend-to-idle (s2idle)
only**; the tablet has not confirmed it yet. A real suspend-to-RAM (SoC logic
powered down, DDR in self-refresh) needs new kernel code, or firmware support
that is not known to exist here:

1. **No Rockchip platform suspend for RK3126/RK3128.**
   `arch/arm/mach-rockchip/pm.c` registers `platform_suspend_ops` only for
   `rockchip,rk3288-pmu` (its `rockchip_pmu_of_device_ids` table has that one
   entry). The RK3128 is not even in `rockchip_board_dt_compat` in
   `arch/arm/mach-rockchip/rockchip.c` (rk2928, rk3066a/b, rk3188, rk3228,
   rk3288, rv1108), so this board boots as the generic DT machine and
   `rockchip_suspend_init()` never runs.
2. **The kernel does not use PSCI SYSTEM_SUSPEND.** `drivers/firmware/psci/psci.c` sets
   `psci_suspend_ops` only from `psci_probe()` when the firmware reports
   major version >= 1 and `PSCI_FEATURES(SYSTEM_SUSPEND)` is not
   `NOT_SUPPORTED`. Our board DTS declares `compatible = "arm,psci"` (v0.1,
   CPU_ON and CPU_OFF only, `kernel/mainline/rk3126-taq102.dts`), which takes
   `psci_0_1_init` and never probes. The firmware answers PSCI_VERSION with
   `0xffffffff` (`PSCIv65535.65535` in both the stock 4.4.103 and our dmesg).
   That is the `NOT_SUPPORTED` value read as a version, so mainline would not go
   on to ask about SYSTEM_SUSPEND. It does not show what the firmware would do
   with a SYSTEM_SUSPEND call: PSCI 0.1 has no PSCI_VERSION, and nobody has made
   the call, so support is unknown. The `arm,psci-1.0` node that would
   make the kernel ask was tried on 2026-11-03 and broke `reboot-loader`
   (PSCI became the restart handler), so it is not coming back for this.
3. **No CPU idle states.** `CONFIG_ARM_PSCI_CPUIDLE=y` comes with
   `multi_v7_defconfig`, but the DTS declares neither `idle-states` nor
   `cpu_suspend`, so idle CPUs only execute WFI.

What `/sys/power/state` should therefore show is `freeze mem`
(`kernel/power/suspend.c:pm_states_init()` always lists both), and with no
`suspend_ops` registered, `mem_sleep_current` stays at `PM_SUSPEND_TO_IDLE`:
writing `mem` performs s2idle, exactly like `freeze`. `CONFIG_SUSPEND` is on by
default (`ARCH_SUSPEND_POSSIBLE` on ARMv7) and our fragment does not turn it
off. `CONFIG_PM_DEBUG` is not in `multi_v7_defconfig`, so `/sys/power/pm_test`
does not exist on today's kernel.

## What s2idle would and would not save

s2idle freezes userspace, runs every driver's system-suspend callback and parks
the CPUs in WFI. The firmware is never called, so the "a failed attempt hangs
the board" risk is about drivers failing to resume, not about the trust
firmware. It does not lower the SoC clocks or voltages: the CPU, DDR controller
and PLLs keep their running rates. Compared with today's sleep (backlight off,
CRTC off, touch suspended through the fb-blank path), the extra saving would be
what the remaining devices drop on system suspend: the RTL8723CS (if rtw88's
SDIO suspend is used rather than a full power-off), the USB gadget/PHY and
whatever the four cores' idle work costs at 600 MHz. That is probably tens of
mA, not hundreds, and it is unmeasured.

Known risks for a first attempt, each from this tree's own history:

- **rtw88 on SDIO.** The 8703b card-disable path was defective until patch
  0018, and `trans_cardemu_to_carddis_8703b` still never requests SDIO suspend
  (TODO, Kernel and drivers). A resume that leaves the WLAN MAC asleep loses the
  network, which is also the only way in besides the USB console.
- **USB gadget console.** `ttyGS0` disappears while suspended; the host side
  sees a disconnect, and mainline `u_serial` already warns in `gs_close()` when
  the host vanishes (TODO, Infrastructure).
- **Wake sources.** `rk805-pwrkey` calls `device_init_wakeup(dev, true)`, so
  the power key should wake s2idle. Accelerometer pickup does not (it is
  polled by userspace, which is frozen). The RK816 RTC (`CONFIG_RTC_DRV_RK808=y`)
  gives a timed wake for tests, if its alarm interrupt is wired as a wakeup;
  that is unverified.
- **Display and touch.** The VOP/LVDS and the GSL3673 (patch 0006 clears slots
  on suspend) have only been exercised through runtime blanking, never system
  suspend.

## Real deep suspend: what it would take

Either a firmware that implements PSCI 1.0 SYSTEM_SUSPEND (the vendor trust
blob does not even answer PSCI_VERSION, so mainline will not use it; whether it
would honour a raw SYSTEM_SUSPEND call is not established; replacing it is out of scope for an appliance that has
to be ready for events), or an RK3128 entry in `mach-rockchip/pm.c`: PMU power
mode programming, DDR self-refresh from SRAM and a resume trampoline, modelled
on the RK3288 code but against registers the trust firmware may own. Firmware
ownership was suspected when the `rockchip,rk3036-smp` image hung the board on
2026-11-02, but that is unverified: the image turned out to carry a truncated
zImage, so it never tested SMP, and the untruncated `rk3036-smp` trial image
has not been flashed (TODO, Mainline). That is a kernel port of its own,
with a real chance of a board that does not come back, and the vendor 4.4
tree's RK312x suspend code would have to be read first to see which side owns
those registers.

## Smallest on-device test (needs the owner)

Do this only when the tablet can be spared. Nothing below runs at boot, so a
failed resume should cost the running session and end with a power cycle, but
that is an expectation, not a guarantee. After v103 (2026-11-04, see
`docs/journal.md`) the tablet did not come back from a plain reboot, and a power
cycle and two tries at the two-button loader entry brought up nothing on USB.
Check first that the known-good image boots and that loader mode can be
reached. A power
cycle destroys the evidence, though: ramoops lives in RAM, and holding power
until the PMIC drops the rails clears it (`kernel/mainline/README.md`). It did
not survive the power cycle after the v54 white screen (`TODO_LOG.md`,
2026-09-08), and pstore was empty after the 2026-11-03 power cycle (`TODO.md`,
Mainline), so anything not already saved over ssh is lost.

1. Over ssh, confirm the starting point: `cat /sys/power/state
   /sys/power/mem_sleep` (expect `freeze mem` and `[s2idle]`) and
   `cat /sys/class/rtc/rtc0/name`.
2. With the USB ammeter in line and the backlight already off, note the
   current, then arm the RTC and freeze only if every check passes. Writing
   `+30` to `wakealarm` fails with `EBUSY` when an alarm is already enabled
   (`wakealarm_store()` in upstream `drivers/rtc/sysfs.c`), so clear it first
   with `0`, read it back (an enabled alarm reads as a non-empty epoch), and
   require the RTC device to be a wakeup source:

   ```sh
   r=/sys/class/rtc/rtc0
   echo 0 > $r/wakealarm &&
   echo +30 > $r/wakealarm &&
   a=$(cat $r/wakealarm) && [ -n "$a" ] &&
   [ "$a" -gt "$(cat $r/since_epoch)" ] &&
   [ "$(cat $r/device/power/wakeup)" = enabled ] &&
   echo freeze > /sys/power/state || echo 'not frozen: RTC wake not armed'
   ```

   If the last line prints, do not freeze; the power key is then the only
   wake source and that is a different test. Note the current while frozen.
3. After wake (RTC, else the power key), save `dmesg` and check Wi-Fi, touch
   and display. If it does not come back within a minute, power-cycle, knowing
   that the frozen session's log is lost with it (see above): nothing from it
   survives in ramoops. Pull `dmesg` off the board over ssh before step 2 so
   at least the lead-up is kept.
4. Only if steps 2-3 show a worthwhile saving and a clean resume, wire s2idle
   into the launcher's sleep and give it a TODO of its own.
