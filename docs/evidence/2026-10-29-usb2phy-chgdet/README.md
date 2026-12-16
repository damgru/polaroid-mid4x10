# Trace, 2026-10-29: why the usb2phy publishes no cable at all

This continues the open item from `docs/evidence/2026-09-10-charging/README.md`.
On mainline the OTG port's extcon reads every cable as zero with VBUS present
and the gadget enumerated. This page is a host-side trace of the code and of
existing evidence. Nothing here was run on the tablet, and the trace does not
yet say which cause applies. It narrows the causes to a short list and gives
the read-only device steps that tell them apart.

## Sources read

- `drivers/phy/rockchip/phy-rockchip-inno-usb2.c`, `drivers/usb/dwc2/platform.c`,
  `drivers/usb/dwc2/gadget.c` and `drivers/usb/common/common.c` from the
  torvalds master branch on 2026-10-29, whose top Makefile reads 7.3.0. The
  tablet runs 7.3.0-rc2. The PHY driver's only later commit (2026-10-03,
  "Make sure clk_init_data is fully initialized") changes clock setup and does
  not touch detection. dwc2's platform code last changed in 2025. The build VM
  tree at `/work/linux-mainline` was not available to confirm this byte for
  byte.
- `arch/arm/boot/dts/rockchip/rk3128.dtsi` from the same tree, and this
  repository's `kernel/mainline/rk3126-taq102.dts`.
- The vendor-kernel snapshots in `docs/evidence/2026-09-03/`.

## The vendor kernel detects a charger on this board

Both vendor kernels in the 2026-09-03 snapshots ran BC1.2 detection to the end
on this hardware:

    [    2.713709] phy phy-20008000.syscon:usb2-phy@17c.0: Failed to get VBUS supply regulator
    [    3.270584] phy phy-20008000.syscon:usb2-phy@17c.0: charger = USB_CDP_CHARGER
    [    3.422679] rk816-bat: receive extcon notifier event: CDP1.5A...

(`snapshot-ours-4.4.167/dmesg:171,320,400`; the stock 4.4.103 dmesg has the same
lines at 159, 313 and 397.) Those snapshots do not record which host or port
the tablet was plugged into, so "CDP" is not yet tied to a known source.
Still, the D+/D- comparators, the GRF status bits and the VBUS-valid signal
did produce a classification on this board. So the all-zero state on mainline
should not be blamed on a hardware signal until the checks below rule out the
software causes. The vendor rk816 driver then dropped to "NONE DC, input=450"
four milliseconds later. That is a separate vendor bug and does not affect
this trace.

## What mainline does, step by step

The RK3128 configuration (`rk3128_phy_cfgs`) provides every field detection
needs. GRF base 0x20008000 is confirmed by the extcon name
`20008000.syscon:usb2phy@17c`:

| field | GRF offset, bits | absolute |
| --- | --- | --- |
| `utmi_bvalid` | 0x014c bit 5 | 0x2000814c |
| `utmi_id` | 0x014c bit 8 | 0x2000814c |
| `phy_sus` / `opmode` | 0x017c bits 8:0 / 3:0 | 0x2000817c |
| `idp_sink_en` .. `vdm_src_en` | 0x0184 bits 7..12 | 0x20008184 |
| `dcp_det`, `cp_det`, `dp_det` | 0x02c0 bits 5, 6, 7 | 0x200082c0 |

1. At PHY probe, `rockchip_usb2phy_otg_port_init` takes the mode from the
   controller that references the PHY (`of_usb_get_dr_mode_by_phy`). Here that
   is `usb_otg`, `dr_mode = "peripheral"`. Only in this mode does it set up the
   detection work, the otg state machine and the `otg-bvalid`/`otg-id` IRQs.
2. Nothing runs until the controller calls `phy_init`.
   `rockchip_usb2phy_init` enables the bvalid and id interrupts and schedules
   `otg_sm_work` at `OTG_SCHEDULE_DELAY * 3` = 6 s.
