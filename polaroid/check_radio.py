#!/usr/bin/env python3
"""Compare the radio DTB and local RTL8723BS UART configuration with the stock board."""
import argparse
from pathlib import Path
import re
import struct
import subprocess

from check_stock import check_board, read_local, require


def check_stock_idle(data):
    """Check only the filtered 5.1.1 idle radio observation, never dump raw data."""
    lines = [b" ".join(line.split()) for line in data.splitlines()]
    require(len(lines) == 19 and len(set(lines)) == 19, "incomplete or duplicate idle records")
    require(b"SDIO" in lines and b"sdio:c07v024CdB723" in lines, "unexpected SDIO function")
    for clock, counts in ((b"clk_sdio", b"1 1 74250000"), (b"g_hclk_sdio", b"1 1 148500000"),
                          (b"clk_uart1", b"0 0 24000000"), (b"g_pclk_uart1", b"0 0 74250000")):
        require(clock + b" " + counts in lines, "different controller clock state")
    for pin, group in ((3, "sdio0_cmd"), (30, "sdio0_pwren"), (32, "sdio0_clk"),
                       *((n, "sdio0-bus-width4") for n in (33, 34, 36, 37)),
                       (40, "uart1-cts"), (41, "uart1-xfer"), (42, "uart1-xfer"), (43, "uart1-rts")):
        bank, index = divmod(pin, 32)
        owner = "10218000.rksdmmc" if pin < 40 else "20064000.serial"
        claim = "gpio0:30" if pin == 30 else "(GPIO UNCLAIMED)"
        function = "gpio0_sdio0" if pin < 40 else "gpio1_uart1"
        if pin == 43:
            owner, claim = "wireless-bluetooth.19", "gpio1:43"
        record = (f"pin {pin} (gpio{bank}-{index}): {owner} {claim} function {function} group {group}")
        require(record.encode() in lines, f"unexpected idle pin {pin}")
    for record in (rb"gpio-30 \(spk_ctl *\) out lo", rb"gpio-43 \(ap6335_rts *\) out hi"):
        require(any(re.fullmatch(record, line) for line in lines), "unexpected speaker or RTS state")


def check_uart(data):
    # Linux drivers/bluetooth/btrtl.c, btrtl_get_uart_settings().
    require(len(data) >= 6, "short Realtek config")
    magic, size = struct.unpack_from("<IH", data)
    require(magic == 0x8723ab55 and size == len(data) - 6, "invalid config header")
    pos = 6
    found = False
    while pos < len(data):
        require(pos + 3 <= len(data), "short config entry")
        offset, length = struct.unpack_from("<HB", data, pos)
        pos += 3
        require(pos + length <= len(data), "truncated config payload")
        if offset == 0x0c:
            require(not found and length >= 13, "invalid UART settings")
            speed, = struct.unpack_from("<I", data, pos)
            require(speed in (0x04928002, 0x01128002), "expected 1500000 baud")
            require(data[pos + 12] & 4, "hardware flow control disabled")
            found = True
        pos += length
    require(found, "no UART entry")


def cells(tree, node, key):
    raw = subprocess.check_output(["fdtget", "-t", "u", tree, node, key])
    return tuple(map(int, raw.split()))


