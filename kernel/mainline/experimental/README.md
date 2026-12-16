# Experimental patches, not applied

Nothing here is part of the build, and nothing here has run on the tablet.

## `rk816-regulators.patch`

Describes the RK816 regulators in the board DTS, gives lima `vdd_logic` as
`mali-supply`, and restores the GPU operating points up to 480 MHz. Made
against 593686e and built once as a DTB on 2026-11-02; the schema check
output is inside the patch.

Do not apply it whole. v103 combined the RK816 rails, CPU scaling and GPU
devfreq and left the tablet unresponsive (`docs/journal.md`). Since then
`main` runs PSCI v0.1 with the GPU fixed at 297 MHz. Before testing:

1. Have a recovery path ready: the tablet may not boot.
2. Rebase onto the current DTS and regenerate patch 0017 from it.
3. Enable the rails alone, with the GPU clock still fixed, and check voltage and
   repeated reboots.
4. Only then add devfreq, and hold a sustained GPU load.

## CCK packet detection for the RTL8703B (2026-11-10)

`0020` and `0021`, in this folder so that nothing applies them with the numbered
series, give the 8703b the dynamic CCK packet-detection threshold it
had no hook for. They are compiled, compared with the vendor policy and run
under KUnit against fake registers, but **they have never run on a tablet**,
and they are not submitted upstream.

`0020` adds an optional `cck_pd_lv` chip op, because the generic
`rtw_phy_cck_pd_lv()` decides from IGI and fixed thresholds across five levels,
which is not this chip's RSSI-tiered policy. `0021` implements the op and
`cck_pd_set` with the
policy of `odm_cck_packet_detection_thresh()` in the vendor `rtl8723cs` driver.
The sibling's tables are not copied. Register `0xa0a` takes one of three
values, and the BB table already leaves it at `0x83`, which is level 1:

| State | RSSI | CCK false-alarm average | `0xa0a` |
|---|---|---|---|
| Associated | above 35 | any | `0xcd` |
| Associated | 21 to 35 | above 480 | `0xcd` |
| Associated | 21 to 35 | below 256 | `0x83` |
| Associated | 21 to 35 | 256 to 480 | unchanged |
| Associated | 8 to 20 | any | `0x83` |
| Associated | 7 or less | any | `0x40` |
| Not associated | any | above 1024 | `0x83` |
| Not associated | any | below 512 | `0x40` |
| Not associated | any | 512 to 1024 | unchanged |

The average is `(3 * average + sample) >> 2`. It starts at 0, as in the
vendor's zeroed adapter, and after a write it restarts from the next sample.
Starting it from the driver's reset value instead changes real decisions: at
RSSI 30 with samples 400 then 800 the vendor averages 275 and stays at `0x83`,
where a reset start averages 500 and moves to `0xcd`.

`tools/test-rtw8703b-cck-pd.py` compiles the two functions and the two
initialisation lines out of the patch, then compares register value, write
count and average with a transcription of the vendor function on every step:
404992 steps, and 9 deliberate mutations of the patch are all caught. It proves
the arithmetic agrees with the transcription. It says nothing about the radio.

`tools/test-rtw8703b-cck-pd-kernel.sh` covers the integration that model cannot.
It applies `0018` to `0021` to mainline `28924df2a` in a `debian:trixie`
container and runs `tools/rtw8703b-cck-pd-kunit/rtw8703b_cck_pd_kunit.c` under
KUnit on 32-bit ARM in QEMU. The test calls the real `rtw_phy_cck_pd()`, the
ops of `rtw8703b_hw_spec` and `phy_set_param` with the real BB table, through
a fake `rtw_hci_ops` register file. It checks the table above at each edge,
that `ext_lna_2g` changes nothing, and that a second `phy_set_param`, which
`rtw_power_on()` runs on every interface up, reloads `0x83` and records level 1
with the average at 0. Five deliberate breakages of the patched driver each
fail a named case. The only code added to the driver is a one-line wrapper,
because `rtw_phy_cck_pd()` is static.

Sources: the vendor function comes from `rockchip-linux/kernel` branch
`develop-4.4` at `d7db16868`,
`drivers/net/wireless/rockchip_wlan/rtl8723cs/hal/phydm/phydm_dig.c`. The
`/work/kernel` tree at `f016d717` that earlier work read lives in a VM this
build could not reach, so that revision was not compared: before building an
image, repeat the `ext_lna` grep below on it, and add the vendor's early return
if anything there sets the flag.

Known differences from the vendor driver:

- The vendor's average survives an interface down/up. The patch restarts it at
  0 and records level 1 on each `phy_set_param`.
- The vendor's `odm_pause_cck_packet_detection` is not modelled.

The vendor function has an `if (p_dm_odm->ext_lna) return;`, and the patch
deliberately has no equivalent, because that branch cannot run on this chip. In
`rtl8723cs` at `d7db16868` the flag's only source is `pHalData->ExternalLNA_2G`,
and nothing in that driver assigns it, so it stays 0 in the zeroed adapter. The
efuse offset `EEPROM_2G_LNA_TYPE_GAIN_SEL_8703B` (`0xbd`) is defined and never
read. rtw88 does derive `efuse->ext_lna_2g` from bit 3 of that byte, and testing
it would stop the policy on a board where the vendor driver runs it. The grep
is in `docs/evidence/2026-11-10-cck-pd/ext-lna-vendor-grep.log`. The efuse of
this tablet was not read, because the result does not depend on it.

The build used Debian GCC 14.2.0, not the Buildroot GCC 14.3 of the project
image. It compiled only `drivers/net/wireless/realtek/rtw88/` with `W=1`, on
`28924df2a` plus `0018` to `0021`, with `multi_v7_defconfig` and
`taq102-mainline.config`: no compiler warnings, no errors. The one `warning:`
line in the log is Kconfig reporting an override of `U_SERIAL_CONSOLE`. The
logs are in `docs/evidence/2026-11-10-cck-pd/`, with `kunit.log` from the
kernel test. To repeat it in a
`debian:trixie` container with `gcc-arm-linux-gnueabihf`, `git`, `make`, `flex`,
`bison`, `bc`, `libssl-dev`, `perl` and `python3`, `kernel/mainline` mounted at
`/p`, and a checkout of `28924df2a` as the working directory:

```sh
git apply /p/0018-* /p/0019-*
I="-c user.name=build -c user.email=build@invalid"
git $I commit -qam "base: 0018 0019"
git $I am /p/experimental/0020-* /p/experimental/0021-*
A="ARCH=arm CROSS_COMPILE=arm-linux-gnueabihf-"
cp /p/taq102-mainline.config arch/arm/configs/taq102.config
make $A multi_v7_defconfig taq102.config
make $A -j"$(nproc)" prepare
make $A -j"$(nproc)" W=1 drivers/net/wireless/realtek/rtw88/
perl scripts/checkpatch.pl --strict --no-tree /p/experimental/0020-* /p/experimental/0021-*
```

Whether this helps is open. It needs an image with `0018` to `0021`, a boot on
the tablet, a successful association, and `0xa0a` observed moving with RSSI and
false alarms, before anyone sends it upstream.