3. In peripheral mode dwc2 calls `phy_init` at probe and `phy_exit` at the
   end of probe (`platform.c:613-614`, "Gadget code manages lowlevel hw on its
   own"). It calls `phy_init` again in `dwc2_hsotg_udc_start` and `phy_exit`
   in `udc_stop` (`gadget.c:4628, 4699`). The probe-time `phy_exit` cancels the
   first schedule before it fires. The built-in `g_serial`
   (`CONFIG_USB_G_SERIAL=y`) then binds through `usb_add_gadget_udc`
   (`platform.c:620`), and its `udc_start` schedules the run that counts. The
   configfs bind in `init` fails on mainline ("NO gadget" in every mainline
   console log), so it adds no start/stop cycle.
4. `otg_sm_work` reads `utmi_bvalid`. If it is 1 and no detection has run, it
   queues `rockchip_chg_detect_work` and returns. DCD, primary and secondary
   detection then take 0.1-0.7 s. **Every finished pass sets SDP, CDP or DCP.**
   No branch ends in "nothing" (`phy-rockchip-inno-usb2.c:826-918`).
5. Detection calls `otg_sm_work` again. It publishes the cable only when
   `rport->vbus_attached` differs from the bvalid it just read
   (`:748-759`). It also publishes `EXTCON_USB` alongside SDP only.

So, if the running kernel matches this source, the extcon stays all zero only
when no state-machine run has published. These are hypotheses for how that can
happen. None has been observed on the tablet:

- **A. `utmi_bvalid` reads 0 every time `otg_sm_work` runs.** Then the code
  takes the "no VBUS" branch, detection never starts and no cable is set. The
  extcon cannot tell this apart from an unplugged cable.
- **A2. The register read fails.** The driver reads the GRF through regmap.
  `property_enabled` returns false when the read fails, which the state machine
  cannot tell from a 0 bit, so it looks like A from outside. A `devmem` read of
  the same address bypasses that path and may still show the bit set.
- **B. The latch race.** If `otg_sm_work` runs while `chg_state` is between
  UNDEFINED and DETECTED, the inner `switch` reaches `default: break`. The code
  then sets `rport->vbus_attached = true` with `notify_charger` false, so the
  plug edge is consumed and nothing is published. When detection finishes,
  `vbus_attached` already equals bvalid, and the real result is never
  published. Two ways in:
  - B1. `phy_exit` (`cancel_delayed_work_sync` on `chg_work`) runs during
    detection. Nothing resets `chg_state`: only the unplug branches and probe
    write UNDEFINED (`:744, :764, :1391`). The next `phy_init` then strands the
    port in the intermediate state for as long as VBUS stays up. This is
    reachable whenever the gadget is unbound or rebound, or dwc2 suspends,
    inside the detection window. It is not on the normal boot path traced in
    step 3.
  - B2. `otg_sm_work` is re-entered during detection by the bvalid IRQ thread
    (`rockchip_usb2phy_bvalid_irq` calls it directly, with no lock against the
    workqueue copy). This happens if bvalid toggles within the window, for
    example a cable inserted close to the 6 s point.
  Reading the code, this looks like a defect in the driver whether or not it
  caused the 2026-09-10 state.
- **C. Detection never armed.** The mode resolves to host or unknown, so
  `otg_port_init` sets up no work and no IRQs. The gadget still works because
  it does not need them. The DTS makes this unlikely, but one line of
  `/proc/interrupts` rules it out.

The trace also shows two more behaviours. They are not candidates, because
each still ends in a published cable, but they matter for what a fixed driver
would report:

- On mainline, detection runs 6 s after `udc_start`, with the gadget's D+
  pull-up and the high-speed link already up. `opmode` is set to non-driving
  only `if (!vbus_attach)`, and detection only starts with VBUS present, so it
  never takes effect here. The vendor kernel classified at 3.27 s, before dwc2
  had registered a gadget. A wrong class (for example a DCP seen as SDP) is
  therefore possible after a fix and needs its own check.
- An extcon reading taken within about 7 s of the gadget binding is probably
  zero: the scheduled run waits 6 s and detection takes up to 0.7 s. It is not
  certain, because a bvalid edge runs `otg_sm_work` from the IRQ thread at once,
  without that wait.

## Device procedure that separates A, B and C (read-only, owner present)

These steps change nothing. They need only SSH and two known sources: a
computer port (SDP) and a wall adapter (DCP). They do not involve flashing,
the BCB or a reboot. `devmem` is the same BusyBox applet `panel-trap` uses.

```sh
grep usb2phy /proc/interrupts
for r in 0x2000814c 0x2000817c 0x20008184 0x200082c0; do echo "$r $(devmem $r 32)"; done
for c in /sys/class/extcon/extcon0/cable.*; do echo "$(cat $c/name)=$(cat $c/state)"; done
cat /sys/class/power_supply/usb/online /sys/class/power_supply/usb/input_current_limit
```

Run this once with the cable as it is now, then again 15 s after each replug
into the known SDP and the known DCP.

| observation | points to |
| --- | --- |
| no `rockchip_usb2phy_bvalid` line | C: mode not resolved, detection never armed |
| bvalid IRQ present, 0x2000814c bit 5 = 0 with VBUS in | A: look at the VBUS-valid path (PHY power, GRF, board) |
| bit 5 = 1, any of 0x20008184 bits 7-12 set at rest | B1: detection may have been cut off with its current sources left on |
| bit 5 = 1, bits 7-12 clear, extcon all zero | A2, B2, or a publish lost some other way: replug and compare |
| replug publishes SDP/DCP correctly | boot or rebind timing rather than detection itself |

These registers are a snapshot of the hardware. They do not show `chg_state`,
`vbus_attached` or which thread ran, so they narrow the list and do not name the
cause. That takes the driver's own trace:

1. Build with `CONFIG_DYNAMIC_DEBUG=y` (not set in `taq102-mainline.config`).
   The option only makes the driver's `dev_dbg` lines available. Each one stays
   silent until it is switched on.
2. Switch them on before the gadget binds, from the kernel command line, since
   the run that counts happens about 6 s after boot:
   `phy_rockchip_inno_usb2.dyndbg=+pt`. For a replug test on a running system:

   ```sh
   mount -t debugfs none /sys/kernel/debug 2>/dev/null
   echo 'file phy-rockchip-inno-usb2.c +pt' > /sys/kernel/debug/dynamic_debug/control
   ```

3. Check that they are on before trusting a silent log. Every line this prints
   must end its flags in `=pt`, and there must be at least one:

   ```sh
   grep phy-rockchip-inno-usb2 /sys/kernel/debug/dynamic_debug/control
   ```

4. Repeat the replugs and save `dmesg`. `chg detection work state = %d` and
   `charger = %s` then give the order of states, with the thread that ran each.

## What a fix would look like (not done)

For B, reset `chg_state` and `vbus_attached` in `rockchip_usb2phy_exit`, after
the work is cancelled. Also, in `otg_sm_work`, latch `vbus_attached` only when
the result is published, not while detection is in flight. That is a small
upstreamable patch, but it should not be written before the driver's trace on
the tablet, with a known SDP and a known DCP, shows that B is the cause.