def sdio_bus_pins(tree, *, migrate=False):
    """Keep GPIO0_D6 out of the SDIO mux, even with a renamed pin group."""
    node = "/mmc@10218000"
    group = "/pinctrl/sdio/sdio-"
    refs = cells(tree, node, "pinctrl-0")
    require(subprocess.check_output(["fdtget", tree, node, "pinctrl-names"]).strip() == b"default",
            "unexpected SDIO pin states")
    expected = []
    for name, pins in (("cmd", (0, 3, 2)), ("clk", (1, 0, 2)),
                       ("bus4", (1, 1, 2, 1, 2, 2, 1, 4, 2, 1, 5, 2))):
        values = cells(tree, group + name, "rockchip,pins")
        require(len(values) % 4 == 0 and
                tuple(v for i, v in enumerate(values) if i % 4 != 3) == pins,
                "unexpected SDIO bus pins")
        handle, = cells(tree, group + name, "phandle")
        expected.append(handle)
    require(len(expected) == len(set(expected)) == 3 and all(expected), "invalid SDIO phandles")
    if len(refs) == 4:
        # Legacy disabled profiles copied the vendor PWREN group. Only the
        # disposable SD tree may be rewritten, never the source DTB.
        power = group + "pwren"
        pins = cells(tree, power, "rockchip,pins")
        handle = subprocess.check_output(["fdtget", "-t", "u", "-d", "0", tree, power, "phandle"])
        require(subprocess.check_output(["fdtget", tree, node, "status"]).strip() == b"disabled"
                and int(handle) == refs[0] != 0 and refs[0] not in expected
                and len(pins) == 4 and pins[:3] == (0, 30, 1), "unexpected legacy SDIO power pin")
        refs = refs[1:]
        require(refs == tuple(expected), "unexpected legacy SDIO bus")
        if migrate:
            subprocess.run(["fdtput", "-t", "u", tree, node, "pinctrl-0", *map(str, refs)], check=True)
            refs = cells(tree, node, "pinctrl-0")
    require(refs == tuple(expected), "unexpected SDIO pin groups")
    return refs


