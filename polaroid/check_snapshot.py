#!/usr/bin/env python3
"""Check the dedicated RK3126 AXP192 measurement DTB before packaging."""
import argparse
import subprocess

from check_radio import cells
from check_stock import require

BUS = "/i2c@20072000"
PMIC = BUS + "/pmic@34"
GROUP = "/pinctrl/i2c0/i2c0-xfer"


def check_snapshot(tree, *, iomux=False):
    def get(*args):
        return subprocess.check_output(["fdtget", *args], text=True).split()

    def string(node, key):
        return get("-t", "s", tree, node, key)

    require(string("/", "compatible") == ["polaroid,midb147pce51", "rockchip,rk3126"], "wrong board")
    for addr in ("mmc@10214000", "mmc@10218000", "mmc@1021c000", "serial@20064000",
                 "i2c@20056000", "i2c@2005a000", "i2c@2005e000"):
        require(string("/" + addr, "status") == ["disabled"], f"unexpected active {addr}")
    if iomux:
        grf = "/syscon@20008000"
        require(string(BUS, "status") == ["disabled"] and not get("-l", tree, BUS),
                "IOMUX must not probe I2C0")
        require(string(grf, "compatible") == ["rockchip,rk3128-grf", "syscon", "simple-mfd"]
                and cells(tree, grf, "reg") == (0x20008000, 0x1000), "unexpected GRF")
        return
    require(get("-l", tree, BUS) == ["pmic@34"] and not get("-l", tree, PMIC)
            and set(get("-p", tree, PMIC)) == {"compatible", "reg"}
            and string(PMIC, "compatible") == ["polaroid,mid4x10-axp192-snapshot"]
            and cells(tree, PMIC, "reg") == (0x34,), "unexpected I2C0 client or PMIC function")
    require(string("/aliases", "i2c0") == [BUS]
            and string(BUS, "status") == ["okay"]
            and string(BUS, "compatible") == ["rockchip,rk3128-i2c", "rockchip,rk3288-i2c"]
            and cells(tree, BUS, "reg") == (0x20072000, 0x1000)
            and cells(tree, BUS, "interrupts") == (0, 24, 4), "wrong I2C0 controller")
    cru, = cells(tree, "/clock-controller@20000000", "phandle")
    require(string(BUS, "clock-names") == ["i2c"]
            and cells(tree, BUS, "clocks") == (cru, 332)
            and cells(tree, BUS, "clock-frequency") == (100000,), "wrong I2C0 clock")
    bias = "/pinctrl/pcfg-pull-none"
    pull, = cells(tree, bias, "phandle")
    require(string(BUS, "pinctrl-names") == ["default"]
            and cells(tree, BUS, "pinctrl-0") == cells(tree, GROUP, "phandle")
            and set(get("-p", tree, bias)) == {"bias-disable", "phandle"}
            and cells(tree, GROUP, "rockchip,pins") == (0, 0, 1, pull, 0, 1, 1, pull),
            "wrong I2C0 pins or bias")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dtb")
    check_snapshot(parser.parse_args().dtb)
    print("Verified isolated I2C0 snapshot DTB at 100 kHz")
