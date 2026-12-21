#!/usr/bin/env python3
"""Compare the radio DTB and local RTL8723BS UART configuration with the stock board."""
import argparse
from pathlib import Path
import struct
import subprocess

from check_stock import check_board, read_local, require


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
                                 for x in ("pwren", "cmd", "clk")] +
         [("gpio0_sdio0/sdio0-bus-width4", "sdio/sdio-bus4")]),
        (uart, uart, [("gpio1_uart1/uart1-" + x, "uart1/uart1-" + x)
                      for x in ("xfer", "cts", "rts")]),
    ):
        old_refs = cells(stock, source, "pinctrl-0")
        if source == uart:
            old_refs += cells(stock, bt, "pinctrl-0")
        new_refs = cells(radio, target, "pinctrl-0")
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
    args = parser.parse_args()
    check_pins(args.stock_dtb, args.radio_dtb)
    if args.power:
        check_power(args.stock_dtb, args.radio_dtb)
        print("AXP192 interrupt and disabled radio power connections match")
    check_uart(read_local(args.bt_config, 65541))
    print("SDIO and UART1 pin mux match, BT config requests 1500000 baud with flow control")