def check_pins(stock, radio):
    check_board(read_local(stock, 1024 * 1024))
    old = "/pinctrl@20008000/"
    sdio = "/rksdmmc@10218000"
    uart = "/serial@20064000"
    bt = "/wireless-bluetooth"
    require(cells(stock, bt, "uart_rts_gpios") ==
            (*cells(stock, old + "gpio1@20080000", "phandle"), 11, 1), "unexpected RTS GPIO")
    for node, prop in (("/wireless-wlan", "axp_gpio_level"), (bt, "axp_bt_gpio_level")):
        require(cells(stock, node, prop) == (1,), "unexpected radio enable polarity")
    for left, right in (("clock-frequency", "max-frequency"), ("bus-width", "bus-width")):
        require(cells(stock, sdio, left) == cells(radio, "/mmc@10218000", right),
                "SDIO parameters differ")
    require(cells(radio, uart + "/bluetooth", "max-speed") == (1500000,), "BT speed mismatch")
    for source, target, groups in (
        (sdio, "/mmc@10218000", [("gpio0_sdio0/sdio0_" + x, "sdio/sdio-" + x)
                                 for x in ("cmd", "clk")] +
         [("gpio0_sdio0/sdio0-bus-width4", "sdio/sdio-bus4")]),
        (uart, uart, [("gpio1_uart1/uart1-" + x, "uart1/uart1-" + x)
                      for x in ("xfer", "cts", "rts")]),
    ):
        old_refs = cells(stock, source, "pinctrl-0")
        if source == uart:
            old_refs += cells(stock, bt, "pinctrl-0")
            new_refs = cells(radio, target, "pinctrl-0")
        else:
            pwren = old + "gpio0_sdio0/sdio0_pwren"
            gpio0 = cells(stock, old + "gpio0@2007c000", "phandle")
            require(old_refs[:1] == cells(stock, pwren, "phandle") and
                    cells(stock, pwren, "rockchip,pins") == (0xd61,) and
                    cells(stock, "/codec@20030000", "spk_ctl_io") == (*gpio0, 30, 0),
                    "unexpected stock SDIO and speaker routing")
            old_refs = old_refs[1:]
            new_refs = sdio_bus_pins(radio)
        require(len(old_refs) == len(new_refs) == len(groups), "unexpected pin group count")
        for (vendor, mainline), before, after in zip(groups, old_refs, new_refs):
            vendor, mainline = old + vendor, "/pinctrl/" + mainline
            require(cells(stock, vendor, "phandle") == (before,) and
                    cells(radio, mainline, "phandle") == (after,), "wrong pin group reference")
            values = cells(radio, mainline, "rockchip,pins")
            require(len(values) % 4 == 0, "invalid mainline pins")
            # Stock packs bank, A-D port, line and mux into four nibbles.
            packed = [(bank << 12) | ((10 + pin // 8) << 8) | ((pin % 8) << 4) | mux
                      for bank, pin, mux in zip(values[::4], values[1::4], values[2::4])]
            require(sorted(packed) == sorted(cells(stock, vendor, "rockchip,pins")),
                    f"pin mux mismatch at {mainline}")


def check_power(stock, radio):
    for node in ("/mmc@10214000", "/mmc@1021c000"):
        status = subprocess.check_output(["fdtget", "-t", "s", radio, node, "status"])
        require(status.strip() == b"disabled", f"unexpected active node {node}")
    check_radio_power(stock, radio)


def check_sdio_voltage(tree):
    # RK3126 stock WLAN skips sdio_vref. No measured supply or switch yet.
    props = subprocess.check_output(["fdtget", "-p", tree, "/mmc@10218000"], text=True).split()
    unverified = {"sdio_vref", "vqmmc-supply", "vqmmc2-supply", "voltage-ranges"}
    unexpected = sorted(p for p in props if p in unverified or p.startswith("sd-uhs-"))
    require(not unexpected, f"unverified SDIO voltage settings: {unexpected}")


def check_radio_power(stock, radio):
    check_sdio_voltage(radio)
    bus = "/i2c@20072000"
    old = bus + "/axp192@34"
    pmic = bus + "/pmic@34"
    bt = "/serial@20064000/bluetooth"
    for node in (bus, pmic, "/radio-gpio", "/wlan-pwrseq", "/mmc@10218000",
                 "/serial@20064000", bt):
        status = subprocess.check_output(["fdtget", "-t", "s", radio, node, "status"])
        require(status.strip() == b"disabled", f"unexpected active node {node}")
    require(cells(stock, old, "reg") == cells(radio, pmic, "reg") == (0x34,), "wrong PMIC")
    require(cells(radio, "/radio-gpio", "pmic") == cells(radio, pmic, "phandle"),
            "wrong GPIO supplier")
    old_parent, *irq = cells(stock, old + "/axp192-irq", "axp,irq-gpio")
    require((old_parent,) == cells(stock, "/pinctrl@20008000/gpio2@20084000", "phandle")
            and cells(radio, pmic, "interrupt-parent") ==
            cells(radio, "/pinctrl/gpio@20084000", "phandle")
            and tuple(irq) == cells(radio, pmic, "interrupts") == (9, 8), "wrong PMIC IRQ")
    require(cells(radio, "/mmc@10218000", "mmc-pwrseq") ==
            cells(radio, "/wlan-pwrseq", "phandle"), "wrong SDIO power sequence")
    gpio, = cells(radio, "/radio-gpio", "phandle")
    require(cells(radio, "/wlan-pwrseq", "reset-gpios") == (gpio, 0, 1),
            "expected active-low WLAN reset on GPIO3")
    require(cells(radio, bt, "enable-gpios") == (gpio, 1, 0),
            "expected active-high Bluetooth enable on GPIO4")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stock_dtb", type=Path)
    parser.add_argument("radio_dtb", type=Path)
    parser.add_argument("bt_config", type=Path)
    parser.add_argument("--power", action="store_true", help="verify the disabled AXP192 wiring")
    parser.add_argument("--stock-idle", type=Path, help="filtered private factory radio observation")
    args = parser.parse_args()
    if args.stock_idle:
        check_stock_idle(read_local(args.stock_idle, 4096))
        print("Matched stock SDIO and idle UART1 clocks, pin owners and GPIO reports")
    check_pins(args.stock_dtb, args.radio_dtb)
    if args.power:
        check_power(args.stock_dtb, args.radio_dtb)
        print("AXP192 interrupt and disabled radio power connections match")
    check_uart(read_local(args.bt_config, 65541))
    print("SDIO and UART1 pin mux match, BT config requests 1500000 baud with flow control")
